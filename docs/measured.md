---
type: explanation
version: 0.1.0
owner: bi-toru-to
---

# Measured speed, memory and disk

This page holds the figures the other pages quote, with how each was measured. Those pages
link here rather than repeating the conditions.

## How they were measured

| | |
|---|---|
| **Data** | e621's database exports of 2026-12-19: 6,109,433 posts (the README rounds this to 6 million) |
| **Machine** | A Windows 11 laptop with 15.4 GB of memory |
| **Version** | BooruLab 0.1.0 before its release, with polars 2.1.0, the version it requires, except where another is named |
| **Method** | Each figure in a fresh process, on a database whose files had been read before. A query's first answer and a repeat are timed apart. A "page" is the app's grid of 60 posts. Memory is the most the process held at once (its peak working set), except where the text says otherwise |
| **Units** | Memory as Windows counts it: 1 GB is 1,024 MB. Disk as BooruLab shows it: 1 GB is 1,000 MB |

## Speed and memory

| | 1 thread | 4 threads (the app's default) |
|---|---|---|
| Build the database from the exports, memory held to 1 GB | 434 s (about 7 minutes), peak 1.97 GB | 291–301 s (about 5 minutes), peak 2.40–2.46 GB |
| Open the database | 0.44 s | 0.30 s |
| Count `score:>=100` (1,759,808 posts) | 0.027 s | 0.021 s |
| Count `cat` (411,803 posts) | 5.8 s | 2.0 s |
| Count `cat -dog rating:s` (91,329 posts) | 7.1 s | 2.5 s |
| The same count asked again | under 0.005 s | under 0.005 s |
| First page of `score:>=100`, `cat` and `cat -dog rating:s` | 6.0, 11.5 and 12.9 s | 1.9, 3.8 and 4.1 s |
| Peak memory over those queries, one after the other in one process | 0.38 GB | 0.62 GB |
| The tag vocabulary held in memory once the database is open | 0.1 GB | 0.1 GB |

A count on score or rating alone is answered from the database files' statistics, without
reading the posts. That is why it takes milliseconds. A tag reads the tags of every post it
can't rule out, so it takes seconds and grows with the number of posts. More threads answer
sooner, at more memory: at 16 threads, the first count of `cat` in a process took 1.1 s and
1.2 GB above the open database, against 1.9 s and 0.4 GB at 4. "Memory held to 1 GB" is
what the build lets its reading of the posts use; the process as a whole peaks above it.

The queries ran with the allocator setting the app uses, which the next section explains. The
build and that count at 16 and 4 threads ran without it, as commands do. Without it, the
tag vocabulary holds 0.2–0.3 GB.

With polars 1.44.1, measured the same way on the same day, the queries took the same
within about a tenth, and the 1-thread build 418 s at a peak of 1.60 GB.

### The build on a Mac

Measured on an Apple M3 with 16 GB of memory and macOS 15.6, from e621's exports of
2026-12-27 (6,128,373 posts), in one run each. The memory is the most the process's
footprint came to, as Activity Monitor counts it: what macOS has compressed is in it.

| Threads | `--memory` | Time | Peak memory |
|---|---|---|---|
| 8 (all this Mac has) | `3GB` | 170 s | 2.6 GB |
| 1 | `3GB` | 293 s | 1.9 GB |
| 4 | `1GB` | 230 s | 2.2 GB |

BooruLab 0.1.0 took 172 s and 8.2 GB for the first of these. It measured each batch of
posts after the batch was freed, so its batches grew to 2,000,000 posts whatever
`--memory` said. They now settle at 506,250 there.

Reading the posts stays close to `--memory`, and the steps after it can go further past a
small one. With `1GB`, reading them took 1.1 GB and writing them in order 1.6 GB. Building
the pools afterwards doesn't follow `--memory`, and took the 2.2 GB.

### The app over many searches

The app's own calls for ten searches, replayed in one process set up as `boorulab app`
sets itself up (4 threads). Two databases were searched at once: e621's and a second
database of 2,000 posts. The ten ran from `scenery` to `outside` and `solo`. Each had its
first page, tags and Stats, and started as soon as the last had answered.

| When polars' allocator gives back the memory a search freed | Peak memory | The ten searches | Held 25 s afterwards |
|---|---|---|---|
| At once (`MIMALLOC_PURGE_DELAY=0`, which the app sets) | 1.17 GB | 174–177 s | 0.30–0.35 GB |
| When the thread that freed it next asks for memory (its default) | 2.03 GB | 166 s | 0.90 GB |

polars' allocator on Windows and macOS, mimalloc, keeps what a thread freed until that
thread asks for memory again. polars' idle workers seldom do, so each search added to
what the last ones had left. On Linux polars uses another allocator, which this setting
doesn't change. The same replay under Ubuntu (WSL 2, on the same machine) peaked at
1.20–1.21 GB in 163–165 s, and held 0.26 GB afterwards.

More threads answer sooner and hold more: at 16 threads, with the app's setting, the replay
took 115 s and peaked at 1.86 GB.

In the app itself, typed in a browser, the ten peaked at 1.26–1.28 GB in 193–197 s with the
setting, and at 2.09 GB in 183 s without it.

The setting costs some time. Replayed in one process on e621 alone, a count and a first page
took 5.8–6.0 s with it and 5.4–5.5 s without (two runs each, every one the median of twenty
searches, which is the middle time when the twenty are put in order).

### Balancing a selection

Measured at 4 threads, with the app's allocator setting. Each figure is what the app asks
for one search in a fresh process: its count, its first page, the Inspector's tags and
Stats. Each search ended with `limit_per:group=artist;n=3`, three posts an artist.

| The search before the step | Posts it selects | Peak memory |
|---|---|---|
| `forest` | 76,437 | 0.71 GB |
| `tree` | 199,270 | 0.72 GB |
| `solo` | 3,124,313 | 1.18–1.20 GB |
| Nothing: every post | 6,109,433 | 1.69–1.80 GB |

The step reads the artist of every post the rest of the search selects before it keeps
any. So its memory grows with them: here about 0.2 GB for each million posts, on top of
the 0.7 GB a small search takes. A tag, a rating or a score before the step lowers it.
With polars 1.44.1 `solo` peaked at 2.92 GB, and every post passed 4.4 GB and was stopped.

### A best N over two sites

Measured at 4 threads with the app's allocator setting, on two full-size databases. One
is e621's (6,109,433 posts). The other is a second site made from it, with the md5s
changed for all but about 1 in 20 of its pictures (305,367 keep theirs), so those are on
both. The search was
`order:score limit:100001`, shaped together, as **+ Sites** does by default. Up to a best
100,000 the first N are found without reading either site's whole selection; past that,
both are read.

| How it was asked | Time | Peak memory |
|---|---|---|
| In the app, typed in the browser, each run in a fresh app (two runs) | 8.7–8.8 s from Enter to the grid's first page | 3.54–3.56 GB |
| The page's calls replayed in one process (two runs) | count 0.6–0.7 s; first page 8.4–8.9 s; the Inspector's tags and related 1.8–2.0 s each | 3.42–3.43 GB |

### Saving from several sites

Measured at 4 threads with polars' allocator at its default, with `score:>=160` (1,095,325
posts), in three runs each. The same database was opened twice under two names, so every
picture is on both "sites". The figures cover choosing the posts and planning their file
names; nothing was downloaded. Each run first counted the search and showed its first page,
as browsing does before a save. The memory is what the save added to what the process held
after that browsing.

| Saving `score:>=160` | Time | Peak memory added |
|---|---|---|
| From one site | 2.3 s | 758–821 MB |
| From two sites | 2.8 s | 847–995 MB |

The difference, about 100 MB, is matching every picture across the two sites by its md5.

Choosing whose post a shared picture comes with, measured the same way. Every picture was
on both sites, so every one was compared:

| Take the post | Time | Peak memory added |
|---|---|---|
| From the first site in the order | 2.8 s | 865–969 MB |
| With the highest score | 2.9–3.0 s | 784–824 MB |
| With the most tags | 5.9–6.0 s | 832–935 MB |

The peaks overlap from run to run. The most tags takes longer because it reads every
post's tags to count them.

Which pictures are kept, measured the same way, every picture on both sites:

| Keep the pictures | Time | Peak memory added |
|---|---|---|
| On any of them | 2.8 s | 813–980 MB |
| On every one | 3.7–3.8 s | 972–979 MB |
| On at least 2 of them | 3.7–3.8 s | 825–1,036 MB |
| On every one, in the grid's order | 4.0 s | 970–1,178 MB |

Any choice but "on any of them" needs every site's whole selection before the grid can
show a page. With "on every one" the grid's first page took 3.8 s, against 3.6–3.7 s with
"on any of them". Later pages are cut from the same match, and took 0.01 s.

Shaping each site on its own, or both together, measured the same way:

| Shaping step | Each site on its own | Together |
|---|---|---|
| At most 1,000 a year | 1.9 s, 764–975 MB | 2.2–2.3 s, 905–1,134 MB |
| At most 3 per artist | 5.8–5.9 s, 1,037–1,219 MB | 4.0–4.1 s, 998–1,137 MB |

Together reads only the tags its steps group by, such as a post's artists. So a cap per
artist takes less time than shaping each site, which reads every post's tags.

| Starting up | Time |
|---|---|
| `import boorulab` (the library alone) | 0.11 s, of which Python itself takes 0.07 s (1.04 s before the library loaded its parts on first use) |
| `boorulab --help` and other light commands | 1.0–1.1 s |

## Disk

| What | Size |
|---|---|
| e621's exports, as downloaded (the seven files BooruLab reads) | 2.10 GB; the posts file alone is 2.03 GB |
| The posts export decompressed during a build (deleted when the build ends) | 6.46 GB |
| The built database (`db/`) | 0.98 GB; the posts table is 0.93 GB |

So building e621 fills about 10 GB at its peak, and about 3 GB afterwards with the
exports kept. BooruLab asks for a little more than the peak before it starts, so that a
build does not stop halfway on a full disk: the export files it is about to download, and
four and a half times the size of the posts export for the build. For e621 that comes to
about 11 GB, and a command that finds less stops with the two figures before it downloads
or builds anything.

In short, as the other pages give it:

<!-- --8<-- [start:build-cost] -->
On e621's whole export, 6 million posts, the build takes about 5 minutes with 4
threads and uses at most about 2.5 GB of memory. BooruLab asks for about 11 GB of free disk
before it starts, the exports included, and the build leaves about 3 GB with the exports kept
([measured](https://bi-toru-to.github.io/boorulab/measured/)).
<!-- --8<-- [end:build-cost] -->
