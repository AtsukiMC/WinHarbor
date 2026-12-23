# 過去の検証記録

以下は 3.1 系までの開発メモです。手順、ファイル名、対応状況は検証当時のものです。[現在の検証手順](TESTING.md)を先に確認してください。

[通常のテスト](#ビルドと通常のテスト) · [Wine を使ったテスト](#実-wine-のテスト) · [オフラインでのテスト](#通信を遮断した検証) · [2.11.5 の検証結果](#2115-の検証範囲)

過去の検証結果はバージョンごとに記載しています。以下の開発用コマンドにはソース一式が必要です。配布アーカイブに検証用の EXE、MSI、外部アプリ、Wine、テストスクリプトは含めていません。

## Linux 別の動作確認

開発版のテストでは、x86_64 の Ubuntu 24.04 上で各ディストリビューションのユーザー空間を分け、Xvfb で画面を表示しました。カーネルは共通です。各 OS をインストールした PC や、実際の GPU を使ったゲームの検証は含みません。

| 環境 | 確認したこと |
| --- | --- |
| Ubuntu 24.04 | ビルド、単体テスト、GTK の起動確認画面とファイル選択 |
| Debian 13、Fedora 44、Arch Linux | 管理画面の表示、メニュー登録、Kron4ek 版 Wine 11.0 を使った EXE・MSI の実行 |
| Arch Linux | pacman でのパッケージのインストール、Wine のオンライン取得と 32 bit EXE の起動 |

`tests/linux_wine.py` はローカルの配布ファイルを検証して一時ホームに Wine を導入します。64 bit の親から 32 bit の子、さらに cmd.exe を経由して孫を起動し、同じレジストリの値が読めるか確認します。MSI はインストールされたファイルの内容と起動結果の両方を調べます。再実行するには、`dist/winharbor --json component list` に表示された Wine の配布物を同じフォルダーに保存して `make test-linux-wine WINE_PACKAGES=/path/to/downloads` を実行してください。事前に取得が必要なファイルは実行環境により異なります。

## Linux 向けパッケージの作成

ソースのルートで下記のうち必要なコマンドを実行します。出力先は `dist/` です。[共通のビルド要件](#ビルドと通常のテスト)に加え、各形式の作成には `desktop-file-validate` と以下のツールが必要です。

| コマンド | 配布形式 | 追加のツール |
| --- | --- | --- |
| `make build` | Linux 共通の実行ファイルと tar.gz | なし |
| `make deb` | Debian、Ubuntu | dpkg-deb |
| `make rpm` | Fedora | rpmbuild、rpm2cpio、cpio |
| `make arch` | Arch Linux | makepkg、fakeroot、pacman、bsdtar、GNU tar、zstd |

RPM と Arch Linux のパッケージは、ビルド後に中の実行ファイルを元のファイルと比較します。ELF 末尾の ZIP データが失われていればビルドは失敗します。別の Linux で Arch 版を作る場合、makepkg はビルド元の OS に Arch の依存パッケージを要求しません。インストール先で pacman が依存関係を確認します。

## 2.11.5 の検証範囲

- `tests/test_updates.py` は公開版の応答を模擬し、GitHub CLI がない状態で検証からユーザー単位のインストールまで確認します。接続失敗や想定外の転送先、取得内容の不一致も検査します。
- `tests/test_reports.py` はログの切り詰め位置にまたがる認証情報、添付の合計サイズ、保存終了時のエラーを扱います。自動処理だけで個人情報をすべて取り除ける保証はありません。
- ZIP の名前の判定、ダウンロード先が英語や日本語以外の場合のゲーム用フォルダー、監視中断後の診断、インストール記録の破損を単体テストで確認します。

## 2.11.4 の検証範囲

`tests/test_install.py` で拡張機能の導入と削除、対応する拡張子の変更、既定の設定の保持を確認します。画面の確認には Nautilus 46 と python3-nautilus 4 が必要です。同じフォルダーを開いたまま、テキストの既定をアイコンの異なる登録済みアプリ2つに順に変更し、最後に Linux アプリに戻します。マークが切り替わり、最後に消えることと、別の種類のファイルに影響しないことを確認してください。

## 2.11.3 の検証範囲

`tests/test_chooser.py` で、空のファイルの推奨候補に「Windows アプリで開く」が含まれ、既定のアプリと設定ファイルが変わらないことを確認します。登録済みのテキストエディタも推奨候補に表示され、許可していない拡張子のファイルは空でも開けないことを確認します。

## 2.11.2 の検証範囲

サクラエディタ 2.4.3 では、標準エラー出力を引き継ぐと保存確認がログに出てしまうため、Wine の `start.exe /wait` 経由で起動します。`make test-sakura` では保存済みのテスト文書を再編集し、閉じるときに確認画面が開くこと、キャンセルで編集を続けられること、「いいえ」で保存済みの内容を変えずに閉じられることを確認します。

## 2.11.1 の検証範囲

`make test-presentation` は Xvfb 上で、アイコンを設定し直した後も Discord の枠が残り、Resolve の大きな通常ウィンドウだけ追加の枠が消えることを確認します。実際の Discord では、最大化の前後に閉じるボタンが表示されるかを別途確認してください。

## 2.11.0 の検証範囲

- `make test-report-ui` はインストールした GTK 画面で、管理画面の識別名とアイコン、説明の入力、ログのマスク、画像の追加・削除、保存後の ZIP を確認します。画像選択と実行ログにはテストデータを使います。外部への投稿は行いません。
- `make test-presentation` は Xvfb 上の模擬ウィンドウで Discord・Resolve の枠の再設定と対象外の画面を確認します。実際の Ubuntu のドックやアプリ内の操作ボタンは別途確認が必要です。
- サクラエディタのテストでは、文書を開いたウィンドウの `_NET_WM_ICON` も確認します。

## ビルドと通常のテスト

一般ユーザーでプロジェクトのルートから実行します。ビルドには GNU Make、C コンパイラー（既定は `cc`）、glibc と X11 の開発ファイル（Ubuntu の `libc6-dev`、`libx11-dev`）、Python 3.11 以上の標準ライブラリを使います。`/usr/bin/python3` が PyGObject にアクセスできることを確認してください。

```sh
make build
(cd dist && sha256sum -c SHA256SUMS)
make test
make check
```

`tools/build.py` は `tools/launcher.c` と `tools/windows.c` を PIE でコンパイルし、Python ファイルを構文検査してアセットと一緒に ELF の末尾に ZIP として格納します。ELF の識別子、ZIP の CRC とメンバー集合を照合します。配布アーカイブには本体、文書、機械可読マニフェスト、チェックサムを格納します。同じソースとビルド環境では、時刻やファイルの所有者が変わっても同じ内容になるように固定しています。

`make check` は Ruff と ShellCheck による静的検査（`make lint`）と `make test` を実行します。Ruff と ShellCheck は `RUFF`、`SHELLCHECK` で指定できます。

`make test` は `unittest` の検証です。デスクトップ連携のテストでは `desktop-file-utils`、`xdg-utils`、PyGObject、GIO と一時 HOME を使います。Wine を模したテストプログラムを使い、引数、環境変数、ファイル形式、初期化の失敗と再試行、複数プロセスの競合、権限、登録、削除、ログ上限、インストーラーの保護などを確認します。実 Wine の互換性は別のテストで確認します。

## 実 Wine のテスト

検証用 EXE は MinGW-w64 の x86 / x64 C コンパイラー、MSI は `wixl` から作成します。Ubuntu では `gcc-mingw-w64-i686-posix`、`gcc-mingw-w64-x86-64-posix`、`wixl` が候補です。`tools/build-fixtures.sh` は両版を `-Wall -Wextra -Werror` 付きでコンパイルします。配布済みの外部 EXE を標準テストで実行することはありません。

仮想画面には Xvfb と xauth、一般テストには D-Bus の `dbus-run-session` が必要です。Ubuntu の 64 bit / 32 bit Wine、十分なディスク容量とメモリを用意してください。実行用の一時 HOME と Prefix は成功時に破棄します。失敗時は `Test home` に表示された専用フォルダーを調査できます。実行中の Wine や監視プロセスが残っていないか確認してから扱ってください。

```sh
make test-wine
make test-ui
make test-everyday
make test-background
make test-actions
make test-portable
make test-downloads
make test-login-ui
make test-login-window
make test-library
make test-folders
make test-stop-ui
make test-window-ui
make test-game-ui
make test-desktop
make test-first-run
make test-kde
make test-package
make test-upgrade PREVIOUS=/path/to/2.1.0/dist/winharbor
make test-upgrade PREVIOUS=/path/to/2.2.0/dist/winharbor
make test-upgrade PREVIOUS=/path/to/2.3.0/dist/winharbor
make test-upgrade-links PREVIOUS=/path/to/2.3.0/dist/winharbor
make test-upgrade PREVIOUS=/path/to/2.4.1/dist/winharbor
make test-upgrade-links PREVIOUS=/path/to/2.4.1/dist/winharbor
make test-upgrade PREVIOUS=/path/to/2.4.2/dist/winharbor
make test-upgrade-links PREVIOUS=/path/to/2.4.2/dist/winharbor
make test-upgrade PREVIOUS=/path/to/2.5.0/dist/winharbor
make test-upgrade-links PREVIOUS=/path/to/2.5.0/dist/winharbor
make test-upgrade PREVIOUS=/path/to/2.6.0/dist/winharbor
make test-upgrade-links PREVIOUS=/path/to/2.6.0/dist/winharbor
make test-upgrade PREVIOUS=/path/to/2.7.0/dist/winharbor
make test-upgrade-links PREVIOUS=/path/to/2.7.0/dist/winharbor
make test-upgrade PREVIOUS=/path/to/2.8.0/dist/winharbor
make test-upgrade-links PREVIOUS=/path/to/2.8.0/dist/winharbor
make test-upgrade PREVIOUS=/path/to/2.9.3/dist/winharbor
make test-upgrade-links PREVIOUS=/path/to/2.9.3/dist/winharbor
make test-upgrade PREVIOUS=/path/to/2.11.4/dist/winharbor
make test-upgrade-links PREVIOUS=/path/to/2.11.4/dist/winharbor
```

- `test-wine` は Xvfb、独立した D-Bus セッション、一時的な HOME と XDG 保存先で動きます。ファイルシステムやネットワーク全体を隔離するものではありません。
- `test-upgrade` には以前の 2.1.0、2.2.0、2.3.0、2.4.0、2.4.1、2.4.2、2.5.0、2.6.0、2.7.0、2.8.0、2.9.3 または 2.11.4 の x86_64 版が必要です。指定バイナリの SHA-256 を照合し、一時 HOME で実行中の Windows アプリを残したまま更新します。アプリと環境、ショートカット、既定値、旧版の常時受け取り、親の正常終了と更新後の再起動を照合します。
- `test-upgrade-links` では 2.2.0、2.3.0、2.4.0、2.4.1、2.4.2、2.5.0、2.6.0、2.7.0、2.8.0、2.9.3 または 2.11.4 に自動切り替えを設定し、Windows アプリ 2 本を同時に起動します。ブラウザーとの連携が有効な間は更新を拒否し、プログラム、登録記録、既定設定、メニュー登録が変わらないことをバイト単位で確認します。テスト用のログインリンクを受け取ったアプリが閉じ、元の設定に戻った後、もう一方が動いている状態で更新し、次回の許可が残ることも調べます。
- `test-background` では複数の作業を同時に始め、ダイアログを閉じた後の起動抑止、成功・失敗の通知、スレッドを作れない場合と循環参照の回収を確認します。
- `test-actions` は [GIO の DesktopAppInfo](https://docs.gtk.org/gio-unix/method.DesktopAppInfo.launch_action.html) からメニューの 4 操作を呼び出します。ウィンドウ ID で管理画面の再利用を確認し、独立した EXE 2 本の確認画面が別プロセスで動き、キャンセルしても何も登録されないことを検査します。デスクトップシェルがメニューをどう表示するかは対象外です。
- `test-portable` では、複数の EXE がある ZIP、検索、キャンセル、追加のみ、元の ZIP の移動とメニューの反映を確認します。さらに拡張子の異なるファイル 3 件を `gio launch`、複数選択、行へのドロップから 1 つのプロセスに渡し、順序と Windows 側の引数、既定アプリの維持を照合します。
- `test-ui` はインストールした本体の GTK コンポーネントを使い、ファイル選択、登録、検索、設定、エラー、実行、停止、依存ソフトの導入、環境の削除と復元、独立した CLI との情報共有を確認します。
- `test-library` は `wixl` でスタートメニューのリンクを作る MSI を組み立て、実 Wine の標準以外の場所に導入します。自動表示、390 px 幅の画面、非表示と再発見、起動、フォルダーの自動選択、Linux 文書の変更検出、登録解除、別の場所への再インストールと直後の起動を確かめます。文書はテスト用 Windows アプリが記録した UTF-16 の引数列と突き合わせます。`paths.msi` はスタートメニューを作らず App Paths だけに登録します。拡張子を省略した登録と通常の登録を検出し、実際にクリックしたアプリの起動先を確認します。
- `test-folders` は `xprop` で実際のメモ帳の `WM_CLASS` と GIO が読み込んだメニュー項目の `StartupWMClass` が一致するかも確認します。さらに、H ドライブの作成、行へのドロップ、Windows パスでの場所の表示、メモ帳での保存、文書を開く候補の追加と解除を調べます。GIO から登録したエディターを再び開き、同じ Linux ファイルのバイト列と元の既定を照合します。フォルダーを開く際には Nautilus を使います。作業フォルダーを個別に割り当ててメモ帳から同じ原本に保存し、解除後もファイルが残ることを調べます。表示設定の変更と復元、ファイルを含む実際の Windows 引数も照合します。
- `test-stop-ui` は、ウィンドウマネージャーのない環境で「もう一度開く」の確認をキャンセルし、二重起動がないことを確かめます。閉じる要求に応じないアプリで通常終了、強制停止の確認、キャンセル、実行一覧からの強制停止を順番に操作し、別のアプリが残ることを検査します。
- `test-window-ui` には `openbox`、`xdotool`、`xprop`（Ubuntu の `x11-utils`） が必要です。実行中の行を選んで既存のウィンドウを手前に戻し、最小化した別のウィンドウを「表示」で戻します。個別停止の確認も同じ画面で行います。
- `test-game-ui` は模擬の Heroic 目録と検証用 EXE で、検索、登録前の確認、他のゲームを開かないことを調べます。実クライアントとの接続は `test-heroic` と `test-heroic-proton` で別に検査します。
- `test-login-window` は Openbox 上でテスト用の Windows 受信アプリを最小化します。ログイン用のテストリンクを受け取った後に、同じウィンドウ ID がアクティブに戻り、ジョブが増えていないことを調べます。
- `test-login-ui` では、テスト用 Windows アプリが登録した独自のリンクを使います。CLI からの起動中に GUI の「ログイン設定」を開き、`gio open` からテスト用リンクを渡します。Windows の名前付きイベントの通知、履歴の保持、リンク受信後とアプリ終了後の画面の自動更新を確認します。
- `test-first-run` は展開先のバイナリの種類を照合し、Nautilus でダブルクリックして起動します。GUI によるメニュー登録、確認画面のキャンセル、設定の維持、アンインストールまで調べます。`test-ui` はドラッグ操作、Ctrl+O と Ctrl+F、セットアップ後の候補の追加も確認します。テスト用の独立した GTK プロセスと `xdotool` を使います。
- `test-package` は配布アーカイブを展開し、メンバー、チェックサム、マニフェストを検査します。日本語・空白・記号・`%f` を含む一時 HOME に導入し、`gio launch` から未登録の EXE と MSI を直接開く処理、個別ショートカット、アンインストール後のデータ保持を確かめます。GNU tar、sha256sum、GIO と desktop-file-utils を使います。
- `test-desktop` と `test-kde` は実際の Nautilus / Dolphin で EXE、MSI、ZIP を右クリックし「別のアプリケーションで開く」を操作します。ファイルマネージャーの版、テーマ、ロケール、ウィンドウの配置に依存します。意図しないアプリを選ばないように、テスト用の既定アプリと限られた候補を用意し、開いたファイル、WinHarbor の履歴、Windows 側の結果を照合します。
- GUI とデスクトップには `python3-pil`、`xdotool`、`x11-utils`、`gir1.2-atspi-2.0` とアクセシビリティバスを使います。Nautilus と Dolphin はそれぞれのテストで必要です。Dolphin 23.08.5 は `kbuildsycoca5` と Qt 5 の Fusion スタイルで検証しました。Ubuntu の依存パッケージを作業用フォルダーに展開した場合だけ、そのルートを `KDE_STAGE` に指定できます。
- `tests/fixtures/probe.c` の 64 bit 親は、HKCU と C ドライブに印を残し、`CreateProcessW` で 32 bit の子を起動して終了します。子は親の終了後に外部からの合図を待ち、`cmd.exe` を経て孫を起動します。子と孫は同じレジストリ値とファイルを読み取って結果を書き、別環境からは見えないことを確認します。ランタイムの版は Windows プロセス内の `ntdll.dll` にある Wine 固有の `wine_get_version` でも照合します。

- 同じ実 Wine のテストで、Windows の検証用アプリが HKCU に独自の URL Protocol を登録します。`gio open` から呼び出した EXE が引数中の記号と URI 全体を照合し、待機中の親が作った名前付きイベントを開いて合図します。親が合図を受け取り、既定設定が元に戻り、テスト値が履歴とログにないことを検査します。

## 通信を遮断した検証

`tools/offline.sh` は Ubuntu 向けの追加テストです。`bubblewrap` がユーザー名前空間などを作成できる環境が必要です。テスト専用の HOME と仮想画面を使い、システムファイル・検証対象・入力を読み取り専用で渡します。画面記録を保存するテストには専用の出力先を、ゲームテストには GPU デバイスも渡します。ネットワークを分け、ホストのホームをマウントしません。通常の製品起動で使う機能ではありません。

```sh
make test-offline
make test-offline WINE_ROOT=/opt/wine-stable
make test-mixed WINE_ROOT=/opt/wine-stable
```

`WINE_ROOT` は `bin/wine` と `bin/wineserver` に加え、その版のライブラリや Windows モジュールが揃ったディレクトリです。`test-mixed` ではシステム版と指定版を同時に使います。`make test-wine` でも `WINHARBOR_TEST_WINE` に別の `wine` 実行ファイルの絶対パスを指定できます。

### 個別の停止と日本語表示

```sh
make test-stop WINE_ROOT=/opt/wine-stable
make test-fonts WINE_ROOT=/opt/wine-stable
make test-fonts WINE_ROOT=/opt/wine-stable FONTS_DIR=/path/to/verified-debs
make test-directwrite WINE_ROOT=/opt/wine-stable
make test-directwrite WINE_ROOT=/opt/wine-stable FONTS_DIR=/path/to/verified-debs
make test-font-ui WINE_ROOT=/opt/wine-stable FONTS_DIR=/path/to/verified-debs
```

`test-stop` では同じ 64 bit EXE を二重に起動し、別の 32 bit アプリも同じ環境で開きます。一つのウィンドウだけが終了メッセージを受け取ること、古い実行 ID や PID を拒否すること、強制停止と通常終了の違いを検査します。

`test-fonts` は Win32 の GDI で 16 種類の書体名を指定し、文字列と数値を描画します。各行の文字幅、高さ、描画結果、主要な日本語書体の欠字数、DPI、RGB とグレースケールの画素、元の設定への復元を検査します。`FONTS_DIR` を渡す場合は `winharbor/components.py` に記録した IPA ゴシック・明朝の deb 2 本が必要です。システムの日本語フォントを見せない環境で、検証したフォントを WinHarbor 側に追加して比較します。

`test-directwrite` は [DirectWrite の描画](https://learn.microsoft.com/en-us/windows/win32/directwrite/render-to-a-gdi-surface)を 32 / 64 bit の検証用 EXE で試します。12 種類の書体名を指定し、各行 36 文字について描画時のグリフ番号と実際の画素を検査します。別の書体に置き換わっても描けていれば合格とし、指定した書体そのものが導入されていることまでは保証しません。

`test-directwrite` と `test-font-ui` の `FONTS_DIR` には [Ubuntu の fonts-noto-cjk パッケージ](https://archive.ubuntu.com/ubuntu/pool/main/f/fonts-noto-cjk/fonts-noto-cjk_20230817+repack1-3_all.deb)を元のファイル名のまま置きます。Windows 環境を作った後で、外部通信を遮断したまま手元のパッケージから Noto CJK を追加します。配布物と展開したフォントのハッシュを照合します。`test-font-ui` では、キャンセル時に取得処理を始めないこと、追加後に未保存の倍率が保たれること、保存・再表示後も設定が残り、再取得を勧めないことを検査します。`test-directwrite` は `FONTS_DIR` を省略すると Linux に導入済みのフォントを使います。

### 文書の右クリックから Windows アプリを選ぶ

`make test-chooser-ui` は自作の Windows 用引数記録プログラムと GTK、GIO を使います。アプリ名の候補に依存しない手動指定、ドロップ、キャンセル、選び直し、アプリや文書の差し替え、複数指定、独自形式、フォルダーを確認します。`tests/chooser_types.py` は 99 拡張子に対する Linux 側の判定と候補表示を照合します。アプリが 99 種類の内容を読み書きできるという意味ではありません。

実際の製品を使うテストでは、[Notepad4 v26.12r6496](https://github.com/zufuliu/notepad4/releases/tag/v26.12r6496) と [JPEGView 1.3.46](https://github.com/sylikc/jpegview/releases/tag/v1.3.46) の次の配布物を用意します。テストが自動でダウンロードしたり、利用中のアカウントのアプリ一覧に追加したりすることはありません。

| ファイル | SHA-256 |
| --- | --- |
| `Notepad4_ja_Win32_v26.12r6496.zip` | `a6e19339e39ab17351d7d00d8acec1f73b0153c443725df33cbc3046b5197a4c` |
| `Notepad4_ja_x64_v26.12r6496.zip` | `261ce3b287b70cbe2cf82541f644ecca02ddd671aab5e9cd9af2595152a692eb` |
| `JPEGView_1.3.46.zip` | `ba71d5983b6c9e2dc55abbec0da53be54e67cf3251d6e9d2d8be82fe7d85bbe5` |

```sh
export CHOOSER_DIR=/path/to/verified-files
make test-choose          # Nautilus で文書 → x64 の EXE → 編集と保存
make test-choose-x86      # 32 bit の EXE
make test-choose-kde      # Dolphin 23.08 / KF5
make test-choose-image    # PNG → JPEGView。ウィンドウ名と画像内の色を検査
make test-choose-zip      # 複数の EXE を含む ZIP。元の ZIP を外した後も起動
make test-choose-msi      # 自作の menu.msi だけを使い、導入後の本体に文書を渡す
make test-choose-setup    # 文書を渡すと失敗する自作の Setup.exe で同じ流れを確認
make test-choose-once     # 既定の明示がない環境で「別のアプリ」から一度だけ開く
make test-choose-dual     # 1 本目の編集中に別の EXE を登録。両方で同じ種類のファイルを開く
make test-choose-manager  # 初回画面 → Windows 版 Notepad4 で編集 → 原本を照合
make test-choose-manager-image  # 初回画面 → Windows 版 JPEGView で表示 → 画面と原本を照合
```

ファイルマネージャーの操作は日本語ロケール、専用 Xvfb と一時 HOME で行います。通信を分離し、テスト対象の配布物だけを読み取り専用で渡します。Windows アプリ未登録の状態から始め、候補に追加するテストでは、次の文書をアプリ名で開くまでを確認します。`test-choose-once` では個別の候補が作られないことを確認します。`test-choose` と `test-choose-image` には、一時 HOME でだけ既定アプリを明示的に選び、`gio open` からの起動を確認する手順も含みます。ホストの既定アプリを変更する手順はありません。

### サクラエディタのダウンロードから右クリックでの編集まで

[公式の 2.4.3](https://github.com/sakura-editor/sakura/releases/tag/v2.4.3) から次の ZIP を同じディレクトリに取得します。テストは SHA-256 が一致した配布物だけを使います。WinHarbor の配布物には含めません。

- `sakura-tag-v2.4.3-build2916-fe1a4a281-Win32-Release-Exe.zip`
- `sakura-tag-v2.4.3-build2916-fe1a4a281-Win32-Release-Installer.zip`

```sh
make test-sakura SAKURA_DIR=/path/to/downloads WINE_ROOT=/opt/wine-stable
make test-sakura-library SAKURA_DIR=/path/to/downloads WINE_ROOT=/opt/wine-stable
make test-sakura-setup SAKURA_DIR=/path/to/downloads WINE_ROOT=/opt/wine-stable
make test-sakura-kde SAKURA_DIR=/path/to/downloads WINE_ROOT=/opt/wine-stable
```

日本語ロケール、Pillow、AT-SPI、xdotool、xwininfo と Xvfb を使います。最初の 3 つは Ubuntu 24.04 の Nautilus 46、最後は Dolphin 23.08 と KF5 が対象です。KDE のパッケージを一時展開した場合は、`usr/bin/dolphin` があるルートを `KDE_STAGE` に指定します。テーマや表示倍率が異なる場合は、テスト用のクリック位置と実際の画面を照合してください。`WINE_ROOT` を省略するとシステムの Wine で実行します。

- `test-sakura-library` は日本語版 Nautilus と `xmessage` を使います。WinHarbor をテキストの候補に登録せず、別のウィンドウを表示している間に本体入り ZIP を保存します。管理画面に戻り「追加のみ」でサクラエディタを登録して、アプリ本体が起動していないことを確認します。管理画面を閉じてから文書を右クリックします。最後にメニュー登録を解除し、エディター本体と既定の設定が残るか確かめます。
- `test-sakura` と `test-sakura-kde` は、アプリを一つも登録していない状態で `.txt` を右クリックし、テキストの候補に追加した WinHarbor を選びます。
- `test-sakura-setup` は GIO から最初の文書を渡し、インストール後に本体を選びます。

どの試験でもメニュー登録後にテスト用の ZIP を取り除き、別の `.txt` からエディターを直接選びます。ウィンドウのタイトルと保存後のバイト列を照合し、別の文書を編集中に Markdown も保存できるか調べます。ファイルマネージャーが明示的な選択を記憶する場合と、WinHarbor が候補を追加する操作を分けて検証します。

日本語入力とクリップボードは本体入り ZIP を使って個別に検査します。

```sh
make test-sakura-ime SAKURA_DIR=/path/to/downloads WINE_ROOT=/opt/wine-stable
make test-sakura-clipboard SAKURA_DIR=/path/to/downloads WINE_ROOT=/opt/wine-stable
```

- `test-sakura-ime` は試験専用の IBus で Mozc を有効にし、XIM 経由で `nihongo` を「日本語」に変換します。BOM 付き UTF-8 と CP932 でそれぞれ保存し、終了後に Linux 側のファイルをバイト単位で照合します。IBus、Mozc、Python の IBus バインディング、xprop が必要です。
- `test-sakura-clipboard` は専用の Xvfb で GTK 4 とサクラエディタの間の日本語の貼り付け、コピー、取り消し、再保存を確認します。個人用デスクトップのクリップボードは使用しません。

`make test-downloads` はローカルでコンパイルした引数記録用の EXE と MSI を使います。ファイル名を変えた ZIP・EXE の手動選択、ドロップ、自動検索の停止、選択中の文書の変更、登録の取り消し、インストール後の再検索と `SupportedTypes` を確かめます。サクラエディタ本体の検証には上記の個別試験が必要です。

### 複数アプリの候補と実際のファイル表示

下記の Notepad++ 64 bit 版、SumatraPDF、qView、VLC の ZIP を同じディレクトリに用意します。各配布物は個別試験と同じハッシュで検査します。Openbox と FFmpeg も必要です。

```sh
make test-catalog CATALOG_DIR=/path/to/downloads WINE_ROOT=/opt/wine-stable
```

GTK 画面から TXT、PDF、PNG、MP4 を選び、対応するダウンロード候補が各 1 件に絞られることを確認します。各アプリを **追加のみ** で登録して、EXE の起動や確認の省略がないことを検査します。テスト用の ZIP を取り除き、隔離したアカウントで各 EXE の起動確認の省略を明示的に許可します。GUI が作った登録を GIO から呼び、原本の保存、描画、動画の動き、通常の終了を確認します。

### Windows 版 Notepad++ で Linux の文書を編集する

[Notepad++ 8.9.9.1 の公式配布ページ](https://github.com/notepad-plus-plus/notepad-plus-plus/releases/tag/v8.9.9.1)の `npp.8.9.9.1.portable.x64.zip` と `npp.8.9.9.1.portable.zip` を同じフォルダーに置きます。日本語ロケール、xdotool と Pillow が必要です。

```sh
make test-editor EDITOR_DIR=/path/to/archives WINE_ROOT=/opt/wine-stable
```

通信を遮断した一時環境で、公式の SHA-256 と一致するファイルを `portable add` で追加します。展開結果を元の ZIP と照合し、テスト用コピーを削除してから起動します。Windows 版の 64 bit と 32 bit を同じ環境に登録し、H ドライブ経由で Linux のファイルを渡します。日本語と空白、記号を含む文書を編集して Ctrl+S で保存し、通常の停止要求で閉じた後も元のパスに期待どおりの内容が残っているかを BOM を含めて確認します。

`test-editor` は GTK 4 の入力欄も使います。隔離した Xvfb のクリップボードに日本語を含む文字列を設定し、Windows 版 Notepad++ で貼り付けて保存します。その文書の全文を Windows 側でコピーし、実際に Linux 側の入力欄に貼り付けて、一文字ずつ一致するかを確かめます。その後 Notepad++ に戻り、貼り付けを取り消して再保存します。利用者のクリップボードには触れません。

日本語の変換には、追加で IBus、Mozc、`gir1.2-ibus-1.0`、`xprop`、`dbus-run-session` を使います。

```sh
make test-ime EDITOR_DIR=/path/to/archives WINE_ROOT=/opt/wine-stable
```

テスト専用の画面と D-Bus で IBus を立ち上げ、[Mozc の設定](https://github.com/google/mozc/blob/master/docs/configurations.md)を一時ホームに作ります。ローマ字の `nihongo` を送り、空白キーで変換、Enter で確定してから保存します。合格条件は元の文書の末尾に「日本語」の 3 文字だけが加わることです。変換前後の画面も記録します。日常使う入力設定や辞書は変更しません。

### Linux 版 Chrome から Windows のテストアプリに戻る

```sh
make test-login-chrome WINE_ROOT=/opt/wine-stable
```

Google Chrome（`/opt/google/chrome`）、Openbox、Xvfb、xdotool、Pillow、D-Bus、`ja_JP.UTF-8` が必要です。Openbox を検証用の場所に展開した場合は `WM_STAGE` を指定します。通信を遮断した一時環境で、空の Chrome プロファイルとローカルの HTML を使います。個人のブラウザーや実際の認証情報は使用しません。

テストはローカルのリンクをクリックし、Chrome の確認画面から `winharbor-demo` のリンクを 1 回だけ開きます。最小化した Win32 の受信ウィンドウが手前に戻ること、同じ環境の名前付きイベントによる受け渡し、終了後に既定が元に戻ること、WinHarbor の履歴・ログに URL が含まれないことを検査します。クリック位置はブラウザーの言語、版、テーマ、表示倍率に依存します。サービスへのログインや実製品のコールバック処理は検査対象外です。

### PDF・画像・動画の表示と Office 文書の保存

`test-readers` と `test-office` は Xvfb 上の Openbox、`ja_JP.UTF-8`、xdotool、Pillow、GIO、desktop-file-utils と bubblewrap を使います。Ubuntu 用の Openbox と依存パッケージを一時ディレクトリに展開して使う場合は `WM_STAGE=/path/to/stage` を追加してください。どちらも外部と通信できない一時 HOME 内で動きます。`--trust` は、ハッシュを照合したテスト用配布物から導入した EXE に対して、その一時 HOME の中でのみ指定します。

`READERS_DIR` に以下の 3 ファイルを用意します。`tests/readers_flow.py` は各 ZIP の SHA-256 を照合します。動画の作成には libx264 を有効にした FFmpeg が必要です。

- [SumatraPDF](https://www.sumatrapdfreader.org/download-free-pdf-viewer) の `SumatraPDF-3.6.1-64.zip`（[照合元](https://github.com/ScoopInstaller/Extras/blob/master/bucket/sumatrapdf.json)）
- [qView 7.1](https://github.com/jurplel/qView/releases/tag/7.1) の `qView-7.1-win64.zip`
- [VLC 3.0.24](https://download.videolan.org/pub/videolan/vlc/3.0.24/win64/) の `vlc-3.0.24-win64.zip`（[SHA-256](https://download.videolan.org/pub/videolan/vlc/3.0.24/win64/vlc-3.0.24-win64.zip.sha256)）

`OFFICE_DIR` には [LibreOffice 26.8.3 の Windows x64 用 MSI](https://download.documentfoundation.org/libreoffice/stable/26.8.3/win/x86_64/LibreOffice_26.8.3_Win_x86-64.msi.mirrorlist) を `LibreOffice_26.8.3_Win_x86-64.msi` の名前で用意します。`tests/office_flow.py` が SHA-256 を検査します。検証文書を作成するために Linux 版 LibreOffice の Writer、Calc と `/etc/libreoffice` が必要です。

```sh
make test-readers READERS_DIR=/path/to/archives WINE_ROOT=/opt/wine-stable
make test-office OFFICE_DIR=/path/to/packages WINE_ROOT=/opt/wine-stable
```

- `test-readers` は CLI と GIO 経由で各アプリを開き、テスト画像の色の配置と動画のフレーム変化を調べます。VLC の初回確認を停止操作で閉じないことも調べ、試験ではオンライン機能をオフにします。通常終了と元データの一致も判定条件です。
- `test-office` は Linux 側で作成した日本語名の DOCX と XLSX を Windows 版 Writer と Calc で編集します。保存前の確認、原本の ZIP 整合性、文書内の文字列、メニューからの再表示、同一プロセスが管理する別文書の保護を調べます。履歴と画面の画像は区別し、画像だけで判定しません。

### CrystalDiskMark 本体で直接 I/O を確認する

```sh
make test-diskmark CDM_DIR="/path/to/CrystalDiskMark9" WINE_ROOT=/opt/wine-stable
```

システムの Wine を使う場合は WINE_ROOT を省略します。CrystalDiskMark 9.0.3 x64 の本体と DiskSpd を照合し、外部通信のない一時環境で実際の画面を操作します。build の保存先が測定対象になるので、通常のローカルディスク上で実行してください。Wine の準備と測定で一時的な書き込みが発生します。

64 MiB、1 秒、1 回で SEQ1M Q1T1・Q8T1、RND4K Q32T1・Q1T1 の読み取りと、RND4K Q1T1 の書き込みを測定します。各処理について /proc で測定用ファイルの O_DIRECT と read_bytes または write_bytes の増加を調べ、画像と観測値を build/diskmark.* に保存します。書き込み量は 64 MiB を超えます。さらに、試験用の `tmpfs` を P ドライブに割り当て、RND4K Q1T1 の読み取りでメモリー上のドライブと診断することを確認します。測定後の Alt+F4 に対する終了値は別に記録します。Windows 実機との性能比較や SSD の寿命診断は行いません。

### ファイルの読み取りを比較する

```sh
make test-fileio WINE_ROOT=/opt/wine-stable
make test-diskspd DISKSPD_EXE=/path/to/DiskSpd64.exe WINE_ROOT=/opt/wine-stable
```

- `test-fileio` は一時ファイル 16 MiB を 8 回読みます。Win32 の `FILE_FLAG_NO_BUFFERING` と書き込み用の `FILE_FLAG_WRITE_THROUGH` を使い、Linux 側のファイル記述子のフラグとプロセスの入出力量を比較します。読み取った内容と 1 MiB のコピーを照合し、同じファイルを Linux の `O_DIRECT` でも読みます。
- `test-diskspd` の観測には Linux 5.3 以降の [pidfd_open](https://man7.org/linux/man-pages/man2/pidfd_open.2.html) が必要です。終了処理中に `/proc` の参照権限がなくなったときは、同じプロセスについて 50 ミリ秒以内に終了を確認できた場合だけ、その時点のサンプルを除きます。読み取れたサンプルの数、読み取り量、ファイルの整合性と終了値の判定は維持します。
- `test-diskspd` には [CrystalDiskMark 9.0.3](https://github.com/microsoft/winget-pkgs/blob/master/manifests/c/CrystalDewWorld/CrystalDiskMark/9.0.3/CrystalDewWorld.CrystalDiskMark.installer.yaml) の `CdmResource/DiskSpd/DiskSpd64.exe` が必要です。SHA-256 は `7281bf6da6c03797016eddf2e8aaec4c644ae893d403d57a030b7e2e14b61079` です。異なるファイルは実行しません。一般の DiskSpd とコマンドが異なるため、[CrystalDiskMark のコード](https://github.com/hiyohiyo/CrystalDiskMark/blob/master/DiskBench.cpp)に合わせて計測用の共有メモリーを用意します。
- 64 MiB の一時ファイルを事前に読み、1 MiB 単位、キュー 1、スレッド 1、読み取り専用、2 秒の処理を、Wine 直接、WinHarbor 経由、WinHarbor 経由、Wine 直接の順に調べます。終了後にファイルの SHA-256 も照合します。`/proc/<pid>/io` の `rchar` と `read_bytes` はファイルを開いている間の観測値で、実行全体やドライブ全体の転送量ではありません。
- キャッシュは消去せず、生のデバイスや既存の文書を使いません。1 GiB の標準試験や書き込みの速度測定とは条件が異なります。

#### 読み取りの実測値

CrystalDiskMark 9.0.3 付属の DiskSpd が返した値です。各行は試した順で、単位は MB/s です。

| Wine | 直接 1 回目 | WinHarbor 1 回目 | WinHarbor 2 回目 | 直接 2 回目 |
| --- | ---: | ---: | ---: | ---: |
| 9 | 30,047.10 | 23,858.18 | 21,657.18 | 24,779.74 |
| 11 | 27,173.15 | 26,991.29 | 28,147.32 | 29,461.16 |

8 回とも観測中の `read_bytes` の増加は 0 バイトで、対象のファイル記述子に `O_DIRECT` はありませんでした。別の 16 MiB のファイルで行った `test-fileio` では、キャッシュを使わず Linux から直接読むと `read_bytes` が 134,217,728 バイト増えました。Wine 経由では直接起動でも WinHarbor 経由でも増加は 0 バイトです。事前に読み込んだデータをメモリーから再利用したと考えられます。この値から物理 SSD の速度、故障の有無、書き込み値の原因は判断できません。

1 MiB のコピーは Wine 9・11 で、直接起動と WinHarbor 経由の両方で内容が一致しました。書き込み後に開いたままのファイル記述子を調べたところ、いずれも `O_DIRECT` と完全な `O_SYNC` は設定されていませんでした。`FlushFileBuffers` を呼んだ結果も確認しましたが、フラグの有無だけでは書き込みがいつ媒体に反映されたかは分かりません。

### Windows Forms と Wine Mono

```sh
make test-mono MONO_DIR=/path/to/msi WINE_ROOT=/path/to/wine
make test-mono-ui MONO_DIR=/path/to/msi WINE_ROOT=/path/to/wine
```

テスト用の C# コンパイラー `mcs` と Windows Forms ライブラリ、Pillow、`xdotool`、Xvfb が必要です。`MCS` でコンパイラーを指定できます。`WINE_ROOT` を省くとシステム版を使います。Wine Mono を同梱しない Wine で、追加前の失敗も検証します。Wine 9.0 は `wine-mono-8.1.0-x86.msi`、10.0 は `wine-mono-9.4.0-x86.msi`、11.0 は `wine-mono-10.4.1-x86.msi` を [WineHQ](https://dl.winehq.org/wine/wine-mono/) から用意してください。WinHarbor が版、サイズ、SHA-256 を検証します。

通信を遮断した新規環境で、未導入の診断、検証のみの操作、MSI 導入と再導入の拒否、Windows 版 EXE のウィンドウ、Enter キーの入力、保存した日本語のバイト列を照合します。GUI 版は検証済みの MSI をキャッシュし、「原因を確認」から追加を承認した後、アプリを手動で再起動する手順を調べます。

### Windows 版 LINE

[小型版](https://desktop.line-scdn.net/win/new/LineInst.exe)と、[配布情報](https://desktop.line-scdn.net/win/bin/real/installer/installer.json)にある[本体入りの x64 版](https://desktop.line-scdn.net/win/bin/real/installer/LineInst.exe)を別々のフォルダーに保存します。WinHarbor には同梱しません。

| 入力 | バイト数 | SHA-256 |
| --- | ---: | --- |
| 小型版 | 903088 | `5dbceadb14d130b76f8d16c3519f0e41ac0cbb5b4c6bdae302a850a7cf0a2462` |
| 本体入り 26.7.0.4043 | 77843992 | `4257ff09e79983c4b96010b24c82c8b7280a56ddac57f05ebd2fe8797f2aad81` |

今回の入力では両方とも `osslsigncode verify -index 1` で署名者 LY Corporation の SHA-256 署名とタイムスタンプを確認しました。検証には信頼するルートと中間証明書が必要です。新しい配布物では署名の順番、発行元、インストール画面が変わる場合があります。ハッシュが異なる入力を自動操作しないでください。

```sh
make test-line LINE_BOOTSTRAP=/path/small/LineInst.exe \
  LINE_FULL=/path/full/LineInst.exe WINE_ROOT=/path/to/wine-stable
make test-line-desktop LINE_BOOTSTRAP=/path/small/LineInst.exe
make test-line-client LINE_BOOTSTRAP=/path/small/LineInst.exe \
  LINE_FULL=/path/full/LineInst.exe LINE_BIN=/path/to/LINE/bin WINE_ROOT=/path/to/wine-stable
```

- `test-line` は日本語ロケール、Xvfb、xdotool、xwininfo、Pillow、GTK、D-Bus と bubblewrap を使用します。`WINE_ROOT` を省略するとシステムの Wine を使います。ネットワークと利用者のホームを切り離し、検査した 2 ファイルで GTK と CLI の案内、キャンセル、終了値 255、登録済みの項目とログからの再試行、保存済みファイルの照合、実際の起動先を調べます。`build/line.*/` の画像で署名エラーと使用許諾画面を確認します。同意ボタンは押しません。
- `test-line-desktop` は `test-desktop` と同じ Nautilus 46 と一時ホームを使います。小型版のハッシュを照合した後、重複ダウンロード名の `LineInst (1).exe` を右クリックして WinHarbor を選びます。案内画面でキャンセルし、ジョブ、アプリ、環境、既定の関連付けが変わらないことを確認します。実際のダウンロードや Windows プログラムの起動は行いません。
- `test-line-client` では WineHQ 11.0 と、検証済みの配布物に入っている `LineLauncher.exe`、`26.7.0.4043/LINE.exe` だけを追加で読み取ります。利用者の LINE のデータやレジストリは不要です。実 Wine で初期化した一時環境に 2 ファイルを置き、GUI、CLI、起動を許可した個別メニューの案内と、アプリや DLL の非改変を確認します。ここでは LINE を起動しません。
- 公式サイトとの通信は別試験です。個人データを持たない環境で `winharbor --json package line --verify-only` を実行し、取得物の SHA-256 と起動履歴を照合します。続いて `winharbor package line` で同じファイルを開き、使用許諾画面で終了します。

### Windows 版 Discord

[公式の Windows 用セットアップ](https://discord.com/download)、Wine 11.0 と `wine-mono-10.4.1-x86.msi` が必要です。受け入れ試験は `winharbor/discord.py` の `RELEASES` と一致する x64 版を使用します。セットアップはリポジトリや配布物に含めません。

```sh
make test-discord DISCORD_SETUP="/path/to/DiscordSetup.exe" \
  MONO_DIR="/path/to/mono" WINE_ROOT="/path/to/wine-stable"
```

`tests/discord_flow.py` はネットワークを遮断し、専用のホームと Xvfb を使用します。日本語、空白、記号のあるパスで確認画面と取得サイズを検査します。事前取得をオフにし、Windows 側のセットアップ、ショートカット、本体、更新画面、停止、再起動、登録の復元を調べます。既存の同名環境と Linux のデスクトップに置いた別ファイルが保持されることも確認します。ここではログイン画面を合格条件に含めません。

事前取得のファイルを手元で用意する場合、`package discord` の `--with-updates --from-dir DIR` は `DIR/版番号/モジュール名/1/full.distro` と `DIR/別の版番号/full.distro` を参照します。内訳は `winharbor/discord_updates.py` の `downloads(版番号)` を参照してください。選んだセットアップと同じ版の本体は取得しません。複数の版でハッシュが同じファイルは一度だけ取得します。Wine、Wine Mono、署名検証ツールが必要な場合は、対応する配布ファイルも `DIR` の直下に置きます。`--from-dir` は Discord が起動後に行う通信を遮断しません。

オンライン検証ではログイン情報や普段のホームにアクセスできない別の環境を用意し、外部通信と公式配布物の取得を許可した場合だけ、初回更新をオンにして起動します。日本語のメールアドレス欄、パスワード欄、ログインボタンを目視し、停止後にアプリ一覧から再度開きます。入力・ログイン・通話・送信は行いません。QR コード、リンク、端末固有の識別子、ログ全文を公開しないでください。

### Visual C++ と .NET Desktop Runtime

`make test-redistributables` は約 142 MB のインストーラー 4 本と、署名検証ツール、証明書、失効情報を取得します。検証ツールの配布アーカイブを用意済みなら `COMPONENT_DIR=/path/to/packages` を追加できます。Microsoft の配布元や失効確認先への通信は必要です。

一時 HOME で `deps setup --verify-only` を使い、x86 / x64 の製品ごとに署名、タイムスタンプ、失効情報、保存後の長さと SHA-256 を検証します。アプリ・履歴が増えず、実行環境が作成直後のままで、C ドライブも初期化されていないことを確認します。インストーラーは実行しません。

### 7-Zip を使う追加テスト

利用者が [7-Zip の公式配布ページ](https://www.7-zip.org/download.html) から入手した対象版を別のディレクトリに置きます。自動ダウンロードはありません。対象を変更する場合は、出所と期待するインストール結果を独立に確認します。今回の SHA-256 は [Microsoft の WinGet マニフェスト](https://github.com/microsoft/winget-pkgs/blob/master/manifests/7/7zip/7zip/26.06/7zip.7zip.installer.yaml) と照合しました。

| 7-Zip 26.06 | SHA-256 |
| --- | --- |
| `7z2606-x64.msi` | `6dc822569e777d9a3ecd5ffcbc22b55600af87e6c5d9810a64e8566cf5a4af9f` |
| `7z2606.exe` | `5e38f80c3752de43887e7a99ad10668c14bf64dcc929a636510b54616ea7dec7` |

```sh
make test-sevenzip SEVENZIP_DIR=/path/to/verified-files
```

一致しなければ実行前に停止します。検証ではパッケージの導入、`7zFM.exe` の検出、`7z.exe` による圧縮・整合性検査・展開、展開前後のバイト比較、ファイルマネージャーのウィンドウ表示を確認します。`ja_JP.UTF-8` がある場合は日本語環境を使います。スクリーンショットは `build/7zip.XXXXXXXX/` に保存します。ウィンドウ検出と日本語の字形の目視確認は別の検証です。

### Wayland で日本語の文書を編集する

[Weston](https://wayland.pages.freedesktop.org/weston/toc/running-weston.html) 13、Xwayland、Xvfb、xdotool、xwininfo、Pillow、日本語ロケールと日本語フォントを使いました。システムの Weston を使う場合は `WESTON_ROOT` を省略します。Ubuntu 24.04 のパッケージを一時ディレクトリに展開する構成では、`usr/bin/weston` のあるルートを指定します。

```sh
make test-wayland
make test-wayland WESTON_ROOT=/path/to/extracted-weston WINE_ROOT=/opt/wine-stable
```

外側の仮想 X サーバーには Weston の出力だけを載せます。GTK の接続先が `GdkWaylandDisplay` であること、Wine のメモ帳が内側の Xwayland サーバーにウィンドウを作ることを別々に検査します。UTF-16 の `日本語 文書.txt` を開き、キーボード操作で英数字と記号を追記して Ctrl+S で保存します。BOM と改行を含めて期待するバイト列と比較した後で、この環境だけを停止します。画面の記録先は `build/wayland.XXXXXXXX/` です。ソフトウェア描画のテストで、物理 GPU は使いません。

## 追加機能のテスト

追加の入力ファイルは配布物に含めません。`./dist/winharbor --json component list` で必要なファイル名とハッシュを確認し、信頼できる配布元から別途用意します。以下では入力用に `/path/to/packages` を使います。検証対象の版を変えるときは配布元の情報とハッシュを再確認してください。

### Direct3D と Windows ゲーム

```sh
make test-game-install COMPONENT_DIR=/path/to/packages
make test-graphics WINE_ROOT=/opt/wine-stable \
    DIRECTX_DIR=/path/to/packages VULKAN_DIR=/path/to/packages
make test-games WINE_ROOT=/opt/wine-stable \
    DIRECTX_DIR=/path/to/packages GAMES_DIR=/path/to/packages
make test-games-portable WINE_ROOT=/opt/wine-stable \
    DIRECTX_DIR=/path/to/packages GAMES_DIR=/path/to/packages
make test-games-local WINE_ROOT=/opt/wine-stable \
    DIRECTX_DIR=/path/to/packages GAMES_DIR=/path/to/packages
```

- WineHQ 11 の x86 / x64、Vulkan、`vulkaninfo`、Xvfb、GLX、DXVK 3.2.1、VKD3D-Proton 3.2、zstd、bubblewrap が必要です。GPU 選択のテストには `VULKAN_DIR` を指定します。`test-graphics` では MinGW-w64 でビルドしたプログラムを使います。メモ帳を開いたまま、色の読み戻し、Present、GPU フェンス、通常の Wine 描画との切り替え、終了時の DLL の内容を検査します。
- `test-games-portable` は同じ 2 本を WinHarbor の ZIP 追加機能で展開して起動し、DirectX の利用、移動、地図の生成、保存、同時起動を確認します。保存先は C ドライブ内です。Linux の日本語パスからの起動は `test-games` で個別に検証します。
- `test-games-local` では外側のテスト環境で新たなユーザー名前空間の作成を禁止し、同じゲームとセーブを再検査します。`test-graphics` はデスクトップからの一時マウントに制限がある環境でも実行し、`TEST_LOCAL_DLLS=1` を指定して、読み込んだ DLL のパスと通常起動時の違いを検査します。
- `test-games` はネットワークを分離し、Xvfb の 1366 × 900 画面でキーボード・マウス操作と画像の検査を行います。画面の位置、処理速度、ゲームの初期設定に依存します。ゲームとグラフィックデータの ZIP は `tests/games_flow.py` の SHA-256 と一致する場合だけ展開します。音声出力と外部サービスは検証しません。
- [SuperTux 0.7.0.1](https://github.com/SuperTux/supertux/releases/tag/v0.7.0.1) の `SuperTux-v0.7.0.1-win32-portable.zip` と、[OpenTTD](https://www.openttd.org/downloads/openttd-releases/latest) の `openttd-15.3-windows-win64.zip`、[OpenGFX](https://www.openttd.org/downloads/opengfx-releases/latest) の `opengfx-8.0-all.zip` を使います。両ゲームを「ゲーム 1」配下に置き、同じ環境に登録します。OpenTTD の [ゲーム内コンソール](https://wiki.openttd.org/en/Manual/Console) から地図を保存し、生成したファイルを検査します。画面記録は `build/games.XXXXXXXX/` に残ります。

`test-game-install` では管理版 Wine と DirectX のパッケージを用意します。ゲーム画面でテスト用 MSI を開き、表示された EXE をゲームとして追加して、同じ C ドライブの指定場所に起動結果を書き出すところまでを確認します。

### Heroic 経由で Windows のゲームを開く

```sh
make test-heroic WINE_ROOT=/opt/wine-stable GAMES_DIR=/path/to/games \
  HEROIC_DEB=/path/to/heroic_2.22.4_amd64.deb
```

[Heroic 2.22.4](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/releases/tag/v2.22.4) の amd64 deb と上記の OpenTTD・OpenGFX を使います。テスト用の一時環境にチェックサムを確認して展開し、手動追加のゲーム 1 本と専用の Wine 環境を用意します。`games file` が正しいクライアントを呼び、実際の Heroic が Windows 版 OpenTTD を起動してマップを保存するところまで検査します。ネットワーク・利用者のストアアカウント・既存ライブラリは使いません。

### Heroic と GE-Proton で日本語パスから起動する

```sh
make test-heroic-proton GAMES_DIR=/path/to/games PROTON_DIR=/path/to/proton-packages \
  HEROIC_DEB=/path/to/heroic_2.22.4_amd64.deb
```

`test-heroic` と同じ入力に加え、次の 3 ファイルを `PROTON_DIR` に置きます。テスト中の取得はありません。

- [UMU 1.4.4](https://github.com/Open-Wine-Components/umu-launcher/releases/tag/1.4.4) の `umu-launcher-1.4.4-zipapp.tar`
- [GE-Proton11-19](https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/GE-Proton11-19) の `GE-Proton11-19-x86_64.tar.gz`
- [Steam Linux Runtime 4](https://repo.steampowered.com/steamrt4/images/4.0.20261209.273066/) の `SteamLinuxRuntime_4.tar.xz`

Ubuntu 24.04 の Mesa、`ja_JP.UTF-8`、入れ子のユーザー名前空間、テスト環境の展開用に数 GiB の空きメモリが必要です。3 件の SHA-256 と Steam Linux Runtime の整合性を確認し、テスト専用のホームで実行します。仮想画面には Mesa の描画ドライバーだけを渡します。

`LC_ALL=ja_JP.UTF-8` だけを渡したとき、当初は Proton が「ゲーム 1」の文字を取り違え、実行ファイルを見つけられませんでした。`LANG` が空のときに限り、起動するクライアントに `LC_ALL` と同じ値を渡します。テストでは UMU、Proton、Steam Linux Runtime の版と日本語パスを起動記録で照合し、ゲーム内で保存したマップの形式とサイズを確認します。Steam ストアのライセンス認証や Steam クライアントでのプレイは含みません。

### 署名付き MSIX と Claude

```sh
make test-msix COMPONENT_DIR=/path/to/packages \
    CLAUDE_MSIX="/path/to/Claude.msix" CLAUDE_SETUP="/path/to/Claude Setup.exe"
```

`COMPONENT_DIR` には管理版 Wine と署名検証用のパッケージを置きます。CA 証明書と失効情報の取得先への通信が必要です。固定版 x64 の MSIX は 334,124,432 バイト、SHA-256 は `1c26aae7be4d923febf435c3cac2a4840eb3f76b621c547444b3496b945de6f1` です。セットアップ用 EXE を指定すると、同じセットアップを開き直す操作も確認します。

正常な MSIX と、テスト用コピーの一部を 1 バイト変更した MSIX を使います。署名エラーの履歴はテストが一時 HOME に作成します。Windows のセットアッププログラムを起動せず、保存済みファイルの選択から署名検証、登録、再度開いた際の操作までを調べます。登録したアプリの本番サービスへのログインは含みません。

### Chrome から実際の Windows 版 Claude への受け渡し

```sh
make test-links COMPONENT_DIR=/path/to/packages \
    CLAUDE_MSIX="/path/to/Claude.msix" CLAUDE_SETUP="/path/to/Claude Setup.exe"
```

同じ引数で `make test-portal` も実行します。`xdg-desktop-portal`、`xdg-desktop-portal-gtk` と `gdbus` が必要です。個人の D-Bus には接続せず、一時環境で Linux 版を記憶済みの状態を作り、起動前、起動中、終了後でブラウザーの選択、回数、閾値、関係しないアプリの記録を比較します。Linux 版の代わりにテスト用 URI のハッシュだけを記録するプログラムを使います。`test-links` はポータルを経由しない場合を確認します。

`test-links` と `test-portal` は `test-msix` の検査を含みます。最初に署名と失効情報を検査し、検証済みのファイルと専用の HOME を準備します。GUI でログイン設定を表示し、同意前には変更がなく、有効化と解除で関連付けが元に戻ることも確かめます。

ブラウザーの試験は `bubblewrap` で外部通信を遮断し、専用の Xvfb、D-Bus、Chrome プロファイルで行います。`/opt/google/chrome/chrome`、`google-chrome`、`xdotool`、`xwininfo`、Pillow と日本語ロケールが必要です。確認ダイアログの操作は Chrome の版、表示言語、画面倍率に依存します。個人のブラウザーや実際の認証用リンクを指定しないでください。

同じ Chrome のウィンドウを開いたまま、Windows 版の起動前・起動中・終了後にテスト用リンクをクリックし、Chrome が表示する外部アプリの確認に応答します。起動中の Windows 版の画面 ID とプロセス、Electron のイベント、ログイン処理の応答、別アプリへの二重送信がないこと、ログとデータベースにテスト値がないことを照合します。認証開始に対応しないテスト値を Windows 版が拒否するのが期待される結果です。アカウントによる認証完了を示す試験ではありません。

### 通知領域に残った Windows 版 Claude を表示して終了する

`make test-tray` は `test-links` と同じ `COMPONENT_DIR`、`CLAUDE_MSIX`、`CLAUDE_SETUP` を使います。外部通信を遮断した Xvfb で Openbox と stalonetray を起動します。Chrome は不要です。Ubuntu の依存パッケージを一時フォルダーへ展開した場合はそのルートを `WM_STAGE` で指定します。日本語表示の固定版、96 DPI の画面で操作位置を確認しています。

「停止」でウィンドウだけが消え、認証用リンクの一時設定が保持されること、確認前は再起動しないこと、「表示」→「もう一度開く」で同じウィンドウに戻ることを検査します。Claude の「ファイル」→「終了」を選んだ後、ウィンドウと実行中の記録が消え、リンクの設定が復元されることを確認します。

2.4.1 の `make test-tray` では通知領域での終了も操作します。確認ダイアログの既定とキャンセル、通知領域を隠した状態での停止、同じ環境のメモ帳が残ったまま Claude だけが終わり、ブラウザー設定が戻ることを検査します。

`make test-tray-gnome` は Ubuntu 24.04、GNOME Shell 46、Ubuntu AppIndicators、Mesa のソフトウェア描画を使います。`test-links` と同じ三つの配布ファイルの指定が必要です。ネットワークを遮断した Xvfb の中で Ubuntu モードの GNOME Shell を起動し、通知領域の変化からアイコンを探します。Claude を連続 2 回起動して、メニューの「終了」を選ぶたびに元の関連付けへ戻ることを検査します。続いて同じ環境にメモ帳を開き、WinHarbor の停止操作で Claude だけが終了することも検査します。通常のデスクトップや実際のシステムバスには接続しません。

`make test-tray-repeat` は同じ引数で通知領域からの終了を連続 2 回試す独立した検査です。どちらかの回でメニューが開かなければ失敗します。WinHarbor からの停止でこの失敗を成功扱いにしません。

### Steam の確認範囲

`winharbor games check-steam` は Steam 本体やゲームを起動しません。管理版は UID マップの作成まで、Flatpak 版はネットワークを遮断した状態でポータル経由のプロセス作成まで確認します。実際に Steam を開く場合は別途同意を得てください。本体や必要な部品のダウンロード、アカウントへの追加、外部通信やクラッシュ報告が生じる場合があります。自動テストは配布元や導入処理を模擬し、システムに Steam を追加しません。

実クライアントの追加確認では、Flatpak の配布物を読み取り専用にし、配布されたクライアント本体のファイルだけを検証用のホームにコピーしました。実際の設定・認証情報・ゲームは入れていません。テスト全体を別のプロセス、通信、ファイルシステムの名前空間内で動かし、専用の D-Bus、Flatpak ポータル、GLX 付き Xvfb を使いました。外部ネットワークに接続できないことを確認してから `games steam` で開き、可視状態のサインイン画面を確認しました。最初の試行での再起動については下記に記載しています。

登録ゲームの検索時間は `/usr/bin/python3 -I tools/benchmark-steam.py dist/winharbor` で測定できます。引数には信頼できる手元のビルドだけを指定してください。一時 HOME にテスト用の ACF 1,000 件を置き、最初の 1 回を除く 20 回の中央値を比較します。Steam クライアントの検出と引き渡しはテスト用処理です。実際のゲーム起動時間や描画性能を示すものではありません。

### 仮想 PC と Xbox PC アプリの受け渡し

```sh
make test-pc TPM_DIR=/path/to/packages
make test-xbox PWSH=/path/to/pwsh
make test-xbox-cmd WINE_ROOT=/path/to/wine
```

QEMU、KVM、OVMF、swtpm と関連ライブラリ、`shim-signed`、`grub-efi-amd64-signed`、`mtools`、`dosfstools`、`xorriso` が必要です。ホストに swtpm が揃っている場合は `TPM_DIR` を省略できます。`tools/build-test-iso.sh` で作る確認用 ISO には Ubuntu の署名付きブートローダーを使います。Windows 本体は含みません。OS のディスクやファームウェアをホストと共有せず、4 GiB の仮想マシンをネットワークなしで起動します。

起動済みの QEMU が実際に開いた読み取り専用 CD からファイルを取り出し、内容とファイル名を比較します。専用ドライブの使用中は拒否し、テスト用ゲストで取り出しを再現してから次の CD に交換します。OS 用のドライブが変わらないことも確認します。

`test-xbox` は Linux 版 PowerShell 7 で同梱スクリプトの PowerShell 部分を実行します。`Get-StartApps` と `Start-Process` だけを模擬し、未導入、導入済み、同名候補、無効な識別子、記号を含む日本語の名前をテストします。Windows PowerShell 5.1 や Microsoft Store、Xbox アプリは起動しません。

`test-xbox-cmd` は通信を分離し、配布本体から読み出したバッチファイルを Wine の `cmd.exe` で実行します。PowerShell の呼び出し先だけを引数記録用の MinGW 製 EXE に差し替え、別ドライブに置いた `Xbox.cmd` と `Play.cmd` が渡した全引数、タイトル用のファイルパスを比較します。作業フォルダーを指定できないときは呼び出し前に中止することも確認します。Windows 本体の試験とは区別してください。

## 2.10.0 の検証範囲

- `make deb` は x86_64 向けの .deb とユーザー更新用実行ファイルを dist に作成します。ビルドには dpkg-deb と desktop-file-validate が必要です。
- `tests/test_updates.py` は配布情報とハッシュの検査、実際の配布バイナリの一時ホームへの導入、GPU 検出ログの判定を確認します。
- `sh tools/isolated.sh tests/update_ui.py` は GitHub の応答と Linux 版の起動を模擬し、選択・キャンセル・更新完了の画面を確認します。

## 2.9.6 の検証範囲

- 製品名の一致、類似名、複数候補、製品名のないセットアップを区別します。
- `tests/setup_result_ui.py` で、付属ツールが 12 件ある場合も本体が先頭に表示され、残りの候補を重複なく表示できることを確認します。候補を表示しただけでは起動も登録もしません。

## 2.9.5 の検証範囲

- ログイン用リンクに含まれる制御文字や、符号化で隠れたパス区切り・親ディレクトリを拒否します。認証パラメーターに含まれる URL はそのまま渡します。
- レジストリからアプリを探す際に、ファイル名にパス区切りや予約名を含む登録を除外します。
- ZIP 内で Windows が区別するファイル名を保持し、大文字と小文字だけが違う重複は拒否します。
- 配布アーカイブに MIT ライセンスの全文を含め、同梱ファイルの一覧を検査します。

## 2.9.4 の検証範囲

x86_64 Linux、ローカルの ext4、Wine 9.0 と 11.0 を使用しました。Windows アプリは一時的なホームと実行環境で起動し、個人の文書・セーブデータ・ログイン情報は使いません。下表のコマンドには、各節に記載したテスト用ファイルとランタイムが必要です。

| 確認項目 | テストと判定方法 |
| --- | --- |
| パスとインストール | `test-offline` と `test-mixed` で、16 通りの名前について Windows の `CreateFileW` と WinHarbor の検索結果を照合。Z ドライブを切り離し、P ドライブから MSI を導入。配置された EXE の全バイトを比較 |
| 子プロセスとログイン | 親が終了し、同じ EXE で起動し直したテストアプリに GIO のコールバックが届くことを確認。`test-login-chrome` はローカルのテスト用リンクと Chrome を使用。外部アカウントの認証は対象外 |
| 表示と停止 | `test-stop` と `test-window-ui` で、同時起動した同じ EXE の片方だけを停止。最小化中の確認画面には応答しない。`test-office` では Windows 版 Writer・Calc で Linux 上の文書を編集し、別の文書を巻き込まないことを確認 |
| 文書と更新 | `test-choose-setup`、`test-choose-dual`、`test-choose-manager-image`、`test-choose-kde` で、セットアップ時の引数と登録後に開く原本を確認。2.9.3 からの更新では、実行履歴、文書の候補、既定の設定、連携中の更新保留を確認 |
| ゲーム | `test-graphics` で 32・64 bit の Direct3D 8～12、`MoveFileExW` で保存した後の再起動を検査。`test-games`、`test-games-local`、`test-games-portable` で Windows 版 SuperTux と OpenTTD を起動して保存 |
| 測定 | `test-diskmark` で CrystalDiskMark 本体の画面、直接 I/O のフラグ、プロセスごとの転送量を照合。`test-fileio` と `test-diskspd` は通常の起動への影響を Wine 単体と比較 |
| 模擬試験 | `test_mono.py` と `setup_result_ui.py` で、親が成功を返した後に取り消しが判明する場面を再現。GPU を取り外した場合の一覧は模擬入力を使用 |

DiskSpd 単体を交互に 4 回起動した比較では、Wine 9・11 ともに全回で直接 I/O が無効で、観測中の `read_bytes` の増加は 0 でした。CrystalDiskMark 9.0.3 x64 の確認済みの組み合わせから起動すると、両方の Wine で実際の読み書きに応じてカウンターが増えました。画面を閉じたときの終了値 115 も記録しました。Windows 実機との速度の一致や、ストレージ機器内部のキャッシュまでは検証していません。

## 2.9.0 の検証範囲

`make test-choose-manager` と `make test-choose-manager-image` は、WinHarbor の初回画面で「文書や画像を開く」を押してから、手元の EXE を指定するまでを GTK のファイル選択画面で操作します。アプリの登録と原本の確認後に WinHarbor の画面を閉じ、別のファイルを Nautilus の右クリックから登録した名前で開きます。

`make test-everyday` は Xvfb、GTK、個別の HOME、ビルドした Windows 用テストプログラム、Wine を使って次の 5 本を実行します。最初のテストは文字サイズを変えて 2 回実行します。配布ソフトの動作や実アカウントの認証を保証する試験ではありません。

- `tests/keyboard_ui.py` で GTK の文字サイズを標準と 125% に設定し、340×360、390×630、1536×1024 の画面で初回のボタンがウィンドウ内に収まることを確かめます。Tab、スペース、Esc によるファイル選択とキャンセル、ダーク表示、絞り込みの解除も確認します。ゲームとランタイムでは、狭い画面でもボタンがはみ出さず、メニューから更新できることを確かめます。幅 760 ピクセルで、文字の大きさに応じてサイドバーが折りたたまれ、選択中の画面を保つかも確認します。
- `tests/launch_choices_ui.py` で EXE とインストーラーの操作の違い、ZIP 内の同名アプリと選び直した後の許可を確認します。Wine がない場合やダウンロード中のファイル変更は模擬します。
- `tests/everyday_ui.py` で製品情報を持たない EXE に文書を渡します。ZIP をアプリ用と文書用に選び分け、EXE の移動とキャンセル、保存後の再選択、一部のフォルダーにアクセスできないときの復帰、起動先と既定の保持を確認します。
- `tests/setup_result_ui.py` で実行ファイルが終了しても本体がない場合、子孫の終了後に本体が現れる場合、別の場所への導入、選択のキャンセル、元文書の引き継ぎを調べます。登録済みの EXE が差し替わっていれば、手動指定でも文書を渡さないことを確認します。
- `tests/recovery_ui.py` で失敗後の再確認、起動中の二重実行の抑止、文書やアプリが入れ替わった場合を確認します。監視が途切れた状態や個別のエラー案内などは合成した状態を使います。

`make test-ui` は一覧の絞り込み、検索結果なし、Esc と「すべて表示」からの復帰も確認します。ゲームを登録した状態で画面を狭め、起動ボタンが小型表示に切り替わるかも検査します。`make test-folders` は初回の準備後にパスのコピーが表示され、パス入力中に画面を狭めてメニューから更新しても、入力とカーソル位置が保たれることを確認します。アプリの場所変更は競合、重複、別の C ドライブ、実行中の変更を単体テストで拒否します。2.8.0 からの更新では文書用のデスクトップエントリーも照合します。

## 2.8.0 の検証範囲

- [文書の右クリックから Windows アプリを選ぶ](#文書の右クリックから-windows-アプリを選ぶ)操作を対象に、アプリの名前を候補データに登録していないエディターと画像ビューアーで確認します。
- テキストの編集では、Windows 側で保存した後の Linux 上の元のファイルをバイト単位で照合します。画像はタイトル、表示色、原本が変わっていないことを確認します。実際の Windows アプリの互換性と、GIO が右クリックの候補に表示できる形式の数を分けて扱います。
- 既存のアプリと設定の引き継ぎ、メニューの所有確認、直接起動と文書用エントリーの独立性、インストーラーを扱う場合のファイル受け渡しも検査します。

## 2.7.0 の検証範囲

- サクラエディタ 2.4.3 の Windows 32 bit 版で、ダウンロード候補の表示、ファイルマネージャーからの起動、アイコン、UTF-8 と CP932 での原本の保存を確認します。本体 ZIP の Nautilus と Dolphin、インストーラー ZIP の Nautilus を分けて試します。
- 複数のダウンロードがある場合の提案、既存アプリのメニュー追加、既定値の保護、ファイルの差し替え、複数文書、登録の解除を検証します。2.6.0 で追加したメニューとファイルの種類、複数ファイルと ZIP の設定が更新後も維持されることを検査します。
- 対象は Ubuntu 24.04 x86_64 です。ファイルマネージャーの検証には専用の Xvfb、D-Bus、HOME、XDG 保存先を使います。サクラエディタなど配布元のプログラムを使う試験ではネットワークも分離します。普段のデスクトップでの利用、別の版、すべての形式や追加機能まで確認する試験ではありません。

## 2.6.0 の検証範囲

Ubuntu 24.04 x86_64 上で、通常のカタログと切り離した一時 HOME を使っています。外部アプリを使うテストは `tools/offline.sh` の通信を遮断した環境、デスクトップ操作は `tools/isolated.sh` の独立した Xvfb と D-Bus で確認しました。実際のデスクトップの個人用ファイルから起動した結果とは区別してください。

| 対象 | 検証の要点 |
| --- | --- |
| ファイルマネージャー | Nautilus と Dolphin の「別のアプリケーションで開く」で EXE、MSI、ZIP を操作。ZIP の追加候補は明示的に有効化し、元の既定アプリを維持 |
| メニューとアプリの検出 | GIO の 4 操作、実行中のウィンドウの復帰、スタートメニューを作らない MSI、通常と拡張子を省略した App Paths、候補から任意で Linux のメニューへ追加 |
| 文書 | テスト用 EXE の引数、Windows のメモ帳、Notepad++、Writer、Calc で元のファイルへの反映を検査。GIO から開く PDF、PNG、MP4 は実際の描画も検査 |
| ブラウザー | Linux 版 Chrome のローカル HTML と専用の Win32 受信アプリで、リンクの受け渡し、最小化した画面の復帰、終了後の切り替えを検査 |
| 停止 | 未回答の確認画面、最小化した文書、複数文書を持つ LibreOffice を保護。応答しない通常のアプリでは別途確認のある強制停止を検査 |
| ZIP とゲーム | 未選択からの誤起動、変更された ZIP、展開先の競合、不正なパス、元データの保護を検査。SuperTux と OpenTTD を ZIP から同じ場所に追加し、2 本同時に起動 |
| 更新 | 2.5.0 からの更新、明示した既定値と既存ショートカットの維持、テスト用のブラウザー連携中の更新拒否と連携終了後の更新 |

修正中には、Nautilus が ZIP に追加する「展開」操作によってキーボードの選択位置がずれました。ファイルの種類ごとに実際の項目を確認し、起動した結果を判定しています。ウィンドウマネージャーを使わず VLC や qView の初回画面を扱うと、確認画面にキーが届かないことがありました。専用の Openbox とアプリ内の画面変化を使って再検証しています。LibreOffice は最初、起動時の EXE しか追跡できず、表示中の文書を閉じられませんでした。共有プロセスを特定し、未保存の確認や別の文書があるときに止めない条件を加えました。

当初、管理画面の操作中に GTK オブジェクトの破棄に関する警告が出て 1 回異常終了しました。並行処理中に作業スレッドで循環参照が回収される条件を再現し、回収処理と UI の参照をメインスレッドに戻しました。異常終了自体の原因をこの挙動だけに特定できたわけではありません。

実サービスのログイン、署名に関係する互換性、PC Game Pass、商用ゲーム全般の動作はこの版で確認していません。下記の以前の版の実績を、2.6.0 で再検証した結果としては扱いません。

## 2.5.0 の検証範囲

Ubuntu 24.04.5 LTS x86_64 で検証しました。GUI は一時 HOME と仮想画面で操作しました。件数は各テスト内の確認項目で、同じ項目を別の条件でも検査しています。

| 状態 | 対象 | 確認したこと |
| --- | --- | --- |
| PASS | ビルドと静的検査 | `make check` で Ruff、ShellCheck、単体テスト 286 件。模擬ランタイムを含む |
| PASS | Wine 9.0・11.0 と両者の併用 | 各 37 項目。親の終了後に 32 bit の子が cmd.exe と孫を起動し、同じ C ドライブとレジストリを使用。別の環境との同時実行、MSI、個別終了も確認 |
| PASS | 初回起動と更新 | 配布アーカイブの導入、2.4.2 からの更新、登録内容と既定の維持、連携中の更新拒否、アンインストール後のデータ保持 |
| PASS | アプリ一覧 | GTK 96 項目に加え、スタートメニューを作る MSI で 20 項目。標準以外のインストール先からの自動表示、非表示と再検索、インストール直後の起動を確認 |
| PASS | Linux のファイル | Nautilus と Dolphin の「別のアプリケーションで開く」から EXE と MSI を起動。フォルダーと文書の検査 20 項目。Wayland の管理画面からも Xwayland のメモ帳で日本語の文書を上書き保存 |
| PASS | 文字の表示 | Wine 9 と 11 で Linux の Noto CJK を使用。GDI で 100～200% の 5 段階と設定の復元を確認。DirectWrite の 32 / 64 bit 各 12 行で 1 行 36 文字の欠字と画素を検査。全アプリで同じ見た目になる保証はない |
| PASS | 7-Zip 26.06 | 32 bit EXE・64 bit MSI で導入。本体を起動候補に自動表示し、圧縮と展開後の内容を比較 |
| PASS | ゲーム | Windows 版 SuperTux と OpenTTD の同時起動、操作と保存。追加のユーザー名前空間を使えない条件でも確認 |
| PASS | ディスク読み取りの比較 | Wine 9 と 11 で CrystalDiskMark 9.0.3 付属の DiskSpd を使い、一時ファイルを各 4 回測定。Wine 単独、WinHarbor 経由とも全回で `O_DIRECT` がなく、観測区間の `read_bytes` 増加は 0。SSD の性能や健康状態は判定していない |
| PARTIAL | Windows 版 Claude 19.9903.1.0 | テスト用リンクが Chrome から既存の Windows アプリに 1 回届き、無効なコードが拒否された。通常の終了要求後は常駐。GNOME の通知領域からは 2 回連続で終了し、元の受け取り先を復元。確認後の個別停止でも同じ環境のメモ帳を維持 |
| PARTIAL | Windows 版 Discord 1.0.9273 | 通信を遮断し、保管したセットアップと更新用ファイルから導入。本体の起動、停止、再起動、一覧の復元を確認 |
| NOT_RUN | 実アカウントでの認証 | ログイン、メッセージ送信、通話、Claude による文書の編集 |

Xbox の確認範囲は、模擬カタログでの別配布版の検索と、Wine の cmd.exe での引数検査です。Xbox PC アプリ、Gaming Services、PC Game Pass のゲームはこの検査で動作を確認できません。

### Windows 版 LINE の本体確認

セットアップの終了、警告の検出、実際の本体起動、アカウントでのログインを別々に判定しました。下表の SHA-256 は今回の入力です。プログラムの自動テストは LINE の利用規約に同意せず、本体を起動する追加検証では、個人用の保存先、アカウント、連絡先を使っていません。

| 対象 | SHA-256 |
| --- | --- |
| `LineLauncher.exe` | `1114d1ba8187ee399ff5044f93f025ce239d1c47a149c2bb66565113bc8ef7fe` |
| `26.7.0.4043/LINE.exe` | `a4110992bdd7199005c5e4ded02202f1a1279b82680163efa9c8ccc344bb6ac7` |
| Wine 11.0 の `system32/crypt32.dll` | `5f972f65383809289fe475e3a07a30907068239e4489a8f72d9415b2427e2e5b` |
| 旧 x86 セットアップ 71,661,888 バイト | `5674e72991619883f4e9450490c789b9a23d40a50191d1804150a8b56c852d7e` |

- **FAIL**　署名確認済みの本体入りパッケージから取り出した x64 版を、ネットワークを遮断した一時 HOME と Xvfb で確認しました。Wine 11.0 の Windows 11 設定で、本体の直接起動とインストール先を登録したランチャー経由の両方で `CRYPT32.dll` の `NO_SIGNATURE` を再現しました。警告の表示には認証操作を必要としませんでした。Wine 9.0 の Windows 10 設定では、先に Themida の `Wrong DLL present` が出ました。
- **PARTIAL**　旧 x86 版だけは、別途利用者の同意を得た上で、個人用ファイルを隔離し、通信できる一時環境に導入しました。9.1.3.3383 は日本語のログイン画面に進みましたが、入力前から一時的にログインできない旨の表示がありました。エラーの原因は特定できていません。製品には同梱せず、自動で切り替える機能もありません。
- **NOT_RUN**　実アカウントへのログイン、QR 認証、トーク、通話、更新、Chrome 拡張機能のインストールと動作確認。

## 2.4.2 の検証範囲

Ubuntu 24.04.5 LTS x86_64 で検証しました。以下は今回の結果です。過去のリリースで確認した他製品の動作は含めていません。

| 状態 | 対象 | 確認したこと |
| --- | --- | --- |
| PASS | `make check` | ビルド、Ruff、ShellCheck、単体テスト 265 件。模擬ランタイムを含む |
| FAIL | LINE の小型版をそのまま起動 | Wine 9.0 と 11.0 で `gdiplus.dll` の `NO_SIGNATURE` を表示。閉じると終了値 255 |
| PASS | LINE の案内と再試行 | 両方の Wine で `test-line` の処理を実行。旧登録の再利用、ログの再読込、指定環境での起動、日本語の使用許諾画面までを確認 |
| PASS | 実際のダウンロード | 別の一時ホームで Wine 11.0 を使用。GIO で開いて「取得して開く」を押す方法と、CLI で先に取得してから起動する方法の両方で、公式の本体入りセットアップを確認 |
| PASS | デスクトップ | Nautilus 46 の右クリックから LINE の案内、キャンセル、通常の EXE と MSI、既定の維持。GTK 94 項目と初回のメニュー登録 |
| PASS | Windows プロセス | ビルドし直した EXE・MSI で Wine 9.0、11.0、両者併用の各 37 項目。子・孫プロセス、別環境との同時実行、テスト用のログインリンクを含む |
| PASS | 2.4.1 からの更新 | アプリ、環境、ショートカット、既定値、実行中のジョブを維持。自動連携中の更新を拒否し、元の受信先に戻った後に更新 |
| PARTIAL | LINE 本体の検索 | 配布物のファイル名を確認し、テスト用の PE で候補表示と登録、リンクの除外を検証 |
| NOT_RUN | LINE の使用許諾後の処理 | インストールの完了、本体起動、ログイン、通話、メッセージ、更新。使用許諾への同意は自動化しない |

## 2.4.1 の検証範囲

2026 年 12 月 16 日、Ubuntu 24.04.5 LTS x86_64 の一般ユーザーで確認しました。Windows アプリは Wine で起動し、GUI の検証には主に Xvfb を使いました。実機のディスプレイ上の操作は含めていません。

| 判定 | 対象 | 確認した内容 |
| --- | --- | --- |
| PASS | `make check` | ビルド、Ruff、ShellCheck、単体テスト 254 件。模擬ランタイムを含む |
| PASS | 実 Wine 9 と 11 | 32 / 64 bit、EXE、MSI、親の終了後の子と孫、並行起動、個別停止、Wine Mono と Windows Forms |
| PASS | ファイルを開く | Nautilus から EXE・MSI を実行。Windows 版 Discord のセットアップに対して追加の確認画面を表示し、キャンセル時には実行しなかった |
| PASS | Windows 版 Discord | 1.0.9273 と 1.0.9274 のオフライン試験に加え、両方の版で実際に通信し、日本語のログイン画面を起動時と再起動時に確認 |
| PASS | Windows 版 Claude | 終了要求で画面だけ閉じる動作、確認のキャンセルと再表示、アプリ内からの終了、確認を経た停止、同じ環境のメモ帳の継続を確認 |
| PASS | Chrome と Windows 版 Claude | 専用のブラウザープロファイルでテスト用リンクを渡し、Windows 版を閉じた後に元の受け取り先に戻った |
| PASS | Ubuntu の通知領域 | GNOME Shell 46 と AppIndicators で「終了」を 2 回続けて操作し、各回の終了と元の設定への復元を確認。同じ環境でメモ帳を開いたまま WinHarbor から Claude だけを停止できた |
| FAIL | stalonetray 0.8.3 | `test-tray-repeat` で 2 回目にメニューを開けなかった。再試験では初回から開けず、X11 の `BadWindow` も記録した。WinHarbor の表示・停止ボタンは別に検証 |
| NOT_RUN | 実アカウントの認証と機能 | Discord のログイン後の操作、通話、メッセージ送信、Claude の実認証とファイル編集は未検証 |

Discord の初期実装では、配信先の誤りによる HTTP 403 と、別の版の更新ファイルが必要なときに受信が完了しない問題を確認しました。公式の配信先に合わせ、インストーラーは選んだものを使い、2 版の重複しない更新候補を事前取得する方式で再検証しました。1.0.9274 の初回起動では、準備済みのファイルを適用した後に更新確認が一度タイムアウトしました。Discord の自動再試行で表示され、再起動時には同じタイムアウトは発生しませんでした。新しい版や後から追加される機能の取得は Discord 側が行うため、すべての更新の完了を保証できません。

## 2.4.0 で検証した構成

| 項目 | 実際の構成 |
| --- | --- |
| OS | Ubuntu 24.04.5 LTS、x86_64、一般ユーザー |
| 本体 | WinHarbor 2.4.0、Python 3.12.3、PyGObject 3.48.2、GTK 4.14.5、libadwaita 1.5.0 |
| Wine | Ubuntu `9.0~repack-4build3` の wine64 と wine32:i386、WineHQ `10.0.0.0~noble-1` と `11.0.0.0~noble-1` の amd64 と i386 |
| デスクトップ | Xvfb、Nautilus 46.4、Dolphin 23.08.5、desktop-file-utils 0.27、Weston 13.0.0、Xwayland 23.2.6 |
| Steam | Flatpak 1.14.6、Flathub 版 com.valvesoftware.Steam 1.0.0.87。通常のデスクトップで起動前の機能検査、通信を分離したテスト環境でサインイン画面まで |
| ゲーム | Heroic 2.22.4（amd64 deb の一時展開）、Windows 版 SuperTux x86 と OpenTTD x64 |
| ブラウザー | Google Chrome 158.0.8127.88、日本語、独立したプロファイル、xdg-desktop-portal 1.18.4 |
| 検証用 Windows バイナリ | MinGW-w64 向け GCC 13.2.0 の POSIX 版、wixl 0.103 |
| GPU | NVIDIA GeForce RTX 5060 Ti（595.99.02）と Ryzen 9 9900X 内蔵 Radeon。Direct3D の指定テストは NVIDIA で実行 |
| 静的検査 | Ruff 0.17.7、ShellCheck 0.9.0、desktop-file-validate |

WineHQ 版の検証用ファイルはリポジトリの署名付き InRelease とパッケージインデックスを照合し、対象パッケージの SHA-256 を確認して一時展開しました。Ubuntu の開発ツール、Dolphin と Weston もパッケージ情報の SHA-256 と照合して一時展開しました。これらのファイルは配布物に入りません。

## 検証で判明した問題と対応

- 2.4 の初回操作テストは「フォルダー」の追加後、従来の座標で「実行状況」を開き、「アンインストール」が見つからず失敗しました。表示された「設定」の位置をアクセシビリティ情報から取得するよう修正し、初回の追加から削除、再追加までやり直しました。
- 「表示」の追加検査で、確認ダイアログに応答シグナルを送っただけではダイアログが画面に残り、後続の画面検査に失敗しました。実際のボタンを選択し、ダイアログが消えたことも確認するようテストを修正しました。
- ウィンドウマネージャーのない仮想画面では、Claude の通常終了を確認できなかった試行があります。Ctrl+Q の後もアプリが残りました。Openbox と stalonetray を使い、実際の「ファイル」→「終了」で再検証しました。終了後にトレイの後片付けで X11 の `BadWindow` が記録されました。
- 2.4 の Windows Forms、IPA フォント、Wine 11、Dolphin の検査では、操作の途中で呼び出し側が終了値 143 で停止した回がありました。終了記録のない回は成功に含めず、同時に動かす検証を減らし、最初から再実行しました。
- 日本語用のフォントを IPA に限ったとき、Wine 11 で GDI の検査に合格しても DirectWrite では一部の行で 36 文字中 24 文字が欠けました。Noto CJK を追加した構成を別に検証しました。追加画面のキャンセルでは応答シグナルだけで画面が閉じなかったため、実際のボタンを押して閉じる手順に直しました。
- 開発中のブラウザー連携の検証で、親の終了後に処理が残り、45 秒以内の復元を確認できなかった回があります。後片付けによる復元は成功に含めていません。再検証では期限を変えず、アプリの終了と元の関連付けへの復元を検査しました。
- Wine 9 で DiskSpd の 3 回目を観測中に `/proc` のファイル記述子を読めず、検証を中断しました。状態文字だけでは終了を確定できないため、対象のファイル記述子から終了を確認するよう観測側を修正しました。生存中のプロセスでのアクセス拒否は引き続き失敗とし、Wine 9・11 とも 1 回目からやり直しました。
- 公式の CrystalDiskMark 9.0.3 x64 で、画面を開けたのに閉じると終了値が 2 になりました。通常終了を期待した最初の検査は失敗です。Wine 11 の直接起動でもウィンドウの終了要求で 2、Alt+F4 で 115 をそれぞれ 2 回確認しました。値を 0 に置き換えず履歴に残します。画面の確認と正常終了は別の判定です。

### CrystalDiskMark の表示と終了

公式の通常版インストーラーの SHA-256 は `1a255154e116a533f86535bc362f101e32d6171604cde9b6b554335856917e5e` です。名前だけを `CrystalDiskMark9_0_3Ads.exe` に変えて、ファイル名だけではセットアップを識別しづらい場合を試しました。広告付きの配布物そのものは実行していません。通信を切ったテスト環境に導入し、「本体を探す」から 64 bit 版を登録、起動しました。インストーラーをもう一度実行する必要はありませんでした。

| 表示サイズ | 比例拡大した場合の予想 | WinHarbor 2.4.0 | Wine 11 単体の新規環境 |
| --- | --- | --- | --- |
| 100% | 480 × 320 | 480 × 320 | 480 × 320 |
| 125% | 600 × 400 | 600 × 400 | 600 × 400 |
| 150% | 720 × 480 | 720 × 480 | 720 × 480 |
| 175% | 840 × 560 | 720 × 484 | 720 × 517 |
| 200% | 960 × 640 | 960 × 639 | 960 × 639 |

ウィンドウのサイズがすべての倍率で比例するという予想は外れました。WinHarbor と Wine 単体のサイズが常に一致するという追加検査も失敗しました。175% では、Wine 単体で日本語が □ になったメニューが 2 行に折り返し、WinHarbor では日本語で 1 行に収まっていました。どちらでも幅は 150% と同じです。[アプリ自身の拡大率の段階](https://github.com/hiyohiyo/CrystalDiskMark/blob/master/DiskMarkDlg.cpp#L550-L560)も影響します。数値は初期表示のまま確認し、この画面からドライブの測定は行っていません。

2.3.0 で作成した日本語環境を同じ場所で 2.4.0 に引き継いだ場合も試しました。次の通常起動で未登録だった代替書体の設定 16 件が補われ、100% の画面は更新前後とも 480 × 320 でした。125% と 175% に変え、「サイズと輪郭を元に戻す」の処理で 480 × 320 に戻りました。この比較では 2.3.0 でも日本語が表示されていました。特定の利用環境でのすべての表示不具合を再現できたわけではありません。

### 2.3 までの変更

- 2.2 では既定を切り替えても、デスクトップのポータルが覚えていたアプリを Chrome が開きました。以前の版で誤転送を再現し、2.3 で両方を切り替えました。初期の試験では既存ウィンドウへの到着直後に環境を停止し、転送処理が正常終了する前に中断した例がありました。現在は転送プロセスの終了も確認してから停止します。
- Wine 9 の `cmd.exe` では `cd /d` が成功しても同じ行の `|| exit /b 1` が実行され、Xbox 用の処理に進みませんでした。次の行で `if errorlevel 1` を調べるように変更し、正常時と移動失敗時の両方を検査しました。
- Microsoft 製品の検証テストで、作成直後のレコードと表示用のランタイム名やパスを付けた一覧を比較したため、署名検証後に失敗しました。現在は同じ一覧を前後で比較し、Prefix が作られていないことも確認します。
- 監視が終了を記録した直後、ログのロックを解放するまでの間に終了待ちが戻る場合がありました。セッション全体を待つときはロックの解放まで確認します。
- ログイン用リンクの既定が Linux 版のままだと、Windows 版を起動しても Chrome から Linux 版に戻りました。連携の許可と既定の変更を分離し、対象の起動中だけ変更します。設定の反映途中に終了した場合の復元も検査します。
- Ubuntu の通常のユーザーセッションで管理版 Steam と同じ起動条件を試すと、`bwrap` の UID マップ作成が拒否されました。開発用プロセスから同じ操作が通るため、通常のユーザーセッションでも確認しました。Flathub 版では子プロセスの生成が通りました。
- ゲーム用 DLL の一時マウントにも同じ制限がかかりました。専用フォルダーの経路を追加し、両方で実際の描画とゲームの動作を調べます。最初の追加検査では Direct3D 10 の入口の `d3d10.dll` を検査して失敗しました。DXVK の対象である `d3d10core.dll` の実際の読み込み元も検査するように修正しました。

- 配布物のスクリプトをダブルクリックするとエディターが起動する場合があったため、ファイルマネージャーから実行できる ELF 形式にしました。実際に展開したものを開いて確認します。
- CRLF で保存された既定アプリの設定で、`xdg-mime` のシェル実装が元のアプリを認識できない場合がありました。事前に GIO から受け取り先を取得し、設定後は新しいプロセスで有効性を再確認します。改行、コメント、ほかの設定を維持し、後から別のアプリが選ばれた場合も検査します。
- 初回の仮想 PC 検査はテスト用イメージを作る `mmd` がなく停止しました。Ubuntu の `mtools` を SHA-256 と照合して作業専用の領域に展開し、再実行しました。

### 以前の版で調査した問題

- Wine 9 の `winecfg -v` が版名を標準エラーに出したため、照合時は標準出力と標準エラーの両方を読みます。初期化の終了後にレジストリファイルも検査します。
- WineHQ 11 の初回起動で Mono の取得ダイアログが待機したため、`wineboot -i` の実行時だけ Mono / Gecko の自動取得を抑えました。アプリの起動時にはこの抑制を引き継ぎません。
- 日本語ロケールで 7-Zip の文字とメモ帳の本文が四角で表示されました。新規 Prefix 内のフォント候補と、メモ帳の最初の本文フォントを調整し、メニュー、ファイル名、本文の字形を画面で確認しました。既存環境の再設定時に上書きしないことはテスト用 Runtime で確認しました。
- 仮想画面では物理 GPU のない状態で Xwayland が NVIDIA の EGL を読み込んで終了しました。テスト用 Weston だけに [Xwayland の描画テスト設定](https://manpages.debian.org/bookworm/xwayland/Xwayland.1.en.html) と Mesa の指定を加えました。通常の起動時にはこれらのテスト設定を使いません。
- 環境の作成画面でビット数の補足が省略されたため、選択肢と説明文を分けました。空の環境名でエラーを発生させ、入力を直して作成を押すと、エラーが消えて初期化の進捗が表示されることも確認しました。
- 日本語を含む場所から SuperTux を開くと `No Unicode translation` で終了し、英数字の場所からは起動しました。管理版 Wine のゲーム起動時に、実行ファイルとの対応を検査した短いフォルダー名を使います。短縮名が別ファイルを指すケースと確認中のファイル変更は単体テストに含めました。
- GTK と CLI で同時に初回起動したときのスキーマ作成を直列化し、既存カタログの読み取りでは不要な書き込みを避けました。
- Claude Setup の失敗履歴から、`0x800B0003` の診断を確認しました。元のエラーが起きたのは転送完了後です。元のインストーラーの署名検証を無効化する処理はありません。

## 2.4.0 の結果

WinHarbor 2.4.0 の確認結果です。各行の件数は検証スクリプトの確認点です。共通の処理を含むため、件数は合算していません。

| 判定 | 対象 | 確認できたこと |
| --- | --- | --- |
| PASS | ビルドと配布 | Ruff、ShellCheck、再ビルドの一致、ZIP の CRC、チェックサム、マニフェスト、展開後の導入・起動・削除など 7 項目 |
| PASS | 単体テスト | 234 件。ログイン用リンクの振り分け、記憶された選択の保護、途中で中断した場合の復元、引数、同時操作、移行、署名検証失敗時の保護など。模擬ランタイムを含む |
| PASS | 実 Wine | システム版、通信を分離した 9・10・11、9 と 11 の同時利用で各 37 項目。EXE、MSI、親終了後の子・孫、cmd.exe、同時起動、環境の分離、Unicode、停止と復元、独自の URL Protocol |
| PASS | GTK・ファイルマネージャー | GTK 94 項目、初回の導入と削除 6 項目、Nautilus 7 項目、Dolphin 5 項目。仮想画面上で右クリックから実際の Windows 側の処理まで検査 |
| PASS | フォルダーと文書 | Wine 9・11 で各 17 項目。H ドライブ、パスの変換、日本語・空白・記号のある文書の上書き、GIO と既定の保存、画面からの表示設定 |
| PASS | Windows 版 Notepad++ 8.9.9.1 | Wine 9・11 で各 6 項目。x86 と x64 で Linux 上の UTF-8 文書を開き、編集・保存して個別に終了 |
| PASS | 日本語入力 | Wine 9・11 で各 9 項目。X11、IBus 1.5.29、Mozc 2.28 で変換・確定。両ビット数の Notepad++ から保存した文書をバイト単位で照合 |
| PASS | アプリの表示・停止 | Wine 9・11 で個別停止各 4 項目。画面は Xvfb 単体で各 7 項目、Openbox を併用して各 8 項目。既存のウィンドウの選択、最小化からの復帰、キャンセル、確認後の強制停止、別アプリの保持 |
| PASS | 通知領域の Windows 版 Claude | 5 項目。通常の終了要求後の常駐、手動での画面の復元、「ファイル」→「終了」からの通常終了と受け取り先の復元 |
| PARTIAL | Windows 版 Claude の終了 | 通常の終了要求ではプロセスが残った。検証専用の環境では確認後の個別強制停止で終了し、ログイン用リンクの元の受け取り先を復元 |
| PASS | フォント | Wine 9・11 で各 6 項目、システムの日本語フォントを見せず IPA を追加した構成で各 7 項目。100～200% の 5 段階と復元を確認 |
| PASS | DirectWrite とフォントの追加画面 | Wine 9・11 の 32 / 64 bit で各 12 書体名を検査。Linux の書体で各 2 項目、既存環境に Noto CJK を追加して各 3 項目、追加画面で各 4 項目 |
| PARTIAL | CrystalDiskMark の導入と表示 | 通常版の本体を検出、登録、起動。日本語メニューと数値を 5 段階で確認 |
| FAIL | CrystalDiskMark のウィンドウサイズと終了 | 175% と 200% で比例拡大の予想と一致せず。175% で Wine 単体との高さにも差があり、閉じたときの終了値も 0 にならなかった |
| PASS | キャッシュの比較 | Wine 9・11 で Win32 による読み書きと、CrystalDiskMark 付属の DiskSpd 読み取りの比較を各 2 項目ずつ実行。SSD の健康状態や書き込み性能は測定していない |
| PASS | 一時的なログイン連携中の更新保護 | 2.2 と 2.3 から各 3 項目。連携中は拒否し、アプリ終了後に元の設定を復元、別アプリが起動中のまま更新 |
| PASS | 更新 | 一時 HOME で 2.1.0、2.2.0、2.3.0 から各 4 項目。実行中の親、登録、ショートカット、設定と元の C ドライブを維持 |
| PASS | 署名付き MSIX | 公式 Claude MSIX の確認・登録、改変コピーの拒否、再度開く操作とログイン設定など 18 項目。過去のセットアップ失敗にはテスト用の履歴を使用 |
| PASS | Chrome → Windows 版 Claude | 上記 18 項目を含め、記憶済みのポータル経由で 37 項目、直接の経路で 33 項目。既存の 19.9903.1.0 のログイン処理がテスト用リンクを 1 回だけ受信し、対応する認証要求のない値を拒否。通常のリンクと終了後の宛先は元のアプリ。Linux 版は受信記録用の代役 |
| PASS | ほかの Windows アプリでの受け渡し表示 | 4 項目。実 Wine 上の検証用 EXE が通知を受け取り、設定画面と一覧が自動で更新され、終了時に戻った |
| PARTIAL | Claude のログイン | 受け渡しを確認。実アカウントの認証完了・ログイン後の操作は未検証 |
| PASS | Wine Mono | Wine 9・10・11 で各 4 項目。未導入時の検出、MSI 検証と導入、二重導入の拒否、Windows Forms のキー操作と日本語の保存。Wine 11 では画面からの復旧も 4 項目 |
| PASS | Microsoft 公式の依存ソフト | 5 項目。Visual C++ v14 と .NET Desktop Runtime 10 の各 x86 / x64 を取得し、署名、タイムスタンプ、失効情報、保存後の SHA-256 を検証。インストーラーの未実行も確認 |
| PASS | Weston と Xwayland | Wine 9、11 で各 4 項目。日本語文書の表示、キー入力、保存内容、停止 |
| PASS | 7-Zip 26.06 | x64 MSI と x86 EXE の各 3 項目。アーカイブ作成・復元と GUI 表示 |
| PASS | Direct3D | 一時マウント 17 項目、専用フォルダー 18 項目。GPU の選択、32 / 64 bit の D3D 8・9・10・11・12、通常アプリとの併用、14 DLL の内容保持と終了処理 |
| PASS | ゲームの導入 | MSI からゲームを追加し、ゲーム一覧から同じ環境で 32 bit EXE を開くまで 6 項目。テスト用インストーラーで確認 |
| PASS | Windows ゲーム | 一時マウント可・不可で各 5 項目。32 bit 版 SuperTux のステージ移動、64 bit 版 OpenTTD の地図生成と保存、同じ環境での同時実行 |
| PASS | ゲーム検索 | 10 項目。模擬目録と検証用 EXE で、Xbox のタイトルからの再検索、手動選択、ファイルの所属、誤起動の防止を確認 |
| PASS | Heroic 経由の起動 | 3 項目。実際のクライアント、手動追加した Windows 版 OpenTTD、マップの生成と保存。ストアでの認証は対象外 |
| PASS | Heroic と GE-Proton | 5 項目。UMU と Steam Linux Runtime 4 を使用。日本語パスから起動して同じゲームで保存。Linux 版 Steam へのログインは含まない |
| PASS | Steam のサインイン画面 | 通信を遮断した一時環境から `games steam` を実行し、実際の Flatpak 版クライアントの 700 × 440 のウィンドウを確認 |
| PASS | Steam の起動前の確認 | 通常のユーザーセッションで導入済みの Flatpak 版を選び、ネットワークを切った状態でポータル経由の子プロセス作成に成功 |
| PASS | アプリの絞り込み | テスト用の 1,000 件で最初の 60 件を描画し、追加表示、全体からの検索、入力中にデータベースを読み直さないことを検査 |
| PASS | 登録済み Steam ゲームの検索 | 1,000 件の模擬目録で 1 件だけを読み、20 回の所要時間を記録。Steam 自体やゲームの起動時間を含まない |
| PARTIAL | Steam のゲーム | テスト用ライブラリの識別と正しいクライアントへの起動引数を検査。実アカウントでの Steam ゲームの起動やプレイは未検証 |
| PASS | ローカル仮想 PC の基盤 | 7 項目。KVM、UEFI、仮想 TPM、専用ディスク、重複起動の拒否、ACPI 終了と状態保持、Xbox とゲーム用の読み取り専用 CD、起動中のメディア交換と使用中の保護 |
| PASS | Xbox 用の起動ファイル | Linux 版 PowerShell で 5 項目。Start メニューと起動先を模擬。Wine 9・11 の cmd.exe で引数と異常時の停止を各 4 項目。Windows 版 PowerShell は引数記録用 EXE に置換 |
| FAIL | XboxInstaller.exe の Wine での直接実行 | Microsoft の署名を検証した x86 版が Wine 11 で終了値 255。Wine Mono 10.4.1 を加えても Windows.Foundation.UniversalApiContract またはその依存先がなく、終了値 1。通常の操作ではこの PC にある別配布版の検索と手元の Windows を案内 |
| BLOCKED | Windows 11 と Xbox PC アプリ | 利用者の Windows 用メディアがなく、ゲスト OS の導入と Xbox PC アプリ、Gaming Services、PC Game Pass タイトルの動作を検証できなかった |
| NOT_RUN | アカウント・実機など | 実際のサービスへのログイン、購入、ゲーム機器、音声、ほかの入力方式や Wayland での IME、Windows への依存ソフトの導入で利用規約への同意が必要な操作 |

### 試験時に起きたことと制約

- 2.4 の最初の Steam 検査では、事前検査用のプロセスが消える前に確認したため、起動前にテストが停止しました。次の試行で一時 HOME を指定しましたが、Flatpak のラッパーが初期設定の移行後にデスクトップのポータルから再起動し、通常のユーザー領域を参照しました。仮想画面への接続に失敗して終了し、通常の Steam の起動ログ、設定、キャッシュなどが更新されました。ログイン操作はしていません。この再起動後の通信の有無は確認できません。以降はテスト全体を個別の環境に入れ、仮想画面でのドライバーの初期化失敗や D-Bus 接続先の不足を解消した後、外部通信と通常のホームへの経路を遮断したままサインイン画面まで確認しました。
- 2.3 の最終候補を並行して確認した際、GTK と Wine 10 の試験で呼び出し側が終了値 143 で停止し、最終結果の記録が残りませんでした。この 2 回は成功に含めず、同時実行数を減らして検査を最初からやり直しました。
- XboxInstaller.exe（SHA-256 `ba30ea16cd8fbd9209d40ae193206ad00f042d100524cf310982c33369325ca2`）は、署名とタイムスタンプ、失効情報を確認した後、通信を分離した一時環境でのみ試しました。通常の起動方法では Wine で直接実行する前に、この PC にある別配布版を探すか、手元の Windows を使うよう案内します。`open --original` で起きたエラーの詳細は[互換性とトラブルシューティング](COMPATIBILITY.md)に記載しました。

- 2.2 の実クライアント試験で、仮想画面上の Steam がグラフィックス関連のエラーによりクラッシュ報告を 1 件自動送信しました。クライアントの記録には送信成功と応答 `Discarded=1` がありました。送信内容や受信側の保存・削除状況は確認できません。アカウントへのログインやゲームの購入・インストールは行っていません。画面検出の最初の自動判定ではログイン画面のタイトルを取得できず、別途 `xwininfo` で `Sign in to Steam` のウィンドウが表示状態であることを確認しました。

- 2.0 の Steam の初回更新テストで、GLX のない仮想画面上のクライアントが異常終了しました。専用の一時 HOME を使い、サインインしていない状態でしたが、Steam は Valve へクラッシュ報告を 2 件自動送信しました。応答は 1 件受理、1 件破棄です。以後の Steam 検証ではネットワークを分離し、GLX ありでログイン画面を確認しました。管理版は X11 の情報を取得できる場合に GLX の有無を確認するよう変更し、GLX が無効な画面では Steam に起動を依頼しないことを確認しました。通常の Steam は外部に通信します。
- 初期のゲーム試験ではタイトル画面が入力待ちになり、自動操作がタイムアウトしました。ステージ開始操作を明示し、プレイ中の表示と背景の移動を照合します。
- Nautilus 46.4 が仮想画面上で `gtk_css_node_insert_after` の警告を出しました。対象プロセスは Nautilus です。EXE と MSI の選択から Windows で生成されたファイルまで照合しましたが、ほかのテーマや画面設定での表示は未確認です。
- Xwayland の終了時に `Broken pipe`、一時 HOME で IBus やオーディオデバイスの警告が出る場合があります。各テストはウィンドウの存在だけでなく、宛先、終了状態、生成物などを照合します。実際の GNOME / Plasma セッションすべての組み合わせを確認したものではありません。
- Windows の仮想 PC は Wine と別の環境です。GPU パススルー、Windows 専用ドライバー、カーネル型アンチチートへの対応はありません。ゲーム、製品、サービスごとの制約は [互換性](COMPATIBILITY.md) にまとめています。

## 2.10.1 の検証範囲

- `tests/test_resolve.py` で対象アプリと環境の判定、ファイルの改変やリンク、マウント失敗、起動オプションの分離を検査します。`tests/update_ui.py` では利用者が選ぶまで準備も起動もしないことを確認します。
- 実機では Windows 版 Resolve 21.2.2、Wine 11、RTX 5060 Ti、X11 で検証。別の検証環境で新規プロジェクトとタイムラインを作成し、DNxHR のテスト動画を読み込みました。GPU 検出ログだけで判断せず、再起動後のプレビュー、再生位置の変化、カット、保存を確認。3 秒のテスト動画を ProRes 422 HQ（1920×1080、24 fps）で書き出し、全 72 フレームを再度デコードしました。Xvfb のソフトウェア描画では CUDA と OpenGL の連携を検証できません。
- H.264 Master は未対応。OpenNI2 の libPS1080 でファイル記述子が 1024 以上になるとプロセスが終了する問題と、Windows Media Foundation のエンコーダーが初期化に失敗する問題を分けて検証します。前者の対策は、該当ドライバーの SHA-256 が一致した場合に限ります。

## 2.10.2 の検証範囲

- Resolve の起動を、開発端末と通常のデスクトップの両方で確認します。Ubuntu 24.04 で bubblewrap が権限エラーを返す場合は、ファイルマネージャーの「別のアプリケーションで開く」からも確認してください。プロジェクトマネージャーが開き、ログに CUDA の選択が記録されること、実行中の Resolve が検証済みの ucrtbase.dll を読み込むことを確認します。
- 専用フォルダーの DLL が改変された場合は起動を中止し、元のアプリと既存ファイルを維持します。動画形式ごとの対応状況は [互換性](COMPATIBILITY.md) を参照してください。
