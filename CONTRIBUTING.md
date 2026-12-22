# WinHarbor の開発に参加する

実装の前に、どの画面やコマンドで、誰が何をできるようになるかを決めてください。たとえば「インストール後に本体を一覧へ追加できる」という変更なら、候補が一つ、複数、ゼロの場合と、何も選ばず閉じた場合を確かめます。

## 手元で動かす

x86_64 Linux の一般ユーザーで作業します。Python 3.11 以上、C コンパイラー、glibc と X11 の開発ファイル（Ubuntu の `libx11-dev`）、Make を使います。GUI や Wine を試すときは[動作条件](docs/GUIDE.md)も確認してください。

```sh
make build
./dist/winharbor --version
make check
```

`make check` は Ruff と ShellCheck、ビルド、単体テストを実行します。テストには `desktop-file-utils`、`xdg-utils`、PyGObject と GIO も必要です。実アプリやデスクトップでの検証は[テスト手順](docs/TESTING.md)に分けています。テスト用の HOME、D-Bus、画面を用意するスクリプトを使い、普段の環境の設定や関連付けを試験のために変更しないでください。

## 変更の考え方

- 通常の操作は「ファイルを開く」から完了できるようにします。ダウンロードの容量、実行の確認、既定アプリへの影響は、操作を決める前に見せてください。
- GTK の処理とデータの処理を分けます。CLI と GUI から共通の操作を呼び、長い処理の結果はメインループで表示します。[設計とモジュールの役割](docs/ARCHITECTURE.md)を参照してください。
- 外部プロセスは引数配列で開始します。関連付け、ログイン情報、署名検証、環境の排他制御に関わる変更には失敗時のテストも追加してください。利用者の既存データを使って試さないでください。
- 個別停止は `make test-stop` と `make test-stop-ui` で、同じ EXE を複数起動しても別の起動を閉じないことを確認します。ファイルの受け渡しは `make test-folders`、Windows 版 Notepad++ の上書き保存は `make test-editor`、日本語の変換と確定は `make test-ime` で検査します。
- フォントの変更時は `make test-fonts` と `make test-directwrite` で 2 種類の描画方式を確認します。追加画面では `make test-font-ui` を使い、キャンセルと追加後の設定を検査します。
- ゲームの判定は `make test-game-ui`、実際のゲームは `make test-games`、`make test-games-local`、`make test-heroic`、`make test-heroic-proton` を使います。目録に載っただけのタイトルを動作確認済みにしないでください。
- ブラウザー連携を変更した場合は、`make test-links` と `make test-portal` で、起動前・起動中・終了後の宛先を確認します。テスト用リンクと専用プロファイルを使ってください。実際のログイン URL や認証コードをテストや報告に含めないでください。
- 自動表示、ファイルの受け渡し、検索範囲の変更は `make test-library` と `make test-folders` で確認します。実行対象は必ず検査済みの EXE に限定し、ショートカットに埋め込まれたコマンドや引数を実行しないでください。
- Windows 版 LINE の変更は [`make test-line`、`make test-line-desktop`、`make test-line-client`](docs/TESTING.md#windows-版-line) で確認します。新しい配布物を扱うときは、発行元と署名、タイムスタンプ、サイズ、SHA-256、対象 CPU を確認してください。画面の遷移とボタンの位置を確認してからテスト専用のハッシュを更新します。自動操作は使用許諾画面で止めます。
- Windows 版 Discord の変更は `make test-discord` で実際のセットアップと更新画面まで確認します。ハッシュを加える際は、発行元の署名、実際に使われるモジュールとパスを確認し、署名の失敗、破損、既存データとの衝突も検査します。ログイン画面の検証はオンラインの別試験です。[検証手順](docs/TESTING.md#windows-版-discord)
- 通知領域からの終了は Ubuntu で `make test-tray-gnome`、Openbox と stalonetray で `make test-tray` と `make test-tray-repeat` を別々に実行します。各試験は通知領域の種類と、終了後の関連付けを区別します。
- 新しいモジュールや配布ファイルは `tools/build.py` の収録リストと配布テストの両方で確認します。アプリ本体、ゲーム、実行環境、認証情報を含むログをリポジトリや配布物に加えないでください。

## 変更を共有する前に

再現方法、解決したい問題、変更した動作、実行した検査と未確認の項目を整理してください。画面の変更にはテスト用データで撮った画像が役立ちます。認証や安全性に関わる問題は[安全な報告方法](SECURITY.md)を参照してください。

## 非公開版の配布

管理者の開発用コピーでは、`release/X.Y.Z` ブランチで `winharbor/__init__.py` の VERSION を同じ新しい番号に変更したコミットが配布の合図です。コミット本文をリリースノートに使うため、利用者向けに書いてください。通常の保存や他のブランチのコミットでは配布しません。

ローカルの post-commit フックが `bash tools/release.sh --hook` を呼びます。フックは他のクローンには導入されません。コミットの内容だけを一時ディレクトリに展開して検証し、非公開の AtsukiMC/WinHarbor に作業ブランチを送信して PR を作ります。配布物のハッシュを GitHub 上の下書きと照合してから Release を確定します。main へのマージは手動です。

フックが失敗してもコミットは残ります。結果は Git の出力と GitHub の両方で確認してください。送信前に失敗した場合は原因を解消し、同じブランチで `bash tools/release.sh` を実行できます。作成済みの下書きやタグがある場合は先に内容を確認してください。既存の Release は上書きしません。
