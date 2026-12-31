<div align="center">

<h1><img src="boorulab/gui/static/icon.svg" width="36" height="36" align="absmiddle" alt=""> BooruLab</h1>

**お気に入りの booru のための、強力で多機能な検索。カタログ全体に何でも数秒で問い合わせ、ダウンロードする前に何が手に入るかを正確に確かめ、好きな形で保存できます。**

**[Windows 版をダウンロード](https://github.com/bi-toru-to/boorulab/releases/latest/download/boorulab-windows-portable.zip)** · [macOS・Linux にインストール](#インストール) · [クイックスタート](#クイックスタート) · [全機能](https://bi-toru-to.github.io/boorulab/features/)

Windows、macOS、Linux · [English](README.md)、日本語、[简体中文](README.zh-Hans.md)、[Русский](README.ru.md) · Apache-2.0

<p><img src="docs/images/showcase.webp" width="100%" alt="ワイヤーフレームで描かれた BooruLab の 30 秒のアニメーション。サイトと同じように検索を入力すると件数が 6,109,433 件から 671 件に減り、ファネルが各フィルターの除外した数を示し、保存ダイアログが投稿をアーティストごとのフォルダーに入れて横にタグファイルを置き、コレクションをもう一度実行すると新しいものだけを取得する"></p>

30 秒でわかる BooruLab：カタログ全体を検索し、各フィルターが何を除外したかを確かめ、保存し、新しいものだけを取得します。

</div>

BooruLab は、booru のメタデータ（すべての投稿、タグ、プール、エイリアス）のコピーを手元に置き、それについての問い合わせにあなたのコンピューター上で答えます。ブラウザーで動くアプリであり、コマンドラインツールであり、Python ライブラリでもあります。

<table>
  <tr><td width="1012"><b>何でも問い合わせる</b><br>タグはいくつでも、カタログ全体を対象に。数百万件の投稿でも、タグ検索の件数は約 2 秒で出ます（<a href="docs/measured.md">測定方法</a>）。</td></tr>
  <tr><td width="1012"><b>先に確かめる</b><br>検索で何件見つかるか、各フィルターが何を除外したか、ディスクをどれだけ使うかが、ファイルを 1 つも取得しないうちにわかります。</td></tr>
  <tr><td width="1012"><b>好きな形で保存する</b><br>アーティストや日付でファイル名を付け、リサイズし、各画像の横にタグファイル（その画像のタグを書いたテキストファイル）を置けます。</td></tr>
  <tr><td width="1012"><b>最新の状態に保つ</b><br>コレクションをもう一度実行すると、新しいものだけを取得します。フォルダーにすでにあるファイルは取得し直しません。</td></tr>
</table>

始めるには、[インストール](#インストール)してから[クイックスタート](#クイックスタート)に進んでください。最初の手順では、何もダウンロードせずに BooruLab を試せます。BooruLab が独自の意味で使う言葉は、[このページの用語](#このページの用語)で説明しています。

<div align="center">

**目次**

[機能](#機能) · [知っておきたいこと](#知っておきたいこと) · [インストール](#インストール) ·
[クイックスタート](#クイックスタート) · [サイトとアカウント](#サイトとアカウント) · [ComfyUI](#comfyui) ·
[言語モデル](#言語モデル) · [拡張機能](#拡張機能) · [言語](#言語) ·
[あなたのデータ](#あなたのデータ) · [バックアップ](#バックアップ) ·
[アップグレードとアンインストール](#アップグレードとアンインストール) ·
[環境変数](#環境変数) · [このページの用語](#このページの用語) ·
[問題の報告と質問](#問題の報告と質問) · [ライセンス](#ライセンス)

</div>

## 機能

ここでは主なものを紹介します。[機能カタログ](https://bi-toru-to.github.io/boorulab/features/)（英語）には、すべての機能がどこで使えるかとともに載っています。

### 検索

<img src="docs/images/workbench.webp" align="right" width="48%" alt="ワークベンチ。左に検索とフィルター、中央にラベル付きのサムネイル、右に各フィルターが除外した数を示すファネルと、投稿に共通するタグ">

- おなじみの booru の検索：タグ、`-除外`、`a | b`、ワイルドカード、`order:score`
- サイトの制限なし：タグはいくつでも、全ページ、カタログ全体をオフラインで
- スコア、お気に入り数、ファイルサイズ、解像度、縦横比、再生時間、日付の範囲指定
- プール、そして検索やリスト同士の集合演算
- すでにディスクにある投稿をファイルから見つけ、検索の対象にも除外の対象にも
- 自分用の検索エイリアスと、すべての検索から除外するブラックリスト
- API（プログラム向けの窓口）を通じたサイトのライブ検索。先にダウンロードするものはありません
- 複数のサイトを 1 つのグリッドに。同じ画像は 1 回だけ表示し、そのまま 1 つのフォルダーに保存できます

[検索の全機能](https://bi-toru-to.github.io/boorulab/features/search/) · [サイトとデータベース](https://bi-toru-to.github.io/boorulab/features/sites/)

<br clear="right">

### 保存する前に確かめる

<img src="docs/images/stats.webp" align="right" width="48%" alt="ある検索の統計。459 件の投稿、690 MB を、レーティング、メディア、ファイル形式、スコア、アップロード日ごとに表示">

- 入力するそばから更新される件数
- 各フィルターが除外したものを、ステップごとに
- どんな選択範囲についても、一緒に付いているタグとその頻度
- 好きなラベルを付けられるサムネイルギャラリー
- コレクション全体の試し実行：何件の投稿が、どれだけのディスクを使い、どのフォルダーに入るか

[保存前の確認について詳しく](https://bi-toru-to.github.io/boorulab/features/see-before-saving/)

<br clear="right">

### 保存

<img src="docs/images/save.webp" align="right" width="48%" alt="保存ダイアログ。アーティストごとのフォルダーと、各画像の横のタグファイル。最初の数件が、保存される形で表示されている">

- 投稿のどの属性からでもフォルダー名とファイル名を：`{artist}/{date:%Y-%m}_{id}`
- 各画像の横にタグファイル。カテゴリの順番は自由
- libvips による忠実なリサイズと変換
- アーティストやキャラクターごとの上限、上位 N パーセント、シード指定のランダム抽出
- フォルダーにすでにあるファイルは取得し直さず、止めた保存は続きから再開
- すべてのオリジナルをサイトの md5 と照合
- ディスクに収まらない保存は、始める前に中止

[保存の全機能](https://bi-toru-to.github.io/boorulab/features/save/)

<br clear="right">

### 最新の状態に保つ

<img src="docs/images/collections.webp" align="right" width="48%" alt="3 つのバッチからなるコレクション。それぞれに検索、投稿数、サイズ、フォルダーがある">

- コレクション：前回以降の新しいものだけを取得する、保存した検索とフォルダーのセット
- 保存先フォルダーごとの履歴：何が対象で、何が実際に保存されたか

[コレクションについて詳しく](https://bi-toru-to.github.io/boorulab/features/keep-current/)

<br clear="right">

### 自分好みにする

- ブラウザーで動くアプリ、コマンドライン、Python ライブラリ
- 人気の booru は組み込み済み。ほかの booru もサイトプロファイル（コードではなくファイル）で追加できます
- 6 つのテーマ：ライト、ダーク、ハイコントラスト、パーチメント、サフラン、青写真。自分のテーマも追加できます
- 保存できるレイアウト、自分で選べるショートカット
- 英語、日本語、簡体字中国語、ロシア語
- ComfyUI のノードと、言語モデル向けのツール
- 動画や似た画像などのための[拡張機能](#拡張機能)

[アプリ、コマンドライン、ライブラリ](https://bi-toru-to.github.io/boorulab/features/app/)

<img src="docs/images/themes.webp" width="100%" alt="1 つの検索を表示した BooruLab のウィンドウが、テーマからテーマへ切り替わるアニメーション。表示中のテーマ名も出る：ライト、パーチメント、サフラン、青写真、ダーク、ハイコントラスト">

## 知っておきたいこと

- サイトのカタログのコピーをいったんビルドすれば、その検索にインターネット接続は要らず、サイトに負荷もかかりません。
- 保存されるのはふつうの画像ファイルとテキストファイルです。どんなビューアーやプログラムでも開け、BooruLab がなくても使い続けられます。
- ふつうのコンピューター 1 台で動き、BooruLab 独自のサーバーやアカウントはありません。大きな booru に必要なディスクとメモリは[インストール](#インストール)に書いてあります。

サイトへのアップロード、編集、投票はしません。クラウドで動かしたり、複数人で同時に使ったりするものでもなく、カタログ全体からある画像に似た画像を探すこともできません。大きな設計判断の理由は [docs/decisions.md](docs/decisions.md)（英語）にあります。

## インストール

BooruLab は 1 つの Python ツールで、`boorulab` コマンドとローカルの Web アプリが使えるようになります。Windows、macOS、Linux で動き、変更のたびに 3 つすべてで Python 3.11 と 3.14 を使ってテストしています。

**どの方法を選ぶか。** Windows では、ポータブル zip をおすすめします。ダウンロードして展開し、ダブルクリックするだけで、先にインストールするものはありません。アプリはヘルプメニューから自分で更新できます。手順は、この下の「Windows ポータブル zip」にあります。macOS と Linux の場合、またはターミナルで `boorulab` コマンドを使いたい場合は、ここの手順に従ってください。

必要なもの：

- Python 3.11 以降。`python --version`（macOS と Linux では `python3 --version`）で、入っているバージョンがわかります。
- [pipx](https://pipx.pypa.io/) または [uv](https://docs.astral.sh/uv/)。Python のプログラムを専用のフォルダーにインストールするツールです。インストール方法はそれぞれのページにあります。
- コードを取得するための [git](https://git-scm.com/)。
- カタログ全体を置くためのディスク容量。大きな booru では、始める前に約 11 GB の空きが必要で、BooruLab がこれを確認します。内訳は、2 GB のエクスポート（全投稿のタグと詳細をサイトが公開しているファイル）と、ビルドのための作業領域です。ビルド後は、エクスポートを残しておく場合で約 3 GB を使います（[詳細](https://github.com/bi-toru-to/boorulab/blob/main/docs/measured.md#disk)）。
- メモリ：大きな booru のデータベースをビルドする間は約 2.5 GB の空き（`--threads 1` なら約 2 GB）。ビルド後の検索は 1 GB 未満で済みます。

1. コードを取得します。ターミナルで開いているフォルダーに、`boorulab` という名前のフォルダーができます。

   ```bash
   git clone https://github.com/bi-toru-to/boorulab
   ```

   Git は `Cloning into 'boorulab'...` と、数行の進行状況を表示します。

2. そのフォルダーに移動します。

   ```bash
   cd boorulab
   ```

   何も表示されません。いまいるフォルダーに、この README と `pyproject.toml` があります。

3. そこから、pipx または uv で BooruLab をインストールします。

   ```bash
   pipx install ".[images,keyring]"
   ```

   ```bash
   uv tool install ".[images,keyring]"
   ```

   pipx は最後に、インストールしたアプリの 1 つとして `boorulab` を表示します。uv は `Installed 1 executable: boorulab` と表示します。`.` は、いまいるフォルダーのことです。`images` は画像のリサイズと変換を追加します。画像ライブラリの libvips も一緒に入るので、ほかにインストールするものはありません。`keyring` を付けると、API キー（サイトのアカウントがプログラム向けに発行するキー）がシステムのキーチェーンに保管されます。付けない場合、キーは設定フォルダー内のファイルに平文で保管されます。

4. 新しいターミナルを開き、コマンドが使えることを確かめます。

   ```bash
   boorulab --help
   ```

   `usage: boorulab` とコマンドの一覧が表示されます。コマンドが見つからないと言われたら、`pipx ensurepath`（または `uv tool update-shell`）を実行し、新しいターミナルを開いてもう一度試してください。

**次へ：** [クイックスタート](#クイックスタート)では、データベースをビルドし、最初の投稿を保存します。

### Python から使う

手順 3 は `boorulab` コマンドを専用のフォルダーに入れます。あなたのスクリプトからはそこに手が届かないため、スクリプトに `import boorulab` と書くと `ModuleNotFoundError` で終わります。スクリプトを実行する Python に BooruLab をインストールする必要があり、その方法は 2 つあります。どちらも、スクリプト（ここでは `forest.py`）のあるフォルダーで実行し、`path/to/boorulab` はクローンした `boorulab` フォルダーのパスに置き換えてください。パスには必ず `/` を残します。スクリプトの隣のフォルダーなら `./boorulab` です。ただの `boorulab[images]` は、あなたのフォルダーではなく、ダウンロードするパッケージの名前として読まれるためです。

uv なら準備は要りません。次のコマンドは BooruLab を添えてスクリプトを実行し、手元の Python が古ければ十分に新しいものを用意します。

```bash
uv run --no-project --with "path/to/boorulab[images]" forest.py
```

初回は、uv がインストールするものを一覧で表示します。そのあとに、スクリプトの出力が表示されます。

もう 1 つは仮想環境です。専用の Python が入った `.venv` という名前のフォルダーを使います。

1. 仮想環境を作ります（macOS と Linux では `python3`）。

   ```bash
   python -m venv .venv
   ```

   何も表示されません。スクリプトの隣に `.venv` という名前のフォルダーができています。

2. そこに BooruLab をインストールします。Windows の場合：

   ```bash
   .venv\Scripts\python -m pip install "path/to/boorulab[images,keyring]"
   ```

   macOS と Linux の場合：

   ```bash
   .venv/bin/python -m pip install "path/to/boorulab[images,keyring]"
   ```

   pip の最後の行は `Successfully installed` で始まります。そのあとに、新しい pip が出ているというお知らせが続くことがありますが、無視してかまいません。

3. その Python でスクリプトを実行します。Windows の場合：

   ```bash
   .venv\Scripts\python forest.py
   ```

   macOS と Linux の場合：

   ```bash
   .venv/bin/python forest.py
   ```

   スクリプトの出力が表示されます。手順 1 と 2 は一度だけで済みます。

### Windows ポータブル zip

Python のない Windows 向けです。zip には専用の Python と、BooruLab に必要なものがすべて入っています。

1. [最新のポータブル zip をダウンロード](https://github.com/bi-toru-to/boorulab/releases/latest/download/boorulab-windows-portable.zip)するか、[リリースページ](https://github.com/bi-toru-to/boorulab/releases)でバージョンを選びます。
2. zip を確認します。リリースの `SHA256SUMS` に zip のチェックサムが載っています。手元のファイルのチェックサムは、PowerShell の `Get-FileHash boorulab-windows-portable.zip` で表示できます。この 2 つが一致しなければなりません。`start.bat` は zip の中の Python を実行するので、zip は必ずリリースページから入手してください。
3. 好きな場所に展開します。`BooruLab` という名前のフォルダーができます。
4. `BooruLab` フォルダーの `start.bat` をダブルクリックします。アプリがブラウザーで開き、ウィンドウを閉じると終了します。Windows が先に確認を求めたり、ファイルをブロックしたりすることがあります。その理由と対処は、下の「Windows が確認を求めたり、ブロックしたりするとき」にあります。

更新するには、アプリのヘルプ >「**BooruLab を更新…**」を使うか、BooruLab を閉じて `update.bat` をダブルクリックします。どちらも最新のリリースをダウンロードし、リリースのチェックサムと照合してから、フォルダーに入れます。続いて新しいバージョンの Python を一度起動し、動くことを確かめます。動かなければ、それまでのバージョンを残します。設定、キー、コレクション、データベースは別の場所にあるため、変更されません。

### Windows が確認を求めたり、ブロックしたりするとき

BooruLab のファイルには署名がありません。署名には、Windows が信頼する会社から証明書を買う必要があり、このプロジェクトはまだ持っていません。そのため Windows には発行元がわからず、知らないプログラムとして扱います。

- **「発行元を確認できませんでした。このソフトウェアを実行しますか?」**（英語版では “The publisher could not be verified. Are you sure you want to run this software?”）
  ダウンロードした zip から取り出した `start.bat` について、Windows がこう尋ねます。「**実行**」を選んでください。
- **「アプリケーション制御ポリシーによってこのファイルがブロックされました。」**（英語版では “An Application Control policy has blocked this file.”）
  これはスマート アプリ コントロール（Smart App Control）です。有効になっていると、署名のあるプログラムか、Microsoft のサービスがすでに知っているプログラムだけを実行し、ダウンロードした zip の `start.bat` はブロックします。ブロックを解除するには、zip を右クリックして「**プロパティ**」を選び、「**許可する**」（Unblock）にチェックを入れて「**OK**」を選び、もう一度展開します。新しい `start.bat` は実行できます。

  スマート アプリ コントロールは、pipx や uv が作る `boorulab` コマンドもブロックします。BooruLab の側ではこれを変えられず、スマート アプリ コントロールをオフにするようお願いすることもしません。そのような PC では、ポータブル zip を使ってください。スマート アプリ コントロールは、BooruLab の土台である表ライブラリ polars の一部のバージョンもブロックします。そのため zip には、実行が許可されるバージョンの polars 2.1.0 が入っています。pipx や uv でインストールした場合は、2.1 系の最新リリースが入ります。zip のファイルのうち 1 つ、画像ライブラリのファイルだけは、それでもブロックされます。検索、データベース、保存は動きますが、画像のリサイズと変換は、起動できないと表示します。それらも使うには、Linux 向けの手順で Windows Subsystem for Linux に BooruLab をインストールしてください。スマート アプリ コントロールはその中には及びません。

どちらのメッセージも、Windows がファイルに問題を見つけたという意味ではありません。知らない、署名のないプログラムには必ず表示されます。自分で確かめられることが 3 つあります。zip のチェックサム（zip の手順 2）、このリポジトリにすべて入っているコード、そして、BooruLab がコンピューターに何を保管し、どこに接続するかを書いた [SECURITY.md](https://github.com/bi-toru-to/boorulab/blob/main/SECURITY.md)（英語）です。

zip は、[`scripts/build_portable.py`](https://github.com/bi-toru-to/boorulab/blob/main/scripts/build_portable.py) がこのリポジトリからビルドします。中のライブラリはすべて、[`scripts/portable.lock`](https://github.com/bi-toru-to/boorulab/blob/main/scripts/portable.lock) でハッシュによって固定されています。Windows と Python 3.14 があれば、このビルドは自分でも実行できます。zip は中の各ファイルが書かれた時刻を記録するため、自分でビルドした zip のチェックサムはリリースのものと異なります。

**コードに手を加えるには**：準備の方法は [CONTRIBUTING.md](https://github.com/bi-toru-to/boorulab/blob/main/CONTRIBUTING.md)（英語）にあります。

## クイックスタート

**まずは、何もダウンロードせずに試す。** アプリを起動します。

```bash
boorulab app
```

ブラウザーで開きますが、動いているのはあなたのコンピューターの中だけです。ターミナルで Ctrl+C を押すと終了します。データベースがまだないうちは、検索できるものを一覧する画面「**ソース**」が開き、「**Safebooru を今すぐ検索**」が表示されます。クリック 1 つで、アカウントなしで Safebooru を API 経由でライブ検索できます。これにはインターネット接続が必要です。

次に、カタログ全体をディスクに置きます。そうすれば、どの検索にも BooruLab が答えます。**ワークスペース**は、サイトのエクスポートファイルを入れるフォルダーです。BooruLab はその中の `db/` にデータベースをビルドし、そのワークスペースの保存した検索、コレクション、何を保存したかの記録を、その横に置きます。データベースに入るのは各投稿のタグと詳細で、画像や動画は入りません。画像や動画は、投稿を保存するときに初めてダウンロードされます。約 2 GB のエクスポートのダウンロードを除けば、以下の手順は 5 分あまりで終わり、そのほとんどはデータベースのビルドです。

置いておきたいフォルダーでターミナルを開き、以下のコマンドはすべてそこで実行してください。手順 1 はそのフォルダーの中に `my_workspace` を作ります。コマンドに出てくるほかのフォルダーやファイル（`saved/forest`、`forest.json`）も同じ場所に、つまり `my_workspace` の中ではなく隣にできます。

1. **booru のデータベースをビルドする。** 次の 1 つのコマンドで、e621 にエクスポートファイルの一覧を問い合わせ、`my_workspace` という新しいフォルダーにダウンロードし、そこからデータベースをビルドします。最後に、エクスポートが書き出されたあとにアップロードされた投稿のタグと詳細を、e621 の API から追加します。

   ```bash
   boorulab db download --root my_workspace --build --topup
   ```

   ダウンロードするのは約 2 GB のエクスポートファイルで、それぞれを e621 の一覧にあるチェックサムと照合します。画像や動画はダウンロードしません。途中で止まっても、同じコマンドで続きから進みます。`--dry-run` を付けると、ファイルとそのサイズ、日付、必要な容量を表示するだけです。ビルド中は表ごとに報告し、最後は次のようになります。

   ```text
   downloaded … export files, … GB, into …my_workspace
   built: …
   …
   added the tags and details of … newer posts, as they are now
   A database holds each post's tags and details as they were on …. It holds no images or videos: those are downloaded only when you save posts.
   ```

   `my_workspace` に `db` フォルダーができました。エクスポートファイルのダウンロードが済めば、いちばん時間がかかるのはビルドです。e621 の全エクスポート（600 万件の投稿）では、4 スレッドで約 5 分、メモリは最大 2.5 GB でした（[測定方法](https://github.com/bi-toru-to/boorulab/blob/main/docs/measured.md)）。このコマンドはプロセッサのスレッドをすべて使うので、もっと速く、メモリをもっと使うかもしれません。

   `not enough free space for …: need about … GB` と表示されて止まったら、`my_workspace` のあるディスクにその分の空きを作るか、フォルダーをもっと大きなディスクに移して、もう一度実行してください。ダウンロード済みのものは残っています。コンピューターが極端に遅くなったり、メモリ不足でビルドが止まったりしたら、必要なメモリが約 0.5 GB 少ない 1 スレッドでビルドしてください：`boorulab db build --root my_workspace --threads 1`。

   ファイルを自分でダウンロードする場合は、[e621 のエクスポートページ](https://e621.net/db_export/)から `my_workspace` という名前のフォルダーに、ファイル名を変えずに入れ、`boorulab db build --root my_workspace --threads 4` を実行します。必要なのは `posts` と `tags` です。`pools` と `tag_aliases` は任意です。

2. **手元にあるものを見る。**

   ```bash
   boorulab db status --root my_workspace
   ```

   ```text
   export files:
   posts … dated …
   tags … dated …
   …
   ready to query.
   ```

   日付は、e621 がエクスポートを書き出した日です。データベースには、その日の時点の e621 のタグと詳細に、手順 1 で追加した新しい投稿の分が加わっています。あとで最新の状態にするには、`boorulab db update --root my_workspace` を実行します。データベースに必要な現在のエクスポートファイルが手元になければダウンロードし、変わったところをビルドし、新しい投稿のタグと詳細を追加します。

3. **アプリで開く。** または、手順 4 ～ 6 のコマンドを使います。

   ```bash
   boorulab app --root my_workspace
   ```

   アプリはフォルダーを覚えているので、次からは `boorulab app` だけで足ります。サイトと同じように検索してください（`forest -night score:>=50 order:score`）。件数と、各フィルターが除外した数は、入力するそばから更新されます。保存では、何かを取得する前にプランが表示されます。

4. **検索の件数を数え、** 各フィルターが何を除外したかを見ます。

   ```bash
   boorulab query --root my_workspace --require "forest, river" --exclude night --min-score 50 --explain
   ```

   フィルターごとに 1 行、そのあとに残った投稿の数と、除外した数が表示されます。次の数字はある e621 のエクスポートのもので、あなたの結果とは異なります。

   ```text
         step                             remaining    removed
      0. all posts                        6,109,433          0
      1. min_score = 50                   2,972,164  3,137,269
      2. tags require 'forest, river'           729  2,971,435
      3. tags exclude 'night'                   671         58
   ```

   **あるタグと一緒に付いているタグを探す。**

   ```bash
   boorulab tags related waterfall --root my_workspace
   ```

   タグごとに 1 行が表示されます。`here` は `waterfall` の付いた投稿のうちそのタグも付いているものの割合、`site` は全投稿での割合、`lift` はサイト全体と比べてここで何倍よく見られるかです。

   ```text
   tag                  category      here     site     lift
   …
   ```

5. **保存のプランを立てる。** `--dry-run` を付けると、何もダウンロードしません。投稿の数、使うディスク容量、最初のファイルの保存先が表示されます。

   ```bash
   boorulab get --root my_workspace --require "forest, river" --min-score 50 --top-n 200 --sort-by score_desc --out saved/forest --filename "{artist|slug}/{id}" --tag-files --dry-run
   ```

   ```text
   200 posts, 2,371.6 MB
   …
   dry run: nothing was downloaded
   ```

   `--dry-run` なしで実行すると、いまいるフォルダーの `saved/forest` に保存します。アーティストごとにフォルダーができ、各画像の横にタグファイル（`.txt`）が置かれます。もう一度実行しても、すでにあるものは取得しません。サイズの正しいファイルがディスクにあれば、そのままにします。以前の実行で保存したものではない、サイズの違うファイルも、別の画像かもしれないのでそのままにし、そのことを報告します。

   最後に `… failed; re-run to retry them` と表示されたら、サイトか接続の都合でいくつかのファイルを取得できなかったということです。同じコマンドをもう一度実行すると、その分だけを取得します。`not enough space for this save` と表示されて実行されないときは、示された分の空きを作るか、`--out` に別のフォルダーを指定してください。Ctrl+C で止めた保存は、もう一度実行すると止めたところから続きます。

6. **コレクションにする。** **コレクション**は 1 つ以上のバッチからなり、バッチはそれぞれ検索、フォルダー、ステップを持ちます。もう一度実行すれば、フォルダーが最新の状態になります。コマンドラインでは、コレクションは JSON ファイルで、コマンドはこれを**プロファイル**と呼びます（`boorulab profile`、`boorulab run`）。ファイルがワークスペースの `profiles/` フォルダーにあれば、アプリの「**コレクション**」に表示されます。

   ```bash
   boorulab profile init forest.json --template starter
   ```

   いまいるフォルダーに `forest.json` ができます。例として 2 つのバッチ、`forest` と、`sky`（スコア 200 以上の上位 500 件）が入っています。各バッチは検索で、手順 4 と同じように書きます。ファイルの中では、`forest` の検索は `"query": {"require": "forest"}` です。

   ```text
   wrote forest.json from the 'starter' template. Edit it, then:
   ```

   まずこのままプランを見て、それから各バッチの `query` を好きな内容に変え、もう一度プランを見てください。プロファイルに書けるすべての項目は、`boorulab schema --of collection` で一覧できます。

   ```bash
   boorulab run forest.json --root my_workspace --dry-run
   ```

   ```text
   profile 'forest': 26,214 posts, 159,942.1 MB at most, in 2 batches
     forest     25,714 posts  149,953.6 MB  -> downloads/forest/forest
     sky           500 posts    9,988.5 MB  -> downloads/forest/sky
   ```

   各バッチには、いまいるフォルダーの `downloads/forest`（Windows では `downloads\forest`）の下に、それぞれのフォルダーがあります。starter の `forest` バッチには上限がないため、e621 では 25,714 件の投稿、150 GB のプランになります。`--dry-run` なしでコレクションを実行する前に、絞り込んでください。

**エクスポートのないサイト**や、最後のエクスポートより新しい投稿については、BooruLab はサイトの API から投稿を取得します。

```bash
boorulab api fetch --site safebooru --require "forest, river" --limit 500 --root safebooru_workspace
```

Safebooru にアカウントは要りません。アカウントが必要なサイトでは、最初に取得する前に一度だけ API キーを登録します。

> **BooruLab にキーを渡す前に：パスワードと同じように扱ってください。** キーはあなたのアカウントとして働き、Danbooru と e621 では、アカウントにできることは何でもできます。BooruLab はキーをシステムのキーチェーンに保管します。キーチェーンがなければ、設定フォルダーの `credentials.toml` に平文で保管します。このファイルは他人に見せず、共有もコピーもしないでください。キーが漏れたら、サイトで無効にしてください。漏れたキーは使えなくなります（[API キーが漏れたら](https://github.com/bi-toru-to/boorulab/blob/main/SECURITY.md#if-an-api-key-leaks)、英語）。

`boorulab auth set gelbooru` は、ログイン（Gelbooru ではユーザー ID）、続いてキーを尋ねます。

同じ手順は Python でもできます。次のスクリプトは件数を表示し、手順 4 の `--explain` と同じようにフィルターごとの行を表示してから、手順 5 と同じように選択範囲を保存します。BooruLab をインポートするスクリプトには、その Python から見えるところに BooruLab がインストールされている必要があります。方法は [Python から使う](#python-から使う)にあります。

```python
from boorulab import Query, Workspace

ws = Workspace("my_workspace").load_db()
query = Query(require="forest, river", exclude="night", min_score=50)

print(ws.count(query))
for step in ws.explain(query):
    print(step["description"], step["rows"], step["removed"])

posts = ws.collect(query.sort("score_desc", top_n=200))
ws.download(posts, "saved/forest")
```

**次へ：** BooruLab のほかの機能は[機能カタログ](https://bi-toru-to.github.io/boorulab/features/)に、どこで使えるかとともに載っています。ほかの booru のデータベースをビルドする方法は[組み込みのサイト](https://bi-toru-to.github.io/boorulab/sites/)にあります。自分でスクリプトを書くなら、[最初のスクリプト](https://bi-toru-to.github.io/boorulab/python/first-script/)が上の Python の例の続きから始まります（いずれも英語）。

## サイトとアカウント

- **エクスポート**が基本の方法です。サイトが全投稿のタグと詳細を公開しているファイルで、一度ビルドすればオフラインで検索できます。e621 のようにサイトがエクスポートファイルの一覧を出している場合は、`boorulab db download`、またはアプリの「**サイトのエクスポートからビルド…**」で、求めたときにだけダウンロードします。`boorulab db update`、または「**更新…**」で、データベースを最新の状態にします。自分でダウンロードすることもできます。画像や動画は含まれていません。
- **API** は、エクスポートのないサイトと、最後のエクスポートより新しい投稿のためのものです。Danbooru と e621 はアカウントがあるとより多くを返し、Safebooru は誰にでも応答し、Gelbooru にはアカウントのキーが必要です。リクエストは、サイトが求める間隔で 1 つずつ送ります。
- **API キー**は、`boorulab auth set` で登録した場所に保管されます。システムのキーチェーンか、なければ設定フォルダーの `credentials.toml` です。環境変数のキー（`BOORULAB_<SITE>_API_KEY`）があれば、それを先に読みます。キーがワークスペース、コレクション、ログ、コマンドラインに残ることはなく、表示されることもありません。送り先は、そのキーを登録した API のアドレスだけです。キーが漏れたときの対処と、セキュリティの問題の報告方法は [SECURITY.md](SECURITY.md)（英語）にあります。

[組み込みのサイト](https://bi-toru-to.github.io/boorulab/sites/)（英語）には、各サイトで何ができるか、キーをどこで作るか、データベースをどうビルドするか、サイトプロファイルでほかの booru をどう追加するかが書いてあります。

## ComfyUI

`comfyui/` はノードパックです。ComfyUI の `custom_nodes` に `comfyui-boorulab` という名前で入れてください。ノードは、データベースやサイトの API の検索、画像の読み込み、タグからのプロンプト作成、プロンプトの確認、ComfyUI の input 内のフォルダーへのコレクションの保存を行います。サイドバーではアプリ全体が使えます。BooruLab 側の Python をアプリのサーバー経由で使うため、ComfyUI の Python には何もインストールしません。[comfyui/README.md](comfyui/README.md)（英語）をご覧ください。

## 言語モデル

`boorulab mcp` は MCP サーバーです。チャットアプリがこれを起動すると、アプリのモデルが投稿やタグを数え、検索し、説明し、プロンプトを確認し、保存のプランを立てられるようになります。`--allow-save` を付けて起動しない限り、読み取りしかしません。

> **`--allow-save` を付ける前に：** モデルが投稿の画像や動画をあなたのディスクに保存できるようになります。保存は毎回、プラン（投稿の数、ディスク容量、フォルダー）と一致していなければならず、実行の前にあなたに確認します。チャットアプリが許していれば BooruLab が、そうでなければチャットアプリ自身の呼び出しの承認が、確認を求めます。保存先はデータベースのフォルダーか、`--save-root DIR` で指定したフォルダーだけです。

Claude Desktop の `claude_desktop_config.json` には、次のように書きます。

```json
{"mcpServers": {"boorulab": {"command": "boorulab", "args": ["mcp"]}}}
```

Claude Code では：`claude mcp add boorulab -- boorulab mcp`。

シェルを使えるエージェントは、同じツールを `boorulab tool <name> key=value ...` で使えます。一覧は `boorulab tools` で表示します。ここでも、保存には `--allow-save` が必要です。`boorulab skill --into ~/.claude/skills` は、これらの使い方をエージェントに教えるスキルをインストールします。

## 拡張機能

拡張機能は機能を追加します。検索のステップ、保存のステップ、タグファイルのステップ、アプリのパネルなどです。BooruLab とは別に、14 の拡張機能を [boorulab-extensions](https://github.com/bi-toru-to/boorulab-extensions) で公開しています。そこの README（英語）に、全部の一覧とインストール方法があります。拡張機能は、インストールするほかのプログラムと同じく、BooruLab があなたの権限で実行するコードです。信頼できるものだけをインストールしてください（[拡張機能にできること](https://github.com/bi-toru-to/boorulab-extensions/blob/main/SECURITY.md#what-an-extension-can-do)、英語）。いくつか紹介します。

- `video_ffmpeg` と `video_advanced` は、BooruLab が画像にするように、FFmpeg で動画をリサイズし、変換します（mp4 または webm、H.264 から AV1 まで、フレームレート、長さ、音声）。
- `similar_images` は、保存した画像の中から、ある投稿や手元の画像ファイルに似たものを探します。
- `smallest_format` は、各画像を、PNG やロスレス WebP など、いちばん小さくなる形式で保存します。
- `one_per_pool` は、検索結果の中のコミックを、40 件ではなく 1 件の投稿として表示します。
- `other_names` は、ほかの言語での名前からタグを探します（初音ミク で `hatsune_miku` が見つかります）。

設定 > 拡張機能には、それぞれが追加したものが一覧され、個別にオフにできます。`boorulab --no-extensions` は、拡張機能なしで動かします。サイトを追加する Python ファイルであるサイトモジュールは拡張機能ではなく、その場合も実行されます。**開発者の方へ：** 作り方は[拡張機能を書く](docs/extending.md)（英語）にあります。

## 言語

アプリは英語、日本語、簡体字中国語（简体中文）、ロシア語（Русский）に対応しています。システムの言語か、設定 > 一般 > 言語で選んだ言語を使います。翻訳は言語モデルによるもので、設定にもそう書いてあります。訂正を歓迎します。直し方と、言語の追加方法は [BooruLab の翻訳](docs/translating.md)（英語）にあります。

この README も、[英語版](README.md)から言語モデルが翻訳したものです。内容が食い違うときは、英語版が正しいものとしてください。コマンドラインの表示と、ほかのドキュメントは英語だけです。

## あなたのデータ

BooruLab はテレメトリーを送信しません。何をどこに送るかは [SECURITY.md](SECURITY.md#what-boorulab-keeps-about-you)（英語）にあります。コンピューターに保管するものすべてと、その場所、消し方も一覧になっています。データベースは Parquet ファイルのフォルダーで、ほかのツールでも読めます。方法は[ほかのツールでデータベースを読む](docs/sites/database-files.md)（英語）にあります。

## バックアップ

バックアップが必要なのは、あなた自身が作ったものだけです。それ以外は BooruLab が作り直せます。

- **残すもの：** 設定フォルダー（Windows では `%APPDATA%\boorulab`、それ以外では `~/.config/boorulab`）と、各ワークスペースの `searches.json`、`profiles/`、`db/history/`。システムのキーチェーンにある API キーは設定フォルダーには入っていないので、控えておくか、復元のあとで登録し直してください。キーチェーンがない場合は、設定フォルダーの `credentials.toml` にキーが平文で入っています。バックアップは自分だけが読める場所に置くか、そのファイルを除いておき、復元のあとでキーを登録し直してください。
- **省いてよいもの：** エクスポートからビルドし直せる `db/` の残り、サムネイルを取得し直せる `.cache/`、そして保存したファイルそのもの。保存したファイルの安全は、置いてある場所しだいです。どの投稿だったかは、`db/history/` の記録に残っています。

復元するには：

> **警告：手順 1 は、いまある設定フォルダーを置き換えます。** 設定、エイリアス、投稿リスト、資格情報ファイルのキーのうち、バックアップより新しいものは失われます。迷うときは、先に別の場所へコピーしてください。

1. 設定フォルダーを元の場所にコピーします（または `BOORULAB_CONFIG_DIR` でコピーを指します）。
2. 各ワークスペースの `searches.json`、`profiles/`、`db/history/` を、ワークスペースのフォルダーにコピーします。
3. サイトのエクスポートをそのフォルダーに入れます。サイトがエクスポートの一覧を出していれば、`boorulab db download --root my_workspace` で現在のものをダウンロードできます。
4. そのフォルダーの名前を使って、`boorulab db build --root my_workspace` でデータベースをビルドします。

これで、保存した検索、コレクション、設定、投稿リスト、記録が元どおりになり、アプリにはワークスペースのコレクションがふたたび表示されます。

## アップグレードとアンインストール

### アップグレード

アプリのヘルプ >「**BooruLab を更新…**」で、新しいバージョンが出ているかどうかがわかります。ポータブル zip は、そこから、または `update.bat` で更新できます（[Windows ポータブル zip](#windows-ポータブル-zip)）。

それ以外の場合は、`boorulab` フォルダーで `git pull` を実行して新しいコードを取得し、上書きでインストールします。`pipx reinstall boorulab`（pipx が元のフォルダーからインストールし直します）か、`uv tool install --reinstall ".[images,keyring]"` です。設定、キー、コレクション、データベースは残ります。古い BooruLab は、新しい BooruLab が書いたファイルを誤って読む代わりに、読むのを断ります。

### アンインストール

プログラムを削除しても、BooruLab がコンピューターに保管したものは残ります。ここの手順ではそれも削除します。全部の一覧と場所は [SECURITY.md](SECURITY.md)（英語）にあります。

1. `boorulab` コマンドがまだあるうちに、BooruLab に渡した API キーを削除します。キーを渡したサイト（`danbooru`、`e621`、`gelbooru`）をそれぞれ指定します。たとえば：

   ```bash
   boorulab auth clear danbooru
   ```

   どこからキーを削除したか（`removed from: …`）、または `nothing stored for danbooru` と表示されます。

2. `pipx uninstall boorulab` または `uv tool uninstall boorulab` でプログラムを削除します。pipx は `uninstalled boorulab!`、uv は `Uninstalled 1 executable: boorulab` と表示し、`boorulab` コマンドはなくなります。

> **警告：手順 3 と 4 は、あなた自身の記録を完全に削除します。** 設定フォルダーには、設定、エイリアス、投稿リスト、そして資格情報ファイルにキーがあればそのキーが入っています。ワークスペースには、保存した検索、コレクション、何を保存したかの記録が入っていて、この記録は何をしても作り直せません。残したいものがあれば、先にコピーしてください（どれを残すかは[バックアップ](#バックアップ)にあります）。保存した画像は、保存した場所に残ります。クイックスタートの `saved/forest` は、`my_workspace` の中ではなく隣にあります。

3. 設定フォルダーを削除します。Windows では `%APPDATA%\boorulab`（エクスプローラーのアドレスバーに貼り付けてください。PowerShell では `$env:APPDATA\boorulab`）、macOS と Linux では `~/.config/boorulab` です。

4. 要らなくなったワークスペースのフォルダーを、それぞれ削除します。

## 環境変数

BooruLab はいくつかの環境変数を読みます。設定フォルダーの場所、サイトのアカウント、FFmpeg のパスなどです。すべての一覧は[環境変数](https://bi-toru-to.github.io/boorulab/reference/environment/)（英語）にあります。コマンドのどこかに `-v`、`--debug`、`--log FILE` を付けると、BooruLab のしていることを詳しく見られます。

## このページの用語

BooruLab が独自の意味で使う言葉です。booru 自体の言葉（投稿、タグ、レーティング、スコア、プール、タグのエイリアス）は、サイトでの意味のままです。かっこ内は、コマンドや英語のドキュメントでの呼び方です。

| 用語 | ここでの意味 |
|---|---|
| 常に除外 (Always leave out) | あなたのブラックリスト。すべてのサイト、または 1 つのサイトについて、どの検索からも除外するタグです。設定 > 常に除外で指定し、しばらくオフにすることもできます。 |
| API、API キー (API key) | サイトがプログラム向けに用意した窓口と、BooruLab があなたとしてそれを使うためのキー。キーは、サイトのアカウント設定で手に入ります。 |
| バッチ (batch) | コレクションの中の 1 つの検索。専用のフォルダーに保存されます。 |
| コレクション (collection) | 1 つ以上のバッチのまとまり。バッチはそれぞれ、検索と、投稿をどこにどう保存するかからなり、もう一度実行できるように残しておきます。ワークスペースの `profiles/` フォルダーにある JSON ファイルで、コマンドラインではプロファイルと呼びます（`boorulab profile`、`boorulab run`）。 |
| ComfyUI | ノードをつないで、画像生成モデルで画像を作るアプリ。BooruLab には ComfyUI 用のノードパックがあります。 |
| データベース (database) | `boorulab db build` がサイトのエクスポートから作るもの。サイトのカタログ全体が、ワークスペースの `db/` フォルダーに表として入り、オフラインで検索できます。入っているのは各投稿のタグと詳細で、画像や動画は、保存するときに初めてダウンロードされます。 |
| 試し実行 (dry run) | プラン（投稿の数、ディスク容量、フォルダー）を表示するだけで、何も保存しない保存や実行：`--dry-run`。 |
| エクスポート (export) | サイトがカタログ全体のデータを公開しているファイル。全投稿のタグと詳細、タグ、プール、エイリアスが、圧縮された CSV に入っています。画像や動画は含まれません。 |
| 拡張機能 (extension) | 機能を追加するアドオン。Python のコードで、アプリの部品を含むこともあります（[拡張機能](#拡張機能)）。 |
| キーチェーン (keychain) | システムのパスワード保管庫。Windows では資格情報マネージャー、macOS ではキーチェーン、Linux では Secret Service です。 |
| 記録 (ledger) | アプリとコレクションが、どの投稿をどのフォルダーに保存したかの BooruLab の記録（`db/history/`）。あとで同じフォルダーに保存するとき、それらを除外できます。 |
| libvips | BooruLab が画像のリサイズと変換に使う画像ライブラリ。 |
| MCP | Model Context Protocol。Claude Desktop などのチャットアプリが、言語モデルにプログラムのツールを使わせるための仕組みです。 |
| md5 | ファイルの中身の指紋。サイトは各ファイルの md5 を公開しているので、同じ md5 の保存済みファイルは、サイトのものとまったく同じです。 |
| Parquet | 多くのデータツールが読める、表のファイル形式。 |
| 投稿リスト (post list) | あなたが指定した投稿の一覧（ID、md5、または手元のファイルで指定）。検索の中でタグと同じように使えます：`list:seen`、`-list:seen`。 |
| 検索エイリアス (search alias) | 検索テキストの代わりになる、あなたの言葉。たとえば `rating:general` の代わりの `sfw`。 |
| サイトプロファイル (site profile) | サイトのエクスポートと API を記述したファイル。BooruLab が知らない booru を使えるようにします。コレクションとは別のものです。 |
| タグファイル (tag file) | 保存した画像の横に置かれる、その画像のタグを並べたテキストファイル。キャプションと呼ぶツールもあります。 |
| ワークスペース (workspace) | 1 つのサイトのエクスポートと、そこからビルドしたデータベースを入れるフォルダー。コレクションと保存した検索もここに置かれます。 |

## 問題の報告と質問

問題の報告や質問は、[issue トラッカー](https://github.com/bi-toru-to/boorulab/issues)へお寄せください。何をしたか、どうなると思っていたか、実際にはどうなったかを書いてください（あれば `--log FILE` の出力も）。アプリでは、ヘルプ > 問題を報告です。セキュリティの問題は、[SECURITY.md](SECURITY.md)（英語）にあるとおり、非公開で報告してください。

## ライセンス

Apache-2.0：[LICENSE](LICENSE) と [NOTICE](NOTICE) をご覧ください。この README は BooruLab 0.1.2 についてのもので、bi-toru-to が管理しています。
