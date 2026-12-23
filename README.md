# WinHarbor

Open a file on Linux, pick a Windows app, and save changes back to the original. WinHarbor remembers which Wine environment each app uses and adds your Windows apps to your file manager’s Open With menu on request. Its game library also lists local games and titles installed through Steam or Heroic.

[Download for x86-64 Linux](https://github.com/AtsukiMC/WinHarbor/releases/latest) · [Get started](docs/QUICKSTART.en.md) · [Compatibility](docs/COMPATIBILITY.en.md) · [Changes](CHANGELOG.md) · [CI results](https://github.com/AtsukiMC/WinHarbor/actions/workflows/ci.yml)

**In development** · [File sets](docs/QUICKSTART.en.md#open-a-file-set) open a group of Linux files in the Windows apps you choose, all in one click. Your default apps stay the same.

Wine apps can access your files. Only open software you trust. The desktop supports English and Japanese. Some diagnostics are still in Japanese.

## Linux で Windows アプリを使う

WinHarbor は、Linux で Windows 向けのアプリやゲームを使うためのオープンソースソフトウェアです。WinHarbor はアプリごとに使う Wine の環境を記憶します。使いたい Windows アプリを右クリックの候補に追加すれば、Linux に保存した文書や画像をファイルマネージャーから直接開けます。

[最新版をダウンロード](https://github.com/AtsukiMC/WinHarbor/releases/latest) · [対応アプリと制限](docs/COMPATIBILITY.md) · [English quick start](docs/QUICKSTART.en.md)

![WinHarbor の初回画面。「アプリを選ぶ」と「文書や画像を開く」から始められます](docs/images/welcome.png)

## Linux 別のダウンロード

[ダウンロードページ](https://github.com/AtsukiMC/WinHarbor/releases/latest)の **Assets** を開き、お使いの Linux に合うファイルを選んでください。対象は Intel または AMD の 64 ビット PC（x86_64）です。

| お使いの Linux | ファイル名の末尾 | インストール方法 |
| --- | --- | --- |
| Ubuntu 24.04、Debian 13 | `_amd64.deb` | ファイルを開き、ソフトウェア管理画面で **インストール** を押します。 |
| Fedora | `.x86_64.rpm` | ファイルを開き、ソフトウェア管理画面で **インストール** を押します。 |
| Arch Linux | `-x86_64.pkg.tar.zst` | [pacman でインストール](docs/GUIDE.md#linux-ごとのインストール方法)します。 |
| その他の Linux、自分のアカウントだけで使う場合 | `-linux-x86_64.tar.gz` | 展開して `dist` フォルダーの **winharbor** を開きます。 |

[必要なソフトウェア](docs/GUIDE.md#必要なもの) · [動作を確認した環境](docs/TESTING-HISTORY.md#linux-別の動作確認)

パッケージのインストールが終わったら、アプリメニューから **WinHarbor** を開きます。管理者権限がない場合は、[tar.gz 版の使い方](docs/GUIDE.md#ユーザー単位でインストールする)をご覧ください。

## 最初の Windows アプリを開く

**アプリを選ぶ** を押して、ダウンロードしたファイルを選びます。WinHarbor の画面にドラッグしても開けます。

| ダウンロードしたもの | 操作 |
| --- | --- |
| インストール不要のアプリ（.exe） | **起動** を押します。次回も同じファイルを使うので、移動や削除はしないでください。 |
| インストーラー（.exe、.msi） | **インストール** を押します。セットアップが終わったら、使いたいアプリの **起動** または **一覧に追加** を選びます。 |
| ZIP 版のアプリ（.zip） | ZIP を選び、中身を確認して **追加して開く** を押します。WinHarbor が自動で展開します。 |

初回は Windows アプリを動かすための Wine の準備に数分かかることがあります。次回からは **アプリ** 一覧で起動できます。別のアプリを追加するには、右上の **アプリを追加** を押します。

> Windows アプリからも Linux 上のファイルを読み書きできます。信頼できる配布元のファイルだけを開いてください。[安全な使い方](SECURITY.md)

## 右クリックで Windows アプリを起動する

ファイルマネージャーで EXE または MSI を右クリックし、**別のアプリケーションで開く → WinHarbor** を選びます。初めて登録するときは、開く前に確認画面が出ます。確認を省くには **選んだらすぐに起動** をオンにします。

候補に WinHarbor がないときは、WinHarbor を開いて次の設定を確認してください。

- **メニューに追加** がある場合は、そのボタンを押し、**ファイルを開く候補に追加** をオンにして **追加** を押します。
- それ以外の場合は **設定 → ファイルマネージャー → 設定** を開き、**EXE と MSI を WinHarbor で開く** をオンにして、**候補に追加** または **保存** を押します。

文書や画像も右クリックから開きたい場合は、同じ画面で **「Windows アプリで開く」を追加** もオンにします。[ファイルマネージャーの設定](docs/GUIDE.md#ファイルマネージャーから開く)

## 文書や画像を Windows アプリで編集する

WinHarbor の **文書や画像を開く** からファイルを選び、使いたいアプリを指定します。

まだ登録していないアプリも、ファイルマネージャーから選べます。例えば、新しくダウンロードしたテキストエディターで開く場合は、次の手順で設定します。

1. テキストファイルを右クリックし、**別のアプリケーションで開く → Windows アプリで開く (WinHarbor)** を選びます。
2. **この PC から選ぶ…** を押し、エディターの EXE を指定します。
3. 次回も右クリックで選べるようにするには、**「別のアプリケーションで開く」に追加** をオンにして **追加して開く** を押します。今回だけ試す場合はオフのまま **開く** を押します。

エディターで上書き保存すると、Linux 上の元のファイルに反映されます。画像など、ほかの形式のファイルも同じ手順で登録できます。

- [ファイルの種類ごとにアプリを登録する](docs/GUIDE.md#文書を開くアプリを追加する)
- [Linux のフォルダーを Windows アプリから開く](docs/GUIDE.md#linux-にある文書をそのまま編集する)

## ファイルセットでまとめて開く（開発中）

撮影プランの PDF、写真、メモを毎回別々に探す手間を省けます。**ファイルセット** にファイルと Windows アプリの組み合わせを保存しておけば、次からは **まとめて開く** を押すだけです。Linux の既定のアプリは変わりません。

[開発版でファイルセットを作成する](docs/GUIDE.md#ファイルセットを使う)

## ゲームを遊ぶ

ダウンロードしたゲームは **ゲーム → Windows のゲーム → ファイルを選択** から EXE を選びます。起動するファイルが分からないときは **フォルダーから探す** を使ってください。

Linux 版の Steam や Heroic にインストールしたゲームは、WinHarbor の **ゲーム** 一覧から起動できます。

Windows 専用のドライバーや一部のアンチチートが必要なゲームは動作しないことがあります。Xbox PC アプリや、Microsoft の Gaming Services が必須のゲームは Wine では起動できません。

- [Steam や Heroic の使い方](docs/GUIDE.md#ゲーム)
- [Xbox のゲームについて](docs/COMPATIBILITY.md#xboxinstallerexe-が閉じるゲームが見つからない)

## 更新とサポート

| やりたいこと | 操作 |
| --- | --- |
| WinHarbor を更新する | **設定 → 更新を確認** を開きます。システム版は **配布ページを開く** から同じ形式のパッケージを入手します。個人用は作業を保存し、Windows アプリを閉じて **更新する** を押します。 |
| インストールしたアプリを探す | **アプリ → インストール済みを探す** を選びます。[一覧に見つからないとき](docs/GUIDE.md#候補に本体が出てこないとき) |
| 起動できない原因を調べる | アプリの **原因を確認** を押します。以前の記録は **設定 → ログ** から開けます。[症状別の対処方法](docs/COMPATIBILITY.md#症状別の確認方法) |
| 不具合を報告する | **設定 → 問題を報告** から、説明やログ、画像を ZIP に保存できます。投稿する場合はブラウザーで GitHub を開きます。[報告の手順](docs/GUIDE.md#問題を報告する) |

[不具合の一覧](https://github.com/AtsukiMC/WinHarbor/issues?q=is%3Aissue+is%3Aopen+label%3Abug) · [新しい不具合を報告](https://github.com/AtsukiMC/WinHarbor/issues/new?template=bug.yml) · [脆弱性を非公開で報告](https://github.com/AtsukiMC/WinHarbor/security/advisories/new)

## 関連ドキュメント

[公式サイト](https://winharbor.hikariserver.com/ja) · [変更履歴](CHANGELOG.md) · [互換機能の仕組みと無効化（英語）](docs/ADAPTERS.md) · [参加ルール](CODE_OF_CONDUCT.md)

- **ユーザー向け**：[使い方ガイド](docs/GUIDE.md) · [アンインストール](docs/GUIDE.md#更新と削除)
- **開発者向け**：[開発に参加する](CONTRIBUTING.md) · [設計](docs/ARCHITECTURE.md) · [テスト](docs/TESTING.md)

## ライセンス

WinHarbor は [MIT ライセンス](LICENSE) で配布しています。Wine や各 Windows アプリには、それぞれのライセンスが適用されます。
