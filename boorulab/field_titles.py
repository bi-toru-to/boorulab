"""Written titles for the settings in BooruLab's option forms.

Without a title, pydantic makes one from the field's name ("Verify Md5", "Tag Sep"),
and the app shows it as the setting's label. These are the labels written for a
reader instead, by field name; a model whose field means something else under the
same name gives its own ``Field(title=...)``. A field missing here falls back to its
name in sentence case, and ``tests/test_field_titles.py`` fails until it is written.
"""

from __future__ import annotations

from typing import Any

__all__ = ["FIELD_TITLES", "written_title"]

FIELD_TITLES: dict[str, str] = {
    # Downloading
    "adaptive_concurrency": "Slow down when the site is busy",
    "backoff_base": "First retry wait (seconds)",
    "backoff_max": "Longest retry wait (seconds)",
    "base_url": "File host address",
    "cdn": "File host",
    "check_free_space": "Check free disk space first",
    "concurrency": "Concurrency",
    "connect_timeout": "Connection timeout (seconds)",
    "filename": "Filename",
    "max_retries": "Retries",
    "max_retry_after": "Longest wait a site may ask for (seconds)",
    "max_speed": "Speed limit (bytes per second)",
    "min_concurrency": "Fewest transfers when slowed down",
    "min_split_size": "Smallest part of a split file",
    "check_existing_md5": "Check files already there by md5",
    "clash_suffix": "When two sites' names meet, add",
    "other_sites_name": "Other sites' tag file names",
    "on_collision": "When two files get the same name",
    "resume": "Resume",
    "skip_existing": "Skip files already there",
    "split_large_files": "Parts per large file",
    "subdir": "Subfolder",
    "timeout": "Timeout",
    "try_alt_sources": "Try the post's source links",
    "user_agent": "User agent",
    "variant": "Variant",
    "verify_md5": "Check each file's md5",
    "verify_size": "Check each file's size",
    # Tag files
    "append_tags": "Tags written last",
    "categories": "Categories",
    "dedupe": "Write each tag once",
    "enabled": "Write tag files",
    "escape": "Escape prompt syntax",
    "include_rating_tag": "Add the rating as a tag",
    "other_sites": "Also write each other site's tags",
    "prefixes": "Text before each category's tags",
    "prepend_tags": "Tags written first",
    "remove_parentheses": "Remove parentheses",
    "remove_tags": "Tags left out",
    "remove_tags_file": "File of tags left out",
    "reorder_tags": "Group tags by category",
    "replace_tags": "Rename tags",
    "replace_underscores": "Spaces for underscores",
    "steps": "Steps",
    "tag_sep": "Between tags",
    "topical_only": "Subject tags only",
    "write_tag_counts": "Write tag counts",
    # Resizing and converting
    "background": "Background",
    "delete_original": "Delete the original",
    "ext": "Format",
    "fail_on_truncated": "Fail on a truncated image",
    "handlers": "Handlers",
    "jpeg_subsample": "JPEG chroma subsampling",
    "keep_alpha": "Keep transparency",
    "keep_animation": "Keep animation",
    "keep_icc_profile": "Keep the colour profile",
    "linear_light": "Resize in linear light",
    "max_short_side": "Shorter side at most (pixels)",
    "on_no_work": "When a file needs no change",
    "output_dir": "Output folder",
    "overwrite": "Overwrite",
    "png_compression": "PNG compression",
    "quality": "Quality",
    "sidecars": "Tag files beside resized images",
    "threads": "Threads",
    "webp_effort": "WebP effort",
    "webp_lossless": "Lossless WebP",
    # Reports
    "folder": "Folder",
    "post_ids": "Post id files",
    "post_ids_as": "Write post ids as",
    "post_ids_in": "Post id files go",
    "summary": "Summary",
    "tables": "Tables",
    # Tag steps
    "category": "Only these categories",
    "chars": "Characters to escape",
    "codes": "Ratings",
    "count": "Fewest posts",
    "exempt": "Tags always kept",
    "exempt_categories": "Categories always kept",
    "expr": "Expression",
    "fn": "Function",
    "keep_first": "Tags kept at the front",
    "labels": "Also the site's labels",
    "mapping": "Mapping",
    "n": "Most tags",
    "names": "Tags",
    "new": "Replace with",
    "old": "Text to replace",
    "reorder": "Group by category",
    "seed": "Seed",
    "sep": "Between tags",
    "templates": "Tags to add",
    "text": "Text",
    "topical": "Subject tags only",
    "wildcards": "Read * as a wildcard",
}


def written_title(name: str, info: Any = None) -> str:
    """A setting's label: its written title, else its name in sentence case.
    Shaped for pydantic's ``field_title_generator``."""
    return FIELD_TITLES.get(name) or name.replace("_", " ").capitalize()
