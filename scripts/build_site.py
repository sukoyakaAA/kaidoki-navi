"""config/ と data/prices/ から静的サイトを site/ に生成する。

  python scripts/build_site.py                 本番（sample 商品は出さない）
  python scripts/build_site.py --with-samples  デザイン確認用（サンプル表示の帯つき）
  python scripts/build_site.py --local         リンクを相対パスにしてローカルで開けるようにする
"""
from __future__ import annotations

import datetime as dt
import html
import json
import shutil
import re
import statistics
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site"
SITE = json.loads((ROOT / "config/site.json").read_text(encoding="utf-8"))
CATS = json.loads((ROOT / "config/categories.json").read_text(encoding="utf-8"))
PRODUCTS = json.loads((ROOT / "config/products.json").read_text(encoding="utf-8"))
WITH_SAMPLES = "--with-samples" in sys.argv
LOCAL = "--local" in sys.argv
THEME = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--theme=")), SITE.get("theme", ""))
BASE = "" if LOCAL else SITE["base_path"]
JST = dt.timezone(dt.timedelta(hours=9))
SOURCES = {"rakuten": "楽天市場", "yahoo": "Yahoo!ショッピング"}
CATNAME = {c["id"]: c["name"] for c in CATS}
SUBNAME = {(c["id"], sc["id"]): sc["name"] for c in CATS for sc in c.get("subcategories", [])}
CAT_ORDER = [c["id"] for c in CATS]
_TREND_FILE = ROOT / "content/trend.json"
TREND = json.loads(_TREND_FILE.read_text(encoding="utf-8")) if _TREND_FILE.exists() else None
GUIDES = sorted((json.loads(f.read_text(encoding="utf-8")) for f in (ROOT / "content/guides").glob("*.json")),
                key=lambda g: g["updated"], reverse=True) if (ROOT / "content/guides").exists() else []


def subname(p: dict) -> str:
    return SUBNAME.get((p["category"], p.get("sub", "")), CATNAME[p["category"]])


def sub_order(p: dict) -> int:
    subs = [sc["id"] for c in CATS if c["id"] == p["category"] for sc in c.get("subcategories", [])]
    return subs.index(p["sub"]) if p.get("sub") in subs else len(subs)
e = html.escape


def shop_url(u: str) -> str:
    """バリューコマースの審査が通るまでは（site.json の vc_active が false の間は）、
    報酬リンクを外して商品ページへ直接つなぐ。押した人がエラーページで止まらないようにするため。"""
    if SITE.get("vc_active", True) or "ck.jp.ap.valuecommerce.com" not in u:
        return u
    q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
    return q.get("vc_url", [u])[0]


def search_query(p: dict) -> str:
    """ほかのお店で検索するための言葉。型番があれば「メーカー名＋型番」、なければ商品名（括弧の中は除く）。"""
    name = re.sub(r"[（(].*?[)）]", "", p["name"]).strip()
    generic = {"USB-C", "USB-A", "IH", "LED", "PD"}
    models = [m for m in re.findall(r"[A-Z][A-Z0-9]*-[A-Z0-9-]+|[A-Z]{2,}[0-9][A-Z0-9]*", name) if m not in generic]
    maker = name.split()[0]
    return f"{maker} {models[-1]}" if models else name


def shop_links(q: str) -> list[tuple[str, str, str]]:
    """ほかのお店の検索結果へのリンク（店名・URL・rel）。楽天市場だけアフィリエイトリンク。"""
    qe = urllib.parse.quote(q)
    rakuten = f"https://search.rakuten.co.jp/search/mall/{qe}/"
    aff = SITE.get("rakuten_affiliate_id")
    if aff:
        rakuten = f"https://hb.afl.rakuten.co.jp/hgc/{aff}/?pc={urllib.parse.quote(rakuten, safe='')}"
    return [("楽天市場", rakuten, "sponsored noopener"),
             ("Amazon", f"https://www.amazon.co.jp/s?k={qe}", "nofollow noopener"),
             ("ヨドバシ", f"https://www.yodobashi.com/?word={qe}", "nofollow noopener"),
             ("ビックカメラ", f"https://www.biccamera.com/bc/category/?q={qe}", "nofollow noopener")]


def shop_row(p: dict) -> str:
    """Yahoo!のボタンのすぐ下に並べる、楽天市場・Amazon・ビックカメラの小さめのボタン（値段は載せない）。"""
    btns = "".join(f'<a class="sbtn" href="{e(u)}" target="_blank" rel="{r}">{e(n)}</a>'
                   for n, u, r in shop_links(search_query(p)) if n != "ヨドバシ")
    return f'<div class="srow"><p>ほかのお店でさがす</p><div>{btns}</div></div>'


def other_shops(p: dict) -> str:
    """値段は載せずに、ほかのお店の検索結果へのリンクだけを並べる（各社の値段を勝手に集めることはしない）。"""
    q = search_query(p)
    shops = shop_links(q)
    btns = "".join(f'<a class="oshop" href="{e(u)}" target="_blank" rel="{r}">{e(n)} ›</a>' for n, u, r in shops)
    return (f'<section class="panel"><h2 class="sec">ほかのお店でも確かめる</h2>'
            f'<p class="small">「{e(q)}」で各お店の検索結果を開きます。値段はリンク先でご確認ください。'
            f'楽天市場へのリンクはアフィリエイトリンクです。</p><div class="oshops">{btns}</div></section>')


def used_panel(p: dict, cur: dict) -> str:
    """中古の最安値（参考）。家電・ガジェットだけ。買い時の判定には使わない。"""
    u = cur.get("used")
    if p.get("category") not in ("kaden", "gadget") or not u:
        return ""
    if u["price"] >= cur["price"]:
        return ""  # 新品より高い中古は載せても意味がないので出さない
    src = SOURCES.get(u.get("src"), "")
    return f'''<section class="panel used-panel">
  <h2 class="sec">中古の最安値（参考）</h2>
  <ul class="offers"><li class="offer">
  <div class="o-shop"><strong class="src">{src}</strong><span class="used-tag">中古</span><span class="shop">{e(u.get("shop", ""))}</span></div>
  <div class="op">{yen(u["price"])}</div>
  <a class="btn btn-sub" href="{e(shop_url(u["url"]))}" target="_blank" rel="sponsored noopener">{src}で見る ›</a>
</li></ul>
  <p class="small">中古品です。傷や付属品の有無など、状態は1点ずつ違います。購入前にお店のページで必ずご確認ください。この値段は買い時の判定には含めていません（判定は新品の値段だけで行っています）。</p>
</section>'''


TOP_PER_CAT = 8


def yen(n: float) -> str:
    return f"{int(round(n)):,}円"


def jdate(s: str) -> str:
    d = dt.date.fromisoformat(s)
    return f"{d.year}年{d.month}月{d.day}日"


def url(path: str, depth: int) -> str:
    """depth はそのページの階層（index=0, item/x.html=1）。ローカル時は相対パスにする。"""
    if LOCAL:
        return ("../" * depth) + path
    return f"{BASE}/{path}"


# ---------- アイコン（線画SVG。端末によって見た目が変わらない） ----------

ICON_PATHS = {
    "kaden":   '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M5 9h14"/><path d="M8 6h2"/><circle cx="12" cy="15" r="3"/>',
    "gadget":  '<path d="M4 14v-2a8 8 0 0 1 16 0v2"/><rect x="3" y="14" width="5" height="7" rx="2"/><rect x="16" y="14" width="5" height="7" rx="2"/>',
    "nichiyo": '<path d="M3 10h18l-2 10H5z"/><path d="M8 10l4-6 4 6"/>',
    "shomo":   '<path d="M9 3h6v3H9z"/><path d="M8 6h8l1 4v10a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V10z"/><path d="M7 13h10"/>',
    "tag":     '<path d="M3 12V4a1 1 0 0 1 1-1h8l9 9-9 9z"/><circle cx="8" cy="8" r="1.5"/>',
    "chart":   '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/>',
    "clock":   '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "shop":    '<path d="M4 9l1-5h14l1 5"/><path d="M4 9h16v11H4z"/><path d="M9 20v-6h6v6"/>',
    "search":  '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
    "check":   '<path d="M5 12l5 5 9-10"/>',
    "trend":   '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    "book":    '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 21V5"/><path d="M8 7h7M8 11h7"/>',
}


def icon(name: str, cls: str = "ic") -> str:
    return (f'<svg class="{cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICON_PATHS[name]}</svg>')


# ---------- 判定 ----------

VERDICTS = {
    "best":  ("今が買い時",   "ここ90日でいちばん安い水準です"),
    "good":  ("お買い得",     "いつもより安くなっています"),
    "usual": ("ふつう",       "いつもと同じくらいの値段です"),
    "wait":  ("待ちが吉",     "いつもより高め。値下がりを待つのがおすすめです"),
    "new":   ("記録中",       "値段の記録を始めたばかりです"),
}


def analyze(hist: list[dict]) -> dict | None:
    days = []
    for h in hist:
        offers = [(s, h[s]) for s in SOURCES if s in h]
        if offers:
            _, best = min(offers, key=lambda x: x[1]["price"])
            # 中古（h["used"]）は判定・グラフには使わず、商品ページの参考枠にだけ出す
            days.append({"date": h["date"], "price": best["price"], "offers": dict(offers), "used": h.get("used")})
    if not days:
        return None
    days.sort(key=lambda d: d["date"])
    cur = days[-1]
    last90 = [d["price"] for d in days[-90:]]
    lo, hi, avg = min(last90), max(last90), statistics.mean(last90)
    if len(days) < SITE["min_days_for_verdict"]:
        v = "new"
    elif cur["price"] <= lo * 1.01:
        v = "best"
    elif cur["price"] <= avg * 0.96:
        v = "good"
    elif cur["price"] >= avg * 1.04:
        v = "wait"
    else:
        v = "usual"
    image = next((o.get("image") for o in cur["offers"].values() if o.get("image")), "")
    return {"days": days, "current": cur, "min": lo, "max": hi, "avg": avg,
            "diff": cur["price"] - avg, "verdict": v, "updated": cur["date"], "image": image,
            "shops": len(cur["offers"])}


# ---------- 図（SVG） ----------

def sparkline(days: list[dict]) -> str:
    """一覧のカードに付ける小さな値段の線グラフ（直近60日）。日付の目盛りつき。
    図は枠の幅に合わせて伸び縮みするので、線と目盛りは SVG、日付の文字と今日の点は HTML で重ねる。"""
    sel = days[-60:]
    if len(sel) < 2:
        return ""
    pts = [d["price"] for d in sel]
    dates = [dt.date.fromisoformat(d["date"]) for d in sel]
    first, end = dates[0], dates[-1]
    span = max((end - first).days, 1)
    H, BASE = 44, 37  # 線は 4〜32、目盛りは 37 から下
    lo, hi = min(pts), max(pts)
    rng = (hi - lo) or 1
    X = lambda d: 100 * (d - first).days / span
    xy = [(X(d), 4 + 28 * (1 - (p - lo) / rng)) for d, p in zip(dates, pts)]
    line = " ".join(f"{x:.2f},{y:.1f}" for x, y in xy)
    step = next(st for st in (7, 14, 28, 56) if span // st + 1 <= 4 or st == 56)
    weekly = [end - dt.timedelta(days=k) for k in range(0, span + 1, step)]
    ticks = f'<line x1="0" x2="100" y1="{BASE}" y2="{BASE}" class="tkb"/>'
    for k in range(span + 1):
        x = X(first + dt.timedelta(days=k))
        ticks += f'<line x1="{x:.2f}" x2="{x:.2f}" y1="{BASE}" y2="{BASE + 3}" class="tk"/>'
    for d in weekly:
        x = X(d)
        ticks += f'<line x1="{x:.2f}" x2="{x:.2f}" y1="{BASE}" y2="{BASE + 6}" class="tkw"/>'
    labels = ""
    for d in weekly:
        x = X(d)
        cls = "r" if d == end else ("l" if x < 12 else "")
        labels += f'<span class="{cls}" style="left:{x:.1f}%">{d.month}/{d.day}</span>'
    lx, ly = xy[-1]
    return (f'<div class="spark-w"><div class="spark-g"><svg class="spark" viewBox="0 0 100 {H}" preserveAspectRatio="none" aria-hidden="true">'
            f'{ticks}<polyline points="{line}"/></svg>'
            f'<span class="spark-dot" style="left:{lx:.1f}%;top:{ly / H * 100:.1f}%"></span></div>'
            f'<div class="spark-ax" aria-hidden="true">{labels}</div></div>')


def meter(a: dict, big: bool = False) -> str:
    """90日の最安値〜最高値の中で、今日の値段がどのあたりかを示すバー。"""
    lo, hi, cur = a["min"], a["max"], a["current"]["price"]
    pos = 50 if hi == lo else max(0, min(100, (cur - lo) / (hi - lo) * 100))
    labels = (f'<div class="meter-lb"><span>安い {yen(lo)}</span><span>高い {yen(hi)}</span></div>' if big
              else '<div class="meter-lb"><span>安い</span><span>高い</span></div>')
    return (f'<div class="meter{" big" if big else ""}" role="img" aria-label="90日の値段の幅の中で、今日は安い方から{int(pos)}%の位置">'
            f'<div class="meter-bar"><span class="meter-dot" style="left:{pos:.0f}%"></span></div>{labels}</div>')


def chart_svg(days: list[dict], avg: float, W: int = 720, H: int = 300, cls: str = "wide") -> str:
    pts = days[-90:]
    L, R, T, B = 78, 20, 20, 44
    prices = [d["price"] for d in pts]
    lo, hi = min(prices), max(prices)
    pad = max((hi - lo) * 0.15, hi * 0.02)
    ymin, ymax = lo - pad, hi + pad
    n = max(len(pts) - 1, 1)
    X = lambda i: L + (W - L - R) * i / n
    Y = lambda p: T + (H - T - B) * (1 - (p - ymin) / (ymax - ymin))
    last = len(pts) - 1
    if last > 0:  # 記録の抜けた日があっても、日付どおりの位置に置く
        d0 = dt.date.fromisoformat(pts[0]["date"])
        span0 = max((dt.date.fromisoformat(pts[-1]["date"]) - d0).days, 1)
        X = lambda i: L + (W - L - R) * (dt.date.fromisoformat(pts[i]["date"]) - d0).days / span0
    line = " ".join(f"{X(i):.1f},{Y(d['price']):.1f}" for i, d in enumerate(pts))
    area = f"{X(0):.1f},{H-B} {line} {X(last):.1f},{H-B}"
    grid = ""
    for k in range(4):
        p = ymin + (ymax - ymin) * k / 3
        y = Y(p)
        grid += f'<line x1="{L}" x2="{W-R}" y1="{y:.1f}" y2="{y:.1f}" class="g"/>'
        grid += f'<text x="{L-10}" y="{y+5:.1f}" text-anchor="end" class="ax">{int(round(p,-1)):,}</text>'
    # 日付の目盛り：毎日の短い線と、今日から1週ごと（狭い図では2週・4週ごと）の日付と縦の補助線
    end = dt.date.fromisoformat(pts[-1]["date"])
    first = dt.date.fromisoformat(pts[0]["date"])
    span = max((end - first).days, 1)
    XD = lambda d: L + (W - L - R) * (d - first).days / span  # 記録の抜けた日があっても日付の位置で置く
    max_labels = max(int((W - L - R) / 80), 2)
    step = next(s for s in (7, 14, 28, 56) if span // s + 1 <= max_labels or s == 56)
    labels = f'<line x1="{L}" x2="{W-R}" y1="{H-B}" y2="{H-B}" class="tkb"/>'
    if (W - L - R) / span >= 3:
        for k in range(span + 1):
            x = XD(first + dt.timedelta(days=k))
            labels += f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{H-B}" y2="{H-B+4}" class="tk"/>'
    k = 0
    while (d := end - dt.timedelta(days=k)) >= first:
        x = XD(d)
        if k:
            labels += f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{T}" y2="{H-B}" class="gv"/>'
        labels += f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{H-B}" y2="{H-B+8}" class="tkw"/>'
        anchor = "end" if k == 0 else ("start" if x - L < 24 else "middle")
        labels += f'<text x="{x:.1f}" y="{H-14}" text-anchor="{anchor}" class="ax">{d.month}/{d.day}</text>'
        k += step
    imin = prices.index(lo)
    ya = Y(avg)
    return f'''<svg viewBox="0 0 {W} {H}" role="img" aria-label="直近{len(pts)}日の最安値の推移グラフ" class="chart {cls}">
<defs><linearGradient id="ga-{cls.replace(" ", "-")}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#2c4f7c" stop-opacity=".22"/><stop offset="1" stop-color="#2c4f7c" stop-opacity="0"/></linearGradient></defs>
{grid}
<line x1="{L}" x2="{W-R}" y1="{ya:.1f}" y2="{ya:.1f}" class="avg"/>
<polygon points="{area}" fill="url(#ga-{cls.replace(" ", "-")})"/>
<polyline points="{line}" class="line"/>
<text x="{L+8}" y="{ya-8:.1f}" class="avgt">平均 {yen(avg)}</text>
<circle cx="{X(imin):.1f}" cy="{Y(lo):.1f}" r="6" class="dmin"/>
<circle cx="{X(last):.1f}" cy="{Y(prices[-1]):.1f}" r="8" class="dcur"/>
{labels}
</svg>'''


# ---------- トップの「表示の例」 ----------

def demo_html(today: str) -> str:
    """トップページで、商品ページの表示を見本として見せる。値段は架空の例（実在の商品ではない）。"""
    import math
    end = dt.date.fromisoformat(today)
    prices = []
    for i in range(90):
        base = 15800 - 900 * math.sin(i / 9) + 500 * math.sin(i / 3.3)
        if 30 <= i < 42:
            base -= 1200  # 途中で一度セール
        if i >= 84:
            base = 13900 - (i - 84) * 190  # 最後に値下がり
        prices.append(int(round(base, -1)))
    prices[-1] = min(prices) - 10
    hist = [{"date": (end - dt.timedelta(days=89 - i)).isoformat(), "yahoo": {"price": pr}} for i, pr in enumerate(prices)]
    a = analyze(hist)
    marks = "".join(f'<li>{badge(k)}<span>{e(VERDICTS[k][1])}</span></li>' for k in ("best", "good", "usual", "wait"))
    return f'''<section class="demo">
  <div class="sec-head"><h2 class="sec">こんなふうに表示します</h2></div>
  <p class="demo-lead">商品ごとに毎日の最安値を記録して、直近90日とくらべた「買い時マーク」を付けます。</p>
  <ul class="demo-marks">{marks}</ul>
  <div class="demo-card">
    <p class="demo-tag">表示の例（イメージ）</p>
    <section class="verdict v-{a["verdict"]}">
      <p class="vl">{VERDICTS[a["verdict"]][0]}</p>
      <p class="vd">{e(VERDICTS[a["verdict"]][1])}</p>
      <p class="vp"><span>今日の最安値</span><strong>{yen(a["current"]["price"])}</strong></p>
      {meter(a, big=True)}
    </section>
    <div class="stats">
      <div><span>90日の最安値</span><strong>{yen(a["min"])}</strong></div>
      <div><span>90日の平均</span><strong>{yen(a["avg"])}</strong></div>
      <div><span>90日の最高値</span><strong>{yen(a["max"])}</strong></div>
    </div>
    {chart_svg(a["days"], a["avg"], cls="wide demo-c")}{chart_svg(a["days"], a["avg"], 420, 320, "narrow demo-c")}
    <p class="cap"><span class="k kc"></span>今日の値段　<span class="k km"></span>90日でいちばん安かった日　<span class="k ka"></span>平均</p>
    <p class="small">※ 見本のための架空の値段です。実際の商品の値段ではありません。</p>
  </div>
</section>'''


# ---------- 共通部品 ----------

def badge(v: str) -> str:
    return f'<span class="badge v-{v}">{VERDICTS[v][0]}</span>'


def thumb(p: dict, a: dict, cls: str = "thumb") -> str:
    if a.get("image"):
        return (f'<div class="{cls}"><img src="{e(a["image"])}" alt="{e(p["name"])}" loading="lazy" '
                f'referrerpolicy="no-referrer" width="300" height="300"></div>')
    return f'<div class="{cls} noimg">{icon(p["category"], "ph")}</div>'


def diff_text(a: dict) -> str:
    if a["verdict"] == "new":
        return '<span class="muted">毎朝の値段を記録しています</span>'
    d = a["diff"]
    if d < -1:
        return f'<span class="down">平均より {yen(-d)} 安い</span>'
    if d > 1:
        return f'<span class="up">平均より {yen(d)} 高い</span>'
    return '<span class="muted">平均と同じくらい</span>'


def card(p: dict, a: dict, depth: int) -> str:
    if a["verdict"] == "new":
        need = SITE["min_days_for_verdict"]
        got = min(len(a["days"]), need)
        extra = (f'<div class="prog" role="img" aria-label="判定まで{need}日中{got}日"><div class="prog-bar"><span style="width:{got / need * 100:.0f}%"></span></div>'
                 f'<div class="meter-lb"><span>判定まで あと{need - got}日</span><span>{got}/{need}日</span></div></div>')
    else:
        extra = f'{sparkline(a["days"])}{meter(a)}'
    return f'''<a class="card" href="{url(f"item/{p['id']}.html", depth)}" data-cat="{p["category"]}" data-name="{e(p["name"])}">
  {thumb(p, a)}
  <div class="card-body">
    <div class="card-top">{badge(a["verdict"])}<span class="cat">{e(subname(p))}</span></div>
    <h3>{e(p["name"])}</h3>
    <p class="price"><small>最安</small>{yen(a["current"]["price"])}</p>
    <p class="diff">{diff_text(a)}</p>
    {extra}
  </div>
</a>'''


def page(title: str, body: str, depth: int, desc: str = "", canonical: str = "", script: str = "", head_extra: str = "") -> str:
    full = f"{title}｜{SITE['name']}" if title else f"{SITE['name']}｜{SITE['tagline']}"
    nav = (f'<a class="nav-trend" href="{url("trend.html", depth)}">{icon("trend")}<span>いま注目</span></a>' if TREND else "")
    nav += "".join(f'<a href="{url(f"category/{c["id"]}.html", depth)}">{icon(c["id"])}<span>{e(c["name"])}</span></a>' for c in CATS)
    if GUIDES:
        nav += f'<a href="{url("guide/index.html", depth)}">{icon("book")}<span>買い時ガイド</span></a>'
    sample_bar = ('<div class="samplebar">これはデザイン確認用の見本です。サンプルと書かれた商品と価格は架空のものです。</div>'
                  if WITH_SAMPLES else "")
    canon = f'<link rel="canonical" href="{SITE["base_url"]}/{canonical}">' if not LOCAL else ""
    year = dt.datetime.now(JST).year
    foot_cats = "".join(f'<li><a href="{url(f"category/{c["id"]}.html", depth)}">{e(c["name"])}の買い時</a></li>' for c in CATS)
    return f'''<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(full)}</title>
<meta name="description" content="{e(desc or SITE['description'])}">
{canon}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=BIZ+UDPGothic:wght@400;700&display=swap" rel="stylesheet">
<link rel="icon" href="{url('static/favicon.ico', depth)}" sizes="any">
<link rel="icon" type="image/png" href="{url('static/favicon-32.png', depth)}" sizes="32x32">
<link rel="icon" type="image/png" href="{url('static/favicon-192.png', depth)}" sizes="192x192">
<link rel="apple-touch-icon" href="{url('static/apple-touch-icon.png', depth)}">
<link rel="stylesheet" href="{url('static/style.css', depth)}">
{f'<link rel="stylesheet" href="{url(f"static/theme-{THEME}.css", depth)}">' if THEME else ""}
{analytics_tag()}
{click_tag()}
{f'<meta name="google-site-verification" content="{e(SITE["google_site_verification"])}">' if SITE.get("google_site_verification") else ""}
{head_extra}
</head>
<body>
{sample_bar}
<div class="prbar"><span class="pr">PR</span>当サイトはアフィリエイト広告を利用しています。リンクからお買い物をしても、お支払い金額は変わりません。</div>
<header class="site">
  <div class="wrap head">
    <a class="logo" href="{url('index.html', depth)}">
      <span class="logo-mark">{icon("tag")}</span>
      <span class="logo-text"><span class="logo-sub">暮らしの</span>買い時ナビ</span>
    </a>
    <p class="tag">{e(SITE['tagline'])}</p>
  </div>
  <nav class="cats" aria-label="カテゴリ">
    <div class="cats-in">
      <div class="wrap cats-scroll" id="cats">{nav}</div>
      <button class="cats-more" id="cats-more" type="button" aria-label="ほかのカテゴリを見る" hidden><span>›</span></button>
    </div>
  </nav>
</header>
<script>(function(){{var h=document.querySelector("header.site .head");function f(){{document.documentElement.style.setProperty("--head-h",h.offsetHeight+"px");}}f();addEventListener("resize",f);}})();</script>
<main class="wrap">
{body}
</main>
<footer class="site">
  <div class="wrap fgrid">
    <div>
      <p class="flogo">{icon("tag")} 暮らしの買い時ナビ</p>
      <p class="note">価格は毎日1回、各ショップの公開情報から取得しています。表示価格は取得時点のもので、送料・ポイントは含みません。ご購入の際は必ずショップのページで最新の価格をご確認ください。</p>
    </div>
    <div>
      <p class="fh">カテゴリ</p>
      <ul class="flist">{foot_cats}</ul>
    </div>
    <div>
      <p class="fh">サイトについて</p>
      <ul class="flist">
        {f'<li><a href="{url("guide/index.html", depth)}">買い時ガイド</a></li>' if GUIDES else ""}
        <li><a href="{url('about.html', depth)}">このサイトについて</a></li>
        <li><a href="{url('policy.html', depth)}">プライバシーポリシー・免責事項</a></li>
      </ul>
    </div>
  </div>
  <div class="wrap fbottom">
    <p class="credit">
      <!-- Rakuten Web Service Center CREDIT -->
      <a href="https://webservice.rakuten.co.jp/" target="_blank" rel="noopener">Supported by Rakuten Developers</a>
      <!-- Begin Yahoo! JAPAN Web Services Attribution Snippet -->
      <a href="https://developer.yahoo.co.jp/sitemap/" target="_blank" rel="noopener">Webサービス by Yahoo! JAPAN</a>
    </p>
    <p class="copy">© {year} {e(SITE['name'])}</p>
  </div>
</footer>
{NAV_JS}
{SPARK_JS}
{script}
</body>
</html>'''


# 小さいグラフの日付：画面の幅や文字の大きさの設定で重なるときは、重なる日付を隠す（今日の日付は必ず残す）
SPARK_JS = '''<script>
(function(){
  function fit(){
    document.querySelectorAll('.spark-ax').forEach(function(ax){
      var s = ax.querySelectorAll('span'), edge = Infinity;
      for (var i = 0; i < s.length; i++) {  // 右（今日）から順に、左隣と重なるものを隠す
        s[i].style.visibility = '';
        var r = s[i].getBoundingClientRect();
        if (i > 0 && r.right > edge - 6) { s[i].style.visibility = 'hidden'; continue; }
        edge = r.left;
      }
    });
  }
  fit(); addEventListener('resize', fit);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(fit);
})();
</script>'''

NAV_JS = '''<script>
(function(){
  var el=document.getElementById('cats'), btn=document.getElementById('cats-more');
  function upd(){ btn.hidden = el.scrollLeft + el.clientWidth >= el.scrollWidth - 4; }
  el.addEventListener('scroll', upd, {passive:true}); window.addEventListener('resize', upd); upd();
  btn.addEventListener('click', function(){ el.scrollBy({left: el.clientWidth * 0.7, behavior: 'smooth'}); });
})();
</script>
'''


def trend_chart(days: list[dict], note: str = "") -> str:
    """「いま注目」のカードに付ける小さな値段の線グラフ。"""
    sp = sparkline(days)
    if not sp:
        return ""
    n = len(days[-60:])
    lo = min(d["price"] for d in days[-60:])
    cap = f"直近{n}日の値段の動き（最安 {yen(lo)}）" + (f"<br>{e(note)}" if note else "")
    return f'<div class="tr-chart">{sp}<p>{cap}</p></div>'


_WATCH: dict | None = None


def watch_days(jan: str) -> list[dict]:
    """控えリスト（config/watchlist.json と data/watch/）から、JANで値段の記録を探す。"""
    global _WATCH
    if _WATCH is None:
        f = ROOT / "config/watchlist.json"
        _WATCH = {w.get("jan"): w["id"] for w in json.loads(f.read_text(encoding="utf-8"))} if f.exists() else {}
    wid = _WATCH.get(jan)
    if not jan or not wid:
        return []
    f = ROOT / "data/watch" / f"{wid}.json"
    try:
        a = analyze(json.loads(f.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []
    return a["days"] if a else []


def trend_card(it: dict, tracked: dict, depth: int) -> str:
    """「いま注目」の商品カード。値段を記録中の商品なら、判定と商品ページへのリンクも出す。"""
    pa = tracked.get(it.get("product_id", ""))
    img = (f'<div class="thumb"><img src="{e(it["image"])}" alt="{e(it["name"])}" loading="lazy" referrerpolicy="no-referrer" width="300" height="300"></div>'
           if it.get("image") else f'<div class="thumb noimg">{icon("trend", "ph")}</div>')
    tag = f'<span class="tbadge">{e(it["badge"])}</span>' if it.get("badge") else ""
    rank = f'<span class="cat">{e(it.get("rank_note", ""))}</span>' if it.get("rank_note") else ""
    if pa:
        p, a = pa
        extra = (f'<p class="tr-v">{badge(a["verdict"])}<a href="{url(f"item/{p["id"]}.html", depth)}">値段の動きを見る ›</a></p>'
                 + trend_chart(a["days"]))
    else:
        # サイトには載せていないが、控えリストで値段を記録している商品は、記録の線だけ出す（判定はまだ出さない）
        w = watch_days(it.get("jan", ""))
        extra = trend_chart(w, note="値段の記録を始めたばかりなので、判定はまだ出していません") if len(w) >= 7 else ""
    price = f'<p class="price"><small>参考</small>{yen(it["price"])}</p>' if it.get("price") else ""
    return f'''<article class="card tcard">
  {img}
  <div class="card-body">
    <div class="card-top">{tag}{rank}</div>
    <h3>{e(it["name"])}</h3>
    {price}
    <p class="tcomment">{e(it.get("comment", ""))}</p>
    {extra}
    <a class="btn btn-s" href="{e(shop_url(it["url"]))}" target="_blank" rel="sponsored noopener">Yahoo!ショッピングで見る ›</a>
    {shop_row(pa[0] if pa else it)}
  </div>
</article>'''


def product_ld(p: dict, a: dict) -> str:
    """検索・AI向けの構造化データ（Product/Offer）。オーナーの方針により、出すのは
    商品名・JAN・今日の値段・このサイトのページのURLだけ。90日の最安値・平均・判定・値動きは入れない。
    Offer の url もショップではなく当サイトの商品ページにする（利用者がサイトを経由するように）。"""
    page_url = f'{SITE["base_url"].rstrip("/")}/item/{p["id"]}.html'
    data = {"@context": "https://schema.org", "@type": "Product", "name": p["name"], "url": page_url,
            "offers": {"@type": "Offer", "price": str(int(a["current"]["price"])), "priceCurrency": "JPY", "url": page_url}}
    if p.get("jan"):
        data["gtin13"] = p["jan"]
    j = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json">{j}</script>'


def llms_txt(items: list) -> str:
    """AI向けのサイト案内（llms.txt）。出すのは商品名・JAN・今日の値段・ページのURLとサイトの案内だけ。"""
    base = SITE["base_url"].rstrip("/")
    lines = [f'# {SITE["name"]}', "", f'> {SITE["tagline"]} {SITE["description"]}', "",
             "家電・日用品・消耗品・ガジェットの値段を毎日記録している日本の価格比較サイトです。"
             "各商品の買い時の判定、直近90日の値動きのグラフ、ショップごとの値段は、それぞれの商品ページでご覧いただけます。",
             "このファイルに載せているのは商品名・JAN・今日の最安値・商品ページのURLだけです。"
             "買い時を確かめるときは、商品ページへの案内をお願いします。", "",
             "## サイトの案内", "",
             f"- [トップページ]({base}/): 買い時の商品の一覧",
             *[f'- [{c["name"]}の買い時]({base}/category/{c["id"]}.html): {c.get("description", "")}' for c in CATS]]
    if TREND:
        lines.append(f"- [いま注目の買い物]({base}/trend.html): ランキングで順位が上がっている商品")
    if GUIDES:
        lines.append(f"- [買い時ガイド]({base}/guide/index.html): 家電や日用品の買い時の読みもの")
    lines.append(f"- [このサイトについて]({base}/about.html)")
    for c in CATS:
        ps = [(p, a) for p, a in items if p["category"] == c["id"]]
        if not ps:
            continue
        lines += ["", f'## {c["name"]}の商品', ""]
        for p, a in ps:
            jan = f'JAN {p["jan"]}、' if p.get("jan") else ""
            lines.append(f'- [{p["name"]}]({base}/item/{p["id"]}.html): {jan}今日の最安値 {yen(a["current"]["price"])}（{jdate(a["updated"])}時点）')
    return "\n".join(lines) + "\n"


def analytics_tag() -> str:
    """Cloudflare Web Analytics。?owner=1 を一度開いた端末（サイト運営者）では読み込まない。"""
    token = SITE.get("cf_beacon_token", "")
    if not token or LOCAL:
        return ""
    return ("<script>(function(){try{var q=location.search;"
            "if(q.indexOf('owner=1')>=0)localStorage.setItem('kaidoki-owner','1');"
            "if(q.indexOf('owner=0')>=0)localStorage.removeItem('kaidoki-owner');"
            "if(localStorage.getItem('kaidoki-owner')==='1')return;}catch(e){}"
            "var s=document.createElement('script');s.type='module';"
            "s.src='https://static.cloudflareinsights.com/beacon.min.js';"
            f"s.setAttribute('data-cf-beacon','{{\"token\": \"{token}\"}}');"
            "document.head.appendChild(s);})();</script>")


# ga_id を入れたときだけ、プライバシーポリシーに出す説明
GA_POLICY = """<p>また、どのお店のボタンが押されたかなどを知るために、Google社のアクセス解析サービス「Google アナリティクス」を利用しています。このサービスはCookieを使い、閲覧したページのURL、押したボタンの種類、お使いの端末やブラウザの情報、おおよその地域などをGoogle社に送信します。お名前や住所など、個人を直接特定する情報は送信しません。広告向けの機能は使っていません。くわしくは<a href="https://policies.google.com/technologies/partner-sites?hl=ja" target="_blank" rel="noopener">Googleの説明ページ</a>をご覧ください。計測を止めたいときは、ブラウザの設定でCookieを無効にするか、<a href="https://tools.google.com/dlpage/gaoptout?hl=ja" target="_blank" rel="noopener">Google アナリティクス オプトアウト アドオン</a>をお使いください。</p>
"""


def click_tag() -> str:
    """お店のボタンが押された回数を Google アナリティクスで数える。site.json の ga_id が空なら何も出さない。
    運営者の端末（?owner=1 を開いた端末）は数えない。イベント名は click_rakuten など、お店ごとに分ける。"""
    gid = SITE.get("ga_id", "")
    if not re.fullmatch(r"G-[A-Z0-9]+", gid) or LOCAL:
        return ""
    return ("<script>(function(){try{if(localStorage.getItem('kaidoki-owner')==='1')return;}catch(e){}"
            "window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
            f"gtag('js',new Date());gtag('config','{gid}',"
            "{allow_google_signals:false,allow_ad_personalization_signals:false});"
            "var s=document.createElement('script');s.async=true;"
            f"s.src='https://www.googletagmanager.com/gtag/js?id={gid}';document.head.appendChild(s);"
            "var m=[['hb.afl.rakuten.co.jp','rakuten'],['ck.jp.ap.valuecommerce.com','yahoo'],"
            "['store.shopping.yahoo.co.jp','yahoo'],['www.amazon.co.jp','amazon'],"
            "['www.biccamera.com','biccamera'],['www.yodobashi.com','yodobashi']];"
            "function hit(ev){if(ev.type==='auxclick'&&ev.button!==1)return;"
            "var a=ev.target.closest&&ev.target.closest('a[href]');if(!a)return;"
            "for(var i=0;i<m.length;i++)if(a.hostname===m[i][0]){gtag('event','click_'+m[i][1]);return;}}"
            "document.addEventListener('click',hit);document.addEventListener('auxclick',hit);})();</script>")


FILTER_JS = '''<script>
(function(){
  var q=document.getElementById('q'), chips=document.querySelectorAll('.chip'), cards=document.querySelectorAll('#all .card'),
      none=document.getElementById('none'), cat='all';
  function apply(){
    var t=(q.value||'').trim(), n=0;
    cards.forEach(function(c){
      var ok=(cat==='all'||c.dataset.cat===cat)&&(!t||c.dataset.name.indexOf(t)>=0);
      c.hidden=!ok; if(ok)n++;
    });
    document.querySelectorAll('#all .group').forEach(function(g){
      g.hidden=!g.querySelector('.card:not([hidden])');
    });
    none.hidden=n>0;
  }
  q.addEventListener('input',apply);
  chips.forEach(function(b){b.addEventListener('click',function(){
    chips.forEach(function(x){x.setAttribute('aria-pressed','false')});
    b.setAttribute('aria-pressed','true'); cat=b.dataset.cat; apply();
  })});
})();
</script>'''


# ---------- 各ページ ----------

def build():
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "category").mkdir(parents=True)
    (OUT / "item").mkdir()
    shutil.copytree(ROOT / "static", OUT / "static")

    items = []
    for p in PRODUCTS:
        if p.get("sample") and not WITH_SAMPLES:
            continue
        f = ROOT / "data/prices" / f"{p['id']}.json"
        if not f.exists():
            continue
        a = analyze(json.loads(f.read_text(encoding="utf-8")))
        if a:
            items.append((p, a))
    # 判定の出ている商品を先に、「記録中」はいちばん後ろに並べる
    order = {"best": 0, "good": 1, "usual": 2, "wait": 3, "new": 4}
    rank = lambda pa: (order[pa[1]["verdict"]], pa[1]["diff"] / pa[1]["avg"])
    updated = max((a["updated"] for _, a in items), default="")

    # ---- トップ
    deals = sorted([pa for pa in items if pa[1]["verdict"] in ("best", "good")], key=rank)[:6]
    n_items = len(items)
    # 実際に値段が取れているショップが2つ以上になったときだけ「◯ショップを比較」を出す（楽天がつながるまでは出さない）
    live_sources = {s for _, a in items for s in a["current"]["offers"]}
    shops_fact = (f'      <li>{icon("shop")}<span><strong>{len(live_sources)}</strong>ショップを比較</span></li>\n'
                  if len(live_sources) >= 2 else "")
    n_days = max((len(a["days"]) for _, a in items), default=0)
    if deals:
        deals_html = f'<div class="cards">{"".join(card(p, a, 0) for p, a in deals)}</div>'
    elif items and all(a["verdict"] == "new" for _, a in items):
        remain = max(SITE["min_days_for_verdict"] - n_days, 0)
        deals_html = (f'<div class="notice">{icon("clock")}<div><strong>ただいま値段を記録中です</strong>'
                      f'<p>毎朝の記録が{SITE["min_days_for_verdict"]}日分たまると、「今が買い時」の判定が始まります（あと{remain}日ほど）。'
                      f'それまでは、下の一覧で今日の最安値をご覧いただけます。</p></div></div>')
    elif items:
        deals_html = '<div class="notice">{0}<div><strong>今日は目立って安い商品はありませんでした</strong><p>明日の朝また更新します。</p></div></div>'.format(icon("clock"))
    else:
        deals_html = '<div class="notice">{0}<div><strong>ただいま準備中です</strong><p>もうしばらくお待ちください。</p></div></div>'.format(icon("clock"))

    chips = '<button class="chip" data-cat="all" aria-pressed="true">すべて</button>' + "".join(
        f'<button class="chip" data-cat="{c["id"]}" aria-pressed="false">{icon(c["id"])}{e(c["name"])}</button>' for c in CATS)
    groups = ""
    for c in CATS:
        # トップでは各カテゴリ8商品まで（判定の出ている商品を優先）。残りはカテゴリのページで見られる
        mine = sorted([pa for pa in items if pa[0]["category"] == c["id"]], key=rank)[:TOP_PER_CAT]
        mine.sort(key=lambda pa: (sub_order(pa[0]), rank(pa)))
        if mine:
            groups += (f'<div class="group" data-cat="{c["id"]}"><h3 class="gh">{icon(c["id"])}{e(c["name"])}'
                       f'<a href="{url(f"category/{c["id"]}.html", 0)}">{e(c["name"])}をもっと見る ›</a></h3>'
                       f'<div class="cards">{"".join(card(p, a, 0) for p, a in mine)}</div></div>')
    legend = "".join(f'<li>{badge(k)}<span>{e(v[1])}</span></li>' for k, v in VERDICTS.items())
    tracked = {p["id"]: (p, a) for p, a in items}
    guide_teaser = ""
    if GUIDES:
        gl = "".join(f'<li><a href="{url(f"guide/{g["slug"]}.html", 0)}">{icon("book")}<span>{e(g["title"])}</span></a></li>' for g in GUIDES[:4])
        guide_teaser = (f'<section class="guide-teaser"><div class="sec-head"><h2 class="sec">買い時ガイド</h2>'
                        f'<a class="more-link" href="{url("guide/index.html", 0)}">すべて見る ›</a></div><ul class="glist">{gl}</ul></section>')
    trend_teaser = ""
    if TREND:
        picks = [it for sec in TREND.get("sections", []) for it in sec.get("items", [])][:3]
        trend_teaser = (f'<section class="trend-teaser"><div class="sec-head"><h2 class="sec">いま注目の買い物</h2>'
                        f'<a class="more-link" href="{url("trend.html", 0)}">もっと見る ›</a></div>'
                        f'<div class="cards">{"".join(trend_card(it, tracked, 0) for it in picks)}</div></section>')
    body = f'''
<section class="hero">
  <div class="hero-text">
    <p class="eyebrow">{icon("check")}家電・日用品の値段を毎朝チェック</p>
    <h1>その値段、<br>本当に安い？</h1>
    <p class="lead">家電から日用品まで、毎日の値段を記録して<br class="pc">「今が買い時かどうか」をひと目でお知らせします。</p>
    <ul class="hero-facts">
      <li>{icon("tag")}<span><strong>{n_items}</strong>商品を記録中</span></li>
{shops_fact}      <li>{icon("clock")}<span><strong>毎朝</strong>自動で更新</span></li>
    </ul>
  </div>
  <div class="hero-art" aria-hidden="true">
    <svg viewBox="0 0 360 270">
      <defs>
        <linearGradient id="ha-area" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#4b4fd1" stop-opacity=".28"/><stop offset="1" stop-color="#4b4fd1" stop-opacity="0"/></linearGradient>
        <linearGradient id="ha-line" x1="0" x2="1" y1="0" y2="0"><stop offset="0" stop-color="#7c7fe6"/><stop offset=".75" stop-color="#4b4fd1"/><stop offset="1" stop-color="#ff3d77"/></linearGradient>
      </defs>
      <rect x="6" y="6" width="348" height="258" rx="22" fill="#fff"/>
      <circle cx="34" cy="38" r="5" fill="#ff5a3c"/>
      <text x="46" y="43" class="ha-t">値段の動き</text>
      <rect x="262" y="25" width="72" height="26" rx="13" fill="#f2f2fb"/>
      <text x="298" y="43" text-anchor="middle" class="ha-s">直近90日</text>
      <path d="M28 100 H332 M28 140 H332 M28 180 H332" stroke="#eef0f6"/>
      <g transform="translate(0,12)">
      <path class="ha-area" d="M28 128 C50 112 66 104 88 110 S124 132 146 120 S182 92 204 102 S236 132 254 126 S278 118 292 140 S312 178 320 184 L320 194 L28 194 Z" fill="url(#ha-area)"/>
      <path class="ha-line" d="M28 128 C50 112 66 104 88 110 S124 132 146 120 S182 92 204 102 S236 132 254 126 S278 118 292 140 S312 178 320 184" fill="none" stroke="url(#ha-line)" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
      <path d="M28 122 H332" stroke="#9aa0b4" stroke-width="1.5" stroke-dasharray="5 5"/>
      <rect x="32" y="128" width="40" height="20" rx="10" fill="#f2f2fb"/>
      <text x="52" y="142" text-anchor="middle" class="ha-s">平均</text>
      <g class="ha-pulse"><circle cx="320" cy="184" r="16" fill="#ff3d77" opacity=".18"/></g>
      <circle cx="320" cy="184" r="8" fill="#ff3d77" stroke="#fff" stroke-width="3"/>
      </g>
      <g class="ha-bubble">
        <path d="M296 104 L316 184" stroke="#22253f" stroke-width="1.5" stroke-dasharray="3 3"/>
        <rect x="200" y="60" width="132" height="46" rx="12" fill="#22253f"/>
        <text x="266" y="79" text-anchor="middle" class="ha-p1">今日の最安値</text>
        <text x="266" y="98" text-anchor="middle" class="ha-p2">平均より15%安い</text>
      </g>
      <text x="28" y="218" class="ha-ax">90日前</text>
      <text x="332" y="218" text-anchor="end" class="ha-ax">今日</text>
      <rect x="28" y="228" width="132" height="28" rx="14" fill="#e3f3e9"/>
      <path d="M42 242 l5 5 l9 -10" fill="none" stroke="#1d7a46" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
      <text x="104" y="247" text-anchor="middle" class="ha-b">今が買い時</text>
      <text x="332" y="247" text-anchor="end" class="ha-s">毎朝こうして判定します</text>
    </svg>
  </div>
</section>
{demo_html(updated or dt.date.today().isoformat())}
{trend_teaser}
<section>
  <div class="sec-head"><h2 class="sec">今日の買い時</h2>{f'<p class="upd">{icon("clock")}{jdate(updated)} 更新</p>' if updated else ""}</div>
  {deals_html}
</section>
{guide_teaser}
<section class="steps">
  <h2 class="sec">使いかた</h2>
  <ol>
    <li><span class="num">1</span><div><strong>気になる商品をさがす</strong><p>カテゴリや商品名から探せます。</p></div></li>
    <li><span class="num">2</span><div><strong>マークで買い時を確認</strong><p>過去90日の値段とくらべた判定をお知らせします。</p></div></li>
    <li><span class="num">3</span><div><strong>いちばん安いお店へ</strong><p>ショップごとの値段を並べているので、安いお店がすぐわかります。</p></div></li>
  </ol>
</section>
<section id="list">
  <h2 class="sec">すべての商品</h2>
  <div class="finder">
    <label class="search">{icon("search")}<input id="q" type="search" placeholder="商品名でさがす（例：炊飯器）" aria-label="商品名でさがす"></label>
    <div class="chips" role="group" aria-label="カテゴリで絞り込む">{chips}</div>
  </div>
  <div id="all">{groups}</div>
  <p id="none" class="notice-s" hidden>条件に合う商品が見つかりませんでした。</p>
</section>
<section class="howto">
  <h2 class="sec">マークの見かた</h2>
  <ul class="legend">{legend}</ul>
  <p class="small">判定は、楽天市場とYahoo!ショッピングの最安値を毎日記録し、直近90日の値段と比べて決めています。くわしくは<a href="{url('about.html', 0)}">このサイトについて</a>をご覧ください。</p>
</section>'''
    (OUT / "index.html").write_text(page("", body, 0, canonical="", script=FILTER_JS), encoding="utf-8")

    # ---- カテゴリ
    for c in CATS:
        mine = [pa for pa in items if pa[0]["category"] == c["id"]]
        cards = ""
        for sc in c.get("subcategories", []) + [{"id": None, "name": "その他"}]:
            sub_items = sorted([pa for pa in mine if (pa[0].get("sub") == sc["id"]) or
                                (sc["id"] is None and pa[0].get("sub") not in [x["id"] for x in c.get("subcategories", [])])], key=rank)
            if sub_items:
                cards += (f'<section class="subsec"><h2 class="sec">{e(sc["name"])}<span class="cnt">{len(sub_items)}商品</span></h2>'
                          f'<div class="cards">{"".join(card(p, a, 1) for p, a in sub_items)}</div></section>')
        if not cards:
            cards = '<div class="notice">{0}<div><strong>このカテゴリの商品は準備中です</strong></div></div>'.format(icon("clock"))
        body = f'''<nav class="crumb"><a href="{url('index.html', 1)}">トップ</a> › {e(c["name"])}</nav>
<div class="cat-head">
  <span class="cat-icon">{icon(c["id"])}</span>
  <div><h1 class="pt">{e(c["name"])}の買い時</h1><p class="lead">{e(c["description"])}。種類ごとに、安くなっている順に並べています。</p></div>
</div>
{cards}'''
        (OUT / "category" / f'{c["id"]}.html').write_text(
            page(f'{c["name"]}の買い時', body, 1, desc=f'{c["name"]}の値段の動きと買い時を毎日更新。', canonical=f'category/{c["id"]}.html'),
            encoding="utf-8")

    # ---- 商品
    for p, a in items:
        cur = a["current"]
        offers = sorted(cur["offers"].items(), key=lambda x: x[1]["price"])
        listing = sorted([(src, o) for src, o in cur["offers"].items()]
                         + [(src, a) for src, o in cur["offers"].items() for a in o.get("alts", [])],
                         key=lambda x: x[1]["price"])
        rows = ""
        for i, (s, o) in enumerate(listing):
            kind = o.get("ship") or ("free" if o.get("free_shipping") else "extra")
            ship = {"free": '<span class="ship">送料無料</span>',
                    "conditional": '<span class="ship ship-c">条件付き送料無料</span>',
                    "extra": '<span class="ship ship-x">送料別</span>'}[kind]
            top = '<span class="cheapest">最安</span>' if i == 0 and len(listing) > 1 else ""
            rows += f'''<li class="offer{' top' if i == 0 else ''}">
  <div class="o-shop"><strong class="src">{SOURCES[s]}</strong>{top}<span class="shop">{e(o.get("shop", ""))}</span>{ship}</div>
  <div class="op">{yen(o["price"])}</div>
  <a class="btn" href="{e(shop_url(o["url"]))}" target="_blank" rel="sponsored noopener">{SOURCES[s]}で見る ›</a>
</li>'''
        # ほかの買い時商品：同じカテゴリから安くなっている順に3つ。足りなければ他カテゴリの買い時商品で埋める
        same = sorted([pa for pa in items if pa[0]["category"] == p["category"] and pa[0]["id"] != p["id"]], key=rank)
        others = sorted([pa for pa in items if pa[0]["category"] != p["category"]], key=rank)
        rel = (same + [pa for pa in others if pa[1]["verdict"] in ("best", "good")])[:3]
        related_html = (f'<section><div class="sec-head"><h2 class="sec">ほかの買い時商品</h2>'
                        f'<a class="more-link" href="{url(f"category/{p["category"]}.html", 1)}">{e(CATNAME[p["category"]])}をもっと見る ›</a></div>'
                        f'<div class="cards">{"".join(card(rp, ra, 1) for rp, ra in rel)}</div></section>') if rel else ""
        v_label, v_desc = VERDICTS[a["verdict"]]
        if a["verdict"] == "new":
            first = a["days"][0]["date"]
            history_html = (f'<section class="notice">{icon("clock")}<div><strong>値段を記録中です（{len(a["days"])}日分）</strong>'
                            f'<p>{jdate(first)}から記録を始めました。{SITE["min_days_for_verdict"]}日分たまると、買い時の判定と値段の動きのグラフを表示します。</p></div></section>')
        else:
            history_html = f'''<section class="panel">
  <h2 class="sec">値段の動き（直近90日）</h2>
  <div class="stats">
    <div><span>90日の最安値</span><strong>{yen(a["min"])}</strong></div>
    <div><span>90日の平均</span><strong>{yen(a["avg"])}</strong></div>
    <div><span>90日の最高値</span><strong>{yen(a["max"])}</strong></div>
  </div>
  {chart_svg(a["days"], a["avg"])}{chart_svg(a["days"], a["avg"], 420, 320, "narrow")}
  <p class="cap"><span class="k kc"></span>今日の値段　<span class="k km"></span>90日でいちばん安かった日　<span class="k ka"></span>平均</p>
</section>'''
        meter_html = "" if a["verdict"] == "new" else meter(a, big=True)
        body = f'''<nav class="crumb"><a href="{url('index.html', 1)}">トップ</a> › <a href="{url(f"category/{p['category']}.html", 1)}">{e(CATNAME[p["category"]])}</a> › {e(subname(p))}</nav>
<div class="item-top">
  {thumb(p, a, "item-img")}
  <div class="item-main">
    <h1 class="pt">{e(p["name"])}</h1>
    <section class="verdict v-{a["verdict"]}">
      <p class="vl">{v_label}</p>
      <p class="vd">{e(v_desc)}</p>
      <p class="vp"><span>今日の最安値</span><strong>{yen(cur["price"])}</strong></p>
      {meter_html}
    </section>
    <a class="btn btn-wide" href="{e(shop_url(offers[0][1]["url"]))}" target="_blank" rel="sponsored noopener">{SOURCES[offers[0][0]]}の最安を見る ›</a>
    {shop_row(p)}
  </div>
</div>
{history_html}
<section class="panel">
  <h2 class="sec">ショップごとの値段（安い順）</h2>
  <ul class="offers">{rows}</ul>
  <p class="small">{jdate(a["updated"])}時点の価格です。表示価格に送料・ポイントは含みません。「送料別」のお店の送料の金額と、最新の価格は、ショップのページでご確認ください。</p>
</section>
{used_panel(p, cur)}
{other_shops(p)}
<section class="memo"><h2 class="sec">ひとことメモ</h2><p>{e(p.get("note", ""))}</p></section>
{related_html}'''
        (OUT / "item" / f'{p["id"]}.html').write_text(
            page(p["name"], body, 1, desc=f'{p["name"]}の値段の動きと買い時。今日の最安値は{yen(cur["price"])}。', canonical=f'item/{p["id"]}.html',
                 head_extra=product_ld(p, a)),
            encoding="utf-8")

    # ---- いま注目の買い物
    if TREND:
        tracked = {p["id"]: (p, a) for p, a in items}
        secs = ""
        for sec in TREND.get("sections", []):
            cards = "".join(trend_card(it, tracked, 0) for it in sec.get("items", []))
            note = f'<p class="lead sec-lead">{e(sec["comment"])}</p>' if sec.get("comment") else ""
            secs += f'<section><h2 class="sec">{e(sec["title"])}</h2>{note}<div class="cards">{cards}</div></section>'
        body = f'''<nav class="crumb"><a href="{url('index.html', 0)}">トップ</a> › いま注目の買い物</nav>
<div class="cat-head">
  <span class="cat-icon">{icon("trend")}</span>
  <div><h1 class="pt">いま注目の買い物</h1><p class="lead">{e(TREND.get("lead", ""))}</p></div>
</div>
<p class="upd">{icon("clock")}{jdate(TREND["updated"])} 更新</p>
{secs}
<section class="howto"><h2 class="sec">このページについて</h2>
<p class="small">Yahoo!ショッピングの「高評価トレンドランキング」（注文数やレビュー評価などを組み合わせた公式ランキング）を毎日記録し、順位が上がっている商品や、上位に入っている商品を選んで紹介しています。コメントはランキングと価格のデータをもとに書いています。価格は記録した時点の参考価格です。最新の価格はショップのページでご確認ください。</p></section>'''
        (OUT / "trend.html").write_text(page("いま注目の買い物", body, 0,
            desc="Yahoo!ショッピングのランキングで順位が上がっている商品を紹介。買い時の判定とあわせてチェックできます。", canonical="trend.html"), encoding="utf-8")

    # ---- 買い時ガイド（読みもの）
    if GUIDES:
        (OUT / "guide").mkdir(exist_ok=True)
        def guide_card(g, depth):
            return (f'<a class="card gcard" href="{url(f"guide/{g["slug"]}.html", depth)}"><div class="card-body">'
                    f'<div class="card-top"><span class="tbadge gbadge">{icon("book")}買い時ガイド</span><span class="cat">{jdate(g["updated"])}</span></div>'
                    f'<h3>{e(g["title"])}</h3><p class="tcomment">{e(g["description"])}</p><p class="more">読む ›</p></div></a>')
        for g in GUIDES:
            secs = ""
            for sec in g["sections"]:
                secs += f'<h2>{e(sec["heading"])}</h2>' + "".join(f"<p>{e(x)}</p>" for x in sec.get("paragraphs", []))
                if sec.get("bullets"):
                    secs += "<ul>" + "".join(f"<li>{e(b)}</li>" for b in sec["bullets"]) + "</ul>"
                if sec.get("table"):
                    t = sec["table"]
                    secs += ('<div class="tbl-wrap"><table class="gtable"><thead><tr>' + "".join(f"<th>{e(h)}</th>" for h in t["head"]) + "</tr></thead><tbody>"
                             + "".join("<tr>" + "".join(f"<td>{e(c)}</td>" for c in r) + "</tr>" for r in t["rows"]) + "</tbody></table></div>")
            srcs = "".join(f'<li><a href="{e(x["url"])}" target="_blank" rel="noopener">{e(x["title"])}</a></li>' for x in g.get("sources", []))
            cat = g.get("category")
            cta = ""
            if cat in CATNAME:
                pick = g.get("products") or []  # 記事で取り上げる商品（id）。指定がなければカテゴリの上位3件
                mine = ([pa for i in pick for pa in items if pa[0]["id"] == i][:6] if pick
                        else sorted([pa for pa in items if pa[0]["category"] == cat], key=rank)[:3])
                if mine:
                    cta = (f'<section><div class="sec-head"><h2 class="sec">記録中の{e(CATNAME[cat])}の値段をチェック</h2>'
                           f'<a class="more-link" href="{url(f"category/{cat}.html", 1)}">{e(CATNAME[cat])}をもっと見る ›</a></div>'
                           f'<div class="cards">{"".join(card(p, a, 1) for p, a in mine)}</div></section>')
            body = f'''<nav class="crumb"><a href="{url('index.html', 1)}">トップ</a> › <a href="{url('guide/index.html', 1)}">買い時ガイド</a> › {e(g.get("short", g["title"]))}</nav>
<article class="doc guide">
  <p class="upd">{icon("clock")}{jdate(g["updated"])} 更新</p>
  <h1>{e(g["title"])}</h1>
  <p class="lead g-lead">{e(g["lead"])}</p>
  {secs}
  {f'<h2>参考にした情報</h2><ul class="srcs">{srcs}</ul>' if srcs else ""}
  <p class="small">この記事は、上の情報源をもとに当サイトがまとめたものです。時期はあくまで目安で、実際の値段は商品やお店によって異なります。</p>
</article>
{cta}'''
            (OUT / "guide" / f'{g["slug"]}.html').write_text(page(g["title"], body, 1, desc=g["description"], canonical=f'guide/{g["slug"]}.html'), encoding="utf-8")
        body = f'''<nav class="crumb"><a href="{url('index.html', 1)}">トップ</a> › 買い時ガイド</nav>
<div class="cat-head"><span class="cat-icon">{icon("book")}</span>
<div><h1 class="pt">買い時ガイド</h1><p class="lead">家電や日用品を、いつ・どう買えば損をしないか。調べたことをわかりやすくまとめています。</p></div></div>
<div class="cards">{"".join(guide_card(g, 1) for g in GUIDES)}</div>'''
        (OUT / "guide" / "index.html").write_text(page("買い時ガイド", body, 1, desc="家電や日用品の買い時をわかりやすくまとめた読みもの。", canonical="guide/index.html"), encoding="utf-8")

    for name in ("about", "policy"):
        src = (ROOT / "static" / f"{name}.body.html").read_text(encoding="utf-8")
        title = "このサイトについて" if name == "about" else "プライバシーポリシー・免責事項"
        (OUT / f"{name}.html").write_text(page(title, src.replace("{{TOP}}", url("index.html", 0)).replace("{{GA_POLICY}}", GA_POLICY if SITE.get("ga_id") else ""), 0, canonical=f"{name}.html"), encoding="utf-8")
    for f in (OUT / "static").glob("*.body.html"):
        f.unlink()
    (OUT / ".nojekyll").write_text("")

    # サイトマップ（Google Search Console に登録する）
    base = SITE["base_url"].rstrip("/")
    today = dt.datetime.now(JST).date().isoformat()
    urls = [("", updated or today, "1.0")]
    urls += [(f"category/{c['id']}.html", updated or today, "0.8") for c in CATS]
    urls += [(f"item/{p['id']}.html", a["updated"], "0.6") for p, a in items]
    if TREND:
        urls.append(("trend.html", TREND["updated"], "0.9"))
    if GUIDES:
        urls.append(("guide/index.html", GUIDES[0]["updated"], "0.7"))
        urls += [(f'guide/{g["slug"]}.html', g["updated"], "0.8") for g in GUIDES]
    urls += [("about.html", today, "0.3"), ("policy.html", today, "0.2")]
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    sm += [f"  <url><loc>{base}/{u}</loc><lastmod>{d}</lastmod><priority>{pr}</priority></url>" for u, d, pr in urls]
    sm.append("</urlset>")
    (OUT / "sitemap.xml").write_text("\n".join(sm) + "\n", encoding="utf-8")
    (OUT / "llms.txt").write_text(llms_txt(items), encoding="utf-8")
    if SITE.get("indexnow_key"):  # IndexNow（Bing など）用の鍵ファイル。公開してよい値
        k = SITE["indexnow_key"]
        (OUT / f"{k}.txt").write_text(k, encoding="utf-8")
    print(f"built {len(items)} items -> {OUT}")


if __name__ == "__main__":
    build()
