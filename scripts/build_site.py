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
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site"
SITE = json.loads((ROOT / "config/site.json").read_text(encoding="utf-8"))
CATS = json.loads((ROOT / "config/categories.json").read_text(encoding="utf-8"))
PRODUCTS = json.loads((ROOT / "config/products.json").read_text(encoding="utf-8"))
WITH_SAMPLES = "--with-samples" in sys.argv
LOCAL = "--local" in sys.argv
BASE = "" if LOCAL else SITE["base_path"]
JST = dt.timezone(dt.timedelta(hours=9))
SOURCES = {"rakuten": "楽天市場", "yahoo": "Yahoo!ショッピング"}
e = html.escape


def yen(n: float) -> str:
    return f"{int(round(n)):,}円"


def url(path: str, depth: int) -> str:
    """depth はそのページの階層（index=0, item/x.html=1）。ローカル時は相対パスにする。"""
    if LOCAL:
        return ("../" * depth) + path
    return f"{BASE}/{path}"


# ---------- 判定 ----------

VERDICTS = {
    "best":  ("今が買い時", "ここ90日でいちばん安い水準です"),
    "good":  ("お買い得",   "いつもより安くなっています"),
    "usual": ("ふつう",     "いつもと同じくらいの値段です"),
    "wait":  ("待ちが吉",   "いつもより高め。値下がりを待つのがおすすめです"),
    "new":   ("データ収集中", "値段の記録を始めたばかりです"),
}


def analyze(hist: list[dict]) -> dict | None:
    days = []
    for h in hist:
        offers = [(s, h[s]) for s in SOURCES if s in h]
        if offers:
            src, best = min(offers, key=lambda x: x[1]["price"])
            days.append({"date": h["date"], "price": best["price"], "offers": dict(offers)})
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
    return {"days": days, "current": cur, "min": lo, "max": hi, "avg": avg,
            "diff": cur["price"] - avg, "verdict": v, "updated": cur["date"]}


# ---------- グラフ（SVG） ----------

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
    line = " ".join(f"{X(i):.1f},{Y(d['price']):.1f}" for i, d in enumerate(pts))
    area = f"{X(0):.1f},{H-B} {line} {X(n):.1f},{H-B}"
    grid = ""
    for k in range(4):
        p = ymin + (ymax - ymin) * k / 3
        y = Y(p)
        grid += f'<line x1="{L}" x2="{W-R}" y1="{y:.1f}" y2="{y:.1f}" class="g"/>'
        grid += f'<text x="{L-10}" y="{y+5:.1f}" text-anchor="end" class="ax">{int(round(p,-1)):,}</text>'
    labels = ""
    last = len(pts) - 1
    for i in sorted({0, last // 2, last}):
        dd = dt.date.fromisoformat(pts[i]["date"])
        anchor = "start" if i == 0 and last > 0 else ("end" if i == last else "middle")
        labels += f'<text x="{X(i):.1f}" y="{H-14}" text-anchor="{anchor}" class="ax">{dd.month}/{dd.day}</text>'
    imin = prices.index(lo)
    last_i = len(pts) - 1
    ya = Y(avg)
    return f'''<svg viewBox="0 0 {W} {H}" role="img" aria-label="直近{len(pts)}日の最安値の推移グラフ" class="chart {cls}">
{grid}
<line x1="{L}" x2="{W-R}" y1="{ya:.1f}" y2="{ya:.1f}" class="avg"/><polygon points="{area}" class="area"/>
<polyline points="{line}" class="line"/>
<text x="{L+8}" y="{ya-8:.1f}" class="avgt">平均 {yen(avg)}</text>
<circle cx="{X(imin):.1f}" cy="{Y(lo):.1f}" r="6" class="dmin"/>
<circle cx="{X(last_i):.1f}" cy="{Y(prices[-1]):.1f}" r="8" class="dcur"/>
{labels}
</svg>'''


# ---------- 共通レイアウト ----------

def page(title: str, body: str, depth: int, desc: str = "", canonical: str = "") -> str:
    full = f"{title}｜{SITE['name']}" if title else f"{SITE['name']}｜{SITE['tagline']}"
    nav = "".join(f'<a href="{url(f"category/{c["id"]}.html", depth)}">{e(c["name"])}</a>' for c in CATS)
    sample_bar = ('<div class="samplebar">これはデザイン確認用の見本です。表示している商品と価格はすべて架空のものです。</div>'
                  if WITH_SAMPLES else "")
    canon = f'<link rel="canonical" href="{SITE["base_url"]}/{canonical}">' if canonical is not None and not LOCAL else ""
    year = dt.datetime.now(JST).year
    return f'''<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(full)}</title>
<meta name="description" content="{e(desc or SITE['description'])}">
{canon}
<link rel="stylesheet" href="{url('static/style.css', depth)}">
</head>
<body>
{sample_bar}
<div class="prbar">当サイトはアフィリエイト広告（PR）を利用しています。リンク先での購入により当サイトに収益が発生することがあります。</div>
<header class="site">
  <div class="wrap head">
    <a class="logo" href="{url('index.html', depth)}"><span class="logo-sub">暮らしの</span>買い時ナビ</a>
    <p class="tag">{e(SITE['tagline'])}</p>
  </div>
  <nav class="cats"><div class="wrap">{nav}</div></nav>
</header>
<main class="wrap">
{body}
</main>
<footer class="site">
  <div class="wrap">
    <p class="flinks"><a href="{url('about.html', depth)}">このサイトについて</a><a href="{url('policy.html', depth)}">プライバシーポリシー・免責事項</a></p>
    <p class="note">価格は毎日1回、各ショップの公開情報から取得しています。表示価格は取得時点のもので、送料・ポイントは含みません。ご購入の際は必ずショップのページで最新の価格をご確認ください。</p>
    <p class="credit">
      <!-- Rakuten Web Service Center CREDIT -->
      <a href="https://webservice.rakuten.co.jp/" target="_blank" rel="noopener">Supported by Rakuten Developers</a>
      <!-- Begin Yahoo! JAPAN Web Services Attribution Snippet -->
      <a href="https://developer.yahoo.co.jp/sitemap/" target="_blank" rel="noopener">Webサービス by Yahoo! JAPAN</a>
    </p>
    <p class="copy">© {year} {e(SITE['name'])}</p>
  </div>
</footer>
</body>
</html>'''


def badge(v: str) -> str:
    return f'<span class="badge v-{v}">{VERDICTS[v][0]}</span>'


def card(p: dict, a: dict, depth: int) -> str:
    diff = a["diff"]
    diff_txt = (f'<span class="down">平均より {yen(-diff)} 安い</span>' if diff < -1
                else f'<span class="up">平均より {yen(diff)} 高い</span>' if diff > 1 else "平均と同じくらい")
    if a["verdict"] == "new":
        diff_txt = "記録を始めたばかりです"
    return f'''<a class="card" href="{url(f"item/{p['id']}.html", depth)}">
  {badge(a["verdict"])}
  <h3>{e(p["name"])}</h3>
  <p class="price">{yen(a["current"]["price"])}<small>〜</small></p>
  <p class="diff">{diff_txt}</p>
  <p class="more">値段の動きを見る ›</p>
</a>'''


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
    order = {"best": 0, "good": 1, "usual": 2, "new": 3, "wait": 4}
    rank = lambda pa: (order[pa[1]["verdict"]], pa[1]["diff"] / pa[1]["avg"])

    # トップ
    deals = sorted([pa for pa in items if pa[1]["verdict"] in ("best", "good")], key=rank)[:8]
    deals_html = ("".join(card(p, a, 0) for p, a in deals) if deals
                  else '<p class="empty">今日は目立って安い商品はありませんでした。明日また更新します。</p>' if items
                  else '<p class="empty">ただいま値段の記録を準備しています。もうしばらくお待ちください。</p>')
    cat_tiles = "".join(
        f'<a class="tile" href="{url(f"category/{c["id"]}.html", 0)}"><span class="ic">{c["icon"]}</span>'
        f'<strong>{e(c["name"])}</strong><span>{e(c["description"])}</span></a>' for c in CATS)
    updated = max((a["updated"] for _, a in items), default="")
    upd = dt.date.fromisoformat(updated) if updated else None
    upd_txt = f"{upd.year}年{upd.month}月{upd.day}日" if upd else "—"
    legend = "".join(f'<li>{badge(k)}<span>{e(v[1])}</span></li>' for k, v in VERDICTS.items() if k != "new")
    body = f'''
<section class="hero">
  <h1>その値段、本当に安い？<br>買う前にひと目でわかります。</h1>
  <p>家電から日用品まで、毎日の値段を記録して<br class="pc">「今が買い時かどうか」をお知らせします。</p>
  <p class="upd">最終更新：{upd_txt}</p>
</section>
<section>
  <h2 class="sec">今日の買い時</h2>
  <div class="cards">{deals_html}</div>
</section>
<section>
  <h2 class="sec">カテゴリから探す</h2>
  <div class="tiles">{cat_tiles}</div>
</section>
<section class="howto">
  <h2 class="sec">マークの見かた</h2>
  <ul class="legend">{legend}</ul>
  <p>判定は、楽天市場とYahoo!ショッピングの最安値を毎日記録し、直近90日の値段と比べて決めています。くわしくは<a href="{url('about.html', 0)}">このサイトについて</a>をご覧ください。</p>
</section>'''
    (OUT / "index.html").write_text(page("", body, 0, canonical=""), encoding="utf-8")

    # カテゴリ
    for c in CATS:
        mine = sorted([pa for pa in items if pa[0]["category"] == c["id"]], key=rank)
        cards = "".join(card(p, a, 1) for p, a in mine) or '<p class="empty">このカテゴリの商品は準備中です。</p>'
        body = f'''<nav class="crumb"><a href="{url('index.html', 1)}">トップ</a> › {e(c["name"])}</nav>
<h1 class="pt">{c["icon"]} {e(c["name"])}の買い時</h1>
<p class="lead">{e(c["description"])}。安くなっている順に並べています。</p>
<div class="cards">{cards}</div>'''
        (OUT / "category" / f'{c["id"]}.html').write_text(
            page(f'{c["name"]}の買い時', body, 1, desc=f'{c["name"]}の値段の動きと買い時を毎日更新。', canonical=f'category/{c["id"]}.html'),
            encoding="utf-8")

    # 商品
    catname = {c["id"]: c["name"] for c in CATS}
    for p, a in items:
        cur = a["current"]
        offers = sorted(cur["offers"].items(), key=lambda x: x[1]["price"])
        rows = ""
        for i, (s, o) in enumerate(offers):
            ship = '<span class="ship">送料無料</span>' if o.get("free_shipping") else ""
            rows += f'''<li class="offer{' top' if i == 0 else ''}">
  <div><strong class="src">{SOURCES[s]}</strong><span class="shop">{e(o.get("shop", ""))}</span>{ship}</div>
  <div class="op">{yen(o["price"])}</div>
  <a class="btn" href="{e(o["url"])}" target="_blank" rel="sponsored noopener">{SOURCES[s]}で見る</a>
</li>'''
        v_label, v_desc = VERDICTS[a["verdict"]]
        if a["verdict"] == "new":
            first = dt.date.fromisoformat(a["days"][0]["date"])
            history_html = (f'<section class="memo"><h2 class="sec">値段の記録について</h2><p>{first.month}月{first.day}日から値段の記録を始めました'
                            f'（現在{len(a["days"])}日分）。{SITE["min_days_for_verdict"]}日分たまると、買い時の判定と値段の動きのグラフを表示します。</p></section>')
        else:
            history_html = f'''<section class="stats">
  <div><span>90日の最安値</span><strong>{yen(a["min"])}</strong></div>
  <div><span>90日の平均</span><strong>{yen(a["avg"])}</strong></div>
  <div><span>90日の最高値</span><strong>{yen(a["max"])}</strong></div>
</section>
<section>
  <h2 class="sec">値段の動き（直近90日）</h2>
  {chart_svg(a["days"], a["avg"])}{chart_svg(a["days"], a["avg"], 420, 320, "narrow")}
  <p class="cap"><span class="k kc"></span>今日の値段　<span class="k km"></span>90日でいちばん安かった日　<span class="k ka"></span>平均</p>
</section>
'''
        d = dt.date.fromisoformat(a["updated"])
        body = f'''<nav class="crumb"><a href="{url('index.html', 1)}">トップ</a> › <a href="{url(f"category/{p['category']}.html", 1)}">{e(catname[p["category"]])}</a> › 商品</nav>
<h1 class="pt">{e(p["name"])}</h1>
<section class="verdict v-{a["verdict"]}">
  <p class="vl">{v_label}</p>
  <p class="vd">{e(v_desc)}</p>
  <p class="vp">今日の最安値 <strong>{yen(cur["price"])}</strong></p>
</section>
{history_html}
<section>
  <h2 class="sec">ショップごとの値段</h2>
  <ul class="offers">{rows}</ul>
  <p class="small">{d.year}年{d.month}月{d.day}日時点の価格です。送料・ポイントは含みません。最新の価格はショップのページでご確認ください。</p>
</section>
<section class="memo"><h2 class="sec">ひとことメモ</h2><p>{e(p.get("note", ""))}</p></section>'''
        (OUT / "item" / f'{p["id"]}.html').write_text(
            page(p["name"], body, 1, desc=f'{p["name"]}の値段の動きと買い時。今日の最安値は{yen(cur["price"])}。', canonical=f'item/{p["id"]}.html'),
            encoding="utf-8")

    for name in ("about", "policy"):
        src = (ROOT / "static" / f"{name}.body.html").read_text(encoding="utf-8")
        title = "このサイトについて" if name == "about" else "プライバシーポリシー・免責事項"
        (OUT / f"{name}.html").write_text(page(title, src.replace("{{TOP}}", url("index.html", 0)), 0, canonical=f"{name}.html"), encoding="utf-8")
    for f in (OUT / "static").glob("*.body.html"):
        f.unlink()
    (OUT / ".nojekyll").write_text("")
    print(f"built {len(items)} items -> {OUT}")


if __name__ == "__main__":
    build()
