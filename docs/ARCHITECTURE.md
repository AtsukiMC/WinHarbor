# WinHarbor の設計

## 対象と技術選定

ファイルマネージャー、管理画面、コマンドラインのどこから開いても、WinHarbor は同じアプリ一覧を参照し、共通の手順で起動する。

通常の Windows アプリは x86_64 Linux 上の Wine で実行する。複数のアプリで一つの環境を共有し、設定が競合する場合は専用の環境を使う。ゲームの起動は Steam や Heroic に、ブラウザーでの認証は Linux のブラウザーに引き渡す。Windows 本体が必要な機能は、別途用意した Windows で実行する。

| 比較した構成 | 判断 |
| --- | --- |
| Python 標準ライブラリ、PyGObject、GTK 4、libadwaita | 採用。SQLite、ファイルロック、プロセス起動、ZIP 配布を標準ライブラリで扱え、デスクトップのファイル選択、テーマ、キーボード操作を利用できる。GUI 関係の import は必要なときに限る |
| Rust と GTK / Qt | ネイティブ配布には利点がある。今回の負荷の中心は Wine とディスク処理で、ランタイムや UI のバインディングを含むビルド環境を増やす利点は小さいと判断した |
| ブラウザー UI と常駐サービス | 複数端末から操作する用途には適する。今回のローカル運用では待ち受けポートも常駐プロセスも必要ない |
| 設定ファイルと SQLite | ファイル単位の同時書き換えを避け、登録の一意性、関連付け、実行履歴を短いトランザクションで扱える SQLite を採用した |

管理画面は [GNOME のサイドバー](https://developer.gnome.org/hig/patterns/nav/sidebars.html) と [グループ化されたリスト](https://developer.gnome.org/hig/patterns/containers/boxed-lists.html) に沿って構成した。画面が狭いときはサイドバーを折りたたむ。Wine の確認、実行ファイルの検索、ハッシュ計算などはバックグラウンドで行い、GTK 操作はメインループに戻す。

## コードの配置

| ファイル | 責務 |
| --- | --- |
| `__main__.py`、`winharbor/__init__.py` | プログラムの入口、バージョンとデスクトップ ID |
| `winharbor/cli.py`、`cli_parser.py`、`cli_commands.py` | コマンドの解釈、JSON、進捗、終了値、ファイルマネージャーからの振り分け |
| `winharbor/common.py` | ユーザー権限とパスの検証、PE・MSI の識別、ファイルの同一性、ロック |
| `winharbor/store.py` | SQLite の初期化、参照整合性、読み書きとスキーマ版の確認 |
| `winharbor/apps.py` | 登録、設定、共有範囲の解決、導入済み EXE の候補検索 |
| `winharbor/start_menu.py`、`registry.py` | スタートメニューと App Paths から候補を読み、同じ C ドライブのアプリ本体に限定 |
| `winharbor/archives.py`、`portable.py`、`portable_view.py` | ZIP の事前検査、展開と登録、選択・確認画面 |
| `winharbor/environments.py` | Prefix の所有関係、ランタイム登録、排他制御、初期化、削除と復元 |
| `winharbor/wine.py` | Wine の検出、プロセス環境、Windows の版設定、EXE / MSI の実行、サーバーの待機・停止 |
| `winharbor/launch.py` | 起動時のファイル照合、アプリ別の[互換処理](ADAPTERS.md)、関連付けの準備 |
| `winharbor/app_list.py`、`dependency_view.py` | アプリ一覧と追加コンポーネントの画面 |
| `winharbor/i18n.py` | gettext による表示言語の選択。翻訳対象は表示文字列に限定 |
| `winharbor/log_storage.py` | 終了した実行ログの集計と利用者の選択に基づく削除 |
| `winharbor/jobs.py` | 実行要求、独立した監視プロセス、状態遷移、ログの収集 |
| `winharbor/processes.py`、`tools/windows.c` | 同じ起動に属するプロセスの確認、ウィンドウの表示・終了要求、個別の強制停止 |
| `winharbor/diskmark.py`、`tools/diskmark.c` | 既知の CrystalDiskMark と DiskSpd の照合、測定ファイルの直接 I/O と診断 |
| `winharbor/fonts.py` | 日本語書体の補完、環境ごとの DPI と描画方法、変更前の値の保管 |
| `winharbor/locations.py`、`drives.py`、`folder_view.py` | 既存のドライブからのパス変換、共通フォルダーの確認、ホームへのショートカット、文書の受け渡し |
| `winharbor/file_sets.py`、`file_set_view.py` | ファイルセットの保存と編集、登録先と実行ファイルの再確認、既存の起動処理への引き渡し |
| `winharbor/documents.py`、`document_view.py` | ファイルの種類と引数の検査、関連付けの編集と確認 |
| `winharbor/chooser.py`、`associations.py` | アプリ本体の選択、既定アプリの読み取りと共通の選択画面を表示する対象の決定 |
| `winharbor/downloads.py`、`file_support.py` | ダウンロード候補の読み取り、アプリが開けるファイルの推定、種類の提案 |
| `winharbor/inventory.py` | Wine レジストリの製品名・発行元・版の読み取り、依存ソフトの導入履歴 |
| `winharbor/desktop.py`、`winharbor/assets/` | ユーザー単位のインストールと削除、デスクトップエントリー、アイコン、CSS |
| `winharbor/mimeapps.py` | ユーザーが選んだ既定のアプリを保持し、WinHarbor が加えた部分だけを戻す |
| `winharbor/browser.py`、`protocols.py` | URL Protocol の検出、アプリごとの許可、起動時と終了時の切り替え、一般のログイン用リンクの受け渡し |
| `winharbor/portal.py` | OpenURI の呼び出し元別の選択を確認し、既存の自動選択だけを変更・復元する |
| `winharbor/line_setup.py` | LINE 公式セットアップの取得・照合、64 bit の環境選択、検証済みの本体と DLL の組み合わせの識別 |
| `winharbor/discord.py`、`discord_updates.py` | Windows 版 Discord の確認、専用環境の準備、配布ファイルの事前取得と本体の登録 |
| `winharbor/claude_links.py` | Windows 版 Claude 本体の照合、登録の復元、ログイン用リンクの受け渡し |
| `winharbor/preferences.py` | メニュー登録・削除と、ユーザーが明示的に選択するデスクトップ連携 |
| `winharbor/ui.py`、`dialogs.py`、`widgets.py` | 管理画面、操作ごとのダイアログ、共通部品 |
| `winharbor/workers.py` | 非同期処理の完了通知、UI の参照とアプリの寿命の管理 |
| `winharbor/file_prompt.py` | EXE と MSI の確認画面、初回ダウンロードの表示、ゲーム用設定、承認後の起動 |
| `winharbor/workspace.py`、`installers.py`、`play.py` | 環境準備、インストーラーの選択、ゲームの管理画面 |
| `winharbor/components.py` | 追加機能の配布元、サイズ、ハッシュ、展開、形式別検証、署名検証ツールの呼び出し |
| `winharbor/packages.py`、`redistributables.py` | 署名付きの Win32 MSIX / AppX の検証・展開と Microsoft の依存ソフトの取得 |
| `winharbor/wine_mono.py` | Wine の版に対応する Wine Mono の選択、既存製品との競合検査、導入後の確認 |
| `winharbor/diagnostics.py`、`icons.py`、`pe_resources.py` | セットアップとログの識別、混在する文字コードの処理、PE からのアプリ名とアイコンの読み出し |
| `winharbor/games.py`、`steam_runtime.py` | Steam のライブラリ、起動前の確認、ユーザー用 Flatpak の追加、Xbox のリンク |
| `winharbor/game_scan.py`、`heroic.py` | 指定フォルダーの検索、Heroic の導入済みゲームの検出と起動依頼 |
| `winharbor/graphics.py`、`game_files.py` | GPU の選択、DirectX の確認、一時マウントとゲーム専用フォルダー |
| `winharbor/pc.py` | 仮想 PC のディスク、UEFI、TPM、起動、読み取り専用 CD、状態と終了要求 |
| `winharbor/xbox.py`、`assets/Xbox.cmd`、`assets/Play.cmd` | Xbox PC アプリ、ストアの商品、導入済みゲームの起動依頼を Windows に渡す |
| `tools/launcher.c`、`tools/build.py` | Linux の実行ファイルの末尾に Python とアセットを ZIP 形式で格納し、マニフェストと配布物を作成 |
| `tools/`、`Makefile` | 配布物と検証用 EXE・MSI のビルド、テスト環境の準備 |
| `tests/`、`tests/fixtures/` | テスト、代替ランタイム、実際にコンパイルする Win32 検証プログラムと MSI の定義 |
| `build/`、`dist/` | 検証用の生成物と、ユーザー向けの成果物。いずれも Git の追跡対象外 |

`Wine.detect` がローダーとサーバーを一組として検出し、`Wine.session` は操作対象のディレクトリとアーキテクチャを結び付ける。`Jobs` は、対象の準備、起動、終了待ちを順に呼び出す。Wine のコマンド生成は `wine.py` に集約した。別のエンジンを扱う場合は検出・初期化・終了待ちの実装に加え、環境の整合性検査やカタログの版も見直す。Steam の Proton と QEMU のゲストにはそれぞれの管理方式を使い、Wine の Prefix として扱わない。

### X11 のクリップボード

Wine 11.0 では Windows アプリがテキストをコピーしても、Linux 側に前の内容が残ることがあった。上流の [a33000a6](https://list.winehq.org/hyperkitty/list/wine-commits%40list.winehq.org/thread/2QOVYXSRPW4VWEELPZE2WCUFUCZ6PXDC/) は、所有権の変更を X サーバーに即座に送る修正である。

`Wine.session` は 11.0 で `DISPLAY` がある場合だけ、クリップボードを扱う [Explorer](https://github.com/wine-mirror/wine/blob/wine-11.0/programs/explorer/desktop.c) に `explorer.exe:trace+synchronous` を指定する。Wine の[プロセス名で絞り込む設定](https://github.com/wine-mirror/wine/blob/wine-11.0/dlls/ntdll/unix/debug.c)と [X11 の同期処理](https://github.com/wine-mirror/wine/blob/wine-11.0/dlls/winex11.drv/x11drv_main.c)を使う。対象は Explorer の X11 通信全体なので、特にリモート X11 では遅延が増える可能性がある。通常のゲームやエディター本体には同期を指定しない。WinHarbor はクリップボードを監視せず、内容を記録しない。

## 操作画面と配布形式

日常操作は「アプリ」「ゲーム」「ファイルセット」「フォルダー」「実行状況」「設定」の 6 画面にまとめた。準備や環境の選択を経ず、最初のファイルから操作を始められる。実行ファイルの選択とドロップは同じ `Dialogs.open_path` に進む。アプリの行へ落とした文書は登録先の EXE に渡す。ファイル名をコマンドとして解釈しない。アプリ一覧は先頭 60 件から表示し、絞り込み時には取得済みの一覧を使う。取得する追加機能は「詳細設定」を閉じた状態でも名前と容量を示す。

セットアップ終了後は同じ環境の通常のインストール先を検索する。アーカイブの古い更新時刻が保持されることがあるので、Linux の inode 変更時刻が実行開始以降の EXE を候補にする。既に登録済みのファイル、組み込みの実行ファイルや既知のインストーラーは除く。通常はセットアップ名から末尾の版番号などを除き、製品名または実行ファイル名と一致する候補を優先する。文書を開く途中ではファイル形式を優先する。各グループを 8 件ずつ表示し、残りは「さらに表示」で確認できる。名前や時刻は出所の証明には使わず、「起動」や「一覧に追加」を選んだ時点で識別情報を照合する。

親の終了後も処理が続き、最初の検索結果が空なら、結果画面でジョブの終了を最長 5 分間確認する。自動での再検索は正常終了時の 1 回に限る。手動で指定した本体は同じ C ドライブ内の実ファイルか確認し、元の文書があれば本体の確認まで保持する。異常終了からの再試行では、後続のジョブ、登録内容、実行ファイルと文書を照合し、再度ユーザーに確認する。

配布物には小さな ELF ランチャーを付ける。ファイルマネージャーがスクリプトをテキストとして開く場合でも、実行権限付きの本体をダブルクリックで起動できる。`/proc/self/exe` の経路を取得し、`execv` で `/usr/bin/python3 -I` にファイルと元の引数を一つずつ渡す。ターミナル、デスクトップ、監視プロセスから同じ Python の ZIP を読める。コンパイラーは配布物の作成時だけ必要になる。

GTK の操作は [PyGObject のスレッドに関する指針](https://pygobject.gnome.org/guide/threading.html)に従ってメインループに戻す。終了時にもウィジェットが作業スレッドで解放されないよう、処理の完了までコールバックの参照を管理画面が持つ。並行作業中は [Python の循環参照の回収](https://docs.python.org/3.12/library/gc.html) をメインループ側で行い、最後の作業が終わると元の自動回収設定に戻す。通常の参照カウントは変えない。

### インストール済みアプリの検出

- 初回表示、一覧の更新、ウィンドウに戻ったときに、準備済みの環境をバックグラウンドで調べる。前回の検索が終わるまで重ねて始めず、画面が変わったら古い結果は描画しない。名前による絞り込みにはメモリー上の結果を使う。検索文字列にだけ Unicode NFKC 正規化と英字・仮名の表記ゆれの吸収を適用し、起動パスやファイルの同一性判定には使わない。
- 登録先が消えた場合は、別の EXE を自動で割り当てない。手動で選んだ移動先を保存する際に、登録情報、選択時のファイル識別情報、元の場所、実行中のジョブ、保存先の重複を再検査する。アプリの ID と保存先を保ち、起動許可や文書・ブラウザーとの連携をリセットする。
- 共通および現在のユーザーのスタートメニューから [MS-SHLLINK](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-shllink/6813269d-0cc8-4be2-933f-e96e8e3412dc) の `LinkInfo` を読む。1 環境あたり最大 4,096 項目、下位 6 階層、1 リンクあたり 64 KiB まで。Unicode がなければ ASCII または同じ環境の `system.reg` で識別できるコードページで復号する。リンクを実行せず、引数、ネットワークパス、環境変数による展開や相対パスには依存しない。
- [Windows の App Paths](https://learn.microsoft.com/en-us/windows/win32/shell/app-registration) も調べる。`system.reg` と `user.reg` の通常のキーと 32 bit ビューを読み、同じビューではユーザー登録を優先する。既定値がキー名と同じ EXE を指す絶対パスのときだけ候補にする。既定値で省略された `.exe` を補い、インストール先の大文字・小文字に違いがあれば一意な候補だけを採用する。フォルダーごとに 2,048 項目を上限に照合し、途中のリンクはたどらない。コマンド、引数、パスの展開、作業用の Temp フォルダーは対象外。1 ファイル 32 MiB、1,024 キーまでとし、レジストリの読み取り結果をキャッシュしても EXE は毎回確認する。
- 自動表示の対象は `Program Files`、`Program Files (x86)`、現在の Windows ユーザーの `AppData/Local` 配下にある実ファイルを指す単純なリンクや登録と、LINE、Discord の既知の保存先。PE を検査し、既に登録されたパス、非表示にしたパス、Wine 付属のツールや既知のインストーラーを外す。手動検索では従来のフォルダー走査も使い、非表示の項目を再登録できる。
- 候補は実行ファイルの識別情報と保存先の ID を持つ。登録前に再検査し、標準設定が変わっても元の保存先で開く。候補の非表示と登録の解除は実ファイルを消さない。非表示の記録は再登録時と環境の完全削除時に消す。ショートカット、既定のアプリ、起動許可は候補の検出だけでは変更しない。

### 文書を開くアプリの選び方

デスクトップエントリーを用途ごとに分ける。どれも Linux から利用者が選んだローカルパスを[独立した引数](https://specifications.freedesktop.org/desktop-entry/latest/exec-variables.html)で受け取る。

| エントリー | 起動先 | 動作 |
| --- | --- | --- |
| `WinHarbor.desktop` | `desktop [--quick] %f` | EXE やインストーラーの起動。既存の ZIP、テキストのオプションを維持 |
| `WinHarbor.Choose.desktop` | `open-with %F` | 文書の選択を保持したまま一覧かファイルの場所からアプリを選択。引数がなければ文書から選ぶ |
| `WinHarbor.App<ID>.desktop` | `desktop --app ID --document %f` または `%F` | アプリ別の選択。所有記録、拡張子、件数、アプリの変更を検査 |

表では共通の `io.github.winharbor.` を省略した。`open-with` は EXE の直接起動へ分岐しない。選択画面は先に表示し、既存アプリの検索を別スレッドで行う。ファイルの場所から選ぶ操作には、製品名の一覧、対応形式の推定、ダウンロード候補の検索を必要としない。選択に失敗した場合や別のアプリを選ぶ場合は、最初のファイルの識別情報を再確認し、権限を引き継がずに選び直す。

共通の選択画面の登録時に、ユーザーとシステムの `mimeapps.list`（デスクトップ別のファイルを含む）で明示した既定と [GIO が返す既定](https://docs.gtk.org/gio/type_func.AppInfo.get_default_for_type.html)を照合する。両者が一致した既知の形式だけを `MimeType` に載せ、既定のない種類に最初の候補として割り込むリスクを抑える。設定の読み直しはインストール時と連携の保存時に行う。デスクトップごとの自動選択は同一とは限らない。

1. すでに対象の種類を登録したアプリを先に表示する。次に、同じ環境の [Windows の SupportedTypes](https://learn.microsoft.com/en-us/windows/win32/shell/app-registration) に選択中の拡張子がすべてある場合を優先する。管理画面の従来の候補表示では既知のアプリ名も手掛かりにする。レジストリの指定があればファイル名だけの推測に優先し、`NoOpenWith` なら推奨しない。コマンド、引数や任意の MIME 型はレジストリから取り込まない。候補には起動権限を与えない。
2. 管理画面のダウンロード候補については、[GLib のユーザーディレクトリ](https://docs.gtk.org/glib/func.get_user_special_dir.html)からダウンロード先を取得する。未設定なら既存の `Downloads`、`ダウンロード` を順に調べる。無効にした場合、ホームそのもの、ルートやリンクをたどる場所は検索しない。ウィンドウに戻るときやアプリ選択時にバックグラウンドで読み、常駐監視は行わない。
3. 直下と配布名に一致する一段下の最大 32 フォルダーで、合計 4,096 項目までを調べる。対象名に合う本人所有の通常ファイルのうち新しい 12 件までを確認する。ZIP は中央ディレクトリを 512 KiB、2,048 項目に制限する。候補の検索中には展開せず、該当する EXE が一つに絞れた場合だけ表示する。候補を選ぶと通常の ZIP 検査に進む。補助 EXE がある場合は詳細に表示する。
4. 選択した文書のパスとファイルの識別情報を画面内に保持する。インストーラーには渡さず、本体の確認まで引き継ぐ。選択後の置き換えや変更を検出したら渡さない。文書の選択、メニュー登録、次回の起動確認の省略は独立した操作とし、確認を省略する場合だけ実行ファイルのダイジェストを記録する。ショートカットから確認中に候補登録を取り消した場合は、記録の直前にも再確認する。

### ZIP からの追加

- `archives.preview` は書き込み前に中央ディレクトリの位置、長さ、実際のエントリー数を検査する。圧縮ファイルは 2 GiB 以下、展開後は合計 4 GiB 以下、中央ディレクトリは 8 MiB 以下。暗黙の親を含めて 20,000 項目、32 階層、EXE は最大 128 件まで。保存または Deflate を使う通常の ZIP に限定し、分割、暗号化、ZIP64 の終端、特殊ファイル、アプリパッケージのマニフェストなどは拒否する。
- [Python の zipfile](https://docs.python.org/3/library/zipfile.html#zipfile.ZipFile) で UTF-8 フラグを優先し、フラグのない名前は ZIP 全体で UTF-8、CP932、CP437 の順に推定する。親への移動、ドライブ指定、予約名、パスの重複と大文字・小文字の衝突を除外する。候補の先頭 128 KiB で PE を判定し、複数候補の自動選択はしない。
- 追加時には同じファイルか再確認し、ユーザー専用の一時領域でデータを読み切る。CRC、サイズ、実行形式を確認してから、対象の準備と登録に進む。展開先は `drive_c/WinHarbor Apps/` 以下で、ZIP の SHA-256 の先頭 24 桁を使う。同名の既存ツリーはファイルの集合と全内容が一致するときだけ再利用する。更新や追加のファイルがあれば上書きしない。
- 登録は環境のロックを保持したまま行う。登録に失敗した場合は今回移動したツリーだけを一時領域に戻す。初期化や追加処理の途中で確認画面を閉じた場合は処理が完了しても自動起動しない。ZIP のチェックサムは保存場所の識別に使い、信頼の根拠にはしない。

## 起動経路と環境選択

```text
ファイルマネージャー → desktop [--quick] %f → 直接起動・内容照合・確認
管理画面             → ファイルを開く / 登録済みアプリを起動
CLI                  → open / run / deps install
                              ↓
               Applications → Jobs.submit → _worker
                                               ↓
                              Environments.prepare → WineSession
                                               ↓
                             wine EXE / wine msiexec.exe /i MSI
```

ファイルはシンボリックリンクを解決した絶対パスで識別する。環境 ID はランダムな UUID の 32 桁表記で、名前を変えてもディレクトリ名は変わらない。環境内の `drive_c` にあるファイルは、ほかの環境で起動できない。

1. Linux 側で環境を明示した場合はその指定を使う。登録済みの外部ファイルを別環境に明示した場合は、今回だけ指定環境で起動する。既存登録の引数・作業フォルダーは持ち込まない。
2. 指定がなければ完全一致するアプリ登録を優先する。管理中の C ドライブにある未登録ファイルには、その環境を使う。
3. 外部ファイルについては、明示的に共有した最も近い親フォルダーの設定を使う。別の環境に同じ共有フォルダーを登録する操作は拒否する。
4. 残りは `preferences.default` で解決する。未設定なら、最初の登録で `win64`・`win11` の「Windows」を一度だけ予約する。同名があれば末尾の番号で区別する。導入済みで登録も確認できる管理版 Wine 11 を優先し、それ以外はシステムの Wine を使う。保存済みの標準 ID があればその環境を使う。
5. 明示的な `--separate` またはアプリごとに分ける設定では、新しい専用環境は `win64`・`win10`。同じパスは二重登録しない。標準に指定できるのは有効な 64 bit 環境だけで、標準を変更しても既存の登録は移さない。標準の環境を削除済みに移すと次回は自動作成に戻る。

アプリの追加・更新時には実行ファイルの CPU 形式、引数配列、作業フォルダーを検査する。MSI は `msiexec.exe /i` へ渡す。パスは管理中の C ドライブまたはルートに対応する Z ドライブを確認して Windows 表記に変換する。[Wine の msiexec マニュアル](https://manpages.ubuntu.com/manpages/noble/man1/msiexec-stable.1.html) にあるインストール方式を使う。

## 子プロセスと実行状態

[Wine のプロセス環境](https://manpages.ubuntu.com/manpages/noble/man1/wine-stable.1.html) に従い、起動ごとに `WINEPREFIX`、`WINEARCH`、`WINESERVER` を指定する。親が `CreateProcessW` などで開始する子・孫は Wine が扱う。Linux 側では Windows の子プロセスをフックせず、別のローダーでもう一度起動することもない。

起動 1 件につき Python の監視プロセスを新しいセッションで 1 個開始する。CLI や GTK のウィンドウを閉じても監視は続く。引数と起動時点の設定は標準入力経由で渡す。カタログには通常の登録設定と実行履歴を残し、一時的な追加引数の専用履歴は作らない。

- `queued → checking → initializing → configuring → starting → running`。初期化済みなら準備の一部を省略する。
- 親の終了値を保存する。EXE が正常終了して同じ起動の同じ実行ファイルが残っているときは `running` のまま PID を更新し、`pidfd` で終了を待つ。対象がなくなると `draining` に遷移する。対象 Prefix を指定して [`wineserver -w`](https://manpages.debian.org/bookworm/wine/wineserver.1.en.html) を実行し、同じサーバーが終了するまで共有ロックを保持する。
- サーバーが終了したら、通常は親の終了値に応じて `done` または `failed` を記録する。強制停止した実行中の親には `stopping → stopped` を記録し、終了値も残す。 セットアップの取り消しを示す既知の Wine Mono の記録は、親の終了時とログの収集後に確認する。親の終了値が 0 でも失敗を記録できる。
- 監視の有無は共有ロックで調べる。複数の読者が同時に見ても監視役と誤認しない。`--wait-env` は終了の記録と監視用ファイルの解放を両方確認する。監視用ファイルのロックを失ったまま未完了なら `lost` を記録する。Wine 側がまだ動作している可能性があるため成功扱いしない。

`draining` は同じ環境の別アプリやサービスだけが残っている場合にも続く。個々の子プロセスを数えたり、孫プロセスの終了値を親に合成したりはしない。表示用の PID だけで停止対象を決めない。対象を再確認できなければ、Wine サーバーの終了を待つ。

### 選んだアプリの表示と停止

実行を識別する値を Wine の起動時に `WINHARBOR_JOB` として渡す。親の正常終了時と表示・停止の操作時に、同じ UID の Wine プロセスの実行イメージ、デバイスと inode、Prefix、起動の識別値を照合する。別名で動く Wine の組み込みプログラムは対象ファイルの内容も照合する。同じ Prefix で同じ EXE を起動した場合も区別する。個別の停止は同じ起動・同じ実行イメージの範囲に限り、別の EXE に処理を引き継いだ場合に親子関係を推測して止めない。

「表示」では [freedesktop.org のウィンドウ管理仕様](https://specifications.freedesktop.org/wm/latest-single/) に従い、`_NET_CLIENT_LIST_STACKING` から対象プロセスの最前面のウィンドウを選び、`_NET_ACTIVE_WINDOW` を要求する。採否はウィンドウマネージャーが決める。最小化で非表示になっても `WM_STATE` が `IconicState` なら対象に含める。通知領域に隠れたウィンドウを強制的にマップしない。管理対象が見つからない場合は、明示的に「もう一度開く」を選んだ場合だけ、登録と起動状態を再確認して通常の起動処理に進む。

Linux のアプリメニューから起動したときは、同一のアプリ ID、環境、EXE が実行中なら、直近の起動に表示要求を送る。文書を渡す場合、セットアップを実行する場合は通常の起動経路を使う。

終了要求を送る前にウィンドウを列挙する。同じ起動の親を持つ `WM_TRANSIENT_FOR` と `_NET_WM_WINDOW_TYPE_DIALOG` を確認したら、先に確認画面の表示を依頼し、閉じる操作を保留する。アプリ内で描画する独自の確認画面などを識別できない場合もある。

通常の停止では X11 または Xwayland の対象ウィンドウへ `WM_DELETE_WINDOW` を送る。ウィンドウマネージャーのフレームも考慮する。要求を送っただけでは終了扱いにしない。保存確認や通知領域への格納はアプリが決める。明示的な強制停止では `pidfd_open` で保持した対象に `pidfd_send_signal` を使う。照合できないときは失敗を返し、同名プロセスの一括停止や `wineserver -k` に切り替えない。

通知領域に常駐する Windows 版 Claude と Discord では、終了を依頼して 1.6 秒後にも動作中で、ほかのダイアログが開いていなければ、強制停止の確認画面を表示する。確認の既定はキャンセル。実行記録が終了した場合は確認を閉じる。期限を過ぎても自動で強制停止しない。

確認済みの対象が複数あり、`CrBrowserMain` が一つだけなら、そのプロセスに `SIGTERM` を送り、グループ全体で最長 1 秒、終了を待つ。残った対象に限り `SIGKILL` を送る。スレッド名は順序の決定にだけ使う。

LibreOffice の標準インストール先では、Writer や Calc の EXE が文書の表示を `soffice.bin` に委ねる。表示と通常の停止に限り、元の EXE と同じフォルダーで同じ CPU 形式の PE を照合し、両方のプロセスで起動識別値と Prefix が一致することを確認する。複数のアプリが同じプロセスで文書を開けるため、[ウィンドウマネージャーの管理リスト](https://specifications.freedesktop.org/wm-spec/latest/ar01s03.html) に最小化中を含めて複数の対象があれば閉じない。プロセスへの強制停止と `.bin` の直接起動は許可しない。

## 整合性と競合対策

SQLite の `runtimes`、`environments`、`apps`、`jobs` に対象を分ける。書き込みは `BEGIN IMMEDIATE`、外部キーは有効。初回登録時の同じパスに対する同時要求は、同じアプリ登録と環境に収束する。DB トランザクションを維持したまま Wine の終了やユーザーの操作を待つことはない。 1.0 のスキーマには `preferences`、`games`、`game_mode` だけを追加する。旧テーブルを作り直さず、既存の登録や ID を保つ。ゲーム設定はアプリへの外部キーで管理し、登録を解除したら一緒に消える。

| 保護対象 | 方法 |
| --- | --- |
| 初期化と起動直前の検査 | 環境 ID ごとの `.gate` で直列化。初期化・設定変更のときは `.active` の排他ロックも取得 |
| 通常起動 | ゲートを解放する前に `.active` の共有ロックを取得し、同じ環境で複数の起動を許可 |
| 設定変更・削除・復元 | 両方の排他ロックと、対象 `wineserver -w` の短い待機を要求。監視が途絶えてもサーバーが残る限り処理を止める |
| 環境全体の強制停止 | ゲートの下で、対象環境・対象ランタイムに対してのみ `wineserver -k` を呼び、終了を確認。通常終了では呼ばない |
| 監視の生存確認 | 実行ごとのログファイルを開いた状態で `flock` を取り、同じファイル記述を監視プロセスに継承。PID の再利用に依存しない |

環境を初期化する際は `wineboot -i`、`winecfg -v win10` または `win11`、`winecfg -v` による読み戻し、サーバー終了後のレジストリ確認を行う。最初の `wineboot` 処理では、WineHQ が追加する Mono や Gecko のダウンロード要求を避けるため `mscoree` と `mshtml` を無効にする。通常のアプリ起動には引き継がない。Wine 独自のランチャーや関連付けが自動作成されないよう `winemenubuilder.exe` は無効にする。

[Wine のフォント代替規則](https://github.com/wine-mirror/wine/blob/wine-9.0/dlls/win32u/font.c#L933-L974) を使い、`HKCU\Software\Wine\Fonts\Replacements` に書体別の候補を登録する。元のフォントが見つかる場合は Wine が優先する。日本語の新規環境では英名と和名を含む 20 種類、ほかの言語では 3 種類が対象。日本語の既存環境では、使用中でないことを確認し、未登録の名前だけを一度の UTF-16 のレジストリ取り込みで補う。反映を読み戻すまでは補完済みと記録しない。使用中なら次回へ持ち越す。

表示倍率は環境ごとに `LogPixels` へ設定し、元の値と今回適用する値を SQLite に先に記録する。取り込み後に中断した場合は、次の変更時に実際の値と照合する。外部で再変更されていれば復元で上書きしない。輪郭の調整や任意で追加した Noto CJK や IPA フォントは、Wine プロセスに限定した fontconfig 設定で適用する。既存ファイルを置き換えず、Linux の書体設定は維持する。

[Wine 11 の DirectWrite](https://github.com/wine-mirror/wine/blob/wine-11.0/dlls/dwrite/analyzer.c#L329-L340) には GDI とは別に文字に応じて書体を選ぶ処理がある。GDI の代替設定だけでは日本語の欠けが残る場合があるため、表示設定を開いたときに `fc-list` で `Noto Sans CJK JP` を探す。未導入または確認できない場合に限り、利用者の選択で Noto CJK を取得する。配布物と展開後の 4 本のフォントをそれぞれ照合する。

日本語の新規環境では、メモ帳の本文の初期フォントを `HKCU\Software\Microsoft\Notepad` の `lfFaceName` で `MS Gothic` にする。[Wine 9 のメモ帳](https://github.com/wine-mirror/wine/blob/wine-9.0/programs/notepad/main.c#L195-L269) と [Wine 11 のメモ帳](https://github.com/wine-mirror/wine/blob/wine-11.0/programs/notepad/main.c#L196-L241) は初期値に `System` を使う。検証環境ではメニューの日本語が表示されても、この初期値では本文が四角になった。メモ帳だけに設定を限定し、他のアプリが使う `System` や `Tahoma` の割り当ては保った。

Wine のローダーとサーバーについて、数値の版と解決後のパスを環境ごとに保存する。変化した場合は承認されるまで起動を止める。承認後にさらに版が変われば再承認を求める。ディストリビューション内の同版パッチや同じパスでのバイナリ差し替えまでは識別しない。Wine の配布元やバイナリの信頼性は利用者が確認する。

## Linux との統合

- メニューには [Desktop Actions](https://specifications.freedesktop.org/desktop-entry/latest/extra-actions.html) を用意する。選択画面、ゲーム、フォルダー、実行状況の 4 種類に限定し、`gui --show` で開く。対応しないデスクトップでも通常の起動には影響しない。
- 管理画面だけが [GApplication の主インスタンス](https://docs.gtk.org/gio/method.Application.run.html) としてセッションバスに登録される。ほかのプロセスから受け取るのは固定の画面名だけで、CLI 全体の再解釈やアプリの起動は行わない。バスがない場合は別ウィンドウで開く。ファイルや文書を指定した起動、エラーの表示には `NON_UNIQUE` を使い、複数の確認やセットアップが互いに干渉しないようにした。
- [Desktop Entry の Exec フィールド](https://specifications.freedesktop.org/desktop-entry-spec/latest/exec-variables.html) に従い `%f` を単独の引数とする。1 回につきローカルファイル 1 個を受け取る。ファイル指定がなければ管理画面を開く。パスの引用とエスケープはデスクトップエントリーの規則に合わせる。
- [Shared MIME-info](https://specifications.freedesktop.org/shared-mime-info/latest/) の登録を利用し、手元の MIME データベースを置き換えない。`--open-with` は EXE・MSI・MSIX・AppX・両バンドル向けの種類を宣言する。利用者が選んだ場合に限り `--zip` で `application/zip`、`--text-files` で `text/plain` と `text/markdown` を加える。一般のバイナリや OLE 文書全般は宣言しない。
- [アプリが扱う MIME 型の宣言](https://specifications.freedesktop.org/desktop-entry/latest/mime-types.html)と[既定のアプリの指定](https://specifications.freedesktop.org/mime-apps-spec/latest/default.html)を分ける。文書の候補追加で `mimeapps.list` は編集しない。既定がない場合はデスクトップ側の自動選択に影響し得る。WinHarbor 自体の文書の候補とアプリ別の候補は互いに独立している。
- GUI で「ファイルを開く候補に追加」を選んだ場合と `install --open-with` では `MimeType` を付ける。ユーザー用アプリケーションディレクトリのキャッシュを更新する。メニューだけの登録では省略する。[既定アプリの決定規則](https://specifications.freedesktop.org/mime-apps-spec/latest/default.html) により、明示的な既定がなければ候補の追加で自動選択が変わる場合がある。ファイルの候補登録では `mimeapps.list`、システム設定、`binfmt_misc` に触れない。
- システム版からの登録では個人用の本体を複製しない。メニュー・文書・ブラウザーの起動先には `/usr/bin/winharbor` を使う。書き込み先はユーザー領域に限定し、解除の処理はシステム版の本体を扱わない。
- 新規登録では起動確認を省略しない。以前の選択は更新後も維持する。
- `desktop --quick` とインストール記録の両方で直接起動が有効な場合、選択した EXE・MSI の構造と登録を確認し、今回の選択に限り起動する。初回も監視プロセスが直前に SHA-256 を記録する。前回起動した同じ登録・パスの記録、または利用者が許可したハッシュと異なる場合は確認画面を出す。直接起動しただけでは個別ショートカットの確認は省略しない。特別な導入方法が必要なファイルは専用の案内に進む。
- [XDG Base Directory 仕様](https://specifications.freedesktop.org/basedir/latest/) に合わせ、アプリのデータとログを分離する。相対パスの XDG 変数は無視する。インストール対象は所有記録とハッシュを照合し、変更済みの既存ファイルがあれば作業前に止める。ファイルごとに同じディレクトリ内で置き換え、途中の I/O 失敗時は元の内容を戻す。複数ファイルにまたがる電源断への原子性はない。
- 個別ショートカットの `Exec` に渡すアプリ固有の値は 32 桁の ID だけ。ファイル名、表示名や引数をコマンドとして埋め込まない。保存したハッシュが合わないメニュー項目は保護する。削除済みに移した環境の項目は `NoDisplay` で隠し、復元時に再表示する。

アプリのメニュー登録時には EXE のアイコンから最大 256 × 256 の RGB または RGBA の PNG を構成する。複数の[アイコングループ](https://devblogs.microsoft.com/oldnewthing/20120720-00/?p=7083)を持つ EXE では先頭のグループを優先する。無圧縮のビットマップでは 24・32 bit に加え、1・4・8 bit の[カラーテーブル](https://learn.microsoft.com/en-us/windows/win32/api/wingdi/ns-wingdi-bitmapinfoheader)と透過マスクを読む。PNG は展開量、チャンク長、CRC と行のフィルターを検査し、付加情報を除いて再圧縮する。利用できない場合は WinHarbor のアイコンを使う。PNG の管理にもメニュー項目と同じハッシュ照合と復旧手順を使う。

X11 / Xwayland では、[Wine の X11 ドライバー](https://github.com/wine-mirror/wine/blob/wine-11.0/dlls/winex11.drv/x11drv_main.c#L405-L417) が EXE 名を小文字にしてウィンドウのクラスに使う。通常の ASCII 名を持つ本体のメニュー項目に [`StartupWMClass`](https://specifications.freedesktop.org/desktop-entry/latest/recognized-keys.html) を付け、ウィンドウをメニューと対応付けるための情報を渡す。クラスは環境をまたいで重複し得るため、起動先の決定や停止の判定には使わない。

### 測定用の直接 I/O

`DiskMark64.exe` と付属の `DiskSpd64.exe` が検証済みの組み合わせに一致する場合だけ、その起動用に複製した環境変数にライブラリを指定する。WinHarbor が別に起動する初期化処理や終了待ちには渡さない。対象のプロセス名、測定ディレクトリ名とファイル名、通常ファイルでリンク数が 1 であることを確認する。

[`F_SETFL`](https://man7.org/linux/man-pages/man2/F_SETFL.2const.html) の成功だけでは転送を確認できない。空の要求ではフラグを変えず、最初の実データの転送後に要求長、`F_GETFL`、[`fstatfs`](https://man7.org/linux/man-pages/man2/statfs.2.html) を調べる。短い転送や後続の読み書きの失敗にも警告を出す。ディスクの性能を推定して結果に補正を加える処理はない。

### ファイルの場所と文書の受け渡し

- `C:` のユーザーフォルダーが Linux の XDG フォルダーを実際に指しているか判定する。環境内の保存先を勝手に統合せず、相互のパス変換にはその環境で使えるドライブを用いる。Windows から受け取った場所を開く操作では UNC、予約名、不正なパスを拒否し、実行ファイルを渡された場合も親フォルダーに移動する。
- `H:` は空いている場合だけ、停止中にホームへのシンボリックリンクとして追加する。作成したリンクの識別情報とリンク先を照合して解除し、既存のドライブを取り外さない。
- 明示的に選んだ Linux フォルダーには、Wine の [dosdevices](https://manpages.debian.org/unstable/wine/wine.1.en.html) にある `P:`～`Y:` の空き文字を割り当てる。使用中の文字と生デバイス用のリンクは避ける。割り当てと解除には停止中の環境の排他ロックを使う。リンクのデバイス・inode・ctime と対象ディレクトリのデバイス・inode を記録し、変化があれば変換に使わない。解除時には作成時と一致するリンクのみ外す。
- 保存先の自動選択では標準の C ドライブを優先する。そこに指定したパスがない場合だけ、ほかの準備済みのドライブを探す。候補が複数なら選択を求める。管理下の C ドライブの Linux パスから Windows パスへの変換では、そのファイルが属するドライブを使う。`P:`～`Y:` の同じ文字が環境ごとに異なる場所を指す場合は、接続を確認できない割り当ても含めて自動選択を止める。
- 正確な綴りを優先し、なければ UTF-16 の 1 単位内で元に戻せる大文字変換で比較する。複数文字に展開する `casefold()` だけで別のファイルを選ばない。末尾の全角空白は名前の一部として残す。レジストリの App Paths と SupportedTypes、ゲームのリンク作成でも同じ名前の比較を使う。ファイルを開く許可の判定では、対応する拡張子の ASCII の大小だけを同一視する。
- MSI と文書引数では、登録済みのドライブも使って Windows パスを作る。実行直前に実際の `dosdevices` のリンクをたどり、選択したファイルとパス、デバイス、inode などが一致するか確認する。別のファイルに変わった場合は実行を中止する。
- GUI で文書を選ぶと、指定した拡張子をメニューに登録したアプリを先に表示する。候補にはインストーラーを出さない。確定時と起動時に文書の識別情報を照合し、キャンセル時は候補をアプリに登録しない。
- Linux のメニューに登録する種類は、アプリごとに選んだ拡張子とグループに限定する。選択画面で手動追加した `.txt` は `.md` の許可にはならない。同じ MIME 型を共有する `.jpg` と `.jpeg` はまとめ、`.tar.gz` は `.gz` と区別する。未対応の形式は一時的に開けても、包括的な MIME 型は宣言しない。既存の単一グループの記録をそのまま使え、複数の場合は決まった順序で保持する。デスクトップエントリーでは通常 `%f` を使い、明示的に許可した場合だけ `%F` で最大 64 件を一つの起動へ渡す。いずれも独立した引数とする。実行時にも現在の登録と拡張子を検査する。セットアップ用のファイルには `--file` の文書を渡さない。CLI では `--file` ごとに検査し、アプリと同じ実行環境で Windows パスへ変換する。シェルを経由せず、ファイルの実体をコピーしない。
- アプリの登録変更や削除では管理するショートカットとデスクトップのキャッシュを更新する。ログイン連携で一時的に受信先を変更している間は、復元処理の世代が変わる更新を保留する。

### ブラウザーから Windows アプリに戻る

外部ブラウザーは Wine のレジストリを参照しない。そこで、許可と実際の切り替えを分ける。許可は `installation.json` の `browser` にアプリ ID、環境 ID、照合用のハッシュ、引数の区切り方とともに保存する。ファイルの候補登録とは独立している。2.1 の常時受け取りは既存設定と `claude-links enable` の互換性のために維持する。

1. Wine の `user.reg` と `system.reg` から [Windows のプロトコル登録](https://learn.microsoft.com/en-us/windows/apps/develop/launch/handle-uri-activation) のうち、`Software\Classes` に `URL Protocol` があり、コマンドが登録した本体への `"…exe" "%1"` または `"…exe" -- "%1"` に一致するものだけを候補にする。解釈するのは管理下の C ドライブと対応を確認した Z ドライブに限る。レジストリから取得したコマンド自体は一切実行しない。ウェブ、メール、ファイル、Steam などの予約済みの種類は対象外とする。
2. 対象の監視プロセスは起動前に環境のゲート内で登録とハッシュを再確認する。変更前の GIO の受け取り先、追加行の情報、非表示の `.desktop` のハッシュを先に記録する。ユーザーの `mimeapps.list` にある対応する `x-scheme-handler` の先頭にだけ追加する。`update-desktop-database` の後、別プロセスの `xdg-mime` で有効性を確認する。先にあるデスクトップ固有の設定などが優先されたら取り消す。
3. ブラウザーから URI 一つを `%u` で受け取る。`_app-link` は構文を確認し、ホストとパスにログインを示す語があり、クエリまたはフラグメントがある場合だけ Windows 側へ渡す。実行中のジョブ、環境、登録とハッシュを再確認する。承認時に認識した形式で引数配列を作り、保存済みの起動オプションは再利用しない。通常のリンクには元の受け取り先を使う。
4. 同じアプリが終了し、同じ実行ファイルへの引き継ぎも残っていなければ、`wineserver -w` の前に設定を戻す。利用者が途中で変更した既定は上書きしない。複数の連携の解除やアンインストールは、対象のエントリーをまとめて除去する。異常終了後は次の管理画面の起動、状態確認、リンクの受信時などに監視の生存を調べ、残った一時設定を復元する。アプリを削除・移動したときは以前の許可を引き継がない。

受け渡し後、同じセッションとジョブが実行中の場合に限りそのジョブのウィンドウに表示を要求する。すでに閉じた場合や表示を制限するデスクトップでも、受信側の起動や URI の配送は繰り返さない。配送の完了と、サービスが認証を受理したかどうかは別に扱う。

### デスクトップが記憶したブラウザーの選択

[OpenURI 1.18.4 の選択処理](https://github.com/flatpak/xdg-desktop-portal/blob/1.18.4/src/open-uri.c#L793-L857) は、独自スキームで以前選んだアプリを使うことがある。`xdg-mime` と GIO がともに WinHarbor を示していても、Chrome に対する記録が Linux 版のままなら結果が異なる。

- 自動切り替えを許可したスキームに限り、[PermissionStore](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.impl.portal.PermissionStore.html) の `desktop-used-apps` を調べる。ポータルがない環境は通常の MIME 経路を使う。2.1 の常時受け取りはブラウザー別の設定を変更しない。
- HTTPS 対応のブラウザー ID と、呼び出し元を識別しないデスクトップの空 ID が対象。既存の受け取り先が元のアプリと一致し、自動選択の回数に達した項目だけを扱う。常に確認する設定、別の宛先、形式不明の項目には書き込まない。空 ID は発信元を共有するほかのローカルアプリにも影響する。
- 元の回数と閾値を一時的な復元記録に含める。先に復元記録を確定し、デスクトップ側の変更を確認してから `SetPermission` で受け取り先だけを置き換え、直後に読み戻す。復元は受け取り用ファイルを外す前に行う。変更前後には値を比較するが、外部アプリとの原子的な比較交換はできない。通信障害や異常終了時には記録を使って次回復元を試みる。
- 環境の起動処理と重なった場合は最大 6 秒待ち、宛先と許可を再確認する。URI は一度だけ渡す。転送したプロセスが正常終了したときだけ、連携中の記録に `forwarded` を保存する。状態表示の更新に失敗しても転送は繰り返さない。これはアカウントの認証結果ではない。

### Windows 版 Claude の照合と受け渡し

署名付き MSIX の `windows.protocol` に `claude` と `-- "%1"` の指定がある。通常のレジストリ検出からは除外する。起動中の専用の受け取り先は `io.github.winharbor.WinHarbor.Claude.desktop`。`claude-cli` や HTTPS の既定には触れない。

1. `_claude-link` は通常の引数解析や起動履歴の作成に入る前に処理する。スキーム、宛先、長さ、制御文字、エスケープ、ログインのパスとクエリの有無を検査する。クエリの中身は解釈しない。
2. `claude://login/…` のみを対象とする。[会話を開く通常のリンク](https://support.claude.com/en/articles/14729294-open-claude-desktop-with-a-link)は元の受け取り先があれば [GIO の launch_uris](https://docs.gtk.org/gio/method.AppInfo.launch_uris.html) で渡す。受信中に対象アプリが消えた場合はログイン用リンクを転送しない。Windows 版と Linux 版の同時ログインの起点は区別できない。
3. カタログの登録、環境 ID、実行中のジョブ、固定版の展開場所を照合し、対象が一つに決まらない場合は渡さない。同名の EXE を探して実行することはない。環境のロックを取得し、署名確認済み MSIX の `app/` 以下と照合する。相対パスの辞書順に、UTF-8 の相対パス、NUL、各ファイルの SHA-256 のバイナリ値を連結した SHA-256 が `PAYLOAD_HASH` と一致する必要がある。版を更新するときは MSIX と展開後の両方を再検証する。
4. 直前に再度起動状態を確認し、同じ Wine 環境で `--disable-gpu`、`--`、URI を独立した引数として渡す。[Electron の既存インスタンスへの通知](https://www.electronjs.org/docs/latest/tutorial/launch-app-from-url-in-another-app)を利用する。標準出力と標準エラーは破棄し、20 秒で待機を打ち切る。失敗後の再送、別アプリへの再送、アプリの強制終了はしない。

[ネイティブアプリの外部ブラウザー認証](https://www.rfc-editor.org/rfc/rfc8252.html)では URI に短時間有効な認証情報が含まれ得る。WinHarbor は認証サーバーとコードを交換しない。OS のコマンドライン、ブラウザーやアプリ自身の履歴、同じ権限の別プロセスによる監視やファイルの差し替えまでは防げない。テストでは実際のアカウントを使わない。

## 安全性の境界

- 実 UID・実効 UID のどちらかが 0、または両者が違う場合は起動を拒否する。サブプロセスには引数配列を渡す。Wine に渡す環境変数は画面・音声・言語・XDG 設定などに絞る。ログやレジストリから読み取ったコマンドは実行しない。
- [PE ヘッダー](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format) のシグネチャ、CPU、セクション表の範囲、実行属性、DLL フラグなどを検査する。MSI は複合ファイルのセクター配置、ルートエントリー、インストール用 CLSID を確認する。これは形式検査であり、内容すべての検証やマルウェア検査ではない。
- 起動要求時と実際の起動前にデバイス番号、inode、サイズ、更新時刻、状態変更時刻を照合する。個別ショートカットの確認省略は利用者が許可したパスと内容に限定する。右クリックからの直接起動は、候補を追加するときに利用者が選択する。Wine は最終的にパスを開き直すため、同じユーザー権限で動く悪意のある別プロセスとの競合を完全には防げない。
- 専用ディレクトリは本人所有の `0700`、カタログ・ログは `0600`。初期化済み Prefix はデバイスと inode、重要ファイルのリンク、C ドライブの対応、レジストリのアーキテクチャを照合する。通常の削除では登録を非表示にし、標準環境の指定とショートカットを調整する。Prefix は残す。完全削除では対象 ID の再入力を必須とし、`/proc/self/mountinfo` でマウントを確認できない場合も拒否する。ホストへのシンボリックリンクをたどらない。
- ログは 1 実行につきアプリ出力を 4 MiB まで保存し、超過後もパイプを読み続ける。Electron の標準出力エラー対策として `resources/app.asar` を持つアプリでは疑似端末で出力を受ける。表示時は UTF-8 を優先し、行ごとに CP932 も試して端末制御文字を取り除く。ファイル名、ユーザー名、アプリ出力には機密情報が含まれ得る。WinHarbor はこのログを自動送信・自動削除しない。Steam など外部ソフトの通信と障害報告は各製品が制御する。
- WinHarbor はアクセス権を隔離しない。Wine の Z ドライブやユーザーフォルダー経由でホストに変更を加えられる。運用中のカタログや Prefix は、同じ UID のプログラムが変更できる。テスト用のネットワーク分離は製品の実行機能には含まれない。

## 追加機能と署名付きパッケージ

`components.CATALOG` は各配布物の HTTPS URL、正確なサイズ、SHA-256、対象環境、展開先を保持する。初期画面を開くだけでは取得しない。`component install` または GUI の同意操作の後、同じファイルシステムの一時領域に取り込み、長さとハッシュを照合する。`--from-dir` の入力にも同じ検査を適用する。deb は `dpkg-deb --extract` で展開し、パッケージのインストールスクリプトを実行しない。検査後にディレクトリをリネームし、既存の異なる内容は上書きしない。管理版 Wine の準備はローダーとサーバーの登録までで、既存環境の設定を変えない。

MSIX / AppX には次の段階がある。

1. サイズ、ZIP / ZIP64 の終端とディレクトリ、件数、暗号化、ファイル名、重複・リンク・特殊ファイル、XML のサイズと構造を調べる。上限は圧縮ファイルが 4 GiB 未満、展開合計 8 GiB、24,000 エントリー。プレビューは未検証として扱う。単体の Win32 EXE を宣言するエントリーだけを候補にする。
2. ファイルの同一性を再確認し、専用の作業領域に複製する。ハッシュを固定した [osslsigncode](https://github.com/mtrojnar/osslsigncode) で署名とデータの検査を行う。CA とタイムスタンプの信頼元は Linux の CA ファイル。検証失敗を無視する引数や、署名を取り除いて再試行する処理は用意しない。Claude では発行組織も確認し、内蔵のダウンロード経路では対象版のサイズと SHA-256 も固定する。
3. 展開時には [AppxBlockMap.xml](https://learn.microsoft.com/en-us/uwp/schemas/blockmapschema/element-block) に従い、各ファイルのサイズ、64 KiB ごとの SHA-256、宣言されていない内容や欠落を確認する。宣言された最初の Win32 EXE の PE 形式を検査し、環境が使える状態になってから `C:\WinHarbor Packages\<SHA-256>` に配置して登録する。同じ配布物の再登録時にも展開済みの内容を照合する。他バージョンや編集済みの内容を消さない。
4. 登録後の起動は通常の EXE と同じ扱い。Windows のパッケージ ID、サービス、仮想化されたファイルシステム、アプリの更新機構は再現しない。セットアップの識別は操作候補を示す目的に限る。再度開いたときの登録済み候補は対象版の格納場所と有効な登録に限定し、再度の署名検証や安全性の証明とは扱わない。

Microsoft 製品の `deps setup` では、選択した再頒布用インストーラーと [Microsoft PKI](https://www.microsoft.com/pkiops/docs/repository.htm) の証明書を個別に照合する。専用の一時 CA ファイルで Authenticode、署名者、タイムスタンプ、失効情報を検査する。ホストの CA ストアには追加しない。`--verify-only` は検証まで、通常はその後もワーカーが SHA-256 を再確認してから対話形式のセットアップに渡す。

### Wine Mono

.NET Framework 互換用の MSI は Wine のソースにある版と SHA-256 に固定する（[Wine 9.0](https://github.com/wine-mirror/wine/blob/wine-9.0/dlls/appwiz.cpl/addons.c)、[10.0](https://github.com/wine-mirror/wine/blob/wine-10.0/dlls/appwiz.cpl/addons.c)、[11.0](https://github.com/wine-mirror/wine/blob/wine-11.0/dlls/appwiz.cpl/addons.c)）。それぞれ 8.1.0、9.4.0、10.4.1 の x86 MSI を使う。未知の Wine 版に近い版を推測しない。利用者が明示的に追加を選ぶまでは導入しない。

ダウンロード中は Prefix を占有しない。実行時は専用の排他ロックを取り、Wine の版・MSI のハッシュ、既存 Wine Mono や .NET Framework の有無を再確認する。サーバーの終了後、登録済みの Runtime と Windows Support の両方が対象版になったことを確認する。Microsoft 製品用の署名検証とは分離している。

### Windows 版 LINE

- 配布元の小型版と本体入りの版はどちらも `LineInst.exe` という名前を使う。小型版の案内にはファイル名、4 MiB 以下のサイズ、PE の説明 `LineInstaller` を使う。ファイルを開くだけでは追加の取得も実行もせず、利用者の操作を待つ。手元の本体入りセットアップは、既知の起動障害が見つからなければ通常の EXE として扱う。
- 「取得して開く」と `package line` では、[配布元の一覧](https://desktop.line-scdn.net/win/bin/real/installer/installer.json)で確認した URL、サイズ、SHA-256 を使う。共通の `pinned` 処理でキャッシュと指定フォルダーも検証する。保存時は既存ファイルを上書きしない。取得済みと表示した後にファイルが消えても、無断でダウンロードに切り替えない。
- 本体入りセットアップの起動部分は x86 だが、導入するアプリは x64。64 bit の環境で通常の監視プロセスを使い、初期化後にもう一度ハッシュを確認する。元の小型版の引数や実行許可は引き継がない。言語、使用許諾、保存場所は配布元の画面に任せる。
- 親の終了値が 255 で、ファイル名と記録されたハッシュが小型版に一致する場合、または同じ名前でハッシュが未記録の場合は、ログから再試行を案内できる。同じ保存先に既知の本体と DLL がそろっている場合は、再試行よりも本体の署名に関する案内を優先する。親の終了後も同じ環境のアプリが動いている間は監視を続ける。
- 本体を探すときは対象の Windows ユーザーの `AppData/Local/LINE/bin/LineLauncher.exe` を候補に加える。リンク、更新用 EXE、診断ツールはこの候補に含めない。候補の登録と起動には利用者の操作が必要。
- `client_issue` は検証した `LINE.exe` と `system32/crypt32.dll` のサイズと SHA-256 を照合する。ランチャーを通る場合は `LineLauncher.exe` も照合し、別のバージョンの本体が同居する場合は判断を保留する。セットアップの終了値 0 も成功したログインの証拠にはならない。検出した組み合わせではログと起動前に案内し、利用者が明示した場合だけ元のプログラムを試す。署名、証明書ストア、Windows のファイルは変更しない。

### Windows 版 Discord

- `DiscordSetup.exe` という名前は案内を出すための手掛かりに限る。確認済みの 2 版は配布元の署名を検証したファイルと SHA-256 を照合する。ほかの版は説明欄を確認し、セットアップと本体の両方で Discord Inc. の Authenticode 署名を検証する。実行するコピーはダウンロード元のフォルダーから分離する。
- 専用環境の ID は `discord-environment` に保存する。標準設定を変えず、名前が同じ別の環境は再利用しない。準備は導入用ロックと環境の排他制御の下で進める。Wine 11 と Wine Mono 10.4.1 を使い、Windows 側のデスクトップを専用環境に作ってから初期化する。
- Squirrel が使う [TrayNotify キー](https://github.com/Squirrel/Squirrel.Windows/blob/develop/src/Squirrel/TrayHelper.cs)と、Windows では末尾のピリオドが取り除かれるメニューのフォルダーを準備する。既存のショートカットは上書きしない。セットアップを `--silent` で実行し、終了値に加えて、版ごとのフォルダー内にある本体と構成ファイルを検査する。
- 既知の版では、利用者が選べば環境を変更する前に公式の更新ファイルを取得する。同時に配信された 2 版の候補から、選択した本体と重複するファイルを省く。サイズと SHA-256 を検査したデータだけを `download-app` にハッシュ名で置き、既存ファイルを置換しない。版の選択と展開は Discord 側が行う。
- 監視と個別停止ができるように `app-版番号/Discord.exe` を登録する。初期引数は `--disable-gpu`。初回に限り、専用環境で `installer.db` が本体と同じフォルダーに残っており、親フォルダーに存在しない場合に `--squirrel-firstrun` を追加する。データベースの移動や書き換えは Discord に任せる。
- 登録だけを削除した後は、実行履歴と配布物の照合が通る場合に限りセットアップを再実行せず登録を戻す。未知の版や複数の本体を検出したときは推測で登録しない。

## ゲームの実行経路

既存の登録を優先する。Steam と Heroic にあるゲームは、検出したクライアントを通じて開く。Heroic の一覧から検査した識別子と配布元を使い、起動前に登録を読み直す。外部の設定ファイルからコマンド文字列を受け取らない。Heroic の Wine 設定・利用権・アップデートは Heroic に任せる。

フォルダーの検索は明示した場所を起点に、深さ 8、4,096 ディレクトリ、65,536 項目、256 候補を上限とし、補助プログラムや保護されたパッケージを候補から外す。`MicrosoftGame.config` だけで Xbox 専用と判定しない。`XboxGames` 内のタイトル名は、ほかの入手先を利用者が探す際の手がかりに限る。自動的な購入・起動や認証の代替は行わない。

登録前の外部 EXE や MSI をゲーム画面で開き、標準環境の Wine がゲーム用 DirectX に未対応で、新しい Wine を利用できる場合は、専用環境の新規作成を提案する。管理中の C ドライブ、共有フォルダー、登録済みのアプリの指定は優先する。DirectX を取得する前に対象の Wine の版とアーキテクチャを確認する。MSI は通常どおり msiexec で起動し、「ゲームに追加」で選んだ EXE にのみゲーム用設定を保存する。

- 単体のゲームは Wine で実行する。`game_mode` で保存した指定は `open/run --game` や `--no-game` で一時的に上書きできる。[DXVK](https://github.com/doitsujin/dxvk) と [VKD3D-Proton](https://github.com/HansKristian-Work/vkd3d-proton) の x86 / x64 DLL 14 個を確認し、`bubblewrap` による一時的なマウントで対応する Wine 組み込み DLL の位置から読み出せるようにする。元の DLL は書き換えない。手動導入済みの別 DLL やリンクがある場合はゲーム用の起動を止める。
- 同一 Prefix で最初のクライアントが起動した wineserver が後続のファイルを開くため、DirectX を導入した Wine 11 以降の win64 環境では通常アプリが先に起動しても同じマウントを用意する。`WINEDLLOVERRIDES` を各アプリとその子で分け、通常起動は組み込み、ゲームはネイティブ DLL を選択する。マウント手順は実行前に `true` で検査する。失敗時の通常アプリは標準の Wine で実行し、ユーザーの EXE の再実行は行わない。ホストのファイルへのアクセスを制限する用途ではない。
- `bubblewrap` がない場合やユーザー名前空間の制限でマウントできない場合は、[Wine 11 の DLL 探索](https://raw.githubusercontent.com/wine-mirror/wine/wine-11.0/dlls/ntdll/loader.c) を利用する。`C:\WinHarbor Games` に実行ファイルの絶対パスと CPU 形式から決めた専用フォルダーを作り、本体と周囲のデータはリンク、対象 CPU の描画 DLL は内容を検証したコピーで配置する。共用のダウンロード先などでは本体だけをリンクする。既存の DLL や不明なリンクと衝突した場合は書き換えずに中止する。作業ディレクトリは元の場所を保つ。セーブデータを失わないよう専用フォルダーは残す。 ゲームが保存時にリンクを同名の通常ファイルに置き換えた場合、`game_files.SAVE_SUFFIXES` に含まれ、単一リンクで本人所有なら専用フォルダーのファイルを保持する。書き戻しや削除は行わない。
- ゲームの起動は `WINEARCH=wow64` を使う。Vulkan の GPU 一覧は `vulkaninfo --summary` からハードウェア名と版を抽出する。個別指定は `DXVK_FILTER_DEVICE_NAME` と `VKD3D_FILTER_DEVICE_NAME` に渡し、通常アプリ、Steam、OS の設定には反映しない。GPU の一意な識別子は記録しない。同名機種の区別はできない。 GPU を指定していれば起動時にも一覧を確認し、別の機種だけが見つかった回はフィルターを渡さない。検出処理そのものが失敗したときは保存した指定を使う。
- 一時マウント時に日本語などを含むフォルダーでゲーム用 DirectX を使うときは、WineHQ 版と同じ配置のランタイムにある `winepath.exe` を使う。最後の非 ASCII フォルダーまでを `-s` で短縮し、その先の名前を保持して `-u` で戻す。ドライブ・階層・正規化したパス・ファイルの識別情報が一致した場合だけ採用する。変換できなければ元のパスを使う。実行直前に変更を検出した場合は中止する。ファイルの移動、追加のドライブ設定、起動後の自動再試行は行わない。
- Steam はシステム版、Flatpak、Snap、管理版ランチャーを検出する。ライブラリ目録と ACF は読み取り専用で扱い、インストール済みゲームを App ID で照合する。起動は該当クライアントに数値だけを渡す。Proton の Prefix、Steam の設定やゲームファイルは変更しない。WinHarbor が監視できるのは起動依頼までで、アカウント、ダウンロード、ゲーム内の実行状態は Steam が扱う。
- Xbox PC アプリの起動、商品の表示、導入済みのゲームの起動は、手元の Windows 仮想 PC に渡す。起動できなくても別のサービスに切り替えない。利用者が明示したクラウド用のリンクだけが例外で、公式の URL を検査して追跡用のクエリを除き、ブラウザーで開く。

一覧表示は各ライブラリの目録を読み取る。登録済みのゲームを起動するときは、対象 ID の `appmanifest_<ID>.acf` だけを候補とする。ゲームの EXE から起動する場合は、選択したファイルを含むライブラリに対応した Steam クライアントを使う。

### Steam の起動前の確認

管理版の起動元は通常の Steam パッケージと保存場所が異なる。[Ubuntu のユーザー名前空間制限](https://documentation.ubuntu.com/release-notes/24.04/) などにより、プロセスの起動方法で結果が変わることがある。管理版では `bwrap` 内で `true` を動かし、UID のマッピングまで確かめる。失敗時は導入済みの Flatpak 版を使うか、同意を得てからユーザー用の [Flathub 版 Steam](https://github.com/flathub/com.valvesoftware.Steam) を導入する。Steam 本体の実行後に自動で別のクライアントを起動することはない。

[Flatpak のコマンド](https://docs.flatpak.org/en/latest/flatpak-command-reference.html) は引数配列で呼び出す。追加は `--user` に限定する。新しい配布元には HTTPS で取得して SHA-256 を照合した署名鍵だけを取り込む。既存の同名設定が一致しなければ中止する。起動前にネットワークを分離した Flatpak から `flatpak-spawn --sandbox --no-network /usr/bin/true` を起動し、ポータルを経由して子プロセスを作れるかを確認する。Proton やゲーム固有の要件は、この確認だけでは判定できない。

## Windows 仮想 PC

`pc.py` は Wine 環境と別に、ユーザー専用の QEMU/KVM ゲストを一つ管理する。初回のみ UUID、128 GiB のスパースな raw ディスク、Microsoft 鍵入り OVMF の変数領域、[ソフトウェア TPM 2.0](https://www.qemu.org/docs/master/specs/tpm.html) の保存先をまとめて作成する。既存のディスクや不完全な構成を自動作成で上書きしない。起動は 4 vCPU、4 / 8 / 12 / 16 GiB の選択制。仮想 PC ごとバックアップする際は完全に停止して、ディスクと UEFI、TPM の状態をセットで保存する。

ISO と受け渡し用 CD は読み取り専用。任意のパスを QEMU のオプション文字列に埋め込まず、開いたファイル記述子から接続する。指定ファイルを渡すときは `xorriso` に検査済みのファイル記述子を継承し、余分な複製を作らない。CD 作成前後で実体の一致を確認する。自動実行やホストフォルダーの共有はしない。ゲストのネットワークは通常無効で、明示したときだけユーザーモード NAT を使う。ネットワークを有効にすると LAN やホストへの接続もあり得る。外部からのポート転送は設定しない。

起動時には OS インストール用と別に受け渡し専用の SATA ドライブを用意する。起動中は [QMP](https://www.qemu.org/docs/master/interop/qemu-qmp-ref.html) の `query-block` で空きとロックを調べ、`blockdev-change-medium` で読み取り専用のディスクを渡す。接続後に専用ドライブ・ファイル・読み取り専用属性を確認する。使用中のディスクを自動で取り出さない。

Xbox 用の CD は次のいずれかを含む。Windows 側で利用者がファイルを開くと処理が始まる。

- `Xbox.cmd` は [Get-StartApps](https://learn.microsoft.com/en-us/powershell/module/startlayout/get-startapps) で Microsoft.GamingApp の登録を調べる。対象が一つに決まらなければ [Xbox PC アプリのストアページ](https://apps.microsoft.com/detail/9mv0b5hzvk9z) を開く。
- `Store.url` は Xbox または Microsoft Store の商品ページから抽出した 12 桁の英数字 ID のみを [Store の製品リンク](https://learn.microsoft.com/en-us/windows/apps/develop/launch/launch-store-app) に入れる。
- `Play.cmd` は利用者の指定を別ファイル `Title.txt` から UTF-8 で読む。[スタートメニューの登録](https://learn.microsoft.com/windows/configuration/store/find-aumid)から大文字小文字を区別せず完全一致する一件を探し、検査したパッケージ形式の AUMID を Explorer に渡す。名前は引数にもスクリプトにも埋め込まない。インストール、ライセンス管理と起動可否の判断は Windows とゲーム側が担う。

二重起動防止のロックと非公開の Unix ソケット上の QMP で状態を確認し、停止は `system_powerdown` で ACPI の電源ボタン操作を要求する。応答は電源断の完了を意味しない。停止するまで状態を確認する。強制終了やゲストディスクの削除コマンドは用意しない。
