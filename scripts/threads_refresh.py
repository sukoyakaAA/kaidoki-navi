"""Threads の長期アクセストークン（合言葉）を更新する。GitHub Actions から月2回動かす。

- 更新すると、合言葉はその日からまた60日有効になる。
- 返ってきた合言葉が前と同じなら、それで終わり。
- 違う合言葉が返ってきたときは、SECRETS_PAT（オーナーが用意した、Secrets を書き換えられる鍵）があれば
  THREADS_ACCESS_TOKEN を自動で書き換える。無ければ Issue でオーナーに知らせる（合言葉の値は書かない）。
合言葉の値は、ログにも Issue にも決して出さない。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

TOKEN = os.environ.get("THREADS_ACCESS_TOKEN", "")
REPO = os.environ.get("REPO", "sukoyakaAA/kaidoki-navi")


def issue(title: str, body: str) -> None:
    gh = os.environ.get("GITHUB_TOKEN")
    if not gh:
        print(title)
        return
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/issues", method="POST",
                                 data=json.dumps({"title": title, "body": body}).encode(),
                                 headers={"Authorization": f"Bearer {gh}", "Accept": "application/vnd.github+json"})
    urllib.request.urlopen(req, timeout=30).read()


def main() -> None:
    if not TOKEN:
        print("THREADS_ACCESS_TOKEN が未登録なので、何もしません。")
        return
    q = urllib.parse.urlencode({"grant_type": "th_refresh_token", "access_token": TOKEN})
    try:
        with urllib.request.urlopen(f"https://graph.threads.net/refresh_access_token?{q}", timeout=60) as r:
            res = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace").replace(TOKEN, "***")
        print(f"更新に失敗しました（{e.code}）：{body}")
        issue("Threads の合言葉の更新に失敗しました",
              "Threads の合言葉（THREADS_ACCESS_TOKEN）の自動更新に失敗しました。\n\n"
              f"- エラー：{e.code}\n\n"
              "作ってから24時間たっていない場合は、次の更新（毎月1日・15日）で直ることがあります。"
              "期限が切れている場合は、Meta の開発者ページで合言葉を作り直して、Secrets に登録し直してください。")
        sys.exit(1)
    new = res.get("access_token", "")
    if new and os.environ.get("GITHUB_ACTIONS"):
        print(f"::add-mask::{new}")  # Actions のログで伏せ字にする（この行自体はログに出ない）
    days = int(res.get("expires_in", 0)) // 86400
    if not new or new == TOKEN:
        print(f"更新しました（あと約{days}日有効）。合言葉は前と同じです。")
        return
    pat = os.environ.get("SECRETS_PAT", "")
    if pat:
        subprocess.run(["gh", "secret", "set", "THREADS_ACCESS_TOKEN", "-R", REPO, "--body", new],
                       check=True, env={**os.environ, "GH_TOKEN": pat}, capture_output=True)
        print(f"更新しました（あと約{days}日有効）。新しい合言葉を Secrets に登録し直しました。")
        return
    print("更新しましたが、新しい合言葉を Secrets に登録する鍵（SECRETS_PAT）がありません。")
    issue("Threads の合言葉を登録し直してください",
          "Threads の合言葉（THREADS_ACCESS_TOKEN）を自動で更新したところ、新しい合言葉が発行されました。"
          "前の合言葉はそのうち使えなくなります。\n\n"
          "Meta の開発者ページで今の合言葉を確かめて、GitHub の Secrets の THREADS_ACCESS_TOKEN を登録し直してください。"
          "（SECRETS_PAT を用意すると、次からは自動で書き換わります）")


if __name__ == "__main__":
    main()
