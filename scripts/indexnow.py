"""公開したページを IndexNow（Bing・Yandex など）に知らせる。

サイトマップの URL をまとめて送る。鍵は config/site.json の indexnow_key で、
サイトの直下（/kaidoki-navi/<鍵>.txt）に公開している（秘密の値ではない）。
失敗してもサイトの公開には影響させない。
"""
import json, re, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
site = json.loads((ROOT / "config/site.json").read_text(encoding="utf-8"))
key = site.get("indexnow_key")
base = site["base_url"].rstrip("/")
sm = (ROOT / "site/sitemap.xml").read_text(encoding="utf-8")
urls = re.findall(r"<loc>([^<]+)</loc>", sm)
if not key or not urls:
    print("indexnow: skip"); sys.exit(0)
body = json.dumps({
    "host": re.sub(r"^https?://([^/]+).*$", r"\1", base),
    "key": key,
    "keyLocation": f"{base}/{key}.txt",
    "urlList": urls[:10000],
}).encode()
req = urllib.request.Request("https://api.indexnow.org/indexnow", data=body,
                             headers={"Content-Type": "application/json; charset=utf-8"})
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        print("indexnow:", r.status, len(urls), "urls")
except Exception as e:
    print("indexnow: failed", e)
