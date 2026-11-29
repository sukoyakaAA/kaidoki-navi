# 暮らしの買い時ナビ

いつもの買い物を、いちばん安いときに。

家電・ガジェット・日用品・消耗品の値段を毎日記録し、相場より安いかどうかを判定する静的サイトです。

## しくみ
- `config/products.json` … 追跡する商品の一覧（`keyword` か `jan` を入れると取得対象になる）
- `scripts/fetch_prices.py` … 楽天市場・Yahoo!ショッピングから最安値を取得して `data/prices/` に保存
- `scripts/build_site.py` … データから `site/` にHTMLを生成
- `.github/workflows/update.yml` … 毎日 日本時間6時過ぎに自動で取得 → 生成 → GitHub Pages に公開

## 初期設定
1. Settings → Pages → Source を「GitHub Actions」にする
2. Settings → Secrets and variables → Actions に以下を登録
   - `RAKUTEN_APP_ID` / `RAKUTEN_ACCESS_KEY` / `RAKUTEN_AFFILIATE_ID`
   - `YAHOO_CLIENT_ID` / `VC_SID` / `VC_PID`（任意）
3. 楽天ウェブサービスのアプリ設定で、許可するWebサイトに `https://sukoyakaaa.github.io` を登録

## ローカル確認
```
python scripts/make_sample_data.py
python scripts/build_site.py --with-samples --local
```
