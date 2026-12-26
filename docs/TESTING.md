# Build and test WinHarbor

[Current CI results](https://github.com/AtsukiMC/WinHarbor/actions/workflows/ci.yml) · [Release verification](RELEASING.md) · [過去の環境別・アプリ別の検証記録](TESTING-HISTORY.md)

Use the run for the exact commit under review. The **Checks** job covers lint, unit tests, a packaged build, the report service, the website in Chrome, selected GTK dialogs and DEB/RPM. **Wine** builds small Windows programs and MSI files and runs them under Wine. Passing these jobs does not imply compatibility with any particular commercial application.

## ビルドと通常のテスト

一般ユーザーでソースのルートから実行します。x86_64 Linux、Python 3.11 以降、GNU Make、C コンパイラー、glibc、X11 と X Damage の開発ファイル、gettext が必要です。GUI は PyGObject、GTK 4.10 以降、libadwaita 1.4 以降を使います。テストには Ruff、ShellCheck、desktop-file-utils、xdg-utils、GIO も必要です。Ubuntu 用の依存関係は CI の `.github/workflows/ci.yml` を参照してください。

```sh
make build
dist/winharbor --version
make check
```

`tools/build.py` は配布対象とソースの Python モジュールを照合し、英語カタログを検査してから実行ファイルに同梱します。ソースから英語表示を試す場合は `po/README.md` を参照してください。

## 動画と音声の書き出し

x86_64 版のビルドには MinGW-w64 の `x86_64-w64-mingw32-gcc-posix`（Ubuntu の `gcc-mingw-w64-x86-64-posix`）も必要です。`tools/build_media.py` は初回に [Debian の配布元](https://deb.debian.org/debian/pool/main/v/vo-aacenc/) から `vo-aacenc_0.1.3.orig.tar.gz` を取得し、`$XDG_CACHE_HOME/winharbor-build/`（既定は `~/.cache/winharbor-build/`）に保存します。オフラインでビルドする場合は、事前に同じファイルをこの場所に置いてください。ビルドのたびにサイズと SHA-256 を照合し、不一致なら展開せずに停止します。

`make check` は実行ファイル内の `wh-aac.dll` と `wh-h264.dll` を検査します。AAC エンコーダーの著作権表示と Apache License 2.0 の全文は、実行ファイル内の `winharbor/assets/vo-aacenc-NOTICE.txt` に収録しています。次のコマンドで読めます。

```sh
python3 -c 'import zipfile; print(zipfile.ZipFile("dist/winharbor").read("winharbor/assets/vo-aacenc-NOTICE.txt").decode())'
```

インストール後は、DEB 版では `/usr/share/doc/winharbor/copyright`、RPM 版と Arch Linux 版では `/usr/share/licenses/winharbor/vo-aacenc-NOTICE.txt` でも読めます。

実際のエンコードを試すには、WinHarbor で導入した WineHQ 11.0、FFmpeg（ffprobe を含む）、Xvfb、D-Bus、GStreamer の `/usr/bin/gst-inspect-1.0` と `h264parse` を用意します。映像のエンコードには `openh264enc` または `nvcudah264enc` が必要です。`make build` の後、次のコマンドの末尾を Wine 11.0 の実行ファイルの絶対パスに置き換えてください。テスト用の Windows プログラムで音声と映像を別々に書き出す試験です。市販の編集アプリからの書き出しは別途確認してください。

```sh
sh tools/isolated.sh tests/media_flow.py /absolute/path/to/bin/wine
```

## ファイルセット

`make check` は模擬ランタイムでファイルと起動先の対応、保存後のファイル更新、参照切れ、実行ファイルの変更、同時編集を検査します。`make build` の後に `sh tools/isolated.sh tests/file_sets_ui.py` を実行すると、一時環境で作成、編集、起動依頼、削除を確認できます。ファイル選択と起動依頼はテスト用に置き換えます。

実際のアプリで確認するには、別のテスト環境で PDF、画像、テキストのサンプルを用意し、それぞれに対応する Windows アプリを登録します。セットを保存して WinHarbor を開き直し、**まとめて開く** を押します。各ウィンドウで正しいファイルが開いたこと、セットを削除しても元のファイルとアプリが残ることを確認してください。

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
