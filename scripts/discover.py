"""Yahoo!ショッピングでレビューの多い商品を集め、data/candidates.json に保存する（商品選びの候補）。
環境変数 YAHOO_CLIENT_ID が必要。
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEYWORDS = json.loads((ROOT / "config/discover.json").read_text(encoding="utf-8"))
ENDPOINT = "https://shopping.yahooapis.jp/ShoppingWebService/V3/itemSearch"


def search(cid: str, q: str) -> list[dict]:
    params = {"appid": cid, "query": q, "results": 50, "sort": "-review_count", "in_stock": "true"}
    req = urllib.request.Request(f"{ENDPOINT}?{urllib.parse.urlencode(params)}", headers={"User-Agent": "kaidoki-navi/1.0"})
    with urllib.request.urlopen(req, timeout=20) as res:
        data = json.load(res)
    out = []
    for it in data.get("hits", []):
        out.append({
            "name": it.get("name", "")[:120],
            "jan": it.get("janCode") or "",
            "brand": (it.get("brand") or {}).get("name", ""),
            "price": it.get("price"),
            "review_count": (it.get("review") or {}).get("count", 0),
            "review_rate": (it.get("review") or {}).get("rate", 0),
            "shop": (it.get("seller") or {}).get("name", ""),
            "url": it.get("url", ""),
        })
    return out


def main() -> int:
    cid = os.environ.get("YAHOO_CLIENT_ID")
    if not cid:
        print("YAHOO_CLIENT_ID がありません", file=sys.stderr)
        return 1
    result = {}
    for cat, words in KEYWORDS.items():
        result[cat] = {}
        for w in words:
            try:
                result[cat][w] = search(cid, w)
                print(f"[ok] {cat}/{w}: {len(result[cat][w])}")
            except Exception as e:
                result[cat][w] = {"error": str(e)[:300]}
                print(f"[warn] {cat}/{w}: {e}", file=sys.stderr)
            time.sleep(1.1)
    (ROOT / "data/candidates.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
