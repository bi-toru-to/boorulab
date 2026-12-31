<div align="center">

<h1><img src="boorulab/gui/static/icon.svg" width="36" height="36" align="absmiddle" alt=""> BooruLab</h1>

**为你喜爱的 booru 打造的强大、功能丰富的搜索：几秒内向整个目录提出任何问题，下载之前就看清会得到什么，再按你喜欢的方式保存。**

**[下载 Windows 版](https://github.com/bi-toru-to/boorulab/releases/latest/download/boorulab-windows-portable.zip)** · [在 macOS 或 Linux 上安装](#安装) · [快速上手](#快速上手) · [全部功能](https://bi-toru-to.github.io/boorulab/features/)

Windows、macOS 和 Linux · [English](README.md)、[日本語](README.ja.md)、简体中文和 [Русский](README.ru.md) · Apache-2.0

<p><img src="docs/images/showcase.webp" width="100%" alt="以线框图绘制的 30 秒 BooruLab 动画：像在站点上一样输入搜索，数量从 6,109,433 个帖子降到 671 个；漏斗显示每个筛选去掉了多少；保存对话框把每个帖子放进按画师分的文件夹，旁边附上标签文件；再次运行合集，只获取新增的内容"></p>

30 秒了解 BooruLab：搜索整个目录，查看每个筛选去掉了什么，保存，并且只获取新增的内容。

</div>

BooruLab 在本地保存一份 booru 的元数据（每个帖子、标签、图集和别名），并在你自己的电脑上回答关于它的查询。它是在浏览器中使用的应用、命令行工具，也是 Python 库。

<table>
  <tr><td width="1012"><b>想问什么就问什么</b><br>标签数量不限，范围是整个目录。在数百万个帖子中，一次标签搜索约两秒就能数出结果（<a href="docs/measured.md">测量方法</a>）。</td></tr>
  <tr><td width="1012"><b>先看清楚</b><br>搜索找到多少帖子、每个筛选去掉了什么、要占多少磁盘空间，在获取任何一个文件之前就能知道。</td></tr>
  <tr><td width="1012"><b>按你的方式保存</b><br>按画师或日期命名，调整尺寸，并在每张图片旁放一个标签文件（列出其标签的文本文件）。</td></tr>
  <tr><td width="1012"><b>保持最新</b><br>再次运行合集，只会获取新增的内容。文件夹里已有的文件不会重新获取。</td></tr>
</table>

要开始使用，请先[安装](#安装)，再跟着[快速上手](#快速上手)操作；它的第一步无需下载任何内容就能试用 BooruLab。BooruLab 有特定含义的用词，见[本页用词](#本页用词)。

<div align="center">

**目录**

[功能](#功能) · [使用前须知](#使用前须知) · [安装](#安装) ·
[快速上手](#快速上手) · [站点和账号](#站点和账号) · [ComfyUI](#comfyui) ·
[语言模型](#语言模型) · [扩展](#扩展) · [语言](#语言) ·
[你的数据](#你的数据) · [备份](#备份) ·
[升级和卸载](#升级和卸载) ·
[环境变量](#环境变量) · [本页用词](#本页用词) ·
[问题和反馈](#问题和反馈) · [许可证](#许可证)

</div>

## 功能

这里只列重点；[功能目录](https://bi-toru-to.github.io/boorulab/features/)（英文）列出了每一项功能以及在哪里使用。

### 搜索

<img src="docs/images/workbench.webp" align="right" width="48%" alt="工作台：左侧是搜索和筛选，中间是带标注的缩略图，右侧是显示每个筛选去掉多少的漏斗，以及这些帖子共有的标签">

- 你熟悉的 booru 搜索：标签、`-排除`、`a | b`、通配符、`order:score`
- 没有站点限制：标签数量不限，每一页都能看，整个目录离线可用
- 按评分、收藏数、文件大小、分辨率、宽高比、时长和日期设定范围
- 图集，以及搜索与列表之间的集合运算
- 根据文件找出磁盘上已有的帖子：可以搜索它们，也可以排除它们
- 你自己的搜索别名，以及每次搜索都会排除的黑名单
- 通过站点的 API（供程序使用的接口）实时搜索，无需事先下载
- 多个站点显示在同一个网格中，相同的图片只出现一次，并可照此保存到同一个文件夹

[全部搜索功能](https://bi-toru-to.github.io/boorulab/features/search/) · [站点和数据库](https://bi-toru-to.github.io/boorulab/features/sites/)

<br clear="right">

### 保存之前先看清楚

<img src="docs/images/stats.webp" align="right" width="48%" alt="一次搜索的统计：459 个帖子，690 MB，按分级、媒体、文件类型、评分和上传日期列出">

- 随输入更新的数量
- 每个筛选去掉了什么，逐步显示
- 任何选择结果中常一起出现的标签及其频率
- 缩略图画廊，标注由你选择
- 整个合集的试运行：多少帖子、多少磁盘空间、哪些文件夹

[进一步了解保存前的查看](https://bi-toru-to.github.io/boorulab/features/see-before-saving/)

<br clear="right">

### 保存

<img src="docs/images/save.webp" align="right" width="48%" alt="保存对话框：每位画师一个文件夹，每张图片旁有一个标签文件，并按保存后的样子显示最前面的几个帖子">

- 用帖子的任意属性组成文件夹名和文件名：`{artist}/{date:%Y-%m}_{id}`
- 每张图片旁一个标签文件，类别顺序由你决定
- 用 libvips 进行高保真的缩放和转换
- 按画师或角色设上限、取前百分之 N、可指定种子的随机抽样
- 文件夹里已有的文件不会重新获取，中断的保存会从停下的地方继续
- 每个原图都与站点的 md5 核对
- 磁盘放不下的保存，在开始之前就会被拒绝

[全部保存功能](https://bi-toru-to.github.io/boorulab/features/save/)

<br clear="right">

### 保持最新

<img src="docs/images/collections.webp" align="right" width="48%" alt="一个包含三个批次的合集，每个批次都有自己的搜索、帖子数量、大小和文件夹">

- 合集：已保存的搜索和文件夹，只获取上次之后新增的内容
- 每个保存文件夹的历史：想要什么，实际存入了什么

[进一步了解合集](https://bi-toru-to.github.io/boorulab/features/keep-current/)

<br clear="right">

### 变成你喜欢的样子

- 在浏览器中使用的应用、命令行和 Python 库
- 内置常用的 booru，其他站点可用站点配置（一个文件，而不是代码）添加
- 六种主题：浅色、深色、高对比度、羊皮纸、藏红花和蓝图；也可以添加自己的主题
- 可保存的布局，可自选的快捷键
- 英语、日语、简体中文和俄语
- ComfyUI 节点，以及供语言模型使用的工具
- 用于视频、相似图片等的[扩展](#扩展)

[应用、命令行和库](https://bi-toru-to.github.io/boorulab/features/app/)

<img src="docs/images/themes.webp" width="100%" alt="BooruLab 窗口的动画：显示同一次搜索，在各主题之间依次切换，并显示当前主题的名称：浅色、羊皮纸、藏红花、蓝图、深色和高对比度">

## 使用前须知

- BooruLab 为站点目录构建好本地副本之后，搜索它无需联网，也不会给站点带来负担。
- 它保存的是普通的图片文件和文本文件，任何看图软件或程序都能打开，没有 BooruLab 也照样能用。
- 它在一台普通电脑上运行，没有自己的服务器或账号。大型 booru 需要多少磁盘空间和内存，见[安装](#安装)。

它不会在站点上上传、编辑或投票，不在云端运行，也不供多人同时使用，也不能在整个目录中查找与某张图片相似的图片。一些较大的取舍及其理由，见 [docs/decisions.md](docs/decisions.md)（英文）。

## 安装

BooruLab 是一个 Python 工具，提供 `boorulab` 命令和本地网页应用。它可在 Windows、macOS 和 Linux 上运行，每次改动都会在这三个系统上用 Python 3.11 和 3.14 测试。

**选择哪种方式。** 在 Windows 上，推荐使用便携版 zip。下载、解压、双击即可，无需事先安装任何东西，应用还能从“帮助”菜单自行更新。步骤见下文的“Windows 便携版 zip”。在 macOS 和 Linux 上，或者想在终端中使用 `boorulab` 命令时，请按这里的步骤操作。

你需要：

- Python 3.11 或更新版本。`python --version` 会显示你的版本（macOS 和 Linux 上是 `python3 --version`）。
- [pipx](https://pipx.pypa.io/) 或 [uv](https://docs.astral.sh/uv/)，它们把 Python 程序安装到各自独立的文件夹中。安装方法见各自的页面。
- [git](https://git-scm.com/)，用来获取代码。
- 存放整个目录的磁盘空间。对大型 booru 来说，开始之前需要约 11 GB 可用空间，BooruLab 会检查这一点：其中包括 2 GB 的导出文件（站点公布的、包含每个帖子的标签和详细信息的文件）和构建所需的空间。之后，如果保留导出文件，会占用约 3 GB（[详情](https://github.com/bi-toru-to/boorulab/blob/main/docs/measured.md#disk)）。
- 内存：构建大型 booru 的数据库时，需要约 2.5 GB 可用内存（使用 `--threads 1` 时约 2 GB）。之后搜索它只需不到 1 GB。

1. 获取代码。这会在终端当前所在的文件夹中创建一个名为 `boorulab` 的文件夹：

   ```bash
   git clone https://github.com/bi-toru-to/boorulab
   ```

   Git 会显示 `Cloning into 'boorulab'...` 和几行进度。

2. 进入该文件夹：

   ```bash
   cd boorulab
   ```

   不会显示任何内容。你现在所在的文件夹里有这份 README 和 `pyproject.toml`。

3. 在这里用 pipx 或 uv 安装 BooruLab：

   ```bash
   pipx install ".[images,keyring]"
   ```

   ```bash
   uv tool install ".[images,keyring]"
   ```

   pipx 最后会在已安装的应用中列出 `boorulab`，uv 会显示 `Installed 1 executable: boorulab`。`.` 表示你当前所在的文件夹。`images` 增加图片的缩放和转换功能，并自带图像库 libvips，因此无需再安装别的东西。`keyring` 把 API 密钥（站点账号提供给程序使用的密钥）保存在系统钥匙串中。没有它，密钥会以明文保存在配置文件夹的一个文件里。

4. 打开一个新的终端，确认命令可用：

   ```bash
   boorulab --help
   ```

   你会看到 `usage: boorulab` 和命令列表。如果终端提示找不到该命令，请运行 `pipx ensurepath`（或 `uv tool update-shell`），再打开一个新的终端重试。

**下一步：** [快速上手](#快速上手)会构建一个数据库，并保存你的第一批帖子。

### 在 Python 中使用

第 3 步把 `boorulab` 命令放在独立的文件夹中，你自己的脚本访问不到那里，因此脚本中的 `import boorulab` 会以 `ModuleNotFoundError` 结束。需要把 BooruLab 安装到运行脚本的那个 Python 中，有两种方法。两种方法都在脚本（这里是 `forest.py`）所在的文件夹中运行，并把 `path/to/boorulab` 换成你克隆的 `boorulab` 文件夹的路径。路径中要保留一个 `/`，例如脚本旁边的文件夹写作 `./boorulab`，因为单独的 `boorulab[images]` 会被当作要下载的软件包名称，而不是你的文件夹。

使用 uv 无需任何准备。下面的命令会带上 BooruLab 运行脚本，如果你的 Python 太旧，还会获取一个足够新的版本：

```bash
uv run --no-project --with "path/to/boorulab[images]" forest.py
```

第一次运行时，uv 会列出它安装的内容，然后显示脚本的输出。

或者使用虚拟环境，即一个名为 `.venv`、带有独立 Python 的文件夹。

1. 创建它（macOS 和 Linux 上用 `python3`）：

   ```bash
   python -m venv .venv
   ```

   不会显示任何内容。脚本旁边现在有了一个名为 `.venv` 的文件夹。

2. 把 BooruLab 安装进去。在 Windows 上：

   ```bash
   .venv\Scripts\python -m pip install "path/to/boorulab[images,keyring]"
   ```

   在 macOS 和 Linux 上：

   ```bash
   .venv/bin/python -m pip install "path/to/boorulab[images,keyring]"
   ```

   pip 的最后一行以 `Successfully installed` 开头。后面可能会提示有更新的 pip，可以忽略。

3. 用这个 Python 运行脚本。在 Windows 上：

   ```bash
   .venv\Scripts\python forest.py
   ```

   在 macOS 和 Linux 上：

   ```bash
   .venv/bin/python forest.py
   ```

   你会看到脚本的输出。第 1 步和第 2 步只需做一次。

### Windows 便携版 zip

适用于没有 Python 的 Windows。zip 中自带 Python 和 BooruLab 所需的一切。

1. [下载最新的便携版 zip](https://github.com/bi-toru-to/boorulab/releases/latest/download/boorulab-windows-portable.zip)，或在[发布页面](https://github.com/bi-toru-to/boorulab/releases)选择版本。
2. 核对文件：发布版本的 `SHA256SUMS` 列出了 zip 的校验和，在 PowerShell 中用 `Get-FileHash boorulab-windows-portable.zip` 可以显示你手中文件的校验和。两者必须一致。`start.bat` 会运行 zip 中的 Python，所以请只从发布页面获取 zip。
3. 解压到任意位置。会生成一个名为 `BooruLab` 的文件夹。
4. 双击 `BooruLab` 文件夹中的 `start.bat`。应用会在浏览器中打开，关闭窗口即可停止。Windows 可能会先询问，或者阻止该文件。原因和处理方法见下文的“如果 Windows 先询问或阻止运行”。

要更新，请在应用中使用“帮助”>“**更新 BooruLab…**”，或关闭 BooruLab 后双击 `update.bat`。两种方式都会下载最新版本，与发布的校验和核对，再放入文件夹。然后启动一次新版本的 Python，确认它能运行；如果不能，就保留原来的版本。你的设置、密钥、合集和数据库保存在别处，不会受影响。

### 如果 Windows 先询问或阻止运行

BooruLab 的文件没有签名。签名需要向 Windows 信任的公司购买证书，而本项目目前还没有，所以 Windows 无法说明文件由谁发布，只会像对待任何未知程序一样对待它们：

- **“无法验证发布者。你确定要运行此软件吗?”**（英文版为 “The publisher could not be verified. Are you sure you want to run this software?”）
  当 `start.bat` 来自下载的 zip 时，Windows 会这样询问。请选择“**运行**”。
- **“应用程序控制策略已阻止此文件。”**（英文版为 “An Application Control policy has blocked this file.”）
  这是智能应用控制（Smart App Control）。启用后，它只运行有签名的程序，或微软的服务已经认识的程序，并会阻止来自下载的 zip 的 `start.bat`。要解除阻止，请右键单击 zip，选择“**属性**”，勾选“**解除锁定**”（Unblock），选择“**确定**”，然后重新解压。新的 `start.bat` 就能运行。

  智能应用控制也会阻止 pipx 和 uv 生成的 `boorulab` 命令。BooruLab 无法改变这一点，也不会要求你关闭智能应用控制，所以在这样的电脑上请使用便携版 zip。智能应用控制还会阻止某些版本的 polars（BooruLab 所依赖的表格库），因此 zip 附带的是它允许运行的 polars 2.1.0。用 pipx 或 uv 安装时，会使用最新的 2.1 版本。zip 中仍有一个文件会被阻止，即图像库的文件。搜索、数据库和保存都能正常工作，但缩放和转换图片时会提示无法启动。如果也想使用这些功能，请按 Linux 的步骤在 Windows Subsystem for Linux 中安装 BooruLab，因为智能应用控制管不到那里。

这两条消息都不表示 Windows 在文件中发现了问题。对任何它不认识的未签名程序，它都会这样显示。你可以自己核对三样东西：zip 的校验和（zip 步骤的第 2 步）；代码，全部都在这个仓库中；以及 [SECURITY.md](https://github.com/bi-toru-to/boorulab/blob/main/SECURITY.md)（英文），其中说明了 BooruLab 在你的电脑上保存什么、连接到哪里。

zip 由 [`scripts/build_portable.py`](https://github.com/bi-toru-to/boorulab/blob/main/scripts/build_portable.py) 从本仓库构建，其中的每个库都在 [`scripts/portable.lock`](https://github.com/bi-toru-to/boorulab/blob/main/scripts/portable.lock) 中按哈希值固定。你可以在装有 Python 3.14 的 Windows 上自己运行这个构建。自己构建的 zip 与发布版本的校验和不同，因为 zip 会记录其中每个文件的写入时间。

**参与开发**：如何搭建环境，见 [CONTRIBUTING.md](https://github.com/bi-toru-to/boorulab/blob/main/CONTRIBUTING.md)（英文）。

## 快速上手

**先试用，无需下载任何内容。** 启动应用：

```bash
boorulab app
```

它在浏览器中打开，但只在你的电脑上运行。在终端中按 Ctrl+C 可停止。还没有数据库时，它会打开“**来源**”，即列出可搜索内容的界面，并提供“**立即搜索 Safebooru**”。点击一下，就能通过 Safebooru 的 API 实时搜索，无需账号。这需要联网。

接下来，把整个目录放到你的磁盘上，之后每次搜索都由 BooruLab 来回答。**工作区**是存放站点导出文件的文件夹。BooruLab 在其中的 `db/` 里构建数据库，并把该工作区的已保存的搜索、合集和保存记录放在旁边。数据库包含每个帖子的标签和详细信息，不包含图片或视频；只有在你保存帖子时，才会下载图片和视频。除去下载约 2 GB 的导出文件，下面的步骤只需 5 分钟多一点，几乎全部用于构建数据库。

在你想存放它的文件夹中打开终端，并在那里运行下面的每条命令。第 1 步会在该文件夹中创建 `my_workspace`；命令中提到的其他文件夹或文件（`saved/forest`、`forest.json`）也会放在那里，与 `my_workspace` 并列，而不是在它里面。

1. **构建一个 booru 的数据库。** 一条命令就会向 e621 请求导出文件的列表，把文件下载到名为 `my_workspace` 的新文件夹，用它们构建数据库，再通过 e621 的 API 添加导出文件生成之后上传的帖子的标签和详细信息：

   ```bash
   boorulab db download --root my_workspace --build --topup
   ```

   它下载约 2 GB 的导出文件，每个文件都与 e621 列出的校验和核对，不下载任何图片或视频。中途停止后，运行同一条命令会从原处继续。加上 `--dry-run`，则只显示文件、它们的大小和日期，以及所需空间。构建时会逐个报告各个表，最后像这样结束：

   ```text
   downloaded … export files, … GB, into …my_workspace
   built: …
   …
   added the tags and details of … newer posts, as they are now
   A database holds each post's tags and details as they were on …. It holds no images or videos: those are downloaded only when you save posts.
   ```

   `my_workspace` 中现在有了 `db` 文件夹。导出文件下载完成后，耗时最长的一步是构建。使用 4 个线程构建 e621 的完整导出文件（600 万个帖子）用了约 5 分钟，内存最多占用 2.5 GB（[测量方法](https://github.com/bi-toru-to/boorulab/blob/main/docs/measured.md)）。这条命令会使用处理器的全部线程，所以你的可能更快，也可能占用更多内存。

   如果它停下并显示 `not enough free space for …: need about … GB`，请在 `my_workspace` 所在的磁盘上腾出相应空间，或把该文件夹移到更大的磁盘，再运行一次：已下载的内容会保留。如果电脑变得极慢，或构建因内存不足而停止，请用一个线程构建，所需内存约少 0.5 GB：`boorulab db build --root my_workspace --threads 1`。

   如果想自己下载文件，请从 [e621 的导出页面](https://e621.net/db_export/)把它们下载到名为 `my_workspace` 的文件夹，保留原文件名，然后运行 `boorulab db build --root my_workspace --threads 4`。必需的是 `posts` 和 `tags`；`pools` 和 `tag_aliases` 是可选的。

2. **查看已有的内容：**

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

   日期是 e621 生成导出文件的日子。数据库包含 e621 截至那一天的标签和详细信息，以及第 1 步添加的较新帖子的标签和详细信息。以后要更新，请运行 `boorulab db update --root my_workspace`：如果你没有数据库所需的最新导出文件，它会下载，然后构建有变化的部分，并添加较新帖子的标签和详细信息。

3. **用应用打开它，** 或使用第 4 至 6 步中的命令：

   ```bash
   boorulab app --root my_workspace
   ```

   应用会记住这个文件夹，所以下次只需 `boorulab app`。像在站点上一样搜索（`forest -night score:>=50 order:score`）。数量和每个筛选去掉的数目会随输入更新，保存时会在获取任何内容之前先显示计划。

4. **统计一次搜索的数量，** 并查看每个筛选去掉了什么：

   ```bash
   boorulab query --root my_workspace --require "forest, river" --exclude night --min-score 50 --explain
   ```

   每个筛选显示一行：筛选后剩下的帖子数，以及去掉的数目。这些数字来自某一次 e621 导出文件；你的会有所不同。

   ```text
         step                             remaining    removed
      0. all posts                        6,109,433          0
      1. min_score = 50                   2,972,164  3,137,269
      2. tags require 'forest, river'           729  2,971,435
      3. tags exclude 'night'                   671         58
   ```

   **查找常与某个标签一起出现的标签：**

   ```bash
   boorulab tags related waterfall --root my_workspace
   ```

   每个标签显示一行。`here` 是带有 `waterfall` 的帖子中同时带有该标签的比例，`site` 是它在所有帖子中的比例，`lift` 是它在这里的常见程度是全站的多少倍。

   ```text
   tag                  category      here     site     lift
   …
   ```

5. **为保存做计划。** 加上 `--dry-run`，不会下载任何内容。你会看到多少帖子、多少磁盘空间，以及最前面的文件会放在哪里。

   ```bash
   boorulab get --root my_workspace --require "forest, river" --min-score 50 --top-n 200 --sort-by score_desc --out saved/forest --filename "{artist|slug}/{id}" --tag-files --dry-run
   ```

   ```text
   200 posts, 2,371.6 MB
   …
   dry run: nothing was downloaded
   ```

   去掉 `--dry-run` 运行，就会把它们保存到当前文件夹的 `saved/forest` 中，每位画师一个文件夹，每张图片旁有一个标签文件（`.txt`）。再次运行时，不会获取已有的内容：磁盘上大小正确的文件会保持不动。如果某个文件大小不同，又不是之前运行保存的，也会保持不动并加以报告，因为它可能是另一张图片。

   如果结尾显示 `… failed; re-run to retry them`，说明有些文件因站点或连接的问题没有取到。再次运行同一条命令，只会获取这些文件。如果它拒绝执行并显示 `not enough space for this save`，请腾出它所说的空间，或用 `--out` 选择另一个文件夹。用 Ctrl+C 停止的保存，再次运行时会从停下的地方继续。

6. **把它变成合集。** **合集**由一个或多个批次组成，每个批次有自己的搜索、文件夹和步骤，可以再次运行，让文件夹保持最新。在命令行中，合集是一个 JSON 文件，命令称之为**配置文件**（`boorulab profile`、`boorulab run`）。当该文件位于工作区的 `profiles/` 文件夹中时，应用会在“**合集**”中列出它。

   ```bash
   boorulab profile init forest.json --template starter
   ```

   这会在当前文件夹中写入 `forest.json`，其中有两个示例批次：`forest`，以及 `sky`（评分不低于 200 的前 500 个帖子）。每个批次就是一次搜索，写法与第 4 步相同。在文件中，`forest` 的搜索是 `"query": {"require": "forest"}`。

   ```text
   wrote forest.json from the 'starter' template. Edit it, then:
   ```

   先按原样查看它的计划，再把每个批次的 `query` 改成你想要的内容，然后重新查看计划。`boorulab schema --of collection` 会列出配置文件可以包含的每个字段。

   ```bash
   boorulab run forest.json --root my_workspace --dry-run
   ```

   ```text
   profile 'forest': 26,214 posts, 159,942.1 MB at most, in 2 batches
     forest     25,714 posts  149,953.6 MB  -> downloads/forest/forest
     sky           500 posts    9,988.5 MB  -> downloads/forest/sky
   ```

   每个批次在当前文件夹的 `downloads/forest`（Windows 上是 `downloads\forest`）下都有自己的文件夹。starter 模板的 `forest` 批次没有上限，因此在 e621 上会计划 25,714 个帖子、150 GB。在不带 `--dry-run` 运行合集之前，请先缩小范围。

**对于没有导出文件的站点**，或比最近一次导出更新的帖子，BooruLab 通过站点的 API 获取帖子：

```bash
boorulab api fetch --site safebooru --require "forest, river" --limit 500 --root safebooru_workspace
```

Safebooru 不需要账号。需要账号的站点，只需在第一次获取之前提供一次 API 密钥。

> **把密钥交给 BooruLab 之前：请像对待密码一样对待它。** 密钥代表你的账号行事，在 Danbooru 和 e621 上，账号能做的事它都能做。BooruLab 把它保存在系统钥匙串中；没有钥匙串时，则以明文保存在配置文件夹的 `credentials.toml` 里。请勿让他人看到这个文件，也不要分享或复制它。如果密钥泄露，请在站点上撤销它，泄露的密钥就会失效（[如果 API 密钥泄露](https://github.com/bi-toru-to/boorulab/blob/main/SECURITY.md#if-an-api-key-leaks)，英文）。

`boorulab auth set gelbooru` 会先询问你的登录名（在 Gelbooru 上是用户 ID），再询问密钥。

同样的步骤也可以在 Python 中完成。下面的脚本先显示数量，再像第 4 步的 `--explain` 那样显示每个筛选的一行，然后像第 5 步那样保存选择结果。导入 BooruLab 的脚本，需要把 BooruLab 安装在脚本所用的 Python 能找到的地方：方法见[在 Python 中使用](#在-python-中使用)。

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

**下一步：** [功能目录](https://bi-toru-to.github.io/boorulab/features/)列出了 BooruLab 的其他全部功能以及在哪里使用；[内置站点](https://bi-toru-to.github.io/boorulab/sites/)说明如何构建其他 booru 的数据库。想自己写脚本，[你的第一个脚本](https://bi-toru-to.github.io/boorulab/python/first-script/)会从上面的 Python 示例继续讲起（均为英文）。

## 站点和账号

- **导出文件**是主要途径：站点公布的、包含每个帖子的标签和详细信息的文件，构建一次即可离线查询。如果站点像 e621 那样列出导出文件，`boorulab db download` 或应用中的“**用站点的导出文件构建…**”会在你要求时下载它们，除此之外绝不下载；`boorulab db update` 或“**更新…**”会让数据库保持最新。你也可以自己下载。其中没有图片或视频。
- **API** 用于没有导出文件的站点，以及比最近一次导出更新的帖子。Danbooru 和 e621 对有账号的用户提供更多内容，Safebooru 对任何人都会响应，Gelbooru 则需要账号的密钥。请求逐个发送，频率遵循站点的要求。
- **API 密钥**保存在 `boorulab auth set` 放置的地方：系统钥匙串；没有钥匙串时，则是配置文件夹中的 `credentials.toml`。环境变量中的密钥（`BOORULAB_<SITE>_API_KEY`）会优先读取。密钥绝不会保存在工作区、合集、日志或命令行中，也绝不会显示出来，并且只会发送到存储它时所对应的 API 地址。密钥泄露时该怎么做，以及如何报告安全问题，见 [SECURITY.md](SECURITY.md)（英文）。

[内置站点](https://bi-toru-to.github.io/boorulab/sites/)（英文）说明了每个站点提供什么、在哪里创建密钥、如何构建它的数据库，以及如何用站点配置添加其他 booru。

## ComfyUI

`comfyui/` 是一个节点包。把它以 `comfyui-boorulab` 为名放入 ComfyUI 的 `custom_nodes`。它的节点可以搜索数据库或站点的 API、加载图片、把标签变成提示词、检查提示词，以及把合集保存到 ComfyUI 的 input 中的文件夹。侧边栏中可以使用整个应用。它不会在 ComfyUI 的 Python 中安装任何东西，因为它通过应用的服务器使用 BooruLab 自己的 Python。详见 [comfyui/README.md](comfyui/README.md)（英文）。

## 语言模型

`boorulab mcp` 是一个 MCP 服务器。聊天应用启动它之后，应用中的模型就能统计、搜索和描述帖子与标签，检查提示词，并为保存做计划。除非启动时带有 `--allow-save`，否则它只读取。

> **添加 `--allow-save` 之前：** 这样模型就能把帖子的图片和视频保存到你的磁盘。每次保存都必须与计划（多少帖子、多少磁盘空间、哪个文件夹）一致，并且运行前会询问你：聊天应用允许时由 BooruLab 询问，否则由聊天应用自己的调用批准来询问。保存的内容只会放入数据库的文件夹，或你用 `--save-root DIR` 指定的文件夹，不会放到其他任何地方。

在 Claude Desktop 的 `claude_desktop_config.json` 中：

```json
{"mcpServers": {"boorulab": {"command": "boorulab", "args": ["mcp"]}}}
```

在 Claude Code 中：`claude mcp add boorulab -- boorulab mcp`。

能使用 shell 的智能体可以通过 `boorulab tool <name> key=value ...` 使用同样的工具，`boorulab tools` 会列出它们。在那里保存同样需要 `--allow-save`。`boorulab skill --into ~/.claude/skills` 会安装教智能体使用这些工具的技能。

## 扩展

扩展用来增加功能：搜索步骤、保存步骤、标签文件步骤、应用中的面板。有十四个扩展与 BooruLab 分开发布，在 [boorulab-extensions](https://github.com/bi-toru-to/boorulab-extensions) 中；那里的 README（英文）列出了全部扩展和安装方法。扩展是 BooruLab 以你的权限运行的代码，与你安装的任何程序一样，所以请只安装你信任的扩展（[扩展能做什么](https://github.com/bi-toru-to/boorulab-extensions/blob/main/SECURITY.md#what-an-extension-can-do)，英文）。其中几个：

- `video_ffmpeg` 和 `video_advanced` 用 FFmpeg 缩放和转换视频，就像 BooruLab 处理图片那样（mp4 或 webm，从 H.264 到 AV1，帧率、时长和声音）。
- `similar_images` 在已保存的图片中查找与某个帖子或你自己的图片文件相似的图片。
- `smallest_format` 把每张图片保存为体积最小的格式，例如 PNG 或无损 WebP。
- `one_per_pool` 把结果中的一部漫画显示为一个帖子，而不是四十个。
- `other_names` 通过标签在其他语言中的名称找到它（初音ミク 能找到 `hatsune_miku`）。

“设置”>“扩展”列出了每个扩展添加的内容，并可以逐个关闭；`boorulab --no-extensions` 则在不使用任何扩展的情况下运行。站点模块（用来添加站点的 Python 文件）不是扩展，仍会运行。**面向开发者：** 如何编写扩展，见[编写扩展](docs/extending.md)（英文）。

## 语言

应用支持英语、日语（日本語）、简体中文和俄语（Русский）。它使用系统的语言，或你在“设置”>“常规”>“语言”中选择的语言。翻译由语言模型完成，“设置”中也有说明。欢迎指正：如何更正翻译或添加语言，见[翻译 BooruLab](docs/translating.md)（英文）。

这份 README 也是由语言模型从[英文版](README.md)翻译的。如有出入，以英文版为准。命令行的输出和其他文档只有英文。

## 你的数据

BooruLab 不发送遥测数据。它会发送什么、发送给谁，见 [SECURITY.md](SECURITY.md#what-boorulab-keeps-about-you)（英文），其中还列出了它在你电脑上保存的一切、位置以及各自的删除方法。数据库是一个存放 Parquet 文件的文件夹，其他工具也能读取，方法见[用其他工具读取数据库](docs/sites/database-files.md)（英文）。

## 备份

只有你自己创建的内容需要备份。其他一切 BooruLab 都能重新生成。

- **需要保留：** 配置文件夹（Windows 上是 `%APPDATA%\boorulab`，其他系统上是 `~/.config/boorulab`），以及每个工作区中的 `searches.json`、`profiles/` 和 `db/history/`。保存在系统钥匙串中的 API 密钥不在配置文件夹里，所以请另外记下，或在恢复后重新存储。没有钥匙串时，配置文件夹中的 `credentials.toml` 以明文保存着你的密钥。请把备份放在只有你能读取的地方，或不备份该文件，恢复后再重新存储密钥。
- **可以不备份：** `db/` 的其余部分，可以用导出文件重新构建；`.cache/`，其中的缩略图会重新获取；以及已保存的文件本身，它们是否安全取决于你把它们放在哪里。`db/history/` 中的记录写明了它们是哪些帖子。

要恢复：

> **警告：第 1 步会替换现有的配置文件夹。** 比备份更新的设置、别名、帖子列表，以及凭据文件中的密钥都会丢失。如果不确定，请先把它复制到别处。

1. 把配置文件夹复制回原位（或让 `BOORULAB_CONFIG_DIR` 指向该副本）。
2. 把每个工作区的 `searches.json`、`profiles/` 和 `db/history/` 复制回工作区文件夹。
3. 把站点的导出文件放入该文件夹。如果站点列出了导出文件，`boorulab db download --root my_workspace` 会下载当前的文件。
4. 用 `boorulab db build --root my_workspace` 构建数据库，其中换成该文件夹的名称。

这样，已保存的搜索、合集、设置、帖子列表和记录就都恢复原样，应用也会重新列出该工作区的合集。

## 升级和卸载

### 升级

应用中的“帮助”>“**更新 BooruLab…**”会告诉你是否有新版本。便携版 zip 可以从那里自行更新，也可以用 `update.bat` 更新（[Windows 便携版 zip](#windows-便携版-zip)）。

其他情况下，请在 `boorulab` 文件夹中用 `git pull` 获取新代码，再覆盖安装：`pipx reinstall boorulab`（pipx 会从原来的文件夹重新安装）或 `uv tool install --reinstall ".[images,keyring]"`。你的设置、密钥、合集和数据库都会保留。旧版 BooruLab 遇到新版写入的文件时会拒绝读取，而不是读错。

### 卸载

删除程序后，BooruLab 在你电脑上保存的内容仍会留下。下面的步骤会把这些也删除；全部内容及其位置见 [SECURITY.md](SECURITY.md)（英文）。

1. 趁 `boorulab` 命令还在，先删除你交给 BooruLab 的 API 密钥。对每个提供过密钥的站点（`danbooru`、`e621`、`gelbooru`）分别执行，例如：

   ```bash
   boorulab auth clear danbooru
   ```

   它会显示从哪里删除了密钥（`removed from: …`），或显示 `nothing stored for danbooru`。

2. 用 `pipx uninstall boorulab` 或 `uv tool uninstall boorulab` 删除程序。pipx 会显示 `uninstalled boorulab!`，uv 会显示 `Uninstalled 1 executable: boorulab`，`boorulab` 命令随即消失。

> **警告：第 3 步和第 4 步会永久删除你自己的记录。** 配置文件夹中有你的设置、别名、帖子列表，以及凭据文件中的密钥（如果有）；工作区中有已保存的搜索、合集，以及保存过哪些内容的记录，而这份记录无法用任何方式重建。如果想保留其中任何内容，请先复制（哪些需要保留，见[备份](#备份)）。你保存的图片会留在保存的位置：“快速上手”中的 `saved/forest` 与 `my_workspace` 并列，而不在它里面。

3. 删除配置文件夹：Windows 上是 `%APPDATA%\boorulab`（粘贴到文件资源管理器的地址栏中；在 PowerShell 中是 `$env:APPDATA\boorulab`），macOS 和 Linux 上是 `~/.config/boorulab`。

4. 删除不再需要的每个工作区文件夹。

## 环境变量

BooruLab 会读取几个环境变量，例如配置文件夹的位置、站点的账号，以及 FFmpeg 的路径。完整列表见[环境变量](https://bi-toru-to.github.io/boorulab/reference/environment/)（英文）。在命令的任意位置加上 `-v`、`--debug` 或 `--log FILE`，可以更详细地查看 BooruLab 在做什么。

## 本页用词

BooruLab 有特定含义的用词。booru 自己的用词（帖子、标签、分级、评分、图集、标签别名）与站点上的含义相同。括号中是命令和英文文档中的叫法。

| 用词 | 在这里的含义 |
|---|---|
| 始终排除 (Always leave out) | 你的黑名单：每次搜索都会排除的标签，可针对所有站点，也可只针对一个站点。在“设置”>“始终排除”中设置，也可以暂时关闭。 |
| API、API 密钥 (API key) | 站点供程序使用的接口，以及让 BooruLab 以你的身份使用它的密钥；密钥可在站点的账号设置中取得。 |
| 批次 (batch) | 合集中的一次搜索，保存到自己的文件夹中。 |
| 合集 (collection) | 一个或多个批次，每个批次包含一次搜索以及帖子的保存位置和方式，保留下来以便再次运行。它是工作区 `profiles/` 文件夹中的 JSON 文件，命令行称之为配置文件（`boorulab profile`、`boorulab run`）。 |
| ComfyUI | 通过连接节点、用图像生成模型制作图片的应用。BooruLab 有供它使用的节点包。 |
| 数据库 (database) | `boorulab db build` 用站点的导出文件生成的内容：站点的整个目录，以表的形式存放在工作区的 `db/` 文件夹中，可离线搜索。它包含每个帖子的标签和详细信息，不包含图片或视频；只有在你保存时才会下载图片或视频。 |
| 试运行 (dry run) | 只显示计划（多少帖子、多少磁盘空间、哪些文件夹）而不保存任何内容的保存或运行：`--dry-run`。 |
| 导出文件 (export) | 站点公布的、包含整个目录数据的文件：每个帖子的标签和详细信息，以及标签、图集和别名，格式为压缩的 CSV。其中没有图片或视频。 |
| 扩展 (extension) | 增加功能的附加组件：Python 代码，有时还包括应用的部分界面（[扩展](#扩展)）。 |
| 钥匙串 (keychain) | 系统的密码存储：Windows 上是凭据管理器，macOS 上是钥匙串，Linux 上是 Secret Service。 |
| 记录 (ledger) | BooruLab 对应用和合集把哪些帖子保存到哪个文件夹所做的记录（`db/history/`）。以后再保存到该文件夹时，可以排除这些帖子。 |
| libvips | BooruLab 用来缩放和转换图片的图像库。 |
| MCP | Model Context Protocol：Claude Desktop 等聊天应用让语言模型使用程序工具的方式。 |
| md5 | 文件内容的指纹。站点会公布每个文件的 md5，因此 md5 相同的已保存文件与站点上的完全一致。 |
| Parquet | 许多数据工具都能读取的表格文件格式。 |
| 帖子列表 (post list) | 由你指定的一组帖子（按 ID、按 md5，或按你已有的文件），在搜索中可像标签一样使用：`list:seen`、`-list:seen`。 |
| 搜索别名 (search alias) | 你自己定义的、代表一段搜索文本的词，例如用 `sfw` 代表 `rating:general`。 |
| 站点配置 (site profile) | 描述站点的导出文件和 API 的文件，让 BooruLab 能使用它不认识的 booru。它不是合集。 |
| 标签文件 (tag file) | 已保存图片旁边列出其标签的文本文件；有些工具称之为 caption。 |
| 工作区 (workspace) | 存放一个站点的导出文件以及由此构建的数据库的文件夹；它的合集和已保存的搜索也放在这里。 |

## 问题和反馈

要报告问题或提问，请前往 [issue 跟踪器](https://github.com/bi-toru-to/boorulab/issues)：说明你做了什么、期望什么结果、实际发生了什么（如果有 `--log FILE` 的输出，也请附上）。在应用中，请使用“帮助”>“报告问题”。安全问题请按 [SECURITY.md](SECURITY.md)（英文）的说明私下报告。

## 许可证

Apache-2.0：见 [LICENSE](LICENSE) 和 [NOTICE](NOTICE)。这份 README 对应 BooruLab 0.1.2，由 bi-toru-to 维护。
