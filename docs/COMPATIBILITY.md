# 互換性とトラブルシューティング

## 困っていることから探す

- [右クリックの候補にアプリがない](#ダウンロードした-windows-アプリが右クリックの候補にない)
- [ZIP を追加できない](#zip-を追加できない)
- [インストール後にアプリが見つからない](#インストーラーは終わったのに本体が一覧にない)
- [日本語を表示できない、入力できない](#文字が四角くなる入力できない)
- [Linux に保存した文書が見つからない](#linux-の文書が-windows-から見えない)
- [ゲームの画面が真っ黒になる](#ゲームが起動しない黒い画面になる)
- [その他の症状とアプリ別の対処方法](#症状別の確認方法)

## 対応範囲

Windows 10 と Windows 11 の切り替えで変わるのは、Wine がアプリに伝える Windows のバージョンです。設定を変えても、そのアプリに必要な Windows の機能やドライバーが追加されるわけではありません。

設定の判定には [Wine の実装](https://github.com/wine-mirror/wine/blob/wine-9.0/programs/winecfg/appdefaults.c)と `winecfg -v` の出力を使います。

| 対象 | 対応範囲と制約 |
| --- | --- |
| Windows デスクトップ EXE | 32 ビット（x86）と 64 ビット（x86-64）の EXE に対応します。必要な機能を Wine が提供していない場合や、追加ソフトが不足している場合は起動できません。DLL は直接起動できません。 |
| MSI | インストール用の Windows Installer データベースを `msiexec /i` に渡します。32 / 64 bit パッケージの最終判断はインストーラー側です。MSP や MST には対応していません。 |
| ZIP で配布される Windows アプリ | 直接実行できる EXE がある通常の ZIP に対応します。展開と表示を確認した製品は下表のとおりです。暗号化、分割、ZIP64、自己解凍形式、リンク混在は対象外です。 |
| 32 bit | 対応する Wine の 64 bit 環境と、純粋な 32 bit 環境で検証しています。64 bit EXE は 32 bit 専用環境では起動しません。新しい WoW64 専用構成など、すべてのビルドで `win32` を選べるとは限りません。 |
| Windows 版 LINE | 小型版は途中で閉じてしまいます（終了値 255）。本体入り 26.7.0.4043 は使用許諾画面まで進みますが、導入後の本体が Wine 11 で署名確認に失敗します（`CRYPT32.dll`）。ログインは未検証です。 |
| Windows 版 Discord | x64 版 1.0.9273、1.0.9274 でセットアップ、更新用ファイルの準備、日本語のログイン画面、停止と再起動を確認しています。ログイン後の操作、音声・映像、オーバーレイ、自動更新後のすべての版は未検証です。 |
| アップデーター・子プロセス | Wine 内の通常のプロセス生成に対応します。独自サービス、昇格プロンプト、再起動、独自ドライバーを伴う更新は製品ごとに確認が必要です。 |
| 日本語 | 日本語・空白・記号を含む名前、引数、7-Zip の圧縮と展開を検証。日本語ロケールでメニュー、パス欄、ファイル名、メモ帳の日本語本文の表示を確認。Windows 版 Notepad++ で英数字の追記と日本語の変換・確定・保存を検証（X11、IBus と Mozc、Wine 9・11）。ほかの IME や Wayland での変換は未検証 |
| 画面 | X11 の仮想画面で GTK、Nautilus、Dolphin を検証。Weston では管理画面を Wayland、Wine のメモ帳を Xwayland で表示した。Xwayland が存在しない構成は未検証 |
| 単体の Windows ゲーム | [DXVK](https://github.com/doitsujin/dxvk) で Direct3D 8～11、[VKD3D-Proton](https://github.com/HansKristian-Work/vkd3d-proton) で 12 の処理を検証。動作はタイトルごとに異なる。DirectX の旧版補助 DLL、動画コーデック、DRM などを個別に補う機能はない |
| Steam | Linux クライアントに App ID と起動を渡す。[Proton](https://github.com/ValveSoftware/Proton) の取得・版管理・ゲーム別の環境は Steam に任せる。Linux 版、対応する Windows 版、非対応のゲームがある |
| Heroic | Linux 版・Flatpak 版の導入済みゲームの一覧と起動を連携。手動で登録した Windows 版 OpenTTD の起動と保存を Wine 11 と GE-Proton11-19（UMU 1.4.4）で確認。Epic Games・GOG・Amazon Games の実アカウントでの取得・認証は未確認 |
| Xbox PC アプリと PC Game Pass | [Xbox PC アプリ](https://www.xbox.com/ja-JP/xbox-on-pc/) に必要な Windows サービスは Wine では利用できません。Windows をインストールした仮想 PC には、Xbox アプリや Microsoft Store、インストール済みのゲームを開くための仮想 CD を渡せます。仮想 PC 内での各製品の動作は未検証です。クラウドへの接続は専用のリンクを開いたときに限ります。 |
| Visual C++ | [Microsoft Visual C++ v14](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) の 14.52.37025 を x86 / x64 別に確認。古いランタイムを要求するアプリには製品指定の版が必要 |
| .NET Framework | [Wine Mono](https://github.com/wine-mono/wine-mono#readme) は一部の .NET Framework 用アプリに対応。Wine 9.0、10.0、11.0 で Windows Forms の小さな検証用 EXE の起動と保存を確認。WPF、COM、AnyCPU は製品ごとに要確認 |
| .NET 5 以降 | 必要な版とアーキテクチャのランタイムを用意する。Wine Mono は対象外。[Desktop Runtime 10.0.16](https://dotnet.microsoft.com/en-us/download/dotnet/10.0) の署名検証は 2.3 で確認。セットアップ画面は 2.0 で確認 |
| 特殊ドライバー・カーネル型アンチチート | 非対応。Linux カーネルに Windows 専用ドライバーを導入する機能はない。Valve の [Proton 向け案内](https://partner.steamgames.com/doc/steamhardware/proton?l=english) でも、カーネル空間を必要とする方式はサポート対象外。ゲームの保護機能を回避する処理は行わない |
| Windows 版 Claude | 署名付きの 19.9903.1.0 x64 を Wine 11 で起動。Linux の Chrome から戻るリンクは、この版を WinHarbor で起動しているときに対応。実アカウントでの認証、Cowork、自動更新は未確認 |
| MSIX / AppX | x86 / x64 / neutral の単体パッケージで、Win32 EXE が宣言された署名付きのものを検証し取り出す。署名、ブロック一覧、実行形式、サイズや名前に制限がある。[詳細](ARCHITECTURE.md) |
| UWP、Microsoft Store、バンドル | [UWP](https://learn.microsoft.com/en-us/windows/uwp/get-started/universal-application-platform-guide) の機能宣言、パッケージ ID、Store のライセンス認証や Windows サービスの登録が必要な製品は Wine の直接実行の対象外。`.msixbundle` と `.appxbundle` は仮想 PC への受け渡しのみ |
| Windows 仮想 PC | QEMU/KVM で [Windows 11](https://learn.microsoft.com/en-us/windows/whats-new/windows-11-requirements) 用の UEFI、仮想 TPM、仮想ディスクを用意する。ゲスト OS は同梱しない。Windows 本体やゲームの動作は未確認。GPU パススルー、3D アクセラレーション、物理 USB の転送はない |
| ARM64、DOS、16 bit、スクリプト | 今回の対象外。CPU 形式の判定は `common.py` に集約。CPU 命令の変換やエミュレーションは行わない |

[テスト記録](TESTING.md) には、実機・実バイナリを使った範囲と、代替データで確認した範囲を分けて記載しています。[Wine 11 の自動インストール](GUIDE.md#windows-アプリを動かすための準備)は Ubuntu 以外でも利用できます。仮想 TPM、GPU の確認用ツール、Resolve 用の Microsoft ランタイムを WinHarbor から自動で追加できるのは Ubuntu 24.04 だけです。ほかの Linux ではシステムの `swtpm` や `vulkaninfo` を利用できます。Wine 以外の互換ランタイムの直接登録、Winetricks の自動実行、配布物の自動更新は行いません。

## Linux のファイルを開いた Windows アプリ

下表は、ネットワークを分離した一時環境で試した版と操作です。Windows 版を Wine 11 で動かしました。別の版、全機能、実際の業務文書の再現性までは確認していません。

| アプリ | 確認した操作 |
| --- | --- |
| [サクラエディタ 2.4.3](https://github.com/sakura-editor/sakura/releases/tag/v2.4.3) | 32 bit 本体入り ZIP とインストーラー入り ZIP を使用。Linux の `.txt` を開き、UTF-8、BOM 付き UTF-8、CP932 で原本に保存。編集中に別の Markdown ファイルを開いて保存 |
| [Notepad++ 8.9.9.1](https://notepad-plus-plus.org/downloads/v8.9.9.1/) | 32 bit・64 bit のポータブル ZIP を同じ場所に追加。Linux の原本を編集し、Mozc で日本語を入力して保存。X11 上で Linux の入力欄と日本語を相互にコピー |
| [LibreOffice 26.8.3](https://www.libreoffice.org/download/) | Windows x64 の MSI を導入。Writer で DOCX、Calc で XLSX を編集し、元のファイルに保存。ほかの構成アプリは候補の検出のみ |
| [SumatraPDF 3.6.1](https://www.sumatrapdfreader.org/download-free-pdf-viewer) | x64 版で PDF のテスト画像を表示 |
| [qView 7.1](https://github.com/jurplel/qView/releases/tag/7.1) | x64 版で PNG を表示 |
| [VLC 3.0.24](https://www.videolan.org/vlc/download-windows.html) | x64 版で MP4 の再生とフレームの変化を確認。音声出力は未検証 |
| DaVinci Resolve 21.2.2 | Windows 版と NVIDIA RTX 5060 Ti で、クイックエクスポートの H.264 Master と ProRes 422 HQ を確認。[書き出しの条件](#h264-で動画を書き出せない) |

LibreOffice は各アプリの起動用 EXE と、文書の画面を表示するプログラムが別々です。標準の場所に入れた場合、文書が一つなら「表示」と「停止」を使えます。最小化した文書を含めて複数開いている場合は、目的の文書をアプリ側で閉じてください。書式を変えるか確認されたときは、内容を確認してから自分で選びます。複数の文書をまとめて閉じる可能性があるため、この構成ではアプリ単位の強制停止を無効にしています。

## 症状別の確認方法

### ダウンロードした Windows アプリが右クリックの候補にない

ダウンロードだけでは登録されません。文書や画像の右クリックから **Windows アプリで開く (WinHarbor) → この PC から選ぶ…** でアプリ本体の EXE を選び、**「別のアプリケーションで開く」に追加** をオンにします。[ZIP やインストーラーを使う場合](GUIDE.md#文書を開くアプリを追加する)も文書から始められます。

- **WinHarbor 自体が候補にない** ときは、すべてのアプリを表示するか、Linux のアプリメニューから **Windows アプリで開く (WinHarbor)** を探してください。なければ WinHarbor の「設定」→「ファイルマネージャー」→「設定」で追加します。
- **特定の種類だけで候補に出ない** 場合は、ファイルのプロパティで Linux が認識した種類を確認します。明示された既定のアプリを確認できない種類では、共通の選択画面を優先候補に加えません。既定の設定を変えた後は、ファイルマネージャーとの連携をもう一度保存すると候補を更新できます。
- **アプリだけが起動し、文書が開かない** ときは、選んだ EXE がアプリ本体か、ファイルのパスを引数に取るか確認してください。まず 1 件で試してください。専用の起動引数、Windows のシェル拡張、DDE だけで文書を開くアプリには対応できない場合があります。

### ZIP を追加できない

ZIP を開いたときに本体の EXE が表示されない場合は、ダウンロードが完了しているか、配布元が案内している Windows 用のファイルか確認してください。保存または Deflate で圧縮された 2 GiB までの ZIP に対応します。展開後は合計 4 GiB、フォルダーを含めて 20,000 項目、EXE は 128 件までです。ファイル名は UTF-8 の指定を優先します。指定がなければ ZIP 全体で UTF-8、CP932、CP437 の順に判定するため、複数の文字コードで読める名前や文字コードが混在した ZIP では文字化けする場合があります。ZIP に入った MSI は、配布元の手順に従って先に展開し、MSI を開いてください。

同じ ZIP を再び開いて「追加済みのアプリに変更があります」と表示された場合、アプリが作成した設定や保存データが含まれていることがあります。アプリ一覧から開いてください。登録解除後は「インストール済みを探す」で本体を探せます。

### Chrome から Windows 版 Claude に戻るときに Linux 版が開く

1. WinHarbor の **アプリ** から登録済みの Windows 版 Claude を起動します。初回は **連携して起動** を選びます。以前「連携せずに起動」を選んだ場合は「アプリ設定」→「ログイン設定」→「設定する」を押します。設定したままアプリが閉じている場合、Linux 版が受け取るのは通常の動作です。
2. Windows 版の画面からログインをやり直します。Windows 版を開いたまま Chrome で続け、**Claude (WinHarbor) を開く** を押します。Linux 版の名前が出たらキャンセルします。URL やコードはコピーして共有しないでください。
3. アプリ一覧で **ブラウザー連携中** から **ログイン用リンクをアプリに送りました** に変わったら、Windows 版で認証結果を確認します。開いたままの **ログイン設定** も自動で更新されます。表示が変わらない場合は **ログイン設定** → **もう一度確認** を押します。

2.1 の常時受け取りを使っていた場合や、別のアプリが受け取り先を変更した場合は、いったん解除してから自動切り替えを設定し直せます。同じ種類のログインを両方のアプリで同時に始めないでください。

Linux の既定アプリとは別に、Chrome などで以前選んだアプリをデスクトップが記憶することがあります。2.3 以降は、自動切り替えを許可した Windows アプリを開くと、その記録のうち元の受け取り先を自動で選ぶものも切り替えます。毎回確認する設定や、ほかのアプリを指定した選択は尊重します。後者が原因で戻れない場合はブラウザーやデスクトップ側でアプリの選択を確認してください。Linux 版の削除や、ブラウザーの履歴の一括消去は必要ありません。

端末からも状態を確認できます。`xdg-mime` だけではブラウザーが記憶した選択は確認できません。

| 表示 | 意味 |
| --- | --- |
| `automatic` | Windows 版の起動中だけ切り替える設定 |
| `active` | その種類のリンクの現在の既定が WinHarbor |
| `browser_choices` | 起動前に記憶されていた選択のうち、今回の切り替え対象になった数。ゼロでも正常な場合あり |
| `ready` | デスクトップと確認できたブラウザーの受け取り先に矛盾がない。ブラウザー側の確認が表示される場合あり |
| `forwarded` | 今回の自動切り替え中に、リンクを受け取るために起動した Windows プロセスが一度以上正常に終了した。認証が完了したかは Windows 版で確認する |

Windows 版を閉じると元の設定に戻り、受け渡しの表示も消えます。監視処理が中断した場合は、WinHarbor を開き直すか、次の状態確認で復元を試みます。

```sh
"$HOME/.local/bin/winharbor" --json claude-links status
xdg-mime query default x-scheme-handler/claude
```

デスクトップ固有の設定が優先される場合は変更を取り消します。Windows 版の内容が異なる場合、実行中の候補が複数ある場合、送信直前にアプリを閉じた場合はログイン用リンクを渡しません。別のアプリに送り直すこともありません。通常の `claude://claude.ai/…` は元の受け取り先に渡します。Claude Code の `claude-cli://` は対象外です。

### ほかのアプリで「ログイン設定」が表示されない

WinHarbor をメニューに追加し、アプリを一度起動して閉じた後に「アプリ設定」を開いてください。Windows のレジストリに独自の URL Protocol を登録し、その宛先が登録済みの EXE と一致する場合だけ候補を表示します。`winharbor links list アプリ名` でも確認できます。

対応するのは `example-chat://login/callback?…` や `example-chat:/oauth2/redirect?…` のような、ログインと判断できる形式です。Web サイトの既定、メール、Steam などの受け取り先は変更しません。外部の更新プログラムを経由する方式、アプリ固有の引数が必要な方式、HTTP のローカルサーバーへ戻る方式はこの機能の対象外です。EXE の更新で照合に失敗した場合は、配布元を確認のうえ連携を解除し、再設定してください。

### LINE 本体が CRYPT32.dll で止まる

`Security verification failed` と表示され、対象が `C:\windows\system32\CRYPT32.dll`、理由が `NO_SIGNATURE` なら、LINE が Windows の機能を提供する Wine の DLL に署名を見つけられなかった状態です。アカウントを使わない隔離環境でも、26.7.0.4043 と Wine 11 の組み合わせで同じ画面が出ました。認証が通ったかどうかは、この警告からは分かりません。

- **同じ版の再インストール、再ログイン、保存先の作り直しは不要です。** セットアップの終了値が 0 でも、本体が起動できるとは限りません。署名確認を無効にしたり、入手元が不明な DLL を入れたりしないでください。
- WinHarbor は検証したファイルの組み合わせが一致するときに限り、起動前にこの理由を表示します。**原因を確認** から公式の対応状況を確認できます。別の版に変わったときは通常どおり開けます。動作の保証はありません。
- [公式の Chrome 版](https://chromewebstore.google.com/detail/line/ophjlpahpchlmihnnnihgmmeilfjmjjc?hl=ja) は Linux に対応しています。[提供終了の告知](https://help.line.me/line/smartphone?contentId=200001456&lang=ja) に合わせて、2027 年 1 月 26 日（日本時間）以降は WinHarbor 内の配布ページへのボタンを表示しません。拡張機能のインストールやログインは自動で行いません。
- [32 bit 版は更新サポートが終了](https://help.line.me/line/desktop/?contentId=10002433&lang=ja)しています。検証した旧版はログイン画面に進みましたが、入力前から一時的にログインできない旨のエラーが出たため、切り替え先には使っていません。

[WineHQ にも別の版で同じ症状の報告](https://list.winehq.org/hyperkitty/list/wine-bugs%40list.winehq.org/thread/3JDF4ACJN23JWB67IFVPT34E5LTB4X2Q/)があります。[検証に使用した版と範囲](TESTING-HISTORY.md#windows-版-line)も参照してください。

### LINE のセットアップが終了値 255 で閉じる

`LineInst.exe` には同名の小型版と本体入りの版があります。小型版（903,088 バイト）を Wine 9 と 11 で開いたところ、`C:\windows\syswow64\gdiplus.dll` に対する `NO_SIGNATURE` が表示され、閉じると終了値 255 になりました。このエラーは画面にしか出ず、ログには残らない場合があります。

**原因を確認** → **LINE のセットアップを開く** で[公式の本体入りセットアップ](GUIDE.md#windows-版-line-のセットアップ)を試せます。サイズや SHA-256 が合わない場合、配布元がファイルを更新した可能性があります。WinHarbor を更新し、対応する版を確認してください。

本体入りセットアップに切り替えると、小型版で止まった先の使用許諾画面までは進めます。本体で上記の `CRYPT32.dll` が出た場合は、セットアップのやり直しを中止してください。

### ほかのアプリが終了値 255 で閉じる

終了値だけでは原因を特定できません。セットアップの画面に出たファイル名やエラーの文面を確認し、「原因を確認」で不足している DLL などの案内があればそちらを優先してください。`winemenubuilder.exe` の 126 は LINE の使用許諾画面まで進んだときにも出ています。`CoReleaseMarshalData` のメッセージだけでも原因は判断できません。

「同じ環境のほかの処理が終わるのを待っています」は、同じ環境の子プロセスや別のアプリが終了するのを待っている状態です。親がエラーで終わった場合は待機中でもログを確認できます。原因を調べるために環境全体を停止する必要はありません。

### Discord のセットアップがすぐに閉じる、更新が進まない

[Windows 版の動作条件](https://support.discord.com/hc/en-us/articles/213491697-What-are-the-OS-system-requirements-for-Discord)を満たす機能が Wine ですべて使えるとは限りません。症状に合わせて次の手順をお試しください。

- **セットアップが閉じて本体が見つからない**　`DiscordSetup.exe` を WinHarbor で開き、**追加して開く** を選びます。Wine Mono がない環境で .NET Framework の導入に失敗しても、セットアップが終了値 0 を返すケースを確認しています。専用の環境で必要な部品を準備します。
- **更新を繰り返す**　初回は **初回更新をまとめて準備する** をオンにします。Discord が大きなファイルを受信中、最後の一部を取得できずに再試行することがありました。事前に取得しても、配信元が別の版を要求した場合は Discord 側での通信が必要です。
- **更新の確認中に止まって見える**　事前取得が済んでいても、起動時に Discord が配信元へ問い合わせます。1.0.9274 の試験では約 60 秒後に自動で再試行し、ログイン画面が開きました。まず 1〜2 分待ちます。同じ状態が続く場合は、通信を確認し、WinHarbor から Discord を停止して開き直してください。
- **事前取得ができない**　通信や空き容量を確認してください。オフにして追加することもできます。署名やハッシュの不一致が出たときは、手元のファイルの出所と版を確認してください。
- **タイトルバーが隠れる、サイズ変更中に白くなる**　通知領域に残っている Discord も終了し、WinHarbor から開き直してください。専用環境の Discord に限り、Wine のウィンドウ枠と再描画の設定を調整します。手動で指定した `Decorated` と `ClientSideGraphics` は保持します。
- **Phoenix が見つからない**　Discord の設定で「システム」→「Phoenix」を確認します。[先行提供の条件](https://support.discord.com/hc/en-us/articles/45653406599575)は Discord が管理しています。導入済みなら WinHarbor の「インストール済みを探す」で **Discord Phoenix** を別のアプリとして追加できます。従来版の登録はそのまま残ります。Wine 上での Phoenix の動作は未確認です。
- **更新後に本体が移動した**　「インストール済みを探す」で Discord を検索し、`app-版番号/Discord.exe` を確認してください。自動更新で別の版のフォルダーが作られた場合、登録先の変更が必要になることがあります。`Update.exe` や一つ上のフォルダーにある小さな起動用 EXE は登録しません。

### ウィンドウの端に白い線が残る

X11 と Xwayland では、アプリを問わず、Wine のサイズ変更用の枠を判別できれば画面の端の色に合わせます。`libXdamage.so.1` が使える場合は、表示中の子ウィンドウが 1 つで、その周囲に細い枠があるときに限り、後から描き直された枠も調整します。映像や Wine の配色設定は変更しません。枠を判別できない場合は元の色が残ります。

### Claude のダウンロードが 100% で止まる

`Download complete` はダウンロードの完了を示します。Claude Setup が別プロセスを起動すると、署名検証のエラーはそちらが書く `C:\users\<ユーザー名>\Temp\ClaudeSetup.log` にだけ残ることがあります。WinHarbor は起動ログと同じ取得ファイル名の行を探し、`0x800B0003` が見つかれば診断に表示します。これは [TRUST_E_SUBJECT_FORM_UNKNOWN](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-erref/705fb797-2175-4a90-b5a3-3918024b10b8) です。このコードだけでファイルが改ざんされたか、無害かは判定できません。

「アプリ」から登録済みの本体を開くか、[導入ガイド](GUIDE.md)の手順で Windows 版を検証して登録します。失敗したセットアップを繰り返す必要はありません。ダウンロード先が残っていれば `winharbor diagnose 実行ID` でも候補を確認できます。削除済みの環境からは自動で取り出しません。端末で元のセットアップを明示的に使うには `open --original` を指定します。Wine 側の署名検証の対応状況はこの指定でも変わりません。

`winemenubuilder.exe` のエラー 126 は Linux の関連付けを守るためにこのヘルパーを無効にしたときにも出ます。初期化中の OLE / RpcSs のメッセージやプロキシの検出エラーだけで、後続のアプリの失敗原因を決めないでください。「実行状況」、親の終了値、アプリ固有のログを併せて調べます。CP932 と UTF-8 の混在は行単位で処理します。保存前に置換済みの文字は復元できません。

登録後に起動できないときは Wine 11 で作った環境かどうかを確認してください。Web 認証、ファイル関連付け、サービスや [Claude の Windows 向け配布機能](https://support.claude.com/en/articles/12622703-deploy-claude-desktop-for-windows) に依存する機能には制約があります。署名または証明書の検証に失敗した場合は、公式配布元、システム時刻、CA 証明書、失効確認先への接続を確認します。検証を無効化するオプションはありません。

### Steam に「Steam now requires user namespaces to be enabled」と表示される

Steam がゲームの実行に必要なプロセスを作れない場合のエラーです。[Ubuntu 24.04 の保護設定](https://documentation.ubuntu.com/release-notes/24.04/) や起動方法によって結果が変わります。[Flatpak の要件](https://github.com/flatpak/flatpak/wiki/User-namespace-requirements)も関係するため、配布版を変えれば必ず起動できるとは限りません。

1. 以前のランチャーを直接開かず、WinHarbor の **ゲーム** → **Steam** から開きます。管理版で同じ制限が検出された場合は、導入済みの Flatpak 版を選択します。
2. 「Steam を準備」が出たら、必要な容量と配布元を確認します。「追加して開く」を押すと [Flathub 版](https://github.com/flathub/com.valvesoftware.Steam) をこのアカウントに導入します。Flatpak 自体がなければ、ディストリビューションのソフトウェア管理で Linux 版 Steam の提供状況を確認してください。
3. `winharbor games check-steam` で確認できます。Flatpak 版でも失敗する場合は、デスクトップにログインし直し、Flatpak とポータルが利用できるか確認してください。WinHarbor はカーネルや AppArmor の設定を変えません。

この方法は元のゲームデータを移動しません。配布版により Steam の保存先が異なるので、ログインと再ダウンロードが必要になる場合があります。入力機器の権限について Steam が警告を出すこともあります。コントローラーにはディストリビューションの `steam-devices` などの対応が必要な場合があります。

### ゲームが起動しない、黒い画面になる

1. Steam で入手したタイトルなら、ライブラリ一覧から Steam で起動します。Steam がゲームの所有権、更新、起動オプション、[Proton との互換性](https://partner.steamgames.com/doc/steamhardware/proton) を扱います。インストールが進行中の場合は完了後に再読み込みしてください。タイトルが見つからない場合は「ゲームを追加」に Steam ストアの URL または数字の App ID を入力します。
   管理版と Flatpak 版では `DISPLAY` が設定されていて [xdpyinfo](https://xorg.freedesktop.org/archive/X11R7.0/doc/html/xdpyinfo.1.html) がある場合に画面を確認します。X サーバーに接続できないときや GLX が無効なときはクライアントを起動しません。リモート画面で失敗する場合は、GLX が使えるローカルの画面で試してください。
2. 単体の EXE なら、ゲーム用 DirectX を使う環境が 64 bit で Wine 11 以上か確かめます。ゲーム用 DirectX の追加時にメモ帳などが既に動いていた場合は、作業を保存してその環境のすべてのアプリを閉じてから開き直します。自分で DLL を差し替えた環境は保護のため処理を中止する場合があります。新しい環境で試してください。
3. 「ゲーム」→「GPU の設定」または `winharbor games gpu` で対象の GPU を確認します。指定した GPU が一覧になく、ほかの GPU があれば今回だけ自動で選びます。一覧を取得できないときは、保存した指定を使います。[DXVK が求める Vulkan の機能](https://github.com/doitsujin/dxvk/wiki/Driver-support)、GPU ドライバー、X11 / Xwayland の GLX を確認します。Wine 11 のゲームモードは WoW64 で x86 アプリからも 64 bit の Vulkan を使います。Linux 版 Steam や他の Wine では別途 32 bit 用 GPU ライブラリが必要な場合があります。
4. `winharbor run 登録名 --no-game` で通常の Wine に戻して比較します。`--game` と `--no-game` は今回だけの指定です。必要な Visual C++ や .NET は同じ環境に入れます。すべてのゲームで同じ DLL や設定が適切とは限りません。
5. 日本語を含むフォルダーで `No Unicode translation` が出るゲームには、管理版 Wine と「ゲーム用 DirectX」の組み合わせで短いパス名を自動的に試します。ファイル名自体やゲームが追加で読み込むデータの文字コードまでは変更しません。

一時マウントが禁止されている PC では、ゲーム本体の代わりに `C:\WinHarbor Games` 内の本体へのリンクを開き、同じフォルダーの描画 DLL を使います。元の EXE・DLL は置き換えません。ゲーム付属の DLL と衝突するときは中止します。本体の場所を厳密に確認する製品、ほかのフォルダーで起動する子プロセス、特殊なデータ配置には対応できない場合があります。セーブデータがこのフォルダーに残る製品もあります。ゲームが保存時にリンクをファイルに置き換えた場合、同じ名前のセーブデータや設定はこのフォルダーのものを優先します。元のファイルとは同期しません。

### XboxInstaller.exe が閉じる、ゲームが見つからない

Microsoft 署名を検証した x86 版 XboxInstaller.exe は、Wine 11.0 の検証用環境で Wine Mono が見つからず終了しました。Wine Mono 10.4.1 を追加しても、画面の読み込み中に `Windows.Foundation.UniversalApiContract`（7.0.0.0）またはその依存先を読み込めず、`XamlParseException` で終了しました。Windows のバージョン表示を変えるだけでは Microsoft Store や Gaming Services は導入されません。

単体で起動できる Windows ゲームなら「ファイルを選択」または「フォルダーから探す」を使います。同名の別配布版をすでに持っていれば、「ゲーム」→「Xbox PC アプリ」→「PC 版を探す」で一覧を検索できます。ライセンスは配布元ごとに必要です。GDK を使うゲームがすべて Store 専用とは限りません。Microsoft の資料に [PC ゲームの配布方式](https://learn.microsoft.com/en-us/windows/apps/publish/whats-new-game-publishing)、[MSIXVC と Gaming Services の依存関係](https://learn.microsoft.com/en-us/xbox/gdk/docs/features/common/packaging/packaging-testing-pc-install?view=gdk-2604)、[PC Game Pass の動作条件](https://www.xbox.com/en-US/xbox-game-pass/pc-game-pass)が記載されています。

Xbox PC アプリ本体が必要なら「ゲーム」→「Xbox PC アプリ」→「開く」から[手元の Windows 11 を使う手順](GUIDE.md#ローカルの-windows-で-xbox-を開く)に進みます。**Play** から起動できるのは Windows のスタートメニューで名前が一つだけ一致し、パッケージ形式の識別子を持つ場合です。同名のアプリが複数ある場合や識別子が対象外の場合は、Windows 側の Xbox で選択してください。Microsoft アカウント、利用権、タイトル別の動作条件は確認が必要です。

### 仮想 PC を使うには

「設定」→「Windows 仮想 PC」または `winharbor pc status` で KVM、QEMU、OVMF、TPM の不足を確認します。メモリは 4 / 8 / 12 / 16 GiB から選び、起動時にホストに 2 GiB 以上残ることを確認します。ISO と受け渡し用ファイルは一つずつ指定します。新しい仮想 CD を渡す場合は Windows で「WINHARBOR」を取り出し、「Windows に渡す」を選びます。旧版で起動したままの仮想 PC に受け渡し用ドライブがない場合は、Windows を通常の手順でシャットダウンしてから新しい版で起動してください。`pc powerdown` は電源ボタンの要求を送るだけです。未保存の内容があると Windows 側で確認が必要になる場合があります。仮想 PC の利用を禁止するゲームや、実機のドライバーが必要な製品は動作しない場合があります。

### 「別のアプリケーションで開く」に見当たらない

1. メニューに WinHarbor があるか確認します。配布ファイルを起動しただけでは登録されません。
2. GNOME では「その他のアプリ」も検索します。「設定」→「ファイルマネージャー」→「設定」→「候補に追加」または `./dist/winharbor install --open-with` を使えます。既定が未指定なら、OS の自動選択が変わる場合があります。
3. 次のコマンドでファイルの種類と、登録したエントリーを確認します。

```sh
entry="$HOME/.local/share/applications/io.github.winharbor.WinHarbor.desktop"
desktop-file-validate "$entry"
xdg-mime query filetype "/path/to/Example.exe"
gio mime application/vnd.microsoft.portable-executable
gio mime application/x-msi
gio mime application/msix
gio mime application/appx
```

`XDG_DATA_HOME` を設定している場合は `entry` の先頭を該当する保存先に合わせてください。デスクトップ側が一覧をキャッシュしている場合はファイルマネージャーを開き直します。ファイルの種類が汎用の `application/octet-stream` や OLE 文書としか認識されない環境では、管理画面の「ファイルを開く」から選択します。汎用の種類をすべて関連付けると、Windows アプリ以外のファイルも候補に入ってしまいます。

### Wine が見つからない、起動直後に終了する

「設定」→「ランタイム」→「再確認」または `winharbor runtime list` を使います。ランチャーから起動したときの `PATH` は端末と異なることがあります。「Wine を登録」からローダーと対応するサーバーの絶対パスを登録し、そのランタイムを指定して環境を作成してください。登録時の版確認では指定した Linux プログラムを実行するので、配布元を確認してください。

32 bit アプリの場合は Wine が x86 を実行できるか確認します。Ubuntu の従来構成では 32 bit 用のパッケージ・ライブラリも必要です。Wine を別の場所に移した場合は、ログのエラー、環境で確認済みの版と現在の版を比較します。変更の承認はバックアップ後に行ってください。

### インストーラーは終わったのに本体が一覧にない

ほかにセットアップの画面が出ていれば、完了後に「アプリ」へ戻ります。表示されない場合は **インストール済みを探す** で製品名を検索してください。準備済みのすべての場所から、標準のスタートメニューにある単純なショートカット、`Program Files`、`Program Files (x86)`、`WinHarbor Packages`、各ユーザーの `AppData/Local/Programs` などを調べます。「インストーラー」→「本体を探す」では、そのセットアップを実行した場所だけを調べます。

既定外の場所に入れた場合は「設定」→「実行環境」→「管理」→「C ドライブを開く」で本体を確認します。環境を選び直すには外部ファイルの「アプリ設定」を使います。管理中の C ドライブにあるファイルを別環境から起動することはできません。

### DLL やランタイムが不足している

直近の起動に失敗した場合、アプリやゲームの一覧で **原因を確認** を選ぶと該当する実行ログを表示します。Wine Mono が必要な場合はログ画面からも追加できます。

セットアップの終了値が 0 でも、後から起動した処理でインストールが取り消される場合があります。WinHarbor はセットアップ用の EXE、MSI、依存ソフトの導入時に、Wine Mono の不足で KB2934520 のインストールが取り消された記録を確認し、見つかったときは失敗を表示します。一般のインストーラーすべてで導入の成否を自動判定できるわけではありません。

「設定」→「実行環境」→「管理」→「依存ソフトと導入履歴」で、「Visual C++・.NET を取得」または「インストーラーを選択」を使います。自動で不足 DLL を推測したり、不明な配布先からダウンロードしたりはしません。インストーラーの起動履歴と、Windows のアンインストール情報に登録された製品は別々に表示されます。レジストリは Wine サーバーが終了するまでディスク上の情報が古い場合があります。

### 閉じたはずの Windows 版 Claude がブラウザーと連携したままになる

× でウィンドウを閉じても Claude は通知領域に残る場合があります。WinHarbor で **表示** を押し、確認が出たら **もう一度開く** を選びます。Windows 版 Claude の左上のメニューから **ファイル → 終了** を選びます。通知領域から終了できないときは、WinHarbor の **停止** を押します。「Windows 版 Claude はまだ実行中です」と表示されたら、保存を済ませ、対象を確認して **強制停止** を選びます。通常の停止や確認のキャンセルだけでブラウザー連携を切り替えることはありません。旧版で起動したアプリは、アプリ自身のメニューから終了してください。

Ubuntu 24.04 の GNOME Shell 46 と AppIndicators の組み合わせでは、通知領域の **終了** を 2 回続けて操作し、終了と元の関連付けへの復元を確認しました。メニューの下端にはクリックしても反応しない余白があります。「終了」の行に背景色が付いていることを確認してクリックしてください。ほかの通知領域では初回や再起動後にアイコンが表示されず、メニューを開けない場合があります。

### 「停止」を押しても閉じない

保存確認が出ていないか、ウィンドウを閉じた後も通知領域に残るアプリかを確認します。通常の停止は X11 または Xwayland のウィンドウに終了を依頼します。別の EXE に処理を引き継いだ場合や古い WinHarbor から開いた場合は、アプリ自身から終了してください。WinHarbor が対象を照合できる場合のみ、その起動の強制停止を選べます。ほかのアプリも含む環境全体の停止は最後の手段です。

### アプリを閉じても「ほかの処理が続いています」と表示される

同じ EXE で再起動したアプリを追跡できたときは「実行中」のまま表示し、個別に停止できます。親が正常終了していても、アップデーター、子プロセス、同じ環境の別アプリ、常駐サービスが動いていれば待機が続きます。`winharbor status --all` と `winharbor logs 実行ID` で確認してください。アプリの通常の終了操作を優先し、強制停止は未保存データを失ってもよいと判断したときだけ使ってください。

### 文字が四角くなる、入力できない

まず同じ環境のアプリをすべて閉じ、もう一度開きます。日本語で使う場合、新規環境と既存環境の両方で不足している代替書体の設定を補います。既存の割り当ては上書きしません。「設定」→「文字と表示」で書体の補完、表示サイズの変更、色にじみの抑制ができます。Noto CJK が見つからない場合は同じ画面で追加できます。独自の文字描画、大きさが固定されたボタン、アプリの書体指定、IME の動作は個別の調整が必要です。

`fc-match :lang=ja` は Linux 側の候補を表示します。WinHarbor で追加した Noto CJK や IPA フォントは Wine の起動時だけ参照します。Wine 11 の DirectWrite では、IPA だけを追加した環境で「Tahoma」などを指定したときに日本語が欠ける例がありました。Noto CJK を追加した環境では、検証した 12 書体すべてで欠けが解消しました。日本語環境で新しく作るメモ帳の本文には初期値として `MS Gothic` を指定します。

例えば [CrystalDiskMark の拡大率](https://github.com/hiyohiyo/CrystalDiskMark/blob/master/DiskMarkDlg.cpp#L550-L560) は 150% の次が 200% です。Wine で 175% を選んでも、アプリ内のボタンや数値が 150% のときと同じ幅になることがあります。見切れるときはアプリ側と環境側で共通の倍率を試してください。

### Linux の文書が Windows から見えない

文書を WinHarbor の「アプリ」にドロップして使いたい本体を選びます。アプリが起動引数を受け取れない場合は、「フォルダー」で Windows 側のパスをコピーして、アプリ内の「開く」へ貼り付けます。別の場所に同名の文書を作らないように、初めは試し書き用のファイルで保存結果を確認してください。Wine のメモ帳と [Windows 版 Notepad++](TESTING-HISTORY.md#windows-版-notepad-で-linux-の文書を編集する) で、Linux の元のファイルを上書きできることを確認しました。Windows 版 Claude での実際のログインやファイル編集、Cowork の動作は未確認です。

### CrystalDiskMark の読み取り速度が SSD の仕様を超える

2.9.4 以降では x86_64 Linux 用の配布版から `DiskMark64.exe` を起動すると、本体と付属の `CdmResource/DiskSpd/DiskSpd64.exe` の SHA-256 を照合します。対象は確認済みの 9.0.3 x64 です。異なるビルド、32 bit 版、別の Windows アプリから起動した場合は対象外です。

該当する起動に限り、一時フォルダーに展開したライブラリを [LD_PRELOAD](https://man7.org/linux/man-pages/man8/ld.so.8.html) で読み込みます。DiskSpd64.exe が CrystalDiskMark の一時ファイルを読み書きするときに Linux の O_DIRECT を指定します。管理者権限やキャッシュの一括消去は不要です。測定用ファイル以外の読み書きや、スコアの計算方法は変更しません。Wine 11 では 32 bit の補助プロセスがライブラリを読み込めず ELFCLASS64 と記録する場合があります。通常は `/tmp` を使い、ライブラリを実行できない場合は本人専用のキャッシュを試します。どちらも使えなければ理由を表示して起動を中止します。

測定用ファイルで最初の読み取りまたは書き込みが要求したバイト数まで完了し、[O_DIRECT](https://man7.org/linux/man-pages/man2/open.2.html) が有効なことを確認してから `DiskSpd: O_DIRECT` と記録します。`tmpfs` や `ramfs` ではメモリー上の測定と表示します。読み書きの失敗、短い転送、確認できなかった場合の警告が一つでもあれば、その回の測定値を使わないでください。

検証した保存先はローカルの ext4 です。ファイルシステムやネットワーク共有によっては要求が反映されない場合があります。SSD 内のキャッシュや Wine の処理も結果に影響します。物理デバイス単体の性能や Windows 実機と同じ結果は保証できません。画面を閉じたときにも終了値 2 や 115 が返るため、ほかに異常の記録がなければ終了値をそのまま表示します。

CrystalDiskMark は読み書きの速度を測ります。CrystalDiskInfo のような健康状態の検査ではありません。Wine の C ドライブは通常 Linux 上のフォルダーで、Windows で指定したファイルキャッシュの扱いが Linux で同じになるとは限りません。

直接 I/O を指定しない場合の比較では、[CrystalDiskMark が使う DiskSpd](https://github.com/hiyohiyo/CrystalDiskMark/blob/master/DiskBench.cpp) を使い、Wine 9 と 11 の直接起動・WinHarbor 経由の両方で比較しました。メモリーに読んでおいた小さなファイルでは、何十 GB も読み取れたのにそのプロセスのディスクからの読み取り量は増えませんでした。[Windows のバッファー制御](https://learn.microsoft.com/en-us/windows/win32/fileio/file-buffering)と Linux の [O_DIRECT](https://man7.org/linux/man-pages/man2/open.2.html) の違いにも注意が必要です。

この条件での高い数値は物理 SSD の転送速度や異常を示しません。WinHarbor 固有の速度変化を示す証拠もありません。書き込み値の原因や個別のドライブの健康状態はこの試験では判定できません。[比較方法と範囲](TESTING-HISTORY.md#ファイルの読み取りを比較する)を参照してください。

### 環境の破損、監視の中断と表示された

実行環境を手動で移動したり差し替えたりした場合や、権限・レジストリの情報が一致しない場合は起動を止めます。古い環境を消して作り直す前に、レジストリと利用者のデータを保全してください。監視の中断はアプリの終了を保証しません。動作中の実行環境を別の Wine から同時に操作しないでください。

Windows で予約された文字を含む名前、バックスラッシュや制御文字を含むパス、ネットワーク URI、配布元が不明なファイルは避けます。ハッシュやファイル形式の検査を通っても、安全なプログラムという意味ではありません。

### DaVinci Resolve で「未対応の GPU 処理モード」と表示される

Ubuntu 24.04（x86_64）で NVIDIA のドライバーを使っている場合は、他の Windows アプリを終了し、WinHarbor から **DaVinci Resolve** を開いて **準備して起動** を選びます。以降は同じ環境の Windows 版 Resolve を開くと自動で適用します。64 ビット版 Wine 11 以降と Vulkan が必要です。Resolve を使っている間、同じ Windows 環境の他のアプリは起動できません。

初回に GitHub、Ubuntu、Microsoft から必要なファイルを取得します。DXVK と [nvidia-libs](https://github.com/SveSop/nvidia-libs) を使い、同じ環境の System32 に nvapi64.dll を追加します。このファイルは同じ環境の他のアプリからも見えます。既存ファイルは上書きしません。GPU の検出と動画の再生に必要な nvcuda.dll と ucrtbase.dll は、Resolve の起動時にだけ読み込みます。デスクトップで bubblewrap が使えない場合は、環境内の `C:\WinHarbor Resolve` に専用の起動フォルダーを作り、Wine 11 の動画再生用ランタイムを読み込む際に変換用のライブラリを使います。OS の権限設定を変更する必要はありません。Microsoft のインストーラーは実行しません。

Windows 版 21.2.2 と RTX 5060 Ti で確認しました。AMD・Intel GPU、Studio 版、外部プラグインやすべての動画形式の動作は未確認です。

**再生時に「GPU メモリがいっぱいです」と表示される場合**　メモリに余裕があっても、プレビューの描画に CPU が使われ、NVIDIA の GPU と映像を受け渡せないと、この警告が出ることがあります。WinHarbor は CUDA を使う Resolve の起動時に、`/usr/bin/glxinfo` があれば描画先を調べます。NVIDIA で描画できることを確認した場合に限り、必要に応じて Resolve の描画を GLX に切り替えます。Ubuntu では `mesa-utils` に `glxinfo` が含まれます。実際に GPU メモリが不足している場合は、他の GPU 使用アプリを閉じるか、タイムラインの解像度を下げてください。

**閉じた直後に開き直すには**　画面が消えても、Resolve の終了処理が 1 分以上続く場合があります。アプリ一覧に「終了処理中」と表示されたら、**開き直す…** → **終了後に開く** を選びます。最大 75 秒待ち、正常に終了したら自動で開きます。待機をキャンセルしても、終了処理は続きます。

### H.264 で動画を書き出せない

1. WinHarbor を更新し、同じ環境の Windows アプリをすべて終了します。通知領域に残っているアプリも終了してください。
2. Ubuntu では `gstreamer1.0-tools` と `gstreamer1.0-plugins-bad` が必要です。`gst-inspect-1.0 nvcudah264enc` または `gst-inspect-1.0 openh264enc` のどちらかでエンコーダーの情報が表示されることを確認します。
3. WinHarbor から 64 ビット版のアプリを開き直します。Resolve では **クイックエクスポート → H.264 Master** を選びます。

対象は WinHarbor が配布する 64 ビット版 Wine 11.0（`wine-11-noble`）で、標準の `mfh264enc.dll` の SHA-256 が検証済みの値と一致する環境です。WinHarbor は Windows Media Foundation に H.264 と AAC のエンコーダーを別々のクラスとして登録します。既存の DLL は上書きしません。同じ環境のほかの 64 ビットアプリでも、Windows Media Foundation に登録されたエンコーダーを選べる場合は利用できます。[登録の仕組みと解除方法（英語）](ADAPTERS.md#media-foundation-encoders)

Windows 版 Resolve 21.2.2 と NVIDIA RTX 5060 Ti で 2 秒の MOV（1920 × 1080、24 fps）を書き出し、全 48 フレームと音声をデコードできました。長時間の書き出しや、ほかの形式・ドライバーでの動作は未確認です。**クイックエクスポート → ProRes 422 HQ** での MOV 出力も確認しています。ProRes はファイルが大きくなるため、保存先の空き容量を確認してください。

Resolve の書き出し中にアプリが強制終了する原因となった OpenNI2 の深度カメラ用ドライバー（libPS1080）は、問題を確認した版に限り Resolve から見えなくします。システムのファイルは変更しません。
