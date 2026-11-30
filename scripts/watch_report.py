"""控えリストの記録状況と、昇格させやすい商品の一覧。

  python scripts/watch_report.py          記録が14日以上ある商品を、ランキングの上昇が大きい順に
  python scripts/watch_report.py --all    すべて

列：記録日数／今日の最安値／記録期間の平均との差／ランキング（最新・7日前・最高）／名前
"""
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
watch = json.loads((ROOT / "config/watchlist.json").read_text(encoding="utf-8")) if (ROOT / "config/watchlist.json").exists() else []
tfiles = sorted((ROOT / "data/trends").glob("*.json"))
latest = json.loads(tfiles[-1].read_text(encoding="utf-8")) if tfiles else {}
week = json.loads(tfiles[-8].read_text(encoding="utf-8")) if len(tfiles) >= 8 else {}


def rank_in(data, w):
    rows = data.get(w["group"], {}).get(w["query"], [])
    return next((r["rank"] for r in rows if r.get("jan") == w["jan"]), None)


rows = []
for w in watch:
    f = ROOT / "data/watch" / f"{w['id']}.json"
    hist = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    prices = [min(h[s]["price"] for s in ("rakuten", "yahoo") if s in h) for h in hist]
    days = len(prices)
    if days < 14 and "--all" not in sys.argv:
        continue
    now, wk = rank_in(latest, w), rank_in(week, w)
    rise = (wk - now) if (now and wk) else (31 - now if now and week else 0)
    diff = (prices[-1] / statistics.mean(prices) - 1) * 100 if prices else 0
    rows.append((rise, days, prices[-1] if prices else 0, diff, now, wk, w))

rows.sort(key=lambda r: (-r[0], -r[1]))
print(f"控えリスト {len(watch)}件 / 表示 {len(rows)}件（ランキングの記録 {len(tfiles)}日分）\n")
print("上昇 日数     最安値  平均比  順位(今/7日前/最高)  JAN            名前")
for rise, days, price, diff, now, wk, w in rows:
    print(f"{rise:>+4} {days:>3}日 {price:>8,}円 {diff:>+6.1f}%  {str(now or '-'):>3}/{str(wk or '-'):>3}/{w.get('best_rank','-'):>3}       {w['jan']:<14} {w['name'][:46]}")
