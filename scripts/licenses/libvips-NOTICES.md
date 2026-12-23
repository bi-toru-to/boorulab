# libvips in the Windows portable zip

The zip's image support is `pyvips-binary` 8.18.7: one file,
`python/Lib/site-packages/libvips-42-*.dll`, holding libvips 8.18.7 and the libraries it
is built with. libvips is free software under the GNU Lesser General Public License,
version 3 or later; `LGPL-3.0.txt` beside this file is that licence, and `GPL-3.0.txt`
the GNU General Public License it builds on. The libraries under the LGPL are used under
its version 3, through the "any later version" clause of the version their authors
chose.

The library is a separate file, loaded when BooruLab starts. You may replace it with
your own build of libvips, or of any library in it, and BooruLab will use that one.

## Where the source is

| What | Where |
|---|---|
| libvips 8.18.7 | https://github.com/libvips/libvips/releases/tag/v8.18.7 |
| The Windows build of it and every library below | https://github.com/libvips/build-win64-mxe/tree/v8.18.7 (its "web" set) |
| How that build becomes the wheel's library | https://github.com/kleisauke/libvips-packaging/tree/v8.18.7 |
| The wheel, `pyvips-binary` 8.18.7 | https://github.com/kleisauke/pyvips-binary |

## What the library holds

From build-win64-mxe's list for v8.18.7 (its README, "libvips-web dependencies") and
libvips-packaging's THIRD-PARTY-NOTICES.md at the same tag. Each library's own licence
and copyright notices are in its source, at the addresses above.

| Library | Version | Used under the terms of |
|---|---|---|
| aom | 3.15.1 | BSD 2-Clause + Alliance for Open Media Patent License 1.0 |
| cairo | 1.18.6 | Mozilla Public License 1.1 |
| cgif | 0.5.4 | MIT |
| expat | 2.8.5 | MIT |
| fontconfig | 2.18.3 | fontconfig licence (BSD-like) |
| freetype | 2.14.3 | FreeType licence (BSD-like) |
| fribidi | 1.0.17 | LGPLv3 |
| glib | 2.90.0 | LGPLv3 |
| harfbuzz | 14.5.0 | MIT |
| highway | 1.4.0 | BSD 3-Clause |
| lcms | 2.19.1 | MIT |
| libarchive | 3.8.9 | BSD 2-Clause |
| libexif | 0.6.26 | LGPLv3 |
| libffi | 3.8.0 | MIT |
| libheif | 1.23.5 | LGPLv3 |
| libimagequant | 2.4.1 (a BSD-licensed fork) | BSD 2-Clause |
| libnsgif | -- | MIT |
| libpng | 1.6.58 | libpng licence version 2 |
| librsvg | 2.63.2 | LGPLv3 |
| libtiff | 4.7.2 | libtiff licence (BSD-like) |
| libultrahdr | 2.0.2 | MIT |
| libvips | 8.18.7 | LGPLv3 |
| libwebp | 1.6.0 | New BSD |
| libxml2 | 2.15.4 | MIT |
| mozjpeg | 0826579 | zlib, IJG, BSD 3-Clause |
| pango | 1.58.2 | LGPLv3 |
| pixman | 0.46.4 | MIT |
| proxy-libintl | 0.5 | LGPLv3 |
| zlib-ng | 2.3.3 | zlib |

When `scripts/portable.lock` moves to another `pyvips-binary`, this file is brought to
that version's lists; `tests/test_portable_licences.py` fails until it is.
