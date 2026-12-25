"""Threads の「今日の買い時」に付ける短い縦長動画（1080×1920・30fps・音なし）を作る。

  python scripts/make_video.py --need          今日が動画を作る日なら 0、そうでなければ 1 で終わる（作らない）
  python scripts/make_video.py --out site/video  動画を作って site/video/deals-<日付>.mp4 に書き出す
  python scripts/make_video.py --out DIR --id <商品ID>   商品を指定して作る（確認用）
  python scripts/make_video.py --out DIR --stills 2,8,12,16   指定した秒の静止画だけ書き出す（確認用）

取り上げる商品は、scripts/threads_post.py の「今日の買い時」の1番目（値下がりの大きい順）と同じ。
毎朝の update.yml でサイトと一緒に公開し、threads_post.py がその URL を Threads に渡す。
同じ動画は TikTok などにもそのまま使える（投稿は手作業）。

動画に入れるもの：【PR】表記（常に表示）、商品名、値段の記録のグラフ（縦軸は0円から・日付の目盛りつき）、
今日の最安値、判定（今が買い時／お買い得）。90日の平均など判定の根拠の数字は入れない（サイトで見てもらう）。
必要なもの：Pillow、ffmpeg、Noto Sans CJK（Actions では apt の fonts-noto-cjk）。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as B  # noqa: E402
import threads_post as T  # noqa: E402

W, H, FPS = 1080, 1920, 30
SCENES = [(0, 3.5), (3.5, 10.0), (10.0, 13.5), (13.5, 17.0)]
INK = (29, 32, 51); SUB = (95, 99, 122); ACC = (255, 90, 60); PINK = (255, 61, 119); WHITE = (255, 255, 255)
FONT_DIRS = [*[d for d in os.environ.get('KAIDOKI_FONT_DIR', '').split(':') if d], "/usr/share/fonts/opentype/noto", "/usr/share/fonts/opentype/noto-cjk", "/usr/share/fonts/noto-cjk"]


# ---------- 何を作るか ----------

def today_jst() -> dt.date:
    return dt.datetime.now(T.JST).date()


def lead_item(today: dt.date, pid: str | None = None) -> dict | None:
    """動画にする商品と、その記録。Threads の「今日の買い時」の1番目と同じ商品を選ぶ。"""
    if not pid:
        post = T.deals_post(today)
        if not post:
            return None
        pid = post["ids"][0]
    p = next(x for x in B.PRODUCTS if x["id"] == pid)
    a = B.analyze(json.loads((ROOT / "data/prices" / f"{pid}.json").read_text(encoding="utf-8")))
    if not a:
        return None
    days = a["days"][-90:]
    prices = [d["price"] for d in days]
    drop = None  # 今の値段になった日（直前より下がった最後の日）
    for i in range(len(prices) - 1, 0, -1):
        if prices[i] < prices[i - 1]:
            drop = i
            break
    if drop is not None and prices[-1] >= prices[drop - 1]:
        drop = None  # 下がったあと、また元の値段以上に戻っているときは「値下がり」と言わない
    return {"p": p, "a": a, "days": days, "prices": prices, "drop": drop, "today": today}


def need(today: dt.date) -> bool:
    if not T.CONF.get("deals_video", False) or not T.CONF.get("enabled", True):
        return False
    if T.CONF["schedule"].get(T.WD[today.weekday()]) != "deals":
        return False
    return T.deals_post(today) is not None


def video_name(today: dt.date) -> str:
    return f"deals-{today}.mp4"


# ---------- 絵を描く ----------

_FONTS: dict = {}


def F(weight: str, size: int):
    from PIL import ImageFont
    key = (weight, size)
    if key not in _FONTS:
        names = {"black": ["Black", "Bold"], "bold": ["Bold"], "medium": ["Medium", "Regular"]}[weight]
        path = next(f"{d}/NotoSansCJK-{n}.ttc" for n in names for d in FONT_DIRS if os.path.exists(f"{d}/NotoSansCJK-{n}.ttc"))
        _FONTS[key] = ImageFont.truetype(path, size, index=0)  # index 0 = 日本語（JP）
    return _FONTS[key]


def clamp(x): return max(0.0, min(1.0, x))
def ease(x): x = clamp(x); return 1 - (1 - x) ** 3
def back(x):
    x = clamp(x); c = 1.7
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2
def fade(t, a, b, fin=.4, fout=.4):
    if t < a or t > b: return 0.0
    return min(clamp((t - a) / fin) if fin else 1, clamp((b - t) / fout) if fout else 1)
def md(d: dt.date) -> str: return f"{d.month}/{d.day}"


class Layer:
    """透明な層に描いてから重ねる（半透明を正しく合成するため）。"""
    def __init__(self, base):
        from PIL import Image, ImageDraw
        self.base = base
        self.img = Image.new("RGBA", base.size, (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)
    def __enter__(self): return self.d
    def __exit__(self, *a): self.base.alpha_composite(self.img)


def text(L, xy, s, font, fill, alpha=1.0, anchor="la"):
    if alpha <= 0.01: return
    with Layer(L) as d:
        d.text(xy, s, font=font, fill=fill + (int(255 * alpha),), anchor=anchor)


def card(L, box, alpha):
    if alpha <= 0.01: return
    x0, y0, x1, y1 = box
    with Layer(L) as d:
        d.rounded_rectangle([x0, y0 + 10, x1, y1 + 10], 40, fill=PINK + (int(30 * alpha),))
        d.rounded_rectangle(box, 40, fill=WHITE + (int(245 * alpha),))


def wrap(s: str, font, maxw: int) -> list[str]:
    """空白で区切って折り返す。1語が長すぎるときは文字の途中で折る。"""
    lines, cur = [], ""
    for w in s.split():
        cand = (cur + " " + w).strip()
        if font.getlength(cand) <= maxw:
            cur = cand
            continue
        if cur:
            lines.append(cur)
        cur = ""
        for ch in w:
            if font.getlength(cur + ch) > maxw:
                lines.append(cur); cur = ""
            cur += ch
    if cur:
        lines.append(cur)
    return lines


class Video:
    def __init__(self, it: dict):
        from PIL import Image, ImageDraw
        self.it = it
        p, a = it["p"], it["a"]
        self.verdict = a["verdict"]
        self.first = dt.date.fromisoformat(it["days"][0]["date"])
        self.end = dt.date.fromisoformat(it["days"][-1]["date"])
        parts = p["name"].split(maxsplit=1)
        self.maker, rest = (parts[0], parts[1]) if len(parts) == 2 else ("", p["name"])
        for size in (64, 56, 48):
            self.title_font = F("black", size)
            self.title = wrap(rest, self.title_font, 820)
            if len(self.title) <= 3:
                break
        self.title = self.title[:3]
        # 背景（サイトの今どき風テーマと同じ配色のグラデーション）
        self.bg = Image.new("RGB", (W, H))
        d = ImageDraw.Draw(self.bg)
        top, mid, bot = (255, 241, 232), (255, 230, 239), (233, 236, 255)
        for y in range(H):
            u = y / H
            c0, c1, k = (top, mid, u / .45) if u < .45 else (mid, bot, (u - .45) / .55)
            d.line([(0, y), (W, y)], fill=tuple(int(c0[i] + (c1[i] - c0[i]) * k) for i in range(3)))

    # 常に出すもの
    def chrome(self, L):
        from PIL import ImageDraw
        d = ImageDraw.Draw(L)
        d.rounded_rectangle([70, 150, 210, 214], 32, fill=INK + (255,))
        text(L, (140, 182), "PR", F("bold", 36), WHITE, anchor="mm")
        text(L, (240, 182), B.SITE.get("name", "暮らしの買い時ナビ"), F("bold", 38), INK, anchor="lm")

    def s1(self, L, t):
        al = fade(t, 0, 3.5, .01, .4)
        today = self.it["today"]
        u = ease(t / .7)
        text(L, (540, 640 + 40 * (1 - u)), f"{md(today)}（{T.WD[today.weekday()]}）の買い時", F("bold", 64), ACC, al * u, "mm")
        if self.it["drop"] is not None:
            big = ["値下がり", "しています"]
        elif self.verdict == "best":
            big = ["安い値段が", "続いています"]
        else:
            big = ["いつもより", "安くなっています"]
        u2 = ease((t - .35) / .8)
        f = F("black", 150 if max(len(x) for x in big) <= 5 else 120)
        text(L, (540, 860 + 50 * (1 - u2)), big[0], f, INK, al * u2, "mm")
        text(L, (540, 1040 + 50 * (1 - u2)), big[1], f, INK, al * u2, "mm")
        u3 = ease((t - 1.2) / .6)
        text(L, (540, 1250), "毎日の値段の記録から", F("medium", 48), SUB, al * u3, "mm")

    def s2(self, L, t):
        al = fade(t, 0, 6.5, .45, .45)
        u = ease(t / .6)
        oy = 40 * (1 - u)
        a = al * u
        card(L, (70, 300 + oy, 1010, 1480 + oy), a)
        y = 370 + oy
        if self.maker:
            text(L, (130, y), self.maker, F("bold", 42), ACC, a); y += 60
        lh = int(self.title_font.size * 1.3)
        for line in self.title:
            text(L, (130, y), line, self.title_font, INK, a); y += lh
        # グラフ（縦軸は0円から）
        days, prices = self.it["days"], self.it["prices"]
        gx0, gx1, gy0, gy1 = 150, 930, max(y + 90, 680 + oy), 1060 + oy
        span = max((self.end - self.first).days, 1)
        hi = max(prices) * 1.12
        XD = lambda d: gx0 + (gx1 - gx0) * (d - self.first).days / span
        pts = [(XD(dt.date.fromisoformat(d["date"])), gy1 - (gy1 - gy0) * pr / hi) for d, pr in zip(days, prices)]
        step = next(s for s in (7, 14, 28, 56) if span // s + 1 <= 4 or s == 56)
        weekly = [self.end - dt.timedelta(days=k) for k in range(0, span + 1, step)]
        drop_d = dt.date.fromisoformat(days[self.it["drop"]]["date"]) if self.it["drop"] is not None else None
        with Layer(L) as d:
            for i in range(4):
                yy = gy0 + (gy1 - gy0) * i / 3
                d.line([(gx0, yy), (gx1, yy)], fill=(225, 227, 238, int(255 * a)), width=2)
            for wd in weekly[1:]:
                x = XD(wd)
                d.line([(x, gy0), (x, gy1)], fill=(230, 232, 242, int(255 * a)), width=2)
            if (gx1 - gx0) / span >= 8:
                for k in range(span + 1):
                    x = XD(self.first + dt.timedelta(days=k))
                    d.line([(x, gy1), (x, gy1 + 10)], fill=(170, 173, 192, int(255 * a)), width=2)
            for wd in weekly + ([drop_d] if drop_d else []):
                x = XD(wd)
                d.line([(x, gy1), (x, gy1 + 18)], fill=(150, 153, 172, int(255 * a)), width=3)
            d.line([(gx0, gy1), (gx1, gy1)], fill=(170, 173, 192, int(255 * a)), width=3)
            prog = ease((t - .5) / 2.6) * (len(pts) - 1)
            k = int(prog); fr = prog - k
            shown = pts[:k + 1]
            if k < len(pts) - 1:
                (x0, y0), (x1, y1) = pts[k], pts[k + 1]
                shown = shown + [(x0 + (x1 - x0) * fr, y0 + (y1 - y0) * fr)]
            if len(shown) >= 2:
                d.polygon(shown + [(shown[-1][0], gy1), (shown[0][0], gy1)], fill=ACC + (int(40 * a),))
                d.line(shown, fill=ACC + (int(255 * a),), width=10, joint="curve")
                if len(pts) <= 45:  # 毎朝の記録の点（多すぎるときは省く）
                    for (x, yy) in pts[:k + 1]:
                        d.ellipse([x - 7, yy - 7, x + 7, yy + 7], fill=ACC + (int(255 * a),))
                ex, ey = shown[-1]
                d.ellipse([ex - 16, ey - 16, ex + 16, ey + 16], fill=WHITE + (int(255 * a),), outline=ACC + (int(255 * a),), width=8)
        fl = F("medium", 34)
        labels = {wd: SUB for wd in weekly}
        if drop_d:
            labels = {wd: c for wd, c in labels.items() if abs(XD(wd) - XD(drop_d)) >= 120}
            labels[drop_d] = PINK
        for wd, col in labels.items():
            x = XD(wd)
            anchor = "rm" if wd == self.end else ("lm" if x - gx0 < 40 else "mm")
            text(L, (x + (12 if anchor == "rm" else 0), gy1 + 55), md(wd), fl, col, a, anchor)
        text(L, (gx1, gy1 + 105), f"毎朝の記録（{len(days)}日分）", F("medium", 30), SUB, a, "rm")
        if drop_d:
            u2 = ease((t - 2.4) / .5)
            lx = min(max(XD(drop_d) + 10, gx0 + 380), gx1)
            text(L, (lx, gy0 - 40), f"{md(drop_d)}から値下がり", F("bold", 40), PINK, a * u2, "rm")
        u3 = ease((t - 3.3) / .6)
        if u3 > 0:
            price = f"{self.it['prices'][-1]:,}"
            fp = F("black", 150 if len(price) <= 6 else 120)
            text(L, (130, 1200 + oy), f"{md(self.end)}の最安値", F("bold", 44), SUB, a * u3)
            text(L, (130, 1250 + oy + 20 * (1 - u3)), price, fp, INK, a * u3)
            px = 130 + fp.getlength(price) + 12
            text(L, (px, 1340 + oy + 20 * (1 - u3)), "円", F("black", 70), INK, a * u3)
            text(L, (px + 90, 1345 + oy), "（新品）", F("medium", 34), SUB, a * u3)

    def s3(self, L, t):
        from PIL import Image, ImageDraw
        al = fade(t, 0, 3.5, .35, .4)
        s = back(t / .6)
        label = B.VERDICTS[self.verdict][0]
        if s > 0:
            bw, bh, cx, cy = 760 * s, 230 * s, 540, 820
            with Layer(L) as d:
                d.rounded_rectangle([cx - bw / 2, cy - bh / 2 + 12, cx + bw / 2, cy + bh / 2 + 12], int(115 * s), fill=PINK + (int(60 * al),))
            with Layer(L) as d:
                d.rounded_rectangle([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], int(115 * s), fill=ACC + (int(255 * al),))
            if s > .5:
                text(L, (cx, cy - 6), label, F("black", int((118 if len(label) <= 5 else 104) * s)), WHITE, al, "mm")
        if self.verdict == "best":
            sub = ([f"記録を始めた{md(self.first)}から", "いちばん安い水準です"] if len(self.it["a"]["days"]) < 90
                   else ["ここ90日で", "いちばん安い水準です"])
        else:
            sub = ["いつもより", "安くなっています"]
        u = ease((t - .7) / .6)
        f = F("bold", 56)
        text(L, (540, 1060 + 30 * (1 - u)), sub[0], f, INK, al * u, "mm")
        text(L, (540, 1145 + 30 * (1 - u)), sub[1], f, INK, al * u, "mm")
        text(L, (540, 1290), "値段は毎日変わります", F("medium", 42), SUB, al * u, "mm")

    def s4(self, L, t):
        al = fade(t, 0, 3.5, .4, .01)
        u = ease(t / .7)
        text(L, (540, 640 + 30 * (1 - u)), "家電・日用品の値段を", F("bold", 58), INK, al * u, "mm")
        text(L, (540, 725 + 30 * (1 - u)), "毎朝記録しています", F("bold", 58), INK, al * u, "mm")
        u2 = ease((t - .5) / .7)
        card(L, (110, 880, 970, 1180), al * u2)
        text(L, (540, 990), B.SITE.get("name", "暮らしの買い時ナビ"), F("black", 80), INK, al * u2, "mm")
        text(L, (540, 1085), "いつもの買い物を、いちばん安いときに。", F("medium", 38), ACC, al * u2, "mm")
        u3 = ease((t - 1.1) / .6)
        text(L, (540, 1300), "くわしいグラフと買い時の判定は", F("bold", 50), INK, al * u3, "mm")
        text(L, (540, 1375), "サイトで見られます", F("bold", 50), INK, al * u3, "mm")
        host = B.SITE["base_url"].split("//", 1)[-1].rstrip("/")
        text(L, (540, 1460), host, F("medium", 36), SUB, al * u3, "mm")

    def frame(self, t: float):
        L = self.bg.convert("RGBA")
        self.chrome(L)
        for (a, b), fn in zip(SCENES, (self.s1, self.s2, self.s3, self.s4)):
            if a <= t < b:
                fn(L, t - a)
        return L.convert("RGB")


def render_scene(args) -> str:
    it, i, out = args
    v = Video(it)
    a, b = SCENES[i]
    tmp, dst = out / f"_scene{i}.tmp.mp4", out / f"_scene{i}.mp4"
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                          "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "20", "-preset", "veryfast",
                          "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(tmp)], stdin=subprocess.PIPE)
    for k in range(round((b - a) * FPS)):
        p.stdin.write(v.frame(a + k / FPS).tobytes())
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError(f"ffmpeg が失敗しました（場面{i}）")
    os.replace(tmp, dst)
    return str(dst)


def main() -> None:
    args = sys.argv[1:]
    today = today_jst()
    if "--need" in args:
        ok = need(today)
        print("今日は買い時の動画を作る日です" if ok else "今日は動画を作りません")
        raise SystemExit(0 if ok else 1)
    out = Path(args[args.index("--out") + 1]) if "--out" in args else ROOT / "site/video"
    pid = args[args.index("--id") + 1] if "--id" in args else None
    it = lead_item(today, pid)
    if not it:
        print("買い時の商品が無いので、動画は作りません")
        return
    out.mkdir(parents=True, exist_ok=True)
    print(f"動画にする商品：{it['p']['name']}（{B.VERDICTS[it['a']['verdict']][0]}・記録{len(it['days'])}日分）")
    if "--stills" in args:
        v = Video(it)
        for s in args[args.index("--stills") + 1].split(","):
            v.frame(float(s)).save(out / f"still_{s}.png")
        return
    with ProcessPoolExecutor(max_workers=4) as ex:
        files = list(ex.map(render_scene, [(it, i, out) for i in range(len(SCENES))]))
    lst = out / "_list.txt"
    lst.write_text("".join(f"file '{Path(f).name}'\n" for f in files), encoding="utf-8")
    dst = out / video_name(today)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c", "copy", "-movflags", "+faststart", str(dst)], check=True)
    for f in files + [str(lst)]:
        os.remove(f)
    print(f"動画を書き出しました：{dst}（{dst.stat().st_size // 1024}KB）")


if __name__ == "__main__":
    main()
