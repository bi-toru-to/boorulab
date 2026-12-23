---
type: tutorial
version: 0.1.0
owner: bi-toru-to
---

# Your first script

Write a script that opens a database, counts what a search matches, shows what each filter
removed, and saves the best posts with a tag file beside each. It takes about ten minutes.

**You need** the database from the [Quick start](../get-started/quick-start.md), in a folder
named `my_workspace`, and BooruLab installed for your script:
[Install it for a script](index.md#install). The numbers below are that database's. With
your own database, yours will differ.

1. Make a file named `forest.py` beside the `my_workspace` folder, and open the database.

    ```python
    from boorulab import Query, Workspace

    ws = Workspace("my_workspace").load_db()
    print(ws.total_posts())  # 12
    ```

    Run it with `python forest.py`. It prints how many posts the database holds.

2. Say what you want as a `Query`, and count the posts that match.

    ```python
    query = Query(require="forest, river", exclude="night", min_score=50)
    print(ws.count(query))  # 5
    ```

    Counting reads only the columns the filters need, so it is quick even on 6 million
    posts.

3. See what each filter removed.

    ```python
    for step in ws.explain(query):
        print(step["description"], step["rows"], step["removed"])
    ```

    Each line names a filter, how many posts are left after it, and how many it removed.
    A filter that removes nearly everything is the one to loosen.

4. Read the matching posts, best first.

    ```python
    posts = ws.collect(query.sort("score_desc", top_n=200))
    print(posts.df["id"].to_list())  # [9, 1, 3, 10, 4]
    ```

    `posts` is a `PostSet`. Its `df` is a polars table with a row for each post, so any
    polars expression works on it.

5. See where the files would go, before fetching anything.

    ```python
    plan = ws.plan_download(posts, "saved/forest")
    print(plan["path"][0])  # saved/forest/9.png
    ```

    The plan has a row for each post: its address on the site and the path it would be
    saved at.

6. Save the files, and write a tag file beside each one. This step reaches the site.

    ```python
    report = ws.download(posts, "saved/forest")
    print(report.describe())
    ws.write_tag_files(posts, report=report)
    ```

    The report says how many files were saved, skipped or failed. Running the script again
    fetches only what is missing. Each tag file is a `.txt` with the post's tags, named
    after the file it sits beside.

You now have a script that searches and saves. Change the query and run it again.

**Next:** [Build a query](queries.md) covers the other filters, and [Save files](saving.md)
covers file names and what a tag file holds.
