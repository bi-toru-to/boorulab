---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# What BooruLab doesn't do

If a feature isn't in the catalogue, look here before you conclude it's missing. Each item
says what you can do instead, where there is something. The reasons are in
[Design decisions](../decisions.md).

## Upload, edit or vote on a site {#no-upload}

BooruLab only reads from sites. It never uploads posts, edits tags, votes or favourites
anything. Use the site itself for those.

## Run in the cloud, or for several people at once {#no-cloud}

BooruLab runs on your own computer, for one person. The app opens in your browser but
answers only your own computer, and nothing is hosted for others.

## Find similar pictures across a whole catalogue {#no-catalogue-similar}

BooruLab can't take a picture and find look-alikes among a site's millions of posts. The
similar_images extension finds look-alikes among pictures you have already saved.

## Get past a site's rules {#no-site-limits}

BooruLab keeps to each site's rate limits and fetches only what your account may see. It
doesn't get around a login, a limit or a ban.

## An app for a phone {#no-phone}

BooruLab runs on Windows, macOS and Linux. On a phone, open the site itself.
