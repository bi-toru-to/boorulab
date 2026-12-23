# Load Videos (BooruLab)

The posts' videos and animations, as ComfyUI videos. Each one is a file, read only when a later node needs its frames.

## Inputs

- **posts**: from Posts or Posts from Site Search; `media:video,animation` in the search keeps to moving posts.
- **file**:
  - **sample**: the site's smaller copy where it has one (e621: a 480p mp4), else the original.
  - **original**: the full file.

  An animation (gif) always comes as its original: some sites' samples of one are still pictures.

## Outputs

- **videos**: one VIDEO per post. Use **Get Video Components** for its frames, audio and frame rate, or **Save Video** to keep it.
- **posts**: the posts loaded, in the same order as the videos. Feed these to Tags to Prompt.
- **count**: how many loaded.

## Caching, and what is left out

- Files are fetched once into BooruLab's cache, named by md5.
- Pictures and flash are left out, and a notice names them. Load Images takes the pictures.
- A long video has many frames: splitting it into images can take a lot of memory.
