"""控えリストの商品を、サイトに載せる商品（config/products.json）に昇格させる。
それまでの値段の記録（data/watch/w-<JAN>.json）は data/prices/<id>.json に引き継ぐので、昇格した日からグラフと判定が出る。

  python scripts/promote.py --jan 4550556135856 --id sharp-kc-t50 --category kaden --sub life \\
      --name "シャープ 加湿空気清浄機 プラズマクラスター7000 KC-T50" --note "ひとことメモ" \\
      [--require "48ロール,8パック"] [--range 15000,40000]

昇格の前に、CLAUDE.md の「商品選びの基準」を満たしているかを必ず確かめること。
"""
import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
for a in ("jan", "id", "category", "sub", "name", "note"):
    ap.add_argument(f"--{a}", required=True)
ap.add_argument("--require", default="")
ap.add_argument("--range", default="")
args = ap.parse_args()

wf, pf = ROOT / "config/watchlist.json", ROOT / "config/products.json"
watch, products = json.loads(wf.read_text(encoding="utf-8")), json.loads(pf.read_text(encoding="utf-8"))
w = next((x for x in watch if x["jan"] == args.jan), None)
if not w:
    raise SystemExit(f"控えリストに JAN {args.jan} がありません")
if any(p["id"] == args.id or p.get("jan") == args.jan for p in products):
    raise SystemExit("同じ id か JAN の商品がすでにあります")
cats = json.loads((ROOT / "config/categories.json").read_text(encoding="utf-8"))
cat = next((c for c in cats if c["id"] == args.category), None)
if not cat or args.sub not in [s["id"] for s in cat.get("subcategories", [])]:
    raise SystemExit("category / sub が categories.json にありません")

rng = [int(x) for x in args.range.split(",")] if args.range else w["price_range"]
item = {"id": args.id, "category": args.category, "sub": args.sub, "name": args.name, "keyword": "",
        "jan": args.jan, "exclude_words": w["exclude_words"],
        "require_words": [x for x in args.require.split(",") if x], "price_range": rng, "note": args.note}
samples = [p for p in products if p.get("sample")]
products = [p for p in products if not p.get("sample")] + [item] + samples
pf.write_text(json.dumps(products, ensure_ascii=False, indent=2), encoding="utf-8")
wf.write_text(json.dumps([x for x in watch if x["jan"] != args.jan], ensure_ascii=False, indent=1), encoding="utf-8")

src, dst = ROOT / "data/watch" / f"{w['id']}.json", ROOT / "data/prices" / f"{args.id}.json"
if src.exists():
    hist = json.loads(src.read_text(encoding="utf-8"))
    if args.require or args.range:  # 条件を絞ったら、過去の記録も同じ条件で絞る
        req = item["require_words"]
        keep = []
        for h in hist:
            h2 = {k: v for k, v in h.items() if k == "date" or (rng[0] <= v["price"] <= rng[1] and (not req or any(r in v.get("title", "") for r in req)))}
            if len(h2) > 1:
                keep.append(h2)
        hist = keep
    dst.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")
    src.unlink()
    print(f"昇格しました：{args.name}（記録 {len(hist)}日分を引き継ぎ）")
else:
    print(f"昇格しました：{args.name}（まだ記録がないので、明日から記録が始まります）")
