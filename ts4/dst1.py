# -*- coding: utf-8 -*-
"""
EA DST1 (DXT1 / BC1 with split/scrambled payload) encoder for The Sims 4 / Sims 4 Studio.
"""

import struct
import numpy as np
from PIL import Image


def encode_dst1(image: Image.Image) -> bytes:
    """
    Encodes a PIL Image into EA DST1 DDS format (128-byte DDS header with FourCC 'DST1',
    followed by BC1/DXT1 color blocks and index bitmasks separated into two halves).

    Compatible with Sims 4 Studio and The Sims 4 game engine.
    """
    if not isinstance(image, Image.Image):
        raise TypeError("Expected PIL Image instance")

    if image.mode != 'RGBA':
        image = image.convert('RGBA')

    w, h = image.size
    if w <= 0 or h <= 0:
        raise ValueError("Invalid image dimensions")

    # Limit maximum thumbnail dimensions to 1024x1024 to keep package files lightweight
    if max(w, h) > 1024:
        image = image.copy()
        image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        w, h = image.size

    # Block dimensions must be multiples of 4
    pad_w = (w + 3) & ~3
    pad_h = (h + 3) & ~3
    if w != pad_w or h != pad_h:
        image = image.resize((pad_w, pad_h), Image.Resampling.LANCZOS)
        w, h = pad_w, pad_h

    img_data = np.array(image, dtype=np.uint8)
    blocks_y = h // 4
    blocks_x = w // 4
    n_blocks = blocks_y * blocks_x

    blocks = img_data.reshape(blocks_y, 4, blocks_x, 4, 4).transpose(0, 2, 1, 3, 4).reshape(n_blocks, 16, 4)
    alphas = blocks[:, :, 3]
    rgb = blocks[:, :, :3].astype(np.float32)

    has_alpha = np.any(alphas < 128, axis=1)

    diffs = rgb[:, :, None, :] - rgb[:, None, :, :]
    dists = np.sum(diffs**2, axis=-1)
    dists_flat = dists.reshape(n_blocks, 256)
    max_idx = np.argmax(dists_flat, axis=1)
    i = max_idx // 16
    j = max_idx % 16

    max_c = rgb[np.arange(n_blocks), i]
    min_c = rgb[np.arange(n_blocks), j]

    def to_rgb565(c):
        return (((c[:, 0].astype(np.uint16) >> 3) << 11) |
                ((c[:, 1].astype(np.uint16) >> 2) << 5) |
                (c[:, 2].astype(np.uint16) >> 3))

    c0 = to_rgb565(max_c)
    c1 = to_rgb565(min_c)

    # For opaque blocks: require c0 > c1. If equal, nudge c0
    eq = (c0 == c1)
    c0[eq & (~has_alpha)] = np.clip(c0[eq & (~has_alpha)].astype(np.int32) + 1, 0, 65535).astype(np.uint16)

    swap_opaque = (~has_alpha) & (c0 < c1)
    c0[swap_opaque], c1[swap_opaque] = c1[swap_opaque], c0[swap_opaque]

    swap_alpha = has_alpha & (c0 > c1)
    c0[swap_alpha], c1[swap_alpha] = c1[swap_alpha], c0[swap_alpha]

    r0 = ((c0 >> 11) << 3).astype(np.float32)
    g0 = (((c0 >> 5) & 0x3F) << 2).astype(np.float32)
    b0 = ((c0 & 0x1F) << 3).astype(np.float32)

    r1 = ((c1 >> 11) << 3).astype(np.float32)
    g1 = (((c1 >> 5) & 0x3F) << 2).astype(np.float32)
    b1 = ((c1 & 0x1F) << 3).astype(np.float32)

    p0 = np.stack([r0, g0, b0], axis=1)
    p1 = np.stack([r1, g1, b1], axis=1)

    p2 = np.empty_like(p0)
    p3 = np.empty_like(p0)

    # Opaque: c0 > c1, 4-color palette
    p2[~has_alpha] = (2.0 * p0[~has_alpha] + p1[~has_alpha]) / 3.0
    p3[~has_alpha] = (p0[~has_alpha] + 2.0 * p1[~has_alpha]) / 3.0

    # 1-bit Alpha: c0 <= c1, 3-color palette + transparent
    p2[has_alpha] = (p0[has_alpha] + p1[has_alpha]) / 2.0
    p3[has_alpha] = 0.0

    palette = np.stack([p0, p1, p2, p3], axis=1)

    diffs_pal = rgb[:, :, None, :] - palette[:, None, :, :]
    dists_pal = np.sum(diffs_pal**2, axis=-1)
    color_idx = np.argmin(dists_pal, axis=2).astype(np.uint32)

    # Force index 3 for transparent pixels in alpha blocks
    color_idx[alphas < 128] = 3

    color_out = np.zeros((n_blocks, 8), dtype=np.uint8)
    color_out[:, 0] = c0 & 0xFF
    color_out[:, 1] = (c0 >> 8) & 0xFF
    color_out[:, 2] = c1 & 0xFF
    color_out[:, 3] = (c1 >> 8) & 0xFF

    packed_c = np.zeros(n_blocks, dtype=np.uint32)
    for k in range(16):
        packed_c |= (color_idx[:, k] << (2 * k))

    color_out[:, 4] = packed_c & 0xFF
    color_out[:, 5] = (packed_c >> 8) & 0xFF
    color_out[:, 6] = (packed_c >> 16) & 0xFF
    color_out[:, 7] = (packed_c >> 24) & 0xFF

    # EA DST1 Scrambling:
    # First half: all 4-byte color pairs [color0, color1]
    # Second half: all 4-byte index bitmasks [indices]
    payload = np.concatenate([
        color_out[:, 0:4].reshape(-1),
        color_out[:, 4:8].reshape(-1)
    ]).tobytes()

    # Standard DDS Header (128 bytes)
    hdr = bytearray(128)
    hdr[0:4] = b'DDS '
    struct.pack_into('<I', hdr, 4, 124)       # dwSize (124)
    struct.pack_into('<I', hdr, 8, 0x21007)   # dwFlags (DDSD_CAPS | DDSD_HEIGHT | DDSD_WIDTH | DDSD_PIXELFORMAT | DDSD_LINEARSIZE)
    struct.pack_into('<I', hdr, 12, h)        # dwHeight
    struct.pack_into('<I', hdr, 16, w)        # dwWidth
    struct.pack_into('<I', hdr, 20, 0)        # dwPitchOrLinearSize
    struct.pack_into('<I', hdr, 24, 1)        # dwDepth
    struct.pack_into('<I', hdr, 28, 1)        # dwMipMapCount
    # Reserved1: bytes 32..76 are 0
    struct.pack_into('<I', hdr, 76, 32)       # PixelFormat dwSize (32)
    struct.pack_into('<I', hdr, 80, 0x4)      # PixelFormat dwFlags (DDPF_FOURCC)
    hdr[84:88] = b'DST1'                     # PixelFormat dwFourCC
    # PixelFormat bitmasks: 88..108 are 0
    struct.pack_into('<I', hdr, 108, 0x1000)  # dwCaps (DDSCAPS_TEXTURE)
    # Caps2..4 + reserved: 112..128 are 0

    return bytes(hdr) + payload
