# WinHarbor 公式サイト

HTML、CSS、JavaScript のサイトと、同じオリジンで動く報告用の Python サーバーです。静的ファイルだけでは報告一覧やログインは使えません。

## ローカルで確認する

リポジトリのルートで次のコマンドを実行します。Python 3.12 と SQLite 3.35 以降を使用します。

```sh
python3 -m venv .venv
.venv/bin/pip install -r issue_service/requirements.txt
mkdir -p build
export WH_ORIGIN=http://127.0.0.1:4173
export WH_DATABASE="$PWD/build/inbox.sqlite3"
.venv/bin/python -m issue_service.server
```

http://127.0.0.1:4173/reports にアクセスします。認証設定がない場合は報告を閲覧できません。動画とサムネイルは Git の管理外です。サイト配布用 ZIP の `website/assets/` から MP4 6 本と `01.webp` ～ `05.webp` を同じ場所に配置します。

## 管理者ログインと報告一覧

- [GitHub OAuth App](https://github.com/settings/developers) にサイトの URL と、末尾に `/auth/callback` を付けたコールバック URL を登録します。ローカルと本番で登録を分けます。認証用に公開プロフィールだけを取得します。
- サーバー起動前に `WH_CLIENT_ID` と `WH_CLIENT_SECRET` をサーバー専用の環境変数として渡してください。秘密情報はサイト、アプリ、リポジトリには入れません。ブラウザーのセッションは最大 24 時間、アプリのセッションは最大 30 日です。GitHub のトークンは永続化しません。
- トップページの背景にある一番左の鳥を押すと、ログイン画面が開きます。管理者は認証後に `/reports` に移動します。アプリで作成した ZIP や GitHub Issues はここには届きません。旧連携版からの報告と解決通知には引き続き対応しています。
- 報告は一般公開しません。報告とアカウント ID、投稿日時、解決日時、既読日時を SQLite に保存します。一覧の閲覧と解決操作は GitHub の数値 ID 234357904（@AtsukiMC）の Web セッションだけに許可します。GitHub Issues や手元の ZIP は取り込みません。
- 本番では `WH_ORIGIN` を公開 HTTPS オリジンに設定し、リバースプロキシから Host を保って 127.0.0.1 の `WH_PORT`（既定 4173）に転送してください。DB は公開ディレクトリの外に永続化し、バックアップと権限を管理します。OAuth コールバックのクエリや認証ヘッダーを記録せず、ログインへのアクセス制限や報告の削除依頼窓口も用意してください。
- 検証は `.venv/bin/python -m unittest issue_service.test_inbox` と、ビルド後に `sh tools/isolated.sh tests/inbox_ui.py` で行います。いずれも実際の GitHub アカウントや公開データにはアクセスしません。

## 配置と保守

- 公開用には `index.html`、`reports.html`、`style.css`、`main.js`、`issues.js`、`preferences.js`、`assets/` を同じ階層に配置します。MP4 の範囲リクエストに対応した配信環境を推奨します。
- 新版リリース時には `index.html` のバージョン表示と 4 種類のダウンロード先を GitHub Releases の添付ファイルと照合し、対応環境も更新してください。
- 動画を差し替えるときは、プレビュー画像も確認します。「紹介動画を見る」を押すと、新しいタブで [YouTube の紹介動画](https://youtu.be/ls6Oj9rqg7U) が開きます。操作例の5本は音声トラックのない MP4 を使い、操作バーを表示せず自動で繰り返し再生します。メインビジュアルはサイト用に生成した帆船のイラストです。

## 表示設定

ヘッダーの地球アイコンで日本語と英語を、太陽または月のアイコンでライトとダークを切り替えます。初回はブラウザの優先言語のうち最初に対応する言語（該当なしなら英語）と、端末の配色設定を使います。手動の選択はブラウザ内だけに保存します。動画内の日本語は切り替わりません。

日本語の本文に対応する英訳は `index.html` の `data-en`、操作ラベルの英訳は `data-label` に記載します。

## 検索エンジン向けの設定

`/robots.txt` と `/sitemap.xml` は報告サーバーが返します。サイトマップにはトップページだけを掲載します。ログイン画面と管理画面には noindex を指定し、存在しないページにはホームへのリンクを表示して HTTP 404 を返します。

IndexNow の所有権確認には、配信先の `website/indexnow/` に32桁の小文字の16進数をファイル名と本文に使った確認ファイル（拡張子 .txt）を配置します。確認ファイルはサイトごとに管理し、リポジトリには含めません。

Google と Bing の所有権確認ファイルは配信先の `website/verification/` に保存します。サイトを更新するときはこのフォルダと `website/indexnow/` を引き継いでください。
