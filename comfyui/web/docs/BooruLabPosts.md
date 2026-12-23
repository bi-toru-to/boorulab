# Posts (BooruLab)

The posts a search selects in one of BooruLab's databases, in the search's order.

## Inputs

- **database**: one of BooruLab's databases. The app's Sources screen adds more.
- **search**: booru search text, as typed in the app: `forest -night ~lake ~river score:>=50 rating:general order:score`. Tags are suggested as you type. Each site reads its search aliases first (among them, another site's word for a rating) and then yours, from the app's Settings > Search aliases. A term that cannot be read stops the node with its message; it is never left out, which would widen the search.
- **count**: how many posts to pass on.
- **skip**: posts to skip first, to take the next page.
- **follow_app**: use whatever the BooruLab app searches now, instead of the database and search here. The node runs again each time that search changes.

## Outputs

- **posts**: for Load Images, Tags to Prompt.
- **matching**: how many posts the search selects in all.

## Tips

- In the BooruLab sidebar, **Use in workflow** puts the app's search into the selected Posts node, or a new one.
- Dragging a post from the sidebar onto the canvas makes a Posts node selecting it, wired into Load Images.
