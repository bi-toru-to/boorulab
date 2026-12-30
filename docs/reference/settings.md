---
type: reference
version: 0.1.1
owner: bi-toru-to
---

# Save and collection options

Every option of a save and a collection, as a collection's JSON file names it. The Save dialog shows the ones most saves need; any other set in a file shows under its Also set.

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## A collection

The collection file itself: `boorulab schema --of collection` prints all of it.

| Option | Title | Default | What it does |
|---|---|---|---|
| `name` | Name | required |  |
| `description` | Description |  |  |
| `site` | Site |  | The site this profile is written for, whose ratings, categories and attributes it uses. A run refuses a database built from another. None runs on whichever site the database is. |
| `output_dir` | Output folder | `.` | Where a run writes: a folder per batch, and the reports. One that is not a whole path is in the folder 'boorulab run' is run from; the app puts it in the database's folder. |
| `repeats` | Repeats |  | A repeat count for every batch that does not set its own: each folder becomes '<repeats>_<name>', the layout ComfyUI's Load Image-Text node reads. |
| `query` | Query |  | Criteria every batch shares. With no batches, the profile's one selection (named after the profile). |
| `pool_query` | Pool query |  | Pool criteria every batch shares: when set, a batch takes only posts in the matching pools, the same as query={'in_pool': ...}. |
| `batches` | Batches |  | Named selections, each a Batch or just its criteria. Run in the order given; every one is checked before the first starts. |
| `stages` | Stages | `('download', 'tag_files')` | What happens to each batch: 'download', 'tag_files', 'resize', or a stage a recipe registered. They run in their registered order, whatever the order here, so a resize always sees the tag files it should carry along. |
| `download` | Download |  | See [Downloading](#downloading). |
| `tag_files` | Tag files |  | See [Tag files](#tag-files). |
| `tag_pipeline` | Tag pipeline |  | A tag pipeline used instead of tag_files' switches, for anything they cannot say. tag_files.write_tag_counts still applies. |
| `tag_files_by_site` | Tag files by site |  | In a batch that searches several sites: tag_files options one database's pictures take differently, by the database's name, e.g. {'danbooru': {'categories': ['artist', 'general']}} where e621's list names a category Danbooru lacks. Only what differs; the rest is tag_files'. other_sites and other_sites_name are the batch's, set in tag_files. |
| `images` | Images |  | See [Images](#images). |
| `history` | History |  | See [The folder's record](#the-folders-record). |
| `stage_options` | Stage options |  | Options for stages registered by a recipe or plugin, by stage name. Kept as plain data so the profile loads even where that stage's code is absent. |
| `reports` | Reports |  | What each run writes about itself: where, a summary, each step's outcome per batch, post id files (ReportOptions). |

## A batch

One search in a collection, under `batches`.

| Option | Title | Default | What it does |
|---|---|---|---|
| `query` | Query |  | What this batch changes. Each key replaces the profile's shared value of the same name; a Query, a mapping or 'require=cat; min_score=100' text. |
| `dest` | Dest |  | Folder for this batch's files, relative to the profile's output_dir. Defaults to the batch's name; '.' writes into output_dir itself. Not a whole path, and without '..': change output_dir to save elsewhere. Each folder in it is named as a batch is: no device name such as 'con' or 'nul', and no trailing dot or space. Not the reports' folder, nor inside it. |
| `repeats` | Repeats |  | A repeat count written into the folder name: '<repeats>_<name>', the layout ComfyUI's Load Image-Text node reads as 'repeat each image this often'. None uses the profile's repeats. |
| `sites` | Sites |  | Other databases searched with this one, by the names the app lists them under, in order: each picture is saved once, from the first of this database and these that has it, into the batch's one folder. |
| `combine` | Combine | `any` | With sites: which pictures to save, by which databases have them: 'any', 'every', 'only' (this database and none of the others), 'at_least:N', or a rule an extension adds. |
| `shape_across` | Shape across | `False` | With sites: run the search's shaping steps and its top_n once, on every site's pictures together ('at most 3 per artist' over all of them, artists matched by name) rather than on each site's own. The app writes this for every batch it adds, ticked unless you untick it. |
| `prefer` | Prefer | `order` | With sites: when a picture is on several of them, which site's post gives its tags and details: 'order' (the first in the order), 'most_tags', 'score', 'favourites', or a rule an extension adds. |

## Downloading

Under `download`: the Save dialog's file names and Downloading options.

| Option | Title | Default | What it does |
|---|---|---|---|
| `cdn` | File host |  | Where post files are fetched from. |
| `filename` | Filename | `{id}` | How saved files are named, as a template over post attributes, e.g. '{id}', '{md5}', '{artist\|slug}_{id:07d}' or '{date:%Y-%m}/{id}'. A '/' makes a subdirectory. The extension is appended automatically and always matches the file actually saved. See 'boorulab attributes' for what a post has. |
| `subdir` | Subfolder |  | A subdirectory under the output directory, also a template, e.g. '{ext}' splits by file type, '{media}' by media type, and '{rating}/{year}' nests. Empty for a flat directory, which is usually easier to point another tool at. |
| `on_collision` | When two files get the same name | `suffix` | What to do when two posts render to the same name, which a template without {id} or {md5} can easily do. 'suffix' appends _<id> to every post in the clash, and 'error' refuses to plan the run. |
| `clash_suffix` | When two sites' names meet, add | `_{database}` | When a batch searches several sites and two sites' files would get the same name: what each one gets before its extension. {database} is the database's name, {site} the site's own (e621); one of them is needed. '_{database}' makes 3_danbooru.png, '-from-{site}' 3-from-danbooru.png. |
| `concurrency` | Concurrency | `32` | The most transfers at once. It is a ceiling rather than a fixed number, because it is lowered automatically while the server pushes back. Small files are limited by latency, so this is the main control on throughput. Measured on 200 files of ~220 KB: 16 gave 10.9 MB/s and 64 gave 18.1 MB/s. |
| `adaptive_concurrency` | Slow down when the site is busy | `True` | Halve the number of transfers in flight on every 429 or 503, and recover one slot per stretch of clean responses. Turn off only to reproduce a fixed load: a 429 is then one of a file's tries, and the save waits only if the site says for how long. |
| `min_concurrency` | Fewest transfers when slowed down | `2` | How far adaptive_concurrency may reduce the ceiling. |
| `max_retry_after` | Longest wait a site may ask for (seconds) | `120.0` | The longest a save waits when a site asks it to (a Retry-After header). When a site asks for longer, the save asks it for nothing more, or leaves out the one file it calls busy, and the next save into the folder fetches the rest. A save also gives up on a site that has refused every request for this long with 'too many requests'. |
| `split_large_files` | Parts per large file | `8` | The most range requests to open within a single file, like aria2's -x. Above about a megabyte, a single connection limits throughput more than the link does, so a batch of a few large files is much faster when split. 1 turns splitting off. |
| `min_split_size` | Smallest part of a split file | `262144` | Do not make a segment smaller than this, like aria2's -k. It stops a small file from being cut into pieces whose request overhead costs more than the parallel requests save. It is lower than aria2's 1 MB on purpose. In a realistic mixed batch, most of the bytes are in files between 0.5 and 2 MB, and a 1 MB floor would leave each of them on a single connection. Measured on 120 files averaging 1 MB, dropping the floor from 1 MB to 256 KB moved the median from 9.31s to 5.35s. |
| `max_retries` | Retries | `4` | Attempts after the first before a post is called failed. Being told 'too many requests' (429) is not one of them: the save waits, unless this is 0. |
| `timeout` | Timeout | `60.0` | Per-request timeout in seconds. |
| `connect_timeout` | Connection timeout (seconds) | `15.0` | Seconds to wait for the connection itself. |
| `backoff_base` | First retry wait (seconds) | `0.5` | The first retry delay in seconds. It doubles with each attempt, with jitter so that a burst of failures does not retry in lockstep. It is used when the server doesn't say how long to wait, and it is the shortest rest after a 429. |
| `backoff_max` | Longest retry wait (seconds) | `30.0` | Ceiling on the doubling retry delay. |
| `resume` | Resume | `True` | Continue a partial .part file with a Range request. |
| `verify_size` | Check each file's size | `True` | Compare the finished file against file_size from the database, and treat a mismatch as corruption rather than success. |
| `verify_md5` | Check each file's md5 | `True` | Check each original fetched from the site against the md5 the site publishes for it, and treat a mismatch as corruption. Samples and files from a post's other sources have no published md5 and are not checked. |
| `check_free_space` | Check free disk space first | `True` | Refuse to start when the folder's disk cannot hold the files still to fetch. Only sizes the database knows are counted. |
| `max_speed` | Speed limit (bytes per second) |  | Bytes per second at most, across every transfer, so a save can share the connection. None for no limit. |
| `skip_existing` | Skip files already there | `True` | Leave a file already on disk alone. With verify_size on, 'already there' means the length matches the database, not merely that the name exists. A file of another length isn't replaced either, but is reported, unless an earlier run saved it there. When this is off, every file in the way is replaced. |
| `check_existing_md5` | Check files already there by md5 | `False` | Before leaving a file already on disk alone, check it against the md5 the site publishes for the post. A different file is never overwritten: the post is reported as failed, naming the file in its way. This is slower, since every file already there is read. A save from several sites turns it on, because two sites' files can meet under one name. |
| `try_alt_sources` | Try the post's source links | `True` | For posts the CDN no longer has, try the URLs in the source column. |
| `user_agent` | User agent | `boorulab/0.1.1` | Sent with every request. Some hosts require a descriptive one naming a contact, and refuse anonymous or unusual clients. |

## Tag files

Under `tag_files`: the Save dialog's tag file options.

| Option | Title | Default | What it does |
|---|---|---|---|
| `enabled` | Write tag files | `True` | Write a sidecar .txt of tags beside each post. In a profile, leaving 'tag_files' out of its stages does the same. |
| `tag_sep` | Between tags | `, ` | String placed between tags in the file. ', ' or ' ' are usual. |
| `categories` | Categories |  | Which tag categories to write, in the order they appear, by the site's names. None uses the site's own order (on e621: artist, copyright, character, species, general, meta, lore). |
| `reorder_tags` | Group tags by category | `True` | Group tags by category using the order above. |
| `prepend_tags` | Tags written first |  | Tags written before the post's own, e.g. a collection's name. Each may use post attributes, e.g. '{rating}' or 'year_{date:%Y}'. To write the artist as 'by name', use prefixes rather than a second artist tag here. |
| `append_tags` | Tags written last |  | Tags written after the post's own. Templates work too. |
| `remove_tags` | Tags left out | `frozenset()` | Tags dropped from every file, by name, where '*' matches any run of characters (e.g. '*_(artwork)'). These are names, not templates: to leave out every artist, leave the artist category out. |
| `remove_tags_file` | File of tags left out |  | A text file of more tags to drop, one per line ('#' starts a comment). It can be kept anywhere and is read each time the files are written, so editing it changes the next save. |
| `replace_tags` | Rename tags |  | Rename tags on the way out, as {tag: written_as}. |
| `replace_underscores` | Spaces for underscores | `True` | Write 'red car' rather than 'red_car'. |
| `prefixes` | Text before each category's tags |  | Text written before every tag of a category, by the site's category names, e.g. {'artist': 'by '} writes 'by painter a' in place of 'painter a'. |
| `remove_parentheses` | Remove parentheses | `False` | Delete the characters ( and ), so '3d_(artwork)' is written as '3d artwork'. To drop the whole '(artwork)' qualifier, use the drop_qualifier() op. |
| `include_rating_tag` | Add the rating as a tag | `False` | Prepend the post's rating as a tag, in the site's words: on e621 safe, questionable or explicit. |
| `topical_only` | Subject tags only | `False` | Leave out what describes the file rather than its subject: on e621 the meta and invalid categories (e.g. hi_res, 2024) and labels that name nobody (e.g. conditional_dnp, sound_warning). |
| `escape` | Escape prompt syntax | `none` | Put a backslash before the characters a prompt syntax reads as syntax, so '3d (artwork)' stays a tag. 'comfyui' escapes ( ), since ComfyUI's nodes parse tag files like prompts. 'a1111' also escapes [ ], and 'prompt_control' also \ : \| < > #. Tools that read tag files as plain text want 'none'. |
| `write_tag_counts` | Write tag counts | `True` | Write per-category tag frequency CSVs alongside. |
| `dedupe` | Write each tag once | `True` | Write a tag once per file even if two tags render the same. |
| `other_sites` | Also write each other site's tags | `False` | When a batch searches several sites, every other site holding the same picture also writes its tags beside the picture's own tag file, as '<name>.<database>.txt', through these same options (other_sites_name names it). Nothing more is downloaded. |
| `other_sites_name` | Other sites' tag file names | `{name}.{database}.txt` | With other_sites: what another site's tag file is called, its extension included, in the batch's folder. {name} is the picture's name without its extension, {database} the other database's name, {site} its site's own (e621). {name} and one of the others are needed. '{name}.{site}.caption' makes 3.danbooru.caption; '{database}/{name}.txt' keeps each site's in a folder of its own. |
| `steps` | Steps |  | More steps, after the switches above: any tag op by its name and settings, e.g. {'op': 'strip_parentheses'}. An extension's ops work too. Each runs in its tier, in this order, before escaping, and a 'join' step sets the separator. Steps that rename a tag or change its category come before the switches, so the switches apply to the result. |

## Images

Under `images`: resizing and converting.

| Option | Title | Default | What it does |
|---|---|---|---|
| `max_short_side` | Shorter side at most (pixels) |  | Downscale so the shorter side is at most this. None disables resizing. |
| `ext` | Format | `same` | Target format, or 'same' to keep each original's. |
| `quality` | Quality | `90` | For jpg and lossy webp. |
| `webp_lossless` | Lossless WebP | `False` | Encode webp losslessly, ignoring quality. |
| `webp_effort` | WebP effort | `4` | Webp encoder effort. Higher is smaller and slower. |
| `png_compression` | PNG compression | `6` | PNG deflate level. It is lossless at every setting, and only size and time change. |
| `keep_alpha` | Keep transparency | `True` | Preserve transparency. Without it, every transparent image is flattened onto black. |
| `keep_icc_profile` | Keep the colour profile | `True` | Carry the colour profile through, so colours do not shift. |
| `keep_animation` | Keep animation | `True` | Preserve every frame of animated gif/webp. |
| `jpeg_subsample` | JPEG chroma subsampling | `off` | 'off' is 4:4:4, which keeps chroma detail. |
| `on_no_work` | When a file needs no change | `passthrough` | What to do with a file that needs neither resizing nor conversion. 'passthrough' copies it byte for byte, and 'reencode' normalises everything to the target format at the cost of a generation of quality. |
| `linear_light` | Resize in linear light | `True` | Resample in linear light rather than on gamma-encoded values, so fine bright detail on dark does not darken when downscaled. It is slower, so turn it off only for speed. |
| `background` | Background | `(255, 255, 255)` | Colour transparency is flattened onto when the format has no alpha. |
| `delete_original` | Delete the original | `False` | Remove the source file once the output is written. |
| `output_dir` | Output folder |  | Where outputs go, mirroring the source layout. None means in place, which with the same format replaces the originals and so needs delete_original. |
| `sidecars` | Tag files beside resized images | `copy` | What happens to a post's .txt tag file when its image is written elsewhere: copied, moved, or left. Moved whenever the original is deleted, so none is orphaned. |
| `overwrite` | Overwrite | `False` | Redo outputs that already exist. Off, an output newer than its source is kept, so changing the policy needs this, or a fresh output_dir. |
| `fail_on_truncated` | Fail on a truncated image | `True` | Treat a truncated image as a failure. libvips otherwise decodes what is there and fills the rest with grey, which would enter a collection unseen. |
| `threads` | Threads |  | Files processed at once. None means four, and libvips also uses threads within each file. |
| `handlers` | Handlers |  | Other code that makes the output for some files (an extension's video resizer, another image library, the smallest of several formats). Each entry is a handler's name and settings, e.g. {'handler': 'ffmpeg_video', 'crf': 28}. A file goes to the first handler that takes its extension, and the rest are resized with libvips or copied, as before (boorulab.file_handlers). |

## Reports

Under `reports`: what a save writes about itself.

| Option | Title | Default | What it does |
|---|---|---|---|
| `folder` | Folder | `_reports` | Where reports go, relative to the output folder. Empty writes no reports, and post id files then go in each batch's own folder. |
| `summary` | Summary | `True` | run.json: the run's batches, what each step did, and how long it took. |
| `tables` | Tables | `parquet` | Each step's outcome per batch (every post fetched, already there or failed, and where it went), as parquet (small, for tools) or csv (opens in a spreadsheet). |
| `post_ids` | Post id files |  | Text files of post ids, per batch: selected, saved, already_there, failed. |
| `post_ids_as` | Write post ids as | `id` | Write ids, or md5s (the same image on every site). |
| `post_ids_in` | Post id files go | `reports` | Beside the batch's reports, or in the batch's own folder, beside its files. |

## The folder's record

Under `history`: what was saved into which folder, so a later save can leave it out.

| Option | Title | Default | What it does |
|---|---|---|---|
| `enabled` | Keep a record | `True` | Record what each run selected and what landed, so the posts a run did not get are always one call away: history.unobtained(). |
| `name` | Name |  | The ledger's name. None uses the profile's name. |
| `skip_obtained` | Skip obtained | `False` | Leave out posts an earlier run of this ledger already obtained. The downloader skips files it can see on disk anyway; this is for when it cannot: a resize that replaced the originals, or files moved elsewhere. |
