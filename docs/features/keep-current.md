---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Keep it current

Collections that bring their folders up to date.

## Keep a collection, and bring its folders up to date {#collections}

A collection keeps one or more searches, each with its folder and how it's saved, so you
can run them again later and fetch only what's new. Use **Add to collection…** beside Save,
then run it from the Collections screen, where right-clicking a batch changes its name,
search or folder. It saves into `downloads/<its name>` in the database's folder unless you
give it another. On
the command line a collection is a profile: `boorulab profile init` writes one, and
`boorulab run` runs it.

Use it from: App · Command line · Library

## See what each folder was meant to get {#history}

The History screen lists each saved folder with how many posts each save wanted, how many
landed, and which never did, such as `forest` with 200 wanted and 198 landed. Right-click a row and choose
**Forget this folder's record…**, and its posts count as never saved.

Use it from: App

## Follow a save while it runs {#jobs}

The Jobs panel shows each save, fetch and build as it runs, with its progress. **Stop**
stops one, **Run again** runs it again, and **Open the folder** opens where it saved.

Use it from: App
