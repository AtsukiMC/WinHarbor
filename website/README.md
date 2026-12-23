# WinHarbor 公式サイト

Flask が日本語と英語の HTML を生成し、Waitress が配信します。トップページと旧版向けの報告 API は同じオリジンで動きます。HTML を直接開いたり、静的ファイルだけを配信したりすると、言語別のページやダウンロード先を生成できません。

## ローカルで起動する

リポジトリのルートで実行します。Python 3.12 と SQLite 3.35 以降を使います。公開サイトの認証情報やデータは不要です。

```sh
python3 -m venv .venv
.venv/bin/pip install -r issue_service/requirements.txt
mkdir -p build
export WH_ORIGIN=http://127.0.0.1:4173
export WH_DATABASE="$PWD/build/inbox.sqlite3"
.venv/bin/python -m issue_service.server
```

[日本語版](http://127.0.0.1:4173/ja) と [英語版](http://127.0.0.1:4173/en) を開いて確認します。ルートの `/` はブラウザーの優先言語から日本語か英語を選び、該当しない場合は英語を表示します。手動で選んだ言語と配色はブラウザーに保存します。URL で指定した言語は保存した設定より優先します。

## 検証

```sh
.venv/bin/python -m unittest discover -s issue_service -t . -v
for file in website/*.js; do node --check "$file"; done
```

実際のブラウザーで確認する場合は、ローカルサーバーを起動したまま別の端末で次を実行します。Node.js と H.264 を再生できる Chrome が必要です。

```sh
npm install --no-save --prefix build/browser playwright-core@1.66.1
NODE_PATH=build/browser/node_modules CHROME="$(command -v google-chrome)" \
  node website/test.js http://127.0.0.1:4173
```

サーバーのテストは一時 DB とテスト用のアカウント情報を使います。ブラウザーのテストでは言語と配色、画面幅、ダウンロード画面、動画の再生と字幕、動きを減らす設定、FAQ、JavaScript 無効時のリンクを確認します。Linux アプリの報告画面はビルド後に `sh tools/isolated.sh tests/inbox_ui.py` で確認できます。

## 表示と素材

- トップページの文言は `index.html` の `t("日本語", "English")` で管理します。JavaScript が無効でも言語切り替えと GitHub Releases へのリンクを使えます。
- 初回起動時の画面には、日本語版の `docs/images/welcome.png` と英語版の `website/assets/welcome-en.png` を使います。背景の帆船はサイト用に生成したイラストです。Manrope のライセンスは [manrope-OFL.txt](assets/manrope-OFL.txt) にあります。
- メインの紹介動画は [YouTube](https://youtu.be/ls6Oj9rqg7U) で開きます。「ファイルセット」は開発版の紹介です。「WinHarbor の使い方」の操作例 5 本と合わせ、無音 MP4 6 本、プレビュー用 WebP、英語字幕の WebVTT を配信します。一部の操作例は旧版で撮影しているため、現行版と画面が異なる場合があります。
- 動画を差し替える際は対応するプレビューと字幕も確認し、`index.html` の `demo_revision` を更新してください。動画、プレビュー、字幕の URL が同時に切り替わります。
- 操作例は画面内に入ると再生し、画面外やタブが非表示のときは停止します。端末で動きを減らす設定を使っている場合は再生ボタンを押すまで開始しません。

## 配置と更新

1. GitHub Releases の配布ファイル 4 種類が公開されたことを確認します。ダウンロード先のバージョン番号は同じタグの `winharbor/__init__.py` から読み込みます。
2. タグから `website/`、`issue_service/`、`docs/images/welcome.png`、`winharbor/__init__.py` をディレクトリ構成ごと配置します。サーバーの依存関係は `issue_service/requirements.txt` から入れます。更新前に DB のバックアップを取り、DB と秘密情報を配信ディレクトリの外に保管してください。
3. `WH_ORIGIN` はパスを含まない公開 HTTPS オリジンに、`WH_DATABASE` は永続化する SQLite ファイルのパスに設定します。リバースプロキシでは Host を保ち、127.0.0.1 の `WH_PORT`（既定 4173）に転送します。サーバーが設定する Cache-Control と Range を維持してください。公開素材のキャッシュは最長 24 時間です。HTML、認証、報告 API、エラー応答は保存しません。
4. `/ja` と `/en` の表示、ダウンロード先、`/robots.txt`、`/sitemap.xml` を確認します。管理画面はサイトマップに含めず noindex を指定しています。存在しないページはホームへのリンクと HTTP 404 を返します。

検索エンジン用の所有権確認ファイルがある場合は更新時に引き継いでください。Google と Bing は `website/verification/`、IndexNow は `website/indexnow/` に保存します。IndexNow の確認ファイルには 32 桁の小文字の 16 進数をファイル名と本文に使い、拡張子を .txt にします。これらは Git の管理対象外です。

## 管理者ログインと旧版の報告 API

現行のデスクトップアプリは端末内で ZIP を作成します。GitHub Issues への投稿も含め、これらの報告がこのサーバーに自動で届くことはありません。

- 旧連携版の報告だけを `/login` から確認します。認証後に `/reports` が開きます。公開サイト上には管理画面へのリンクを置きません。サーバーは GitHub の数値 ID 234357904（@AtsukiMC）の Web セッションに限り、一覧の閲覧と解決操作を許可します。
- [GitHub OAuth App](https://github.com/settings/developers) のコールバック URL には `WH_ORIGIN` の末尾に `/auth/callback` を付けた URL を指定します。ローカルと本番の登録を分け、サーバーだけに `WH_CLIENT_ID` と `WH_CLIENT_SECRET` を渡してください。未設定の場合はログインできません。
- 旧版は `/auth/login` と `/api/exchange` でアプリ用セッションを作成し、`POST /api/issues` で報告を送信します。`/api/mine` は自分の報告と解決状況の確認、`/api/seen` は既読の記録、`/api/logout` はセッションの終了に使います。アプリ用の認証情報では管理者操作はできません。
- GitHub のトークンは永続化しません。Web セッションの有効期間は最大 24 時間、アプリ用は最大 30 日です。報告内容、アカウント ID、投稿・解決・既読の時刻は SQLite に保存します。運用時はログインの頻度を制限し、OAuth のクエリや認証ヘッダーを記録せず、報告の削除依頼を受け付ける窓口を用意してください。

## 配布素材

WinHarbor のコードにはリポジトリの MIT ライセンスを適用します。Manrope のライセンスはフォントに付属する OFL を参照してください。操作例に映る外部アプリの画面、製品名、商標の権利は各権利者に帰属します。これらの製品の提供元が WinHarbor を推奨しているという意味はありません。

旧連携 API は 3.x の間、既存クライアントとの互換性のために維持します。新規の報告は GitHub Issues を使用してください。廃止する場合は次のメジャー版のリリースノートで移行方法を案内し、保存済みデータは自動削除しません。
