---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Reading a database with other tools

This page is a reference for reading a BooruLab database without BooruLab: with polars,
pandas, DuckDB or a spreadsheet's import. It lists the database's files and their columns.

A database is the folder of Parquet files in a workspace's `db/`. The columns are the same
for every site, so a query written for one site's database works on another's.
`boorulab/schema.py` says what each column holds.

## Files and columns

| File | One row per | Columns |
|---|---|---|
| `posts/part_*.parquet` | post | `id`, `created_at`, `md5`, `source`, `rating`, `image_width`, `image_height`, `tags`, `fav_count`, `file_ext`, `file_size`, `file_path`, `score`, `up_score`, `down_score`, `duration`, `parent_id`, `is_pending`, `is_flagged`, `media_type`, `created_at_estimated` |
| `tags.parquet` | tag | `local_id`, `site_id`, `name`, `category`, `post_count` |
| `tag_aliases.parquet` | alias | `site_id`, `antecedent`, `consequent`, `status` |
| `pools.parquet` | pool | `id`, `name`, `created_at`, `updated_at`, `creator_id`, `description`, `is_active`, `category`, `post_ids`, `post_count` |
| `pool_members.parquet` | post in a pool | `post_id`, `pool_id`, `position` |
| `pool_stats.parquet` | pool | `pool_id`, `present_count`, `median_score`, … |

- A post's `tags` are `local_id`s of `tags.parquet`.
- A tag's `category` is the number the site gives its tag category: on e621, 0 is general,
  1 artist, 4 character. Each site's page lists its numbers, such as
  [e621's](e621.md#categories), and so does `boorulab site` with the site's name.
- A post's `rating` is the site's own code: `s` is safe on e621 but sensitive on Danbooru.
  Each site's page lists its ratings.
- A column the site doesn't give is blank. For example, Safebooru's posts have no
  `created_at` or `score`. `boorulab site` with the workspace's folder as `--root` lists the columns its
  database holds no values for.

## An example query

This DuckDB query, run in the workspace folder, lists the ten most common tags on posts
scored 100 or more:

```python
import duckdb

duckdb.sql("""
    SELECT t.name, count(*) AS posts
    FROM 'db/posts/*.parquet' p, unnest(p.tags) AS u(tag)
    JOIN 'db/tags.parquet' t ON t.local_id = u.tag
    WHERE p.score >= 100
    GROUP BY t.name ORDER BY posts DESC LIMIT 10
""").show()
```

## Sharing a selection

`boorulab db export` writes a selection in the same layout, with its tag names written out,
to share or to build another database from.
[Build a database](build-a-database.md#from-a-boorulab-export) says how.
