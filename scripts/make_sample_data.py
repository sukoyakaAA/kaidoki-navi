"""デザイン確認用のサンプル価格データを作る（実在の価格ではない）。
sample: true の商品だけが対象。本番ビルドでは sample 商品は表示されない。
"""
import datetime as dt
import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS = json.loads((ROOT / "config/products.json").read_text(encoding="utf-8"))
OUT = ROOT / "data/prices"

# 商品ごとの基準価格と、最終日に相場のどこにいるか（-は安い）
PROFILE = {
    "sample-cleaner": (34800, -0.16), "sample-ricecooker": (24800, 0.07),
    "sample-earphone": (16800, -0.10), "sample-battery": (3480, 0.0),
    "sample-storage": (5980, -0.05), "sample-frypan": (3980, 0.09),
    "sample-detergent": (4280, -0.13), "sample-tissue": (5480, 0.02),
}

def main():
    today = dt.date.today()
    for p in PRODUCTS:
        if not p.get("sample"):
            continue
        base, last = PROFILE[p["id"]]
        rnd = random.Random(p["id"])
        hist = []
        for i in range(120, -1, -1):
            d = today - dt.timedelta(days=i)
            wave = 0.05 * math.sin(i / 11) + rnd.uniform(-0.025, 0.025)
            if i < 4:
                wave = last + rnd.uniform(-0.005, 0.005)
            r = round(base * (1 + wave), -1)
            y = round(r * (1 + rnd.uniform(-0.03, 0.05)), -1)
            hist.append({
                "date": d.isoformat(),
                "rakuten": {"price": int(r), "shop": "サンプルショップA", "title": p["name"], "url": "#", "image": "", "free_shipping": True},
                "yahoo": {"price": int(y), "shop": "サンプルストアB", "title": p["name"], "url": "#", "image": "", "free_shipping": False,
                          "alts": [{"price": int(round(y * 1.012, -1)), "shop": "サンプルストアC", "url": "#", "free_shipping": False, "ship": "conditional"},
                                   {"price": int(round(y * 1.035, -1)), "shop": "サンプルストアD", "url": "#", "free_shipping": True, "ship": "free"}]},
            })
        (OUT / f"{p['id']}.json").write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")
    print("sample data written")

if __name__ == "__main__":
    main()
