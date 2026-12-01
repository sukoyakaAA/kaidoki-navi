"""これまでの値段の記録から、中古の出品を取り除く（一度だけ使う後片付け用）。

2026-12-02 までは新品・中古を区別せずに最安値を記録していたため、中古の値段が
新品の履歴に混ざっている可能性がある。Yahoo!ショッピングで JAN ごとに中古の出品を
検索し、その出品の URL と一致する記録を新品の履歴から外す。

- いちばん安いお店が中古だった日は、次に安い新品のお店（alts）を繰り上げる。
  繰り上げられる新品がなければ、その日のそのショップの記録を消す。
- 出品名に「中古」などとある記録も同じように外す。
- 実行には YAHOO_CLIENT_ID が必要（GitHub Actions の clean_used.yml で動かす）。
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_prices import YAHOO_ENDPOINT, http_get_json, looks_used  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def raw_url(u: str) -> str:
    """バリューコマースのリンクなら、中の商品URLを取り出す。"""
    if not u:
        return ""
    q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
    return (q.get("vc_url") or [u])[0]


def used_urls(cid: str, jan: str) -> set[str]:
    urls = set()
    for start in (1, 51):
        params = {"appid": cid, "jan_code": jan, "condition": "used", "results": 50, "start": start}
        data = http_get_json(f"{YAHOO_ENDPOINT}?{urllib.parse.urlencode(params)}")
        hits = data.get("hits", [])
        urls |= {h.get("url", "") for h in hits if h.get("url")}
        time.sleep(1.1)
        if len(hits) < 50:
            break
    return urls


def clean(path: Path, used: set[str]) -> int:
    hist = json.loads(path.read_text(encoding="utf-8"))
    removed = 0

    def is_used(o: dict) -> bool:
        return raw_url(o.get("url", "")) in used or looks_used(o.get("title", ""))

    out = []
    for h in hist:
        for src in ("rakuten", "yahoo"):
            o = h.get(src)
            if not o:
                continue
            alts = o.get("alts", [])
            kept = [a for a in alts if not is_used(a)]
            removed += len(alts) - len(kept)
            if is_used(o):
                removed += 1
                print(f"  {path.stem} {h['date']} {src}: {o['price']:,}円 {o.get('shop', '')} 「{o.get('title', '')[:40]}」を除外")
                if kept:
                    best = dict(kept[0])
                    best["title"] = ""  # 繰り上げた出品は名前を記録していない
                    best["image"] = o.get("image", "")
                    best["alts"] = kept[1:]
                    h[src] = best
                else:
                    del h[src]
            else:
                o["alts"] = kept
        if any(s in h for s in ("rakuten", "yahoo")):
            out.append(h)
    if removed:
        path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return removed


def main() -> int:
    cid = os.environ.get("YAHOO_CLIENT_ID")
    if not cid:
        print("YAHOO_CLIENT_ID がありません", file=sys.stderr)
        return 1
    targets = [(p, ROOT / "data/prices" / f"{p['id']}.json")
               for p in json.loads((ROOT / "config/products.json").read_text(encoding="utf-8"))]
    wl = ROOT / "config/watchlist.json"
    if wl.exists():
        targets += [(w, ROOT / "data/watch" / f"{w['id']}.json") for w in json.loads(wl.read_text(encoding="utf-8"))]
    total = 0
    for p, path in targets:
        if not path.exists():
            continue
        used = set()
        if p.get("jan"):
            try:
                used = used_urls(cid, p["jan"])
            except Exception as e:
                print(f"[warn] {p['id']}: {e}", file=sys.stderr)
        total += clean(path, used)
    print(f"中古として外した記録: {total}件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
