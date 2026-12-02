"""Yahoo!ショッピングの高評価トレンドランキングを取得し、data/trends/<日付>.json に保存する。
「いま注目の買い物」ページの材料。順位の推移は scripts/trend_report.py で見る。
環境変数 YAHOO_CLIENT_ID（必須）、VC_SID / VC_PID（任意。リンクを報酬つきにする）。
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_prices import http_get_json, vc_link  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
QUERIES = json.loads((ROOT / "config/trends.json").read_text(encoding="utf-8"))
OUT_DIR = ROOT / "data/trends"
ENDPOINT = "https://shopping.yahooapis.jp/ShoppingWebService/V1/highRatingTrendRanking"
JST = dt.timezone(dt.timedelta(hours=9))
KEEP_DAYS = 45


def price_of(info: dict) -> int:
    for k in ("bargain_price", "regular_price"):
        v = info.get(k)
        if v:
            return int(v)
    return 0


def main() -> int:
    cid = os.environ.get("YAHOO_CLIENT_ID")
    if not cid:
        print("YAHOO_CLIENT_ID がないためスキップ")
        return 0
    today = dt.datetime.now(JST).date()
    result = {}
    groups = {k: v for k, v in QUERIES.items() if not k.startswith("_")}
    for name, qs in (QUERIES.get("_candidates") or {}).items():
        groups[f"候補:{name}"] = qs  # 新カテゴリ候補の観測用
    for cat, queries in groups.items():
        for q in queries:
            try:
                data = http_get_json(f"{ENDPOINT}?{urllib.parse.urlencode({'appid': cid, 'query': q, 'limit': 30})}")
                rows = []
                for r in (data.get("high_rating_trend_ranking") or {}).get("ranking_data", []):
                    info = r.get("item_information") or {}
                    rows.append({
                        "rank": r.get("rank"),
                        "name": (info.get("name") or "")[:120],
                        "jan": info.get("jan_code") or "",
                        "price": price_of(info),
                        "url": vc_link(info.get("url") or ""),
                        "image": (r.get("image") or {}).get("medium", ""),
                        "review_count": (r.get("review") or {}).get("count", 0),
                        "review_rate": (r.get("review") or {}).get("rate", 0),
                        "shop": (r.get("seller") or {}).get("name", ""),
                    })
                result.setdefault(cat, {})[q] = rows
                print(f"[ok] {cat}/{q}: {len(rows)}")
            except Exception as e:  # 1件の失敗で全体を止めない
                print(f"[warn] {cat}/{q}: {e}", file=sys.stderr)
            time.sleep(2.0)
    if result:
        (OUT_DIR / f"{today.isoformat()}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    cutoff = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for f in OUT_DIR.glob("*.json"):
        if f.stem < cutoff:
            f.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main())
