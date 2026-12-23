# Build and test WinHarbor

[Current CI results](https://github.com/AtsukiMC/WinHarbor/actions/workflows/ci.yml) · [Release verification](RELEASING.md) · [過去の環境別・アプリ別の検証記録](TESTING-HISTORY.md)

Use the run for the exact commit under review. The **Checks** job covers lint, unit tests, a packaged build, the report service, the website in Chrome, selected GTK dialogs and DEB/RPM. **Wine** builds small Windows programs and MSI files and runs them under Wine. Passing these jobs does not imply compatibility with any particular commercial application.

## ビルドと通常のテスト

一般ユーザーでソースのルートから実行します。x86_64 Linux、Python 3.11 以降、GNU Make、C コンパイラー、glibc、X11 開発ファイル、gettext が必要です。GUI は PyGObject、GTK 4.10 以降、libadwaita 1.4 以降を使います。テストには Ruff、ShellCheck、desktop-file-utils、xdg-utils、GIO も必要です。Ubuntu 用の依存関係は CI の `.github/workflows/ci.yml` を参照してください。

```sh
make build
dist/winharbor --version
make check
```

`tools/build.py` は配布対象とソースの Python モジュールを照合し、英語カタログを検査してから実行ファイルに同梱します。ソースから英語表示を試す場合は `po/README.md` を参照してください。

## 実 Wine のテスト

Wine、32 ビット環境、MinGW-w64 の x86 と x86-64 コンパイラー、wixl、Xvfb、D-Bus、xauth を用意します。テストは一時 HOME と専用のディスプレイを使用します。これはセキュリティサンドボックスではありません。

| コマンド | 確認範囲 |
| --- | --- |
| `make test-wine` | EXE、MSI、親子プロセス、複数環境、ファイル引数 |
| `make test-first-run` | 初回起動、メニュー追加、解除のキャンセル |
| `make test-ui` | GTK の操作とアプリ登録、実行履歴、設定 |
| `make test-chooser-ui` | 文書用の候補と実行ファイルの起動確認 |
| `make test-report-ui test-presentation` | 問題報告と表示の検査 |
| `sh tools/isolated.sh tests/update_ui.py` | テスト用更新レスポンスによるバージョン確認、更新先、ログ管理 |

## Linux 向けパッケージの作成

`make deb` には dpkg-deb、`make rpm` には rpmbuild と cpio、`make arch` には makepkg と pacman、fakeroot、bsdtar、zstd が必要です。成果物は `dist/` に出力されます。配布時の検証条件は[リリース手順](RELEASING.md)を参照してください。

## Web と報告サーバー

仮想環境に `issue_service/requirements.txt` を導入して `python -m unittest discover -s issue_service -t . -v` を実行します。GitHub 認証にはテスト用の応答を使います。Chrome の操作テストには `website/README.md` の手順を使い、本番の認証情報や報告データを読み込まないでください。
