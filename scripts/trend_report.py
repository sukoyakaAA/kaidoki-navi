"""ランキングの記録から「順位が上がっている商品」を一覧にする（「いま注目の買い物」の候補選び用）。

  python scripts/trend_report.py            7日前と比べる
  python scripts/trend_report.py --days 3   3日前と比べる

出力：キーワードごとに、今日の順位／比較日の順位／上がった幅。比較日に圏外だったものは「新登場」。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
files = sorted((ROOT / "data/trends").glob("*.json"))
if not files:
    print("ランキングの記録がまだありません")
    sys.exit(0)
days = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 7
latest = json.loads(files[-1].read_text(encoding="utf-8"))
base_file = files[-1 - days] if len(files) > days else files[0]
base = json.loads(base_file.read_text(encoding="utf-8")) if base_file != files[-1] else {}
print(f"今日: {files[-1].stem} / 比較: {base_file.stem if base else 'なし（記録が1日分）'}\n")

for cat, qs in latest.items():
    for q, rows in qs.items():
        prev = {}
        for r in base.get(cat, {}).get(q, []):  # 同じ商品が複数の出品で並ぶときは、いちばん上の順位で比べる
            prev.setdefault(r["jan"] or r["name"], r["rank"])
        print(f"## {cat} / {q}")
        out = []
        for r in rows:
            key = r["jan"] or r["name"]
            if not base:
                mark = ""
            elif key not in prev:
                mark = "新登場"
            else:
                d = prev[key] - r["rank"]
                mark = f"↑{d}" if d > 0 else (f"↓{-d}" if d < 0 else "→")
            out.append((r["rank"], mark, r))
        for rank, mark, r in out[:15]:
            print(f"  {rank:>2}位 {mark:<5} {r['price']:>7,}円 JAN:{r['jan'] or '-':<13} 評価{r['review_rate']}({r['review_count']}) {r['name'][:60]}")
        print()
