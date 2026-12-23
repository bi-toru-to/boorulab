"""Files to ComfyUI's image and mask tensors, decoded with torchvision (which ComfyUI
already has): an IMAGE is ``[1, H, W, 3]`` floats in 0..1, a MASK ``[1, H, W]`` where 1
is transparent, as ComfyUI's own Load Image gives them.
"""

from __future__ import annotations
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    import torch

#: What torchvision decodes; videos and flash are not pictures.
DECODABLE = frozenset({"jpg", "jpeg", "png", "webp", "gif"})


def load(path: str) -> tuple[torch.Tensor, torch.Tensor]:
    """(image, mask) from one file; an animation gives its first frame."""
    import torch
    from torchvision.io import ImageReadMode, decode_image, read_file

    pixels = decode_image(read_file(path), mode=ImageReadMode.UNCHANGED)
    if pixels.dim() == 4:  # an animated gif: its frames
        pixels = pixels[0]
    scale = 65535.0 if pixels.dtype == torch.uint16 else 255.0
    pixels = pixels.to(torch.float32) / scale
    channels = pixels.shape[0]
    colour = pixels[:1].expand(3, -1, -1) if channels in (1, 2) else pixels[:3]
    image = colour.permute(1, 2, 0).unsqueeze(0).contiguous()
    if channels in (2, 4):
        mask = (1.0 - pixels[-1]).unsqueeze(0)
    else:
        mask = torch.zeros((1, pixels.shape[1], pixels.shape[2]), dtype=torch.float32)
    return image, mask
