# Security

How to report a security problem, what BooruLab protects and how, what to do if an API key
leaks, and everything BooruLab keeps on your computer.

**Contents:** [Reporting a vulnerability](#reporting-a-vulnerability) · [Supported versions](#supported-versions) · [How quickly](#how-quickly) · [What BooruLab defends, and how](#what-boorulab-defends-and-how) · [If an API key leaks](#if-an-api-key-leaks) · [What BooruLab keeps about you](#what-boorulab-keeps-about-you) · [The project's duties](#the-projects-duties) · [Other questions](#other-questions)

## Reporting a vulnerability

Please report a security problem privately, not in a public issue. On the project's
GitHub repository, open **Security > Report a vulnerability** (GitHub's private
vulnerability reporting: [report a vulnerability](https://github.com/bi-toru-to/boorulab/security/advisories/new)). Say what an attacker can do, what they need (a file they send
you, a page you visit, access to your computer), the BooruLab version, and the steps to
show it. A report is answered privately, and credited when the fix is published, unless
you would rather it were not.

## Supported versions

| Version | Security fixes |
|---|---|
| The latest 0.x release | Yes |
| Anything older | No: update to the latest |

## How quickly

| Severity | Example | Fixed in a release within |
|---|---|---|
| Critical | A file, collection or web page runs a program, or reads an API key | 14 days |
| High | Your files written outside the folder you chose; another site's page drives the app | 30 days |
| Medium and low | Anything else | The next release |

Every report is answered within 7 days, with what is known and what happens next.

## What BooruLab defends, and how

BooruLab runs on your own computer. It protects your **API keys**, your **files and
folders**, and your **computer**, which must never run a program because of something
BooruLab read. It also protects your **browser session** with the app and your
**standing with the sites**, which can ban an account that floods them.

**The app's local server.** What an attacker might try: a web page you visit calls it, or
reads its answers, or frames it. What stops it:

- It listens on 127.0.0.1 only.
- Every call that changes anything needs a token made for this run.
- The Host and Origin must be this server.
- A thumbnail (the one thing fetched from a site without the token) is not fetched for
  another site's page.
- Framing and other origins' reads are refused.
- Errors carry no paths or tracebacks.

**The ComfyUI pack's routes.** What an attacker might try: another computer, or a page,
changes which Python the pack starts. What stops it:

- Settings change only from this computer, and only to a program named like Python.
- The pack never chooses a database itself.

**`boorulab mcp`, `boorulab tool`.** What an attacker might try: a language model, or a
prompt it read, saves files where it likes. What stops it:

- Read-only unless started with `--allow-save`.
- Saves only under the database's folder or `--save-root`, after their plan.
- Arguments outside each tool's schema refused.
- Results capped.

**Sites' APIs and CDNs.** What an attacker might try: a file name, extension or link that
escapes the folder, or markup in a tag. What stops it:

- Every path a save will write checked to stay in its folder.
- Extensions sanitised.
- Text escaped wherever it is shown.
- Links only http(s).
- Originals checked against the site's md5, other hosts' copies reported as unverified.

**Export files.** What an attacker might try: a malformed or hostile export misread, or a
huge one exhausting memory. What stops it:

- Read in bounded batches.
- Every column typed and checked.
- A row that does not parse is refused, naming it.

**Downloading a site's export files.** What an attacker might try: a site's list, or a
site profile someone sent you, names a file somewhere else, a path that escapes the
workspace, a huge file, or a swapped one; or the download carries your API key along. What
stops it:

- The list and the files are asked for only when you run `boorulab db download` or
  `boorulab db update`, or click the app's buttons for them.
- Only tables the site's profile reads are taken, whatever else the list names.
- Each file is saved under a name BooruLab makes from the table and the date, never one
  from the list.
- A file's address must be https, on the list's own host or one the profile names. A
  redirect anywhere else is refused.
- The room is checked before the first byte, and a file's size before its transfer.
- Each file is checked against the checksum the list gives, and removed if it differs. The
  checksum comes from the same site as the file, so it catches damage and a file changed
  on the way, not a site that publishes a bad one.
- No API key is sent with the request for the list or for a file, only BooruLab's
  User-Agent.
- Each downloaded file is then read with the same checks as any other export file (**Export
  files**, above).

**Collections (profiles), site profiles, lists.** What an attacker might try: a file someone
sends you that starts a program or writes elsewhere. What stops it:

- Nothing in them is run: "Open the folder" opens folders only, a list opens as text, which
  FFmpeg runs is never theirs to say.
- A site profile is data, its parsers chosen from a fixed registry.
- A key goes only to the API address it was stored for. A profile that takes a site's name
  and gives it another API address isn't sent that site's key, and `boorulab auth set`
  names the address, and warns when a file moved a built-in site, before it asks for one.
  So does the app's key dialog. One exception: a key for a site that isn't built in, set in
  the environment or kept by an older BooruLab, records no address and goes wherever that
  site's profile says. Store it with `auth set` to tie it to its address.
- A profile's API address is https, or plain http to this computer only (its host
  compared whole), and holds no login or password.
- Unknown fields refused.

**Extensions and site modules.** What an attacker might try: code you installed does what
code can. What stops it:

- Only from the folders and packages you install.
- Extensions are listed in Settings, where each can be turned off, and
  `boorulab --no-extensions` starts without any. A site module, a `.py` file in the sites
  folder, has no such switch: move the file out to run without it.
- One that fails is reported and skipped.

**The command line and environment.** Yours: what you type and set is trusted.
**Release downloads.** What an attacker might try: a tampered Python or wheel in the
portable zip. What stops it:

- The Python pinned by its SHA-256, every wheel by its hash, audited for known
  vulnerabilities in CI.

**Updating the portable zip.** What an attacker might try: a damaged or swapped download, or
a zip that writes outside its folder. What stops it:

- Asked of GitHub only when you open Update BooruLab or run update.bat.
- Downloaded over https only.
- The zip checked against the release's SHA256SUMS before anything is unpacked.
- Every entry kept inside the folder.
- Put in place only after the new Python runs, and the old one put back if it doesn't. The
  checksums come from the same release, so they catch damage, not a release that was itself
  replaced.

**Checking extensions for newer versions.** What an attacker might try: an extension names
an address for BooruLab to contact, or a release there points somewhere else. What stops it:

- Asked only when you click Check for newer versions or run `boorulab update --extensions`.
- Only an address of a GitHub repository is accepted, and only its list of releases is read,
  over https, from GitHub's own addresses.
- Nothing is downloaded or installed.
- A release's page is shown as a link only if it is on GitHub. Which repository an extension
  is published in is the extension's own word: BooruLab keeps no list of extensions and does
  not vouch for what is published there.

## If an API key leaks

1. Revoke it on the site. On Danbooru and e621, use your account's API key page, and on
   Gelbooru, your account options. From then on the site refuses that key.
2. Remove it here, naming the site (`danbooru`, `e621` or `gelbooru`), for example
   `boorulab auth clear e621`. It removes the key from the keychain and the credentials
   file, and prints where it found it (`removed from: …`), or `nothing stored for e621`. If
   you set `BOORULAB_E621_API_KEY` yourself, unset it too.
3. Make a new key on the site.
4. Give it to BooruLab: `boorulab auth set e621` asks for your login (on Gelbooru, your user
   id), then the key, which isn't shown as you type. It prints `stored for e621 in …`.

BooruLab never writes a key into a log, a workspace, a collection or an error message,
so nothing else needs cleaning.

## What BooruLab keeps about you

Nothing is sent anywhere but the sites you choose to reach, when you ask, and GitHub when you ask it
whether a newer BooruLab, or a newer version of an extension, is out. There is no
telemetry, and no check for updates you didn't ask for. What stays on your computer, and how to remove
it:

> **Warning: removing these is for good.** Only the thumbnails and the built database come
> back on their own, because they are fetched or built again. A deleted settings file, saved
> search, collection, ledger or post list is gone unless you backed it up first, as the
> README's "Backing up" says.

| What | Where | To remove it |
|---|---|---|
| Site logins and API keys | The system keychain (`boorulab:<site>`), the environment, or `credentials.toml` in the config folder | `boorulab auth clear danbooru` (or `e621`, `gelbooru`), before uninstalling: it needs the program |
| App settings, recent searches, your aliases and Always leave out tags, save presets | `app/settings.json` in the config folder | Change them in Settings; delete the file to clear them all |
| The databases the app remembers | `app/databases.json` in the config folder | Forget them in Sources (their files stay), or delete the file |
| Post lists, your sites, extensions, themes, languages | `lists/`, `sites/`, `extensions/`, `themes/`, `locales/` in the config folder | Delete the file or folder |
| Saved searches | `searches.json` in each workspace | Delete them in the app, or delete the file |
| Collections | `profiles/` in each workspace | Delete them in the app, or delete the file |
| What each save chose and saved (the ledgers) | `db/history/` in each workspace, and a run's `run.json` in its output folder | Forget runs in History, or delete the files |
| Thumbnails | `.cache/` in each workspace | Clear them in the app, or delete the folder: they are fetched again |
| Thumbnails and files of sites searched live, and pictures the ComfyUI pack loaded | `cache/` in the config folder | Delete the folder: they are fetched again |
| How the ComfyUI pack finds a running app: its address and the run's token | `app/servers/<port>.json` in the config folder, while the app runs | Removed when the app stops; one left by a crash can be deleted |
| The built database | `db/` in each workspace | Delete it: `boorulab db build` makes it again from the exports |
| Logs | Only where you ask for one, with `--log FILE` | Delete the file |

The config folder is `%APPDATA%\boorulab` on Windows and `~/.config/boorulab` elsewhere
(`BOORULAB_CONFIG_DIR` moves it). To keep your own records safe, back up the config
folder and each workspace's `searches.json`, `profiles/` and `db/history/`. The rest is
made again from the sites' exports.

## The project's duties

| Duty | How it is met |
|---|---|
| Each site's API terms: rate limits, an identifying user agent, accounts | Requests one at a time at the rate each site states, `Retry-After` obeyed, a user agent naming BooruLab and, where a site asks, your account; keys only from you |
| What you download is yours to answer for: copyright, adult content, the law where you are | BooruLab is a tool for your own copies and does not host, upload or share anything; keeping within the sites' terms and the law where you are is up to you |
| Machine translation and tools for language models | The app's translations are marked as made by a language model (README, Languages); the agent tools are read-only unless you allow saving |
| Licences of what is redistributed | Apache-2.0 for BooruLab (LICENSE, NOTICE); the portable zip carries every package's licence and libvips' LGPL texts and notices, checked in CI (`scripts/portable_licences.py`) |
| Privacy | Nothing is collected; what is kept locally is listed above, with how to remove it |

## Other questions

A question that is not about a security problem goes to the
[issue tracker](https://github.com/bi-toru-to/boorulab/issues), as the README's
[Problems and questions](README.md#problems-and-questions) says.

Checked against BooruLab 0.1.1 by bi-toru-to.
