---
type: how-to
version: 0.1.0
owner: bi-toru-to
---

# Search several sites at once

Search two or more sites' databases together, see the results in one grid with each
picture shown once, and save them into one folder. It takes about a minute once the databases are built.

**You need** a database for each site, built or fetched in **Sources**. A site searched
live, through its API, can't be combined with others. Keep what it finds as a database
first, with **Keep these…**.

1. In the Workbench, choose the first site in the database picker on the toolbar.

    The search box and the filters work as usual. Your search is written for this site.

2. Click **+ Sites** beside the picker.

    A box opens with the site's name, then "and:" and a checkbox for each of your other
    databases. If there's no **+ Sites** button, you have only one database, or the picker
    shows a live search.

3. Tick the sites to search too.

    The button now names them, such as **+ danbooru**. Each tile carries a badge for every
    site that has the picture, and the count shows how many databases were searched.

4. When more than one site has a picture, the picture takes its tags and details from
   one site's post. Under **When several have a picture, take the post**, choose which:

    - **The first site in your order**: the order below decides.
    - **The post with the most tags**: the best-tagged post, whose tag file says the most.
    - **The highest-scored post** or **The most favourited post**: each site counts scores
      and favourites from its own users, so a site with more users gives higher numbers.

    An extension can add more choices here.

5. Put the sites in order with ↑ and ↓ beside a site. With the first choice above, the
   order decides. With any other, it settles a tie.

    The site in the picker always comes first. To put another site first, choose it in the
    picker. The grid, the save and a collection all follow your choice.

6. Under **Show images**, choose how to combine them:

    - **On any of them**: every picture any of the sites has, once each.
    - **On every one**: only pictures every chosen site has.
    - **Only on the first**: pictures the first site has and none of the others.
    - **On at least 2 of them**: pictures that many of the sites have, or more. Set the
      number in the box beside it.

    An extension can add more choices here.

    The Funnel lists each site's count, and how many distinct pictures that makes. **Stats**
    above the results counts the same pictures, each once, and says how many come from each
    site.

7. Optional: if the search balances or cuts its results, such as `limit_per:group=artist;n=3`
   or a best 100, **Shape them together** is ticked, so every site's pictures count as one
   set.

    Shaped together, the step keeps three per artist, whichever sites they come from. Artists and other tags
    are matched by name, and ratings by meaning. Untick it to shape each site on its
    own: three per artist from each site, up to nine in all.

    A picture credited to several artists counts for one of them: the one with the
    fewest pictures in the results. So an artist can show more than three times, on
    pictures shared with another artist. To count every artist a picture names, add
    `assign=all` to the step, such as `limit_per:group=artist;n=3;assign=all`. Then each
    artist keeps their own best three, shared pictures included, and some show more. A
    shared picture then takes a place in each of its artists' three, so the results can
    hold fewer pictures than without it.

    Up to a best 100,000, shaping together costs no more than an ordinary search. A
    larger number reads every site's whole results first. With two databases of six
    million posts each, a best 100,001 took about 9 seconds and 3.6 GB of memory
    ([measured](../measured.md#a-best-n-over-two-sites)). If your computer has less to
    spare, lower the number, add a filter, or untick **Shape them together**.

BooruLab asks the other sites your search in their own words. Ratings match by meaning, so
e621's safe is general elsewhere, and each site's tag aliases apply. Pools and post ids
belong to one site, so they only count on the first.

To stop searching several sites, open **+ Sites** again and untick them.

## Save what the grid shows

1. Click **Save…** (Ctrl+S, or ⌘S on a Mac).

    The plan says how many posts each site gives, such as "100 from danbooru, 132 from
    gelbooru", and the first posts as they would be saved.

2. Choose the folder, the layout and the file names, as for one site. To keep each site's
   files apart, use `{site}` in the layout, such as `{site}/{id}`.

    Where two sites' posts would get the same name, each gets its database's name added,
    such as `3_e621.png` and `3_danbooru.png`. To add something else, change **When two
    sites' names meet, add**. For example, `-from-{site}` gives `3-from-e621.png`. If a
    file is already in the folder under that name, BooruLab checks it before keeping it,
    and never replaces it with another picture.

3. Optional: to have every site's tags for a picture, turn on **A tag file beside each
   file**, then **Also write each other site's tags**.

    Beside `5.png` and its own `5.txt`, each other site that has the picture writes
    `5.<database>.txt` in its own words. Nothing more is downloaded. **Other sites' tag
    file names** changes the name, such as `{name}.{site}.caption`, or
    `{database}/{name}.txt` for a folder per site.

    Sites name their tag categories differently. Under **Differently for one site**, give
    a site its own categories, its own tags to leave out, or no tag files.

4. Click the dialog's save button, which says how many posts, such as **Save 232 posts**.

    Each picture is saved once, from the first site in your order that has it. Saving
    again fetches only what's new, even after you reorder the sites. **Add to
    collection…** keeps the same search, with its sites and their order, to update later.
