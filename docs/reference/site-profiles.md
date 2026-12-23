---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Site profiles

A site profile is a JSON file in the config folder's `sites` folder that tells BooruLab about a booru: its address, ratings, tag categories, the columns of its exports and its API. It is data, not code. `boorulab sites` lists the ones known; `boorulab site NAME` shows one; `boorulab schema --of site` prints every field. [Add a site](../sites/add-a-site.md) shows how to write one. The fields at the top level:

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

| Field | Default | What it is |
|---|---|---|
| `name` |  | Short identifier, recorded in the database it builds. |
| `title` |  |  |
| `description` |  |  |
| `exports` |  | How the site's bulk exports are written; None for a site that publishes none, which is reached through its API instead. |
| `api` |  | How the site's API is asked and read, if it has one. |
| `export_list` |  | Where the site lists its export files, for 'boorulab db download'; None for a site whose exports are downloaded by hand, or that has none. |
| `ratings` |  | (code, name) pairs, in the order a UI lists them. |
| `rating_levels` |  | What each rating means on the scale general, sensitive, questionable, explicit, by the rating's name, where the name alone does not say: e621's {'safe': 'general'}. How a query moves between sites (boorulab.catalog). |
| `search_aliases` |  | Search aliases this site's searches read: a word, or a metatag value such as rating:general, and the search text it stands for. They add to the aliases its ratings give (rating_aliases), replace one of them, or drop one (null). The app's settings switch each off, and the user's own aliases win. |
| `rating_aliases` | `True` | Give aliases from the ratings' meanings (rating_levels): the shared scale's words, and other sites' names for a rating, stand for this site's rating that means the same, e.g. rating:general for a site whose general is called safe. |
| `tag_categories` |  | (code, name) pairs, as the tags export numbers them. |
| `tag_attributes` |  |  |
| `tag_order` |  | Categories a default tag file writes, in order. Empty: all of them. |
| `non_topical` |  | Categories that describe the file rather than its subject; left out of a pool's top tags. |
| `media_by_ext` |  | file_ext -> media type; anything unlisted is 'other'. |
| `ids_follow_time` | `True` | Ids increase with upload time, so a blank date can be estimated from the posts either side. |
| `md5_pattern` | `^[0-9a-f]{32}$` | What an md5 looks like; rows that do not match mean a row boundary went wrong. None turns the check off. |
| `alias_statuses` |  | The tag-alias statuses under which an alias applies; pending, deleted and retired ones do not. |
| `cdn` |  |  |
| `post_page` |  | A post's page on the site, as a template over its columns: e621's is 'https://e621.net/posts/{id}'. Galleries link each post to it. |
