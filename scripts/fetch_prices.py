"""楽天市場・Yahoo!ショッピングから対象商品の最安値を取得し、data/prices/<id>.json に1日1件追記する。

必要な環境変数（GitHub の Secrets に登録）:
  RAKUTEN_APP_ID        楽天ウェブサービスのアプリID（UUID形式）
  RAKUTEN_ACCESS_KEY    楽天ウェブサービスのアクセスキー（pk_ で始まる）
  RAKUTEN_AFFILIATE_ID  楽天アフィリエイトID（任意。あれば成果報酬リンクになる）
  YAHOO_CLIENT_ID       Yahoo!デベロッパーネットワークの Client ID
  VC_SID / VC_PID       バリューコマースのサイトIDとYahoo!ショッピングのプログラムID（任意）

キーが無いショップは自動でスキップする。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config/site.json").read_text(encoding="utf-8"))
PRODUCTS = json.loads((ROOT / "config/products.json").read_text(encoding="utf-8"))
PRICES_DIR = ROOT / "data/prices"
WATCH_DIR = ROOT / "data/watch"
JST = dt.timezone(dt.timedelta(hours=9))
YAHOO_ENDPOINT = "https://shopping.yahooapis.jp/ShoppingWebService/V3/itemSearch"
# 問い合わせの間隔（秒）。Yahoo!は短い時間の回数に上限があるので、余裕をもたせる
INTERVAL = 2.0
# 回数の上限にかかったときに待つ秒数（上限は1分ほどで戻る）
LIMIT_WAIT = 60
# 中古枠を出すカテゴリ（日用品・消耗品は中古で買うものではないので出さない）
USED_CATEGORIES = {"kaden", "gadget"}
# 楽天には新品・中古の区別がないので、出品名に含まれるこれらの言葉で中古と判断する
USED_WORDS = ["中古", "ユーズド", "リユース", "再生品", "整備品", "リファービッシュ", "開封品", "美品"]
# 中古枠を探すときは、中古であることを示す言葉は除外しない
USED_OK_WORDS = {"中古", "未使用", "展示品", "アウトレット", "訳あり"}


def http_get_json(url: str, headers: dict | None = None, retries: int = 3) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "kaidoki-navi/1.0", **(headers or {})})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                return json.load(res)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries - 1:
                time.sleep(LIMIT_WAIT)  # 上限が戻るまで待ってから、同じ問い合わせをやり直す
                continue
            body = e.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"HTTP {e.code}: {body}") from e
    raise RuntimeError("retries exhausted")


def looks_used(name: str) -> bool:
    # 「USED」は英単語の一部（FOCUSED など）に反応しないよう、前後が英字でないときだけ中古とみなす
    return any(w in name for w in USED_WORDS) or re.search(r"(?<![A-Za-z])used(?![A-Za-z])", name, re.I) is not None


def acceptable(name: str, price: int, product: dict, used: bool = False) -> bool:
    lo, hi = product.get("price_range", [0, 10**9])
    if used:
        lo = int(lo * 0.3)  # 中古は新品よりかなり安いことがある
    if not (lo <= price <= hi):
        return False
    if not used and looks_used(name):
        return False  # 新品の枠に、中古らしい出品を入れない
    excl = product.get("exclude_words", [])
    if used:
        excl = [w for w in excl if w not in USED_OK_WORDS]
    if any(w and w in name for w in excl):
        return False
    req = product.get("require_words") or []
    return not req or any(w in name for w in req)


def pick_cheapest(cands: list[dict]) -> dict | None:
    """付属品などの外れ値を避けるため、中央値の45%未満は除外してから最安を選ぶ。"""
    if not cands:
        return None
    med = statistics.median(c["price"] for c in cands)
    cands = sorted([c for c in cands if c["price"] >= med * 0.45], key=lambda c: c["price"])
    best, alts, shops = dict(cands[0]), [], {cands[0]["shop"]}
    for c in cands[1:]:  # 同じショップの重複を除いて、次に安いお店を2つまで
        if c["shop"] not in shops and len(alts) < 2:
            shops.add(c["shop"])
            alts.append({k: c.get(k) for k in ("price", "shop", "url", "free_shipping", "ship")})
    best["alts"] = alts
    return best


def first_image(urls) -> str:
    """formatVersion=2 では文字列のリスト、1 では {"imageUrl": ...} のリストで返る。"""
    if not urls:
        return ""
    u = urls[0]
    return u if isinstance(u, str) else u.get("imageUrl", "")


def fetch_rakuten(product: dict, used: bool = False) -> dict | None:
    app_id = os.environ.get("RAKUTEN_APP_ID")
    key = os.environ.get("RAKUTEN_ACCESS_KEY")
    if not (app_id and key):
        return None
    query = product.get("jan") or product.get("keyword")
    params = {
        "applicationId": app_id,
        "keyword": query,
        "hits": 30,
        "sort": "+itemPrice",
        "availability": 1,
        "format": "json",
        "formatVersion": 2,
    }
    if os.environ.get("RAKUTEN_AFFILIATE_ID"):
        params["affiliateId"] = os.environ["RAKUTEN_AFFILIATE_ID"]
    referer = CONFIG["rakuten"]["referer"]
    data = http_get_json(
        f'{CONFIG["rakuten"]["endpoint"]}?{urllib.parse.urlencode(params)}',
        headers={"accessKey": key, "Referer": referer, "Origin": referer.rstrip("/")},
    )
    cands = []
    for it in data.get("Items", []):
        it = it.get("Item", it)
        price = int(it.get("itemPrice", 0))
        name = it.get("itemName", "")
        if used and not looks_used(name):
            continue  # 楽天は出品名に「中古」などとあるものだけを中古として扱う
        if acceptable(name, price, product, used):
            cands.append({
                "price": price,
                "shop": it.get("shopName", ""),
                "title": name[:120],
                "url": it.get("affiliateUrl") or it.get("itemUrl", ""),
                "image": first_image(it.get("mediumImageUrls")),
                "free_shipping": it.get("postageFlag") == 0,
                "ship": "free" if it.get("postageFlag") == 0 else "extra",
            })
    return pick_cheapest(cands)


def vc_link(item_url: str) -> str:
    """バリューコマースのサイトID(sid)とプログラムID(pid)があれば、商品URLを成果報酬つきリンクに包む。"""
    sid, pid = os.environ.get("VC_SID"), os.environ.get("VC_PID")
    if not (sid and pid and item_url):
        return item_url
    return ("https://ck.jp.ap.valuecommerce.com/servlet/referral?"
            + urllib.parse.urlencode({"sid": sid, "pid": pid, "vc_url": item_url}))


def fetch_yahoo(product: dict, used: bool = False) -> dict | None:
    cid = os.environ.get("YAHOO_CLIENT_ID")
    if not cid:
        return None
    r = None
    if product.get("jan"):
        r = _yahoo_search(cid, product, {"jan_code": product["jan"]}, used)
    if r is None and product.get("keyword"):
        # JANで見つからない日は、keyword で探し直す（別商品を拾わないよう require_words / price_range と併用する）
        if product.get("jan"):
            time.sleep(INTERVAL)
        r = _yahoo_search(cid, product, {"query": product["keyword"]}, used)
    return r


def _yahoo_search(cid: str, product: dict, extra: dict, used: bool = False) -> dict | None:
    want = "used" if used else "new"
    params = {"appid": cid, "results": 30, "sort": "+price", "in_stock": "true", "condition": want, **extra}
    data = http_get_json(f"{YAHOO_ENDPOINT}?{urllib.parse.urlencode(params)}")
    cands = []
    for it in data.get("hits", []):
        price = int(it.get("price", 0))
        name = it.get("name", "")
        cond = it.get("condition")
        if cond and cond != want:
            continue  # 念のため、出品の状態でも確かめる
        if used and cond is None and not looks_used(name):
            continue
        if acceptable(name, price, product, used):
            cands.append({
                "price": price,
                "shop": (it.get("seller") or {}).get("name", ""),
                "title": name[:120],
                "url": vc_link(it.get("url", "")),
                "image": (it.get("image") or {}).get("medium", ""),
                "free_shipping": (it.get("shipping") or {}).get("code") == 2,
                "ship": {2: "free", 3: "conditional"}.get((it.get("shipping") or {}).get("code"), "extra"),
            })
    return pick_cheapest(cands)


def fetch_used(p: dict) -> tuple[dict | None, int]:
    """中古の最安値（参考）。楽天・Yahoo!の中古の出品から、いちばん安いものを1つだけ返す。"""
    found, errors = [], 0
    sources = []
    if os.environ.get("RAKUTEN_APP_ID") and os.environ.get("RAKUTEN_ACCESS_KEY"):
        sources.append(("rakuten", fetch_rakuten))
    if os.environ.get("YAHOO_CLIENT_ID"):
        sources.append(("yahoo", fetch_yahoo))
    for source, fn in sources:
        try:
            r = fn(p, used=True)
            if r:
                found.append({"src": source, **{k: r.get(k) for k in ("price", "shop", "title", "url", "image", "ship")}})
        except Exception as e:
            errors += 1
            print(f"[warn] {p['id']} {source}(中古): {e}", file=sys.stderr)
        time.sleep(INTERVAL)
    return (min(found, key=lambda x: x["price"]) if found else None), errors


def record(p: dict, out_dir: Path, today: str, cutoff: str, with_used: bool = False) -> tuple[bool, int]:
    """1商品の最安値を取得して out_dir/<id>.json に追記する。(記録できたか, エラー数) を返す。"""
    entry, errors = {"date": today}, 0
    sources = []
    if os.environ.get("RAKUTEN_APP_ID") and os.environ.get("RAKUTEN_ACCESS_KEY"):
        sources.append(("rakuten", fetch_rakuten))
    if os.environ.get("YAHOO_CLIENT_ID"):
        sources.append(("yahoo", fetch_yahoo))
    for source, fn in sources:
        try:
            r = fn(p)
            if r:
                entry[source] = r
        except Exception as e:  # 1商品・1ショップの失敗で全体を止めない
            errors += 1
            print(f"[warn] {p['id']} {source}: {e}", file=sys.stderr)
        time.sleep(INTERVAL)  # 各APIの毎秒1回程度の制限に合わせる
    if len(entry) == 1:
        return False, errors
    if with_used and p.get("category") in USED_CATEGORIES:
        u, err = fetch_used(p)
        errors += err
        if u:
            entry["used"] = u  # 判定には使わない（build_site.py は rakuten / yahoo だけを見る）
    path = out_dir / f"{p['id']}.json"
    hist = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    hist = [h for h in hist if h["date"] != today and h["date"] >= cutoff] + [entry]
    path.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")
    return True, errors


def main() -> int:
    today = dt.datetime.now(JST).date().isoformat()
    cutoff = (dt.datetime.now(JST).date() - dt.timedelta(days=CONFIG["history_days"])).isoformat()
    errors = 0
    # 1) サイトに載せる商品
    for p in PRODUCTS:
        if p.get("sample") or not (p.get("keyword") or p.get("jan")):
            continue
        ok, err = record(p, PRICES_DIR, today, cutoff, with_used=True)
        errors += err
        if ok:
            print(f"[ok] {p['id']}")
    # 2) 控えリスト（サイトには載せず、裏で値段だけ記録する）
    watch_file = ROOT / "config/watchlist.json"
    if watch_file.exists():
        WATCH_DIR.mkdir(parents=True, exist_ok=True)
        n = 0
        for w in json.loads(watch_file.read_text(encoding="utf-8")):
            ok, err = record(w, WATCH_DIR, today, cutoff)
            errors += err
            n += ok
        print(f"[watch] {n}件を記録")
    return 1 if errors and os.environ.get("STRICT") else 0


if __name__ == "__main__":
    sys.exit(main())
