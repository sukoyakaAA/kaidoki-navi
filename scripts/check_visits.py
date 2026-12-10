"""Cloudflare Web Analytics からページの閲覧数を取得して data/visits.json に記録し、
初めて閲覧があったら GitHub の Issue を立ててオーナーに知らせる。

必要な環境変数（GitHub Actions の Secrets／自動で入るもの）:
  CF_API_TOKEN   Cloudflare の API トークン（Account Analytics: Read）
  CF_ACCOUNT_ID  Cloudflare のアカウントID
  GITHUB_TOKEN, GITHUB_REPOSITORY  Actions が自動で用意する
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/visits.json"
JST = dt.timezone(dt.timedelta(hours=9))
OWNER = "sukoyakaAA"
SITE_URL = "https://sukoyakaaa.github.io/kaidoki-navi/"

QUERY = """
query ($account: String!, $since: Date!, $until: Date!) {
  viewer {
    accounts(filter: {accountTag: $account}) {
      rumPageloadEventsAdaptiveGroups(
        limit: 1000
        filter: {date_geq: $since, date_leq: $until, requestHost: "sukoyakaaa.github.io"}
      ) {
        count
        dimensions { date requestPath }
      }
    }
  }
}"""


def post_json(url: str, body: dict, headers: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.load(res)


def get_json(url: str, headers: dict) -> list | dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as res:
        return json.load(res)


def fetch_days(days: int = 30) -> dict[str, dict]:
    token, account = os.environ["CF_API_TOKEN"], os.environ["CF_ACCOUNT_ID"]
    today = dt.datetime.now(dt.timezone.utc).date()
    data = post_json("https://api.cloudflare.com/client/v4/graphql",
                     {"query": QUERY, "variables": {"account": account,
                                                    "since": (today - dt.timedelta(days=days)).isoformat(),
                                                    "until": today.isoformat()}},
                     {"Authorization": f"Bearer {token}"})
    if data.get("errors"):
        raise RuntimeError(json.dumps(data["errors"], ensure_ascii=False)[:500])
    rows = data["data"]["viewer"]["accounts"][0]["rumPageloadEventsAdaptiveGroups"]
    out: dict[str, dict] = {}
    for r in rows:
        d = r["dimensions"]["date"]
        e = out.setdefault(d, {"pageviews": 0, "pages": {}})
        e["pageviews"] += r["count"]
        path = r["dimensions"]["requestPath"]
        e["pages"][path] = e["pages"].get(path, 0) + r["count"]
    return out


# 運営者の閲覧を数えない設定（?owner=1）にした日。これより後の閲覧を「お客さんの閲覧」として数える
REAL_SINCE = "2026-12-02"


def issue_exists(repo: str, gh: dict, label: str) -> bool:
    items = get_json(f"https://api.github.com/repos/{repo}/issues?state=all&labels={label}&per_page=1", gh)
    return bool(items)


def open_real_visit_issue(repo: str, gh: dict, day: str, info: dict) -> None:
    top = sorted(info["pages"].items(), key=lambda x: -x[1])[:5]
    pages = "\n".join(f"- `{p}`：{n}回" for p, n in top)
    body = (f"@{OWNER} お客さんの閲覧、1人目がやってきました 🎉\n\n"
            f"- 日付（UTC）：{day}\n- 閲覧数：{info['pageviews']}回\n\n見られたページ：\n{pages}\n\n"
            f"サイト：{SITE_URL}\n\n"
            "※ 運営者の端末（`?owner=1` を開いた端末）からの閲覧は数えていません。\n"
            "※ Cloudflare の集計は間引いて数えるため、閲覧数は10回単位になることがあります。\n"
            "※ この Issue は閉じてかまいません。")
    post_json(f"https://api.github.com/repos/{repo}/issues",
              {"title": "🎉 お客さんの閲覧がありました！", "body": body, "labels": ["real-visit"]}, gh)


def open_issue(repo: str, gh: dict, day: str, info: dict) -> None:
    top = sorted(info["pages"].items(), key=lambda x: -x[1])[:5]
    pages = "\n".join(f"- `{p}`：{n}回" for p, n in top)
    body = (f"@{OWNER} おめでとうございます！ 暮らしの買い時ナビに、はじめてのアクセスがありました 🎉\n\n"
            f"- 日付（UTC）：{day}\n- 閲覧数：{info['pageviews']}回\n\n見られたページ：\n{pages}\n\n"
            f"サイト：{SITE_URL}\n\n"
            "※ 運営者の端末（`?owner=1` を開いた端末）からのアクセスは数えていません。\n"
            "※ この Issue は閉じてかまいません。")
    post_json(f"https://api.github.com/repos/{repo}/issues",
              {"title": "🎉 はじめてのアクセスがありました！", "body": body, "labels": ["first-visit"]}, gh)


def main() -> int:
    if not (os.environ.get("CF_API_TOKEN") and os.environ.get("CF_ACCOUNT_ID")):
        print("Cloudflare の Secrets が未登録のためスキップ")
        return 0
    days = fetch_days()
    hist = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    for d, e in days.items():
        hist[d] = e
    OUT.write_text(json.dumps(dict(sorted(hist.items())), ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(e["pageviews"] for e in hist.values())
    print(f"記録済みの合計閲覧数: {total}")

    repo = os.environ.get("GITHUB_REPOSITORY")
    if total > 0 and repo and os.environ.get("GITHUB_TOKEN"):
        gh = {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"}
        if not issue_exists(repo, gh, "first-visit"):
            first = min(d for d, e in hist.items() if e["pageviews"] > 0)
            open_issue(repo, gh, first, hist[first])
            print("はじめてのアクセスを通知しました")
        real = [d for d, e in hist.items() if d >= REAL_SINCE and e["pageviews"] > 0]
        if real and not issue_exists(repo, gh, "real-visit"):
            open_real_visit_issue(repo, gh, min(real), hist[min(real)])
            print("お客さんの閲覧を通知しました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
