"""Threads に1日1回、お知らせを投稿する（GitHub Actions から毎日動かす）。

  python scripts/threads_post.py            投稿する（THREADS_ACCESS_TOKEN が無いときは下書きを表示するだけ）
  python scripts/threads_post.py --dry-run  投稿せず、今日の投稿文を表示するだけ
  python scripts/threads_post.py --check    投稿せず、合言葉が使えるかだけ確かめる
  python scripts/threads_post.py --kind deals|tip  種類を指定して下書きを作る（確認用）
  python scripts/threads_post.py --force    今日もう投稿していても投稿する（お試し用。オーナーの指示があるときだけ）

投稿の種類（config/threads.json の schedule で曜日ごとに決める）
  deals : 「今週の買い時」。判定が「今が買い時」「お買い得」の商品を最大3つ。先頭に【PR】を付ける。
          該当がなければ豆知識に切り替える。
  tip   : 豆知識。content/threads_tips.json を上から順に使う。

動画（config/threads.json の deals_video が true のとき）：deals の投稿は2つに分ける。
  1. 短い一言＋動画（scripts/make_video.py が毎朝の update.yml で作ってサイトと一緒に公開した video/deals-<日付>.mp4）。
     動画は押してもリンクにならず、動画の投稿にはリンクのカードも付かないので、動画にした商品のページの
     URL を一言のすぐ下（動画のすぐ上）に書く。
  2. 1への自分の返信：商品の一覧と、リンクのカード（文字の投稿なのでカードが付く）。
動画がまだ公開されていない・Threads 側で処理に失敗したときは、これまでどおり文字だけの投稿1つにする。
返信だけ失敗したときは、1はそのまま残す。

タグ（トピック）：Threads は1投稿に1つだけ。本文に # を書くと最初の1つがタグになってしまうので、
本文には # を書かず、API の topic_tag で付ける。deals はリンク先のカテゴリ名、tip は豆知識ごとの tag。

方針（CLAUDE.md）：1日1回、豆知識が中心、商品を紹介する投稿には #PR、煽らない。
AI・検索への方針により、90日の平均や判定の根拠の数字は投稿に書かない（サイトで見てもらう）。
リンクはアフィリエイトリンクではなく、サイトのページにする。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as B  # noqa: E402  (analyze・VERDICTS・設定を使い回す)

CONF = json.loads((ROOT / "config/threads.json").read_text(encoding="utf-8"))
TIPS = json.loads((ROOT / "content/threads_tips.json").read_text(encoding="utf-8"))["tips"]
LOG = ROOT / "data/threads/log.json"
API = "https://graph.threads.net/v1.0"
JST = dt.timezone(dt.timedelta(hours=9))
WD = ["月", "火", "水", "木", "金", "土", "日"]
LIMIT = 500  # Threads のテキスト投稿の上限


def load_log() -> list[dict]:
    return json.loads(LOG.read_text(encoding="utf-8")) if LOG.exists() else []


def site_url(path: str) -> str:
    base = B.SITE["base_url"].rstrip("/")
    return f"{base}/{path}" if path else f"{base}/"


def short_name(name: str, n: int = 26) -> str:
    return name if len(name) <= n else name[: n - 1] + "…"


def deals_post(today: dt.date) -> dict | None:
    items = []
    for p in B.PRODUCTS:
        if p.get("sample"):
            continue
        f = ROOT / "data/prices" / f"{p['id']}.json"
        if not f.exists():
            continue
        a = B.analyze(json.loads(f.read_text(encoding="utf-8")))
        # 今日（か昨日）の記録で、判定が「今が買い時」「お買い得」の商品だけ
        if not a or a["verdict"] not in ("best", "good"):
            continue
        if (today - dt.date.fromisoformat(a["updated"])).days > 1:
            continue
        items.append((p, a))
    if not items:
        return None
    order = {"best": 0, "good": 1}
    items.sort(key=lambda pa: (order[pa[1]["verdict"]], pa[1]["diff"] / pa[1]["avg"]))
    pick = items[: CONF.get("deals_max", 3)]
    head = CONF.get("pr_label", "【PR】") + f"【今日の買い時】{today.month}/{today.day}（{WD[today.weekday()]}）\n値段を毎日記録している商品のうち、買い時マークが付いているものをお知らせします。\n"
    lines = [f"・{short_name(p['name'])}：{B.VERDICTS[a['verdict']][0]}" for p, a in pick]
    more = f"\nほか{len(items) - len(pick)}商品" if len(items) > len(pick) else ""
    tail = "\n\n今日の最安値と値段の動きはサイトで確かめてください。"
    text = head + "\n".join(lines) + more + tail
    # グラフが見られるページへ：1商品なら商品ページ、複数なら いちばん多いカテゴリのページ（家電・日用品など）
    cats = [p["category"] for p, _ in pick]
    cat = max(set(cats), key=cats.count)
    if len(pick) == 1:
        link = site_url(f"item/{pick[0][0]['id']}.html")
    else:
        link = site_url(f"category/{cat}.html")
    tag = CONF.get("deals_tags", {}).get(cat) or B.CATNAME.get(cat, "")
    post = {"kind": "deals", "text": text, "link": link, "ids": [p["id"] for p, _ in pick], "tag": tag}
    if CONF.get("deals_video"):
        lead_p, lead_a = pick[0]
        post["video"] = site_url(f"video/deals-{today}.mp4")
        post["video_link"] = site_url(f"item/{lead_p['id']}.html")
        post["video_text"] = (CONF.get("pr_label", "【PR】") + f"【今日の買い時】{today.month}/{today.day}（{WD[today.weekday()]}）\n"
                              f"{short_name(re.sub(r'（[^）]*）$', '', lead_p['name']) if len(lead_p['name']) > 34 else lead_p['name'], 34)}が「{B.VERDICTS[lead_a['verdict']][0]}」になりました。"
                              f"値段の動きは動画とサイトで確かめてください。\n{post['video_link']}")
    return post


def tip_post(log: list[dict]) -> dict:
    used = [x.get("tip") for x in log if x.get("kind") == "tip" and not x.get("dry")]
    # 一巡するまでは、まだ使っていない豆知識を上から使う
    cycle = len(used) % len(TIPS)
    recent = used[len(used) - cycle:] if cycle else []
    t = next((t for t in TIPS if t["id"] not in recent), TIPS[0])
    return {"kind": "tip", "tip": t["id"], "text": t["text"], "tag": t.get("tag") or CONF.get("tip_tag", ""),
            "link": site_url(t["link"]) if t.get("link") is not None else ""}


def compose(today: dt.date, log: list[dict], kind: str | None = None) -> dict:
    kind = kind or CONF["schedule"].get(WD[today.weekday()], "tip")
    post = deals_post(today) if kind == "deals" else None
    return post or tip_post(log)


def api(method: str, path: str, params: dict) -> dict:
    data = urllib.parse.urlencode(params).encode()
    url = f"{API}/{path}"
    req = urllib.request.Request(url if method == "POST" else f"{url}?{data.decode()}",
                                 data=data if method == "POST" else None, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        # トークンがエラー文に入ることはないが、念のため伏せる
        tok = params.get("access_token", "")
        raise RuntimeError(f"Threads API {e.code}: {body.replace(tok, '***') if tok else body}") from None


def video_ready(url: str) -> bool:
    """動画がサイトに公開されているか（毎朝の update.yml が済んでいるか）を確かめる。"""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30) as r:
            return r.status == 200 and "video" in r.headers.get("Content-Type", "")
    except (urllib.error.URLError, TimeoutError):
        return False


def publish_video(post: dict, token: str, uid: str) -> str | None:
    """動画つきで投稿する。うまくいかなければ None を返す（呼び出し側が文字だけで投稿し直す）。"""
    params = {"media_type": "VIDEO", "video_url": post["video"], "text": post["video_text"], "access_token": token}
    if post.get("tag"):
        params["topic_tag"] = post["tag"]
    try:
        cid = api("POST", f"{uid}/threads", params)["id"]
        for _ in range(30):  # Threads 側で動画の処理が終わるのを待つ（最大5分）
            time.sleep(10)
            st = api("GET", cid, {"fields": "status,error_message", "access_token": token})
            if st.get("status") == "FINISHED":
                mid = api("POST", f"{uid}/threads_publish", {"creation_id": cid, "access_token": token})["id"]
                post_reply(post, token, uid, mid)
                return mid
            if st.get("status") in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"動画の処理に失敗：{st.get('error_message', st.get('status'))}")
        raise RuntimeError("動画の処理が5分で終わりませんでした")
    except RuntimeError as e:
        print(f"動画つきの投稿ができなかったので、文字だけで投稿します：{e}")
        summary(f"動画つきの投稿ができなかったので、文字だけで投稿しました：{e}")
        return None


def post_reply(post: dict, token: str, uid: str, parent: str) -> None:
    """動画の投稿に、商品の一覧とリンクのカードを自分の返信として付ける。失敗しても動画の投稿は残す。"""
    params = {"media_type": "TEXT", "text": post["text"], "reply_to_id": parent, "access_token": token}
    if post.get("link"):
        params["link_attachment"] = post["link"]
    try:
        time.sleep(10)
        cid = api("POST", f"{uid}/threads", params)["id"]
        time.sleep(20)
        post["reply_id"] = api("POST", f"{uid}/threads_publish", {"creation_id": cid, "access_token": token})["id"]
        print(f"商品の一覧を返信で付けました（{post['reply_id']}）")
    except RuntimeError as e:
        print(f"商品の一覧の返信ができませんでした（動画の投稿は残っています）：{e}")
        summary(f"商品の一覧の返信ができませんでした（動画の投稿は残っています）：{e}")


def publish(post: dict, token: str) -> str:
    uid = api("GET", "me", {"fields": "id", "access_token": token})["id"]
    if post.get("video"):
        if not video_ready(post["video"]):
            print(f"動画がまだ公開されていないので、文字だけで投稿します：{post['video']}")
            summary("動画がまだ公開されていないので、文字だけで投稿しました")
        else:
            mid = publish_video(post, token, uid)
            if mid:
                return mid
        post["video_failed"] = True
    params = {"media_type": "TEXT", "text": post["text"], "access_token": token}
    if post.get("link"):
        params["link_attachment"] = post["link"]
    if post.get("tag"):
        params["topic_tag"] = post["tag"]
    try:
        cid = api("POST", f"{uid}/threads", params)["id"]
    except RuntimeError as e:
        if "topic_tag" not in params:
            raise
        # タグが原因で断られたときは、投稿を止めないようにタグなしでやり直す（ログに残す）
        print(f"タグ付きで断られたので、タグなしでやり直します：{e}")
        summary(f"タグ「{params.pop('topic_tag')}」付きで断られたので、タグなしで投稿しました")
        post["tag_failed"] = True
        cid = api("POST", f"{uid}/threads", params)["id"]
    time.sleep(30)  # 公式の案内：公開の前に平均30秒待つ
    return api("POST", f"{uid}/threads_publish", {"creation_id": cid, "access_token": token})["id"]


def summary(md: str) -> None:
    f = os.environ.get("GITHUB_STEP_SUMMARY")
    if f:
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(md + "\n")


def check(token: str) -> None:
    """投稿せずに、合言葉が使えるか（どのアカウントにつながるか）だけを確かめる。"""
    if not token:
        raise SystemExit("THREADS_ACCESS_TOKEN が未登録です。")
    me = api("GET", "me", {"fields": "id,username", "access_token": token})
    msg = f"合言葉は使えます。つながっているアカウント：@{me.get('username', '?')}（投稿はしていません）"
    print(msg)
    summary(msg)


def main() -> None:
    if "--check" in sys.argv:
        check(os.environ.get("THREADS_ACCESS_TOKEN", ""))
        return
    dry = "--dry-run" in sys.argv
    kind = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--kind=")), None)
    today = dt.datetime.now(JST).date()
    log = load_log()
    post = compose(today, log, kind)
    tag = post.get("tag", "")
    if tag and (len(tag) > 50 or any(ch in tag for ch in ".&")):
        raise SystemExit(f"タグ「{tag}」は使えません（50文字まで、ピリオドと&は不可）")
    if len(post["text"]) > LIMIT:
        raise SystemExit(f"投稿文が{LIMIT}文字を超えています（{len(post['text'])}文字）")
    if post.get("video") and len(post["video_text"]) > LIMIT:
        post.pop("video")  # 長すぎるときは、文字だけの投稿にする
    vline = (f"動画：{post['video']}\n--- 動画の投稿の本文（上の文は返信になる） ---\n{post['video_text']}"
             if post.get("video") else "動画：なし")

    token = os.environ.get("THREADS_ACCESS_TOKEN", "")
    print(f"--- {today} の投稿（{post['kind']}・{len(post['text'])}文字） ---\n{post['text']}\nリンク：{post.get('link') or 'なし'}\nタグ：{tag or 'なし'}\n{vline}\n")
    summary(f"### {today} の投稿（{post['kind']}）\n\n```\n{post['text']}\n```\n\nリンク：{post.get('link') or 'なし'}　タグ：{tag or 'なし'}　{vline}\n")

    if not CONF.get("enabled", True):
        print("config/threads.json の enabled が false なので、投稿しません。")
        return
    if dry or not token:
        print("下書きだけ表示しました（投稿していません）。" + ("" if token else " THREADS_ACCESS_TOKEN が未登録です。"))
        summary("下書きのみ（投稿していません）" + ("" if token else "：THREADS_ACCESS_TOKEN が未登録"))
        return
    if "--force" not in sys.argv and any(x.get("date") == str(today) and not x.get("dry") for x in log):
        print("今日はもう投稿済みなので、何もしません。")
        return
    # 予約実行が混雑で大きく遅れると、前の日の予備の回が日付をまたいで深夜に動くことがある。
    # そのまま投稿すると、次の日の分を深夜（朝の価格更新と動画づくりの前）に出してしまうので、
    # 予約実行では日本時間の11時より前は投稿しない（その日のお昼の回に任せる）。
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule" and dt.datetime.now(JST).hour < 11:
        print("予約実行が遅れて日本時間の11時前に動いたので、投稿しません（その日のお昼の回で投稿します）。")
        return

    media_id = publish(post, token)
    log.append({"date": str(today), "kind": post["kind"], "tip": post.get("tip"), "ids": post.get("ids"),
                "media_id": media_id, "text": post["text"],
                "video": post.get("video") if not post.get("video_failed") else None,
                "reply_id": post.get("reply_id"),
                "tag": None if post.get("tag_failed") else (tag or None)})
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(json.dumps(log[-400:], ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"投稿しました（{media_id}）")
    summary(f"投稿しました（{media_id}）")


if __name__ == "__main__":
    main()
