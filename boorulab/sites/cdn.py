"""Where a site keeps its files: the CDN's URL template for each variant (original,
sample, thumbnail), per media type, and the headers it wants.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import (
    BaseModel,
    Field,
    field_validator,
    model_validator,
)

from .tables import _FROZEN


#: Headers that carry an identity, which no site profile may set.
_SECRET_HEADERS = frozenset({"authorization", "cookie", "proxy-authorization"})


class MediaUrl(BaseModel):
    """A URL and saved extension for one media type, overriding a rule's defaults."""

    model_config = _FROZEN

    url: str
    ext: str


class UrlRule(BaseModel):
    """How one variant's URL is built: a template over the post's columns.

    Templates are the same ones filenames use, rendered as whole-column expressions.
    ``{base_url}`` is the host; ``{md5|slice:0:2}`` takes characters 0-1 of the md5.
    ``ext`` is the extension the file is saved with -- a sample may be a webp whatever
    the original was. ``verify_size`` says whether the export's ``file_size`` describes
    this variant's file; it does not describe a downscaled one.

    ``unavailable`` lists media types the variant has no file for: their URL and
    extension are null, so nothing is requested for them. ``alt_sources`` says whether
    a post this variant lacks may be fetched from the links in its ``source`` column
    instead; those are originals, so a thumbnail variant turns it off.
    """

    model_config = _FROZEN

    url: str
    ext: str = "{file_ext}"
    verify_size: bool = True
    media: dict[str, MediaUrl] = Field(default_factory=dict)
    unavailable: tuple[str, ...] = ()
    alt_sources: bool = True


class Cdn(BaseModel):
    """Where a site's files live. ``variants`` must include ``original``.

    ``thumbnail`` names the variant a gallery or a GUI shows a post as -- a small file
    the site makes for every post it can. None for a site that has none: a gallery then
    shows a placeholder, and nothing falls back to fetching originals.

    ``embedding`` says whether a page on another site may show the CDN's files:
    ``"open"``, freely; ``"referrer"``, only when the browser sends a referrer, which a
    page opened from disk never does; ``"never"``, not at all. Anything that cannot show
    them straight from the CDN shows local copies from the thumbnail cache instead.
    """

    model_config = _FROZEN

    base_url: str
    variants: dict[str, UrlRule]
    thumbnail: str | None = None
    embedding: Literal["open", "referrer", "never"] = "open"
    #: Headers the CDN wants with every request for its files, and only those:
    #: Gelbooru's answers a request without its own page as the referrer with an HTML
    #: page instead of the image. Never a credential -- a site profile is shared data.
    headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("headers")
    @classmethod
    def _no_secrets(cls, value: dict[str, str]) -> dict[str, str]:
        refused = [h for h in value if h.lower() in _SECRET_HEADERS]
        if refused:
            raise ValueError(
                f"cdn.headers may not set {refused}: a site profile is "
                "shared data, and credentials live in the credential store"
            )
        return value

    @field_validator("base_url")
    @classmethod
    def _url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError(f"base_url must be an http(s) URL, got {value!r}")
        return cleaned

    @field_validator("variants")
    @classmethod
    def _original(cls, value: Any) -> Any:
        if "original" not in value:
            raise ValueError("a CDN needs an 'original' variant")
        return value

    @model_validator(mode="after")
    def _thumbnail_declared(self) -> Cdn:
        if self.thumbnail is not None and self.thumbnail not in self.variants:
            raise ValueError(
                f"thumbnail: no variant {self.thumbnail!r}; the variants "
                f"are {', '.join(self.variants)}"
            )
        return self
