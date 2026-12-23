# Save a Collection (BooruLab)

Saves one of BooruLab's collections into a folder of ComfyUI's input: each batch's posts, with their tag files and resizing as the collection says.

## Inputs

- **collection**: `database/collection`, as made in the app's Collections screen.
- **folder**: the folder in ComfyUI's input to save into. Each batch gets a folder of its own inside it (`boorulab/forest`), and that is the one to choose in Load Image-Text. Give a name such as `boorulab` or `sets/forest`. A full path, or one that leads out of the input folder, is refused, because Load Image-Text and ComfyUI's other loaders read only from its input. To save somewhere else, run the collection in the BooruLab app, or start ComfyUI with `--input-directory` set to the folder you want its input to be.

## Outputs

- **folder**: the folder's name. Choose it in **Load Image-Text (from Folder)**, which reads each picture with its tag file.
- **summary**: per batch, the posts fetched, those already there, and any that could not be. It is also shown on the node.

## Repeats, and running it again

- A batch with repeats is saved as a `10_name` folder. Load Image-Text (from Folder) repeats its pictures that many times.
- The node runs each time it is queued. Files already there are skipped, so running it again only fetches what is new: it keeps the folder up to date.
- BooruLab keeps a record of what was saved, and the app's History screen shows it.
