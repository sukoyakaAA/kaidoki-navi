"""価格データの点検。運用ルール（CLAUDE.md）の週次点検で使う。

  python scripts/check_data.py

出力:
  - 価格が取れていない商品（データなし／直近3日に記録なし）
  - 前日から40%以上の急な値動き（数量違い・付属品の混入の疑い）
  - 中央値から大きく外れた日（同上）
"""
import datetime as dt
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS = [p for p in json.loads((ROOT / "config/products.json").read_text(encoding="utf-8")) if not p.get("sample")]
SOURCES = ("rakuten", "yahoo")
today = dt.date.today()
problems = 0

for p in PRODUCTS:
    f = ROOT / "data/prices" / f"{p['id']}.json"
    if not f.exists():
        print(f"[データなし] {p['id']} {p['name']}")
        problems += 1
        continue
    hist = json.loads(f.read_text(encoding="utf-8"))
    last = dt.date.fromisoformat(hist[-1]["date"])
    if (today - last).days > 3:
        print(f"[更新が止まっている] {p['id']} 最終記録 {last}")
        problems += 1
    for s in SOURCES:
        series = [(h["date"], h[s]["price"], h[s].get("title", "")) for h in hist if s in h]
        if len(series) < 2:
            continue
        med = statistics.median(x[1] for x in series)
        for (d0, p0, _), (d1, p1, t1) in zip(series, series[1:]):
            if abs(p1 - p0) / p0 >= 0.4:
                print(f"[急な値動き] {p['id']} {s} {d0}:{p0:,}円 → {d1}:{p1:,}円 「{t1[:50]}」")
                problems += 1
        for d, pr, t in series:
            if pr < med * 0.6 or pr > med * 1.6:
                print(f"[中央値から外れた値] {p['id']} {s} {d}:{pr:,}円（中央値 {med:,.0f}円）「{t[:50]}」")
                problems += 1

print(f"\n点検した商品: {len(PRODUCTS)}件 / 気になる点: {problems}件")
