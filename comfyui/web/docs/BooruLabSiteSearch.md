# Posts from Site Search (BooruLab)

Posts straight from a site's own search, through its API. No database is needed.

## Inputs

- **site**: Danbooru, Safebooru, e621, Gelbooru, or another site with an API. A site that needs an account (Gelbooru) is listed once its API key is set in the app's Sources screen.
- **search**: booru search text. What the site cannot be asked (more tags than it allows, filters it lacks) is checked here, page by page.
- **count**: how many posts to pass on.
- **order**: newest or oldest first. Oldest first reaches a site's earliest posts, as far back as 2005.

## Outputs

- **posts**: for Load Images, Tags to Prompt.
- **count**: how many came.

## Tips

Each run asks the site again, at its pace. To search the same posts often, keep them as a database: in the app, search the site live, then **Keep these…**.
