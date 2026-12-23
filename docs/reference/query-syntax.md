---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Search syntax

What the search box reads, as Help > Search syntax shows it in the app. Tags are written as on the site: `forest river` needs both, `-night` leaves one out, `forest | river` takes either, and `*` matches any run of letters. Words with a colon are search terms; the second table lists every filter, as a query's file and the library name them.

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## Search terms

| Term | Also written | What it does |
|---|---|---|
| `rating:` |  | Keep these ratings, by the site's names or letters, e.g. rating:safe or rating:s,q. -rating:x drops one. |
| `score:` |  | Score range, e.g. score:>=50 or score:10..100. |
| `favcount:` | `fav_count:`, `favs:` | Favourites range, e.g. favcount:>=20. |
| `date:` |  | Upload date, e.g. date:2020, date:>=2021-06 or date:2019..2020. |
| `width:` |  | Width in pixels. |
| `height:` |  | Height in pixels. |
| `area:` |  | width * height in pixels. mpixels: takes millions. |
| `mpixels:` |  | Megapixels, e.g. mpixels:>=1. |
| `ratio:` |  | width / height, e.g. ratio:>=1 or ratio:16:9. |
| `filesize:` |  | File size, e.g. filesize:<=2mb. |
| `duration:` |  | Video length in seconds, e.g. duration:>=10. |
| `tagcount:` | `tag_count:` | Tags on the post. |
| `upratio:` |  | Share of up votes, 0 to 1, e.g. upratio:>=0.9. |
| `type:` | `filetype:` | File types, e.g. type:png,jpg. -type:swf drops one. |
| `media:` |  | Media kinds (image, animation, video, flash), e.g. media:image,video. |
| `pool:` |  | Posts in a pool, by id or name. As with tags, pool:a,b takes posts in either pool, pool:a pool:b posts in both, and -pool:a leaves a pool's posts out (e.g. pool:123 -pool:456). |
| `list:` |  | Posts in a post list: a file of ids or md5s, by name or path. As with tags, list:a,b takes posts in either list, list:a list:b posts in both, and -list:a leaves a list's posts out (e.g. list:keepers -list:rejects). |
| `id:` | `md5:` | Only these post ids or md5s, e.g. id:123,456. -id: leaves them out. |
| `status:` |  | -status:pending and -status:flagged drop posts awaiting moderation. |
| `parent:` |  | parent:any keeps child posts, and parent:none keeps the rest. |
| `source:` |  | source:any keeps posts that name where they came from. |
| `order:` | `sort:` | Sort: order:score, order:favcount or order:date, highest or newest first (add _asc to reverse); order:id, oldest first (order:id_desc to reverse); order:random. |
| `randseed:` | `seed:` | The seed of order:random, so it repeats. |
| `limit:` | `top_n:` | Keep only the first N posts after sorting. |

## Filters

| Filter | What it does |
|---|---|
| `min_score` | Minimum score. Skip posts scoring below this. Scores can be negative. |
| `max_score` | Maximum score. Skip posts scoring above this. With a minimum, this makes a band. |
| `pools` | Pools. Only posts in these pools, by name or id: a post in any of them. Names ignore case, and a space may stand for an underscore. |
| `in_pool` | In a pool matching. Posts in any pool matching this pool query, e.g. 'categories=series; min_post_count=10'. |
| `not_in_pools` | Leave out these pools. Posts in any of these pools, by name or id, are left out. |
| `ratings` | Ratings. Which content ratings to keep, by the site's names or codes: on e621 'safe', 'questionable' and 'explicit', or 's', 'q' and 'e'. |
| `exclude_extensions` | Excluded file types. Extensions to drop, e.g. {'swf'}. Anything not named is kept, including formats the export gains later. |
| `extensions` | File types. File extensions to keep, e.g. {'png', 'jpg'}. Validated against the extensions your export actually contains. |
| `media` | Media types. image, animation, video, flash, or other. |
| `exclude_pending` | Exclude pending. Drop posts still awaiting approval. |
| `exclude_flagged` | Exclude flagged. Drop posts flagged for moderation. |
| `min_fav_count` | Minimum favourites. Skip posts favourited by fewer people than this. |
| `max_fav_count` | Maximum favourites. Skip posts favourited more than this. |
| `min_up_ratio` | Minimum upvote ratio. up / (up + \|down\|). 0.9 keeps posts where 90% of votes were positive. Posts with no recorded votes have no ratio and are governed by on_missing. |
| `has_parent` | Has a parent post. True keeps only child posts, and False keeps only posts with no parent. |
| `has_source` | Has a source. True keeps only posts that record an origin URL, and False keeps only those that do not. |
| `max_up_ratio` | Maximum upvote ratio. up / (up + \|down\|). 0.7 keeps only posts a third of voters disliked. |
| `min_file_size` | Minimum file size. Skip files smaller than this, as the site reports their size. |
| `max_file_size` | Maximum file size. Skip files larger than this, as the site reports their size. |
| `min_duration` | Minimum duration. Skip clips shorter than this. Only applies to video posts. |
| `max_duration` | Maximum duration. Skip clips longer than this. Only applies to video posts. |
| `min_date` | Earliest date. YYYY, YYYY-MM or YYYY-MM-DD. |
| `max_date` | Latest date. YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period. |
| `allow_estimated_dates` | Allow estimated dates. Posts with a blank date get one interpolated from neighbouring ids. Set False to exclude them. |
| `min_area` | Minimum area. width * height. 921600 is 1280x720, and 1000000 is roughly 1 megapixel. |
| `max_area` | Maximum area. width * height at most this. 2073600 is 1920x1080. |
| `min_aspect_ratio` | Minimum aspect ratio. width / height. 1.0 keeps landscape and square only. |
| `max_aspect_ratio` | Maximum aspect ratio. width / height at most this. 1.0 keeps portrait and square only. |
| `min_width` | Minimum width. Skip anything narrower than this, whatever its height. |
| `max_width` | Maximum width. Skip anything wider than this, whatever its height. |
| `min_height` | Minimum height. Skip anything shorter than this, whatever its width. |
| `max_height` | Maximum height. Skip anything taller than this, whatever its width. |
| `only_ids` | Only these posts. Post ids or md5 hashes to restrict the result to. |
| `skip_ids` | Skip these posts. Post ids or md5 hashes to exclude, e.g. things already downloaded. |
| `in_lists` | Only posts in these lists. Post lists by name (files of ids or md5s kept in the config folder's lists) or a text file's path. A post in any of them is kept. Edit the file, and the next search follows. |
| `not_in_lists` | Leave out posts in these lists. Post lists by name, or a text file's path. Posts in any of them are left out, as with a list of posts already saved or rejected. |
| `min_tags` | Minimum tag count. Skip thinly-tagged posts. The export averages about 40 tags per post. |
| `max_tags` | Maximum tag count. Skip tag-spammed posts, where the tag list has stopped being descriptive. |
| `require` | Required tags. Comma-separated tags are ANDed, '\|' separates alternatives, '*' is a wildcard. Example: 'cat, solo \| dog, solo'. |
| `exclude` | Excluded tags. Same syntax as required tags. A post matching any group is dropped, unless that would empty a required branch. Then the requirement wins for that branch, and a warning is raised. |
