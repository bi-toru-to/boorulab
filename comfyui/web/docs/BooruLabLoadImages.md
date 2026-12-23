# Load Images (BooruLab)

The posts' pictures, as lists of images and masks. Pictures differ in size, so a node after this one runs once per picture.

## Inputs

- **posts**: from Posts or Posts from Site Search.
- **file**:
  - **sample**: the site's resized copy, about 850 px. A picture too small to have one gives its original.
  - **original**: the full file.
  - **thumbnail**: the small preview.

## Outputs

- **images**: one IMAGE per picture.
- **masks**: one MASK per picture, where 1 is transparent; all 0 for a picture with no transparency.
- **posts**: the posts loaded, in the same order as the images. Feed these to Tags to Prompt so each prompt matches its picture.
- **count**: how many loaded.

## Caching, and what is left out

- Files are fetched once into BooruLab's cache, named by md5, and kept for any later search.
- Videos and flash are left out, and a notice names them: Load Videos takes videos. An animation gives its first frame.
- Cancelling the queue cancels the fetch.
