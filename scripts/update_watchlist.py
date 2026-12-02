"""ランキングの記録から、控えリスト（config/watchlist.json）に商品を自動で足す。

控えリストの商品はサイトには載せず、毎朝 fetch_prices.py が値段だけを data/watch/<id>.json に記録する。
ランキングで上がってきたら、Claude が基準を確かめて表の商品に「昇格」させる（scripts/promote.py）。

  python scripts/update_watchlist.py            最新のランキングから追加
  python scripts/update_watchlist.py --dry-run  追加される候補を表示するだけ
"""
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCH_FILE = ROOT / "config/watchlist.json"
WATCH_DIR = ROOT / "data/watch"
JST = dt.timezone(dt.timedelta(hours=9))

MAX_ITEMS = 300        # 控えリストの上限（APIの回数と処理時間に余裕を持たせる）
TOP_N = 15             # 各キーワードのランキングで、上位何位までを候補にするか
MAX_NEW_PER_DAY = 25   # 1日に新しく足す数の上限
# 自動では入れないもの（健康・美容・医薬、返礼品、予約、中古など）。昇格のときにも改めて確かめる
BANNED = ["ふるさと納税", "返礼品", "予約", "中古", "訳あり", "アウトレット", "ジャンク", "福袋",
          "サプリ", "健康食品", "医薬", "医療", "化粧", "美容", "美顔", "スキンケア", "シャンプー", "コンディショナー",
          "トリートメント", "育毛", "脱毛", "除毛", "ReFa", "リファ", "ヘアアイロン", "美顔器", "マスク", "酵素", "プロテイン", "ダイエット",
          "互換", "交換用", "部品", "成人", "アダルト", "タバコ", "お酒", "ビール", "ワイン", "日本酒"]
BASE_EXCLUDE = ["中古", "訳あり", "部品", "交換用", "ジャンク", "未使用", "展示品", "アウトレット", "外箱破損", "箱破損", "箱潰れ", "箱つぶれ", "難あり"]


def main() -> int:
    dry = "--dry-run" in sys.argv
    files = sorted((ROOT / "data/trends").glob("*.json"))
    if not files:
        print("ランキングの記録がありません")
        return 0
    latest, day = json.loads(files[-1].read_text(encoding="utf-8")), files[-1].stem
    products = json.loads((ROOT / "config/products.json").read_text(encoding="utf-8"))
    public_jans = {p.get("jan") for p in products if p.get("jan")}
    watch = json.loads(WATCH_FILE.read_text(encoding="utf-8")) if WATCH_FILE.exists() else []
    by_jan = {w["jan"]: w for w in watch}

    # グループ（家電・日用品…）ごとに候補を集め、偏らないように順番に1つずつ足す
    per_group: dict[str, list] = {}
    for group, qs in latest.items():
        for q, rows in qs.items():
            for r in rows[:TOP_N]:
                jan, price, name = r.get("jan"), r.get("price") or 0, r.get("name", "")
                if not jan or price <= 0:
                    continue
                if jan in by_jan:                       # 既にある → 最後に見た日と順位を更新
                    by_jan[jan]["last_seen"] = day
                    by_jan[jan]["best_rank"] = min(by_jan[jan].get("best_rank", 99), r["rank"])
                    continue
                if jan in public_jans or any(b in name for b in BANNED):
                    continue
                per_group.setdefault(group, []).append((r["rank"], q, r))
    queues = {g: sorted(v, key=lambda x: x[0]) for g, v in per_group.items()}
    added, seen = [], set()
    while len(added) < MAX_NEW_PER_DAY and any(queues.values()):
        for g in list(queues):
            if not queues[g] or len(added) >= MAX_NEW_PER_DAY:
                continue
            rank, q, r = queues[g].pop(0)
            if r["jan"] in seen:
                continue
            seen.add(r["jan"])
            w = {"id": f"w-{r['jan']}", "jan": r["jan"], "name": r["name"][:80], "group": g, "query": q,
                 "keyword": "", "exclude_words": BASE_EXCLUDE, "require_words": [],
                 "price_range": [int(r["price"] * 0.5), int(r["price"] * 1.8)],
                 "added": day, "last_seen": day, "best_rank": rank}
            by_jan[r["jan"]] = w
            added.append(w)

    watch = list(by_jan.values())
    removed = []
    if len(watch) > MAX_ITEMS:  # 上限を超えたら、ランキングで長く見かけていないものから外す
        watch.sort(key=lambda w: (w["last_seen"], -w.get("best_rank", 99)))
        removed, watch = watch[:len(watch) - MAX_ITEMS], watch[len(watch) - MAX_ITEMS:]

    for w in added:
        print(f"[追加] {w['group']}/{w['query']} {w['best_rank']}位 {w['name'][:50]}")
    for w in removed:
        print(f"[除外] {w['name'][:50]}（最後にランキングで見た日 {w['last_seen']}）")
    print(f"控えリスト: {len(watch)}件（追加 {len(added)}・除外 {len(removed)}）")
    if not dry:
        watch.sort(key=lambda w: (w["group"], w["added"]))
        WATCH_FILE.write_text(json.dumps(watch, ensure_ascii=False, indent=1), encoding="utf-8")
        for w in removed:
            (WATCH_DIR / f"{w['id']}.json").unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
