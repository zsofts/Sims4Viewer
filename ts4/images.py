"""Декодеры текстур The Sims 4 без внешних кодеков.

BC1/BC2/BC3/BC4/BC5 на numpy, DDS (включая скрамблированный FourCC EA `DSTn`),
RLE2/RLES (s4pi/RLEResource.cs), LRLE V002 и V000 (TS4SimRipper/LRLE.cs).
"""

import struct
from io import BytesIO

import numpy as np
from PIL import Image

try:
    import imagecodecs
except ImportError:
    imagecodecs = None

PNG_MAGIC = b'\x89PNG\r\n\x1a\n'
JPG_MAGIC = b'\xff\xd8\xff'


def _rgb565(c):
    """RGB565 -> (r, g, b) в 0..255."""
    r = (((c >> 11) & 0x1F) * 255 + 15) // 31
    g = (((c >> 5) & 0x3F) * 255 + 31) // 63
    b = ((c & 0x1F) * 255 + 15) // 31
    return r, g, b


def _color_blocks(blk, coff, nblocks):
    """Цветовая половина BC-блока -> (nblocks, 16, 3) uint8."""
    c0 = blk[:, coff].astype(np.int32) | (blk[:, coff + 1].astype(np.int32) << 8)
    c1 = blk[:, coff + 2].astype(np.int32) | (blk[:, coff + 3].astype(np.int32) << 8)
    r0, g0, b0 = _rgb565(c0)
    r1, g1, b1 = _rgb565(c1)
    pal = np.zeros((nblocks, 4, 3), dtype=np.int32)
    pal[:, 0] = np.stack([r0, g0, b0], 1)
    pal[:, 1] = np.stack([r1, g1, b1], 1)
    gt = (c0 > c1)[:, None]
    pal[:, 2] = np.where(gt, (2 * pal[:, 0] + pal[:, 1]) // 3,
                         (pal[:, 0] + pal[:, 1]) // 2)
    pal[:, 3] = np.where(gt, (pal[:, 0] + 2 * pal[:, 1]) // 3, 0)
    bits = (blk[:, coff + 4].astype(np.uint32)
            | (blk[:, coff + 5].astype(np.uint32) << 8)
            | (blk[:, coff + 6].astype(np.uint32) << 16)
            | (blk[:, coff + 7].astype(np.uint32) << 24))
    shifts = (np.arange(16, dtype=np.uint32) * 2)[None, :]
    idx = ((bits[:, None] >> shifts) & 3).astype(np.int32)
    rows = np.arange(nblocks)[:, None]
    return pal[rows, idx].astype(np.uint8), (c0 > c1)


def _alpha_blocks(blk, aoff, nblocks):
    """Альфа-половина BC3/BC4-блока (2 конца + 16 трёхбитных индексов)."""
    a0 = blk[:, aoff].astype(np.int32)
    a1 = blk[:, aoff + 1].astype(np.int32)
    p7 = np.zeros((nblocks, 8), dtype=np.int32)
    p7[:, 0] = a0
    p7[:, 1] = a1
    for i in range(1, 7):
        p7[:, i + 1] = ((7 - i) * a0 + i * a1) // 7
    p5 = np.zeros((nblocks, 8), dtype=np.int32)
    p5[:, 0] = a0
    p5[:, 1] = a1
    for i in range(1, 5):
        p5[:, i + 1] = ((5 - i) * a0 + i * a1) // 5
    p5[:, 6] = 0
    p5[:, 7] = 255
    pal = np.where((a0 > a1)[:, None], p7, p5)
    bits = np.zeros(nblocks, dtype=np.uint64)
    for i in range(6):
        bits |= blk[:, aoff + 2 + i].astype(np.uint64) << np.uint64(8 * i)
    shifts = (np.arange(16, dtype=np.uint64) * np.uint64(3))[None, :]
    idx = ((bits[:, None] >> shifts) & np.uint64(7)).astype(np.int32)
    rows = np.arange(nblocks)[:, None]
    return pal[rows, idx].astype(np.uint8)


def _untile(blocks, width, height):
    """(nblocks, 16, 4) в порядке блоков -> (height, width, 4) построчно."""
    bx = (width + 3) // 4
    by = (height + 3) // 4
    img = blocks.reshape(by, bx, 4, 4, 4).transpose(0, 2, 1, 3, 4)
    return img.reshape(by * 4, bx * 4, 4)[:height, :width]


def decode_bc(data, width, height, fmt):
    """BC1/BC2/BC3/BC4/BC5 -> RGBA numpy (height, width, 4)."""
    if imagecodecs is not None:
        try:
            bcn_type = {'BC1': 1, 'BC2': 2, 'BC3': 3, 'BC4': 4, 'BC5': 5}.get(fmt)
            if bcn_type in (1, 2, 3):
                return imagecodecs.bcn_decode(data, bcn_type, shape=(height, width, 4))
            elif bcn_type == 4:
                v = imagecodecs.bcn_decode(data, 4, shape=(height, width))
                out = np.empty((height, width, 4), dtype=np.uint8)
                out[:, :, 0] = v
                out[:, :, 1] = v
                out[:, :, 2] = v
                out[:, :, 3] = 255
                return out
            elif bcn_type == 5:
                v = imagecodecs.bcn_decode(data, 5, shape=(height, width, 2))
                out = np.empty((height, width, 4), dtype=np.uint8)
                out[:, :, 0] = v[:, :, 0]
                out[:, :, 1] = v[:, :, 1]
                out[:, :, 2] = 255
                out[:, :, 3] = 255
                return out
        except Exception:
            pass

    bx = (width + 3) // 4
    by = (height + 3) // 4
    nblocks = bx * by
    bsize = 8 if fmt in ('BC1', 'BC4') else 16
    need = nblocks * bsize
    if len(data) < need:
        data = bytes(data) + bytes(need - len(data))
    blk = np.frombuffer(data[:need], dtype=np.uint8).reshape(nblocks, bsize)
    out = np.zeros((nblocks, 16, 4), dtype=np.uint8)
    if fmt == 'BC5':
        # Две BC4-половины: R в первых 8 байтах, G во вторых.
        out[:, :, 0] = _alpha_blocks(blk, 0, nblocks)
        out[:, :, 1] = _alpha_blocks(blk, 8, nblocks)
        out[:, :, 2] = 255
        out[:, :, 3] = 255
        return _untile(out, width, height)
    if fmt == 'BC4':
        v = _alpha_blocks(blk, 0, nblocks)
        out[:, :, 0] = v
        out[:, :, 1] = v
        out[:, :, 2] = v
        out[:, :, 3] = 255
        return _untile(out, width, height)
    coff = 8 if bsize == 16 else 0
    rgb, _ = _color_blocks(blk, coff, nblocks)
    out[:, :, :3] = rgb
    if fmt == 'BC3':
        out[:, :, 3] = _alpha_blocks(blk, 0, nblocks)
    elif fmt == 'BC2':
        nib = np.zeros((nblocks, 16), dtype=np.uint8)
        for i in range(8):
            byte = blk[:, i]
            nib[:, i * 2] = (byte & 0x0F) * 17
            nib[:, i * 2 + 1] = (byte >> 4) * 17
        out[:, :, 3] = nib
    else:
        out[:, :, 3] = 255
    return _untile(out, width, height)


# EA скрамблирует FourCC: DST1/DST3/DST5 == DXT1/DXT3/DXT5.
_FOURCC = {
    b'DXT1': 'BC1', b'DST1': 'BC1',
    b'DXT2': 'BC2', b'DXT3': 'BC2', b'DST3': 'BC2',
    b'DXT4': 'BC3', b'DXT5': 'BC3', b'DST5': 'BC3',
    b'ATI1': 'BC4', b'BC4U': 'BC4',
    b'ATI2': 'BC5', b'BC5U': 'BC5',
}
# DXGI_FORMAT для заголовка DX10.
_DXGI = {
    70: 'BC1', 71: 'BC1', 72: 'BC1',
    73: 'BC2', 74: 'BC2', 75: 'BC2',
    76: 'BC3', 77: 'BC3', 78: 'BC3',
    79: 'BC4', 80: 'BC4', 81: 'BC4',
    82: 'BC5', 83: 'BC5', 84: 'BC5',
}

DDS_FLAG_ALPHAPIXELS = 0x1
DDS_FLAG_FOURCC = 0x4
DDS_FLAG_RGB = 0x40
DDS_FLAG_LUMINANCE = 0x20000


def _unscramble_dst_payload(payload, fourcc):
    """EA DST1/DST3/DST5 хранят компоненты блоков DXT раздельно. Восстанавливаем."""
    data_size = len(payload)
    if data_size == 0:
        return payload
    raw = np.frombuffer(payload, dtype=np.uint8)
    
    if fourcc == b'DST1':
        out = np.empty((data_size // 8, 8), dtype=np.uint8)
        half = data_size // 2
        out[:, 0:4] = raw[:half].reshape(-1, 4)
        out[:, 4:8] = raw[half:half*2].reshape(-1, 4)
        return out.tobytes()
        
    elif fourcc in (b'DST3', b'DST5'):
        out = np.empty((data_size // 16, 16), dtype=np.uint8)
        part0 = data_size // 8
        part2 = data_size // 4
        part1 = (data_size * 6) // 16
        
        off0 = 0
        off2 = off0 + part0
        off1 = off2 + part2
        off3 = off1 + part1
        
        out[:, 0:2] = raw[off0:off2].reshape(-1, 2)
        out[:, 2:8] = raw[off1:off3].reshape(-1, 6)
        out[:, 8:12] = raw[off2:off1].reshape(-1, 4)
        out[:, 12:16] = raw[off3:off3 + part2].reshape(-1, 4) # part3 is same size as part2
        return out.tobytes()
        
    return payload


def decode_dds(data):
    """DDS -> RGBA numpy. Сжатые BC* и несжатые RGB/BGRA/luminance."""
    if len(data) < 128 or data[:4] != b'DDS ':
        return None
    hsize = struct.unpack_from('<I', data, 4)[0]
    height = struct.unpack_from('<I', data, 12)[0]
    width = struct.unpack_from('<I', data, 16)[0]
    pf_flags = struct.unpack_from('<I', data, 80)[0]
    fourcc = bytes(data[84:88])
    rgb_bits = struct.unpack_from('<I', data, 88)[0]
    masks = struct.unpack_from('<IIII', data, 92)
    payload_at = 4 + hsize
    if width <= 0 or height <= 0 or width > 16384 or height > 16384:
        return None
    fmt = None
    if pf_flags & DDS_FLAG_FOURCC:
        if fourcc == b'DX10':
            dxgi = struct.unpack_from('<I', data, payload_at)[0]
            payload_at += 20
            fmt = _DXGI.get(dxgi)
        else:
            fmt = _FOURCC.get(fourcc)
    payload = data[payload_at:]
    if fourcc in (b'DST1', b'DST3', b'DST5'):
        payload = _unscramble_dst_payload(payload, fourcc)
        
    if fmt:
        return decode_bc(payload, width, height, fmt)
    if pf_flags & (DDS_FLAG_RGB | DDS_FLAG_LUMINANCE):
        return _decode_uncompressed(payload, width, height, rgb_bits, masks,
                                    bool(pf_flags & DDS_FLAG_ALPHAPIXELS))
    if imagecodecs is not None:
        try:
            arr = imagecodecs.dds_decode(data)
            if arr.ndim == 3 and arr.shape[2] == 3:
                arr = np.dstack([arr, np.full(arr.shape[:2], 255, np.uint8)])
            return arr
        except Exception:
            pass
    return None


def _decode_uncompressed(payload, width, height, bits, masks, has_alpha):
    """Несжатый DDS по битовым маскам каналов."""
    if bits not in (8, 16, 24, 32):
        return None
    stride = bits // 8
    need = width * height * stride
    if len(payload) < need:
        return None
    raw = np.frombuffer(payload[:need], dtype=np.uint8)
    if bits == 32:
        px = raw.view(np.uint32).reshape(height, width)
    elif bits == 16:
        px = raw.view(np.uint16).reshape(height, width).astype(np.uint32)
    elif bits == 24:
        b3 = raw.reshape(height, width, 3).astype(np.uint32)
        px = b3[:, :, 0] | (b3[:, :, 1] << 8) | (b3[:, :, 2] << 16)
    else:
        px = raw.reshape(height, width).astype(np.uint32)
    rmask, gmask, bmask, amask = masks
    out = np.zeros((height, width, 4), dtype=np.uint8)

    def chan(mask):
        if not mask:
            return None
        shift = (mask & -mask).bit_length() - 1
        span = mask >> shift
        vals = (px & mask) >> shift
        if span == 255:
            return vals.astype(np.uint8)
        return ((vals * 255) // span).astype(np.uint8)

    if not rmask and not gmask and not bmask:
        lum = chan(0xFF if bits == 8 else 0xFFFF)
        out[:, :, 0] = out[:, :, 1] = out[:, :, 2] = lum
    else:
        for i, m in enumerate((rmask, gmask, bmask)):
            c = chan(m)
            if c is not None:
                out[:, :, i] = c
    a = chan(amask) if has_alpha and amask else None
    out[:, :, 3] = a if a is not None else 255
    return out


_ALPHA_TRANSPARENT = b'\x00\x05' + b'\x00' * 6
_ALPHA_OPAQUE = b'\x00\x05' + b'\xff' * 6


def _rle_mip_headers(data, mip_count, is_rles):
    """Пер-мип заголовки + виртуальный sentinel из мипа 0."""
    fields = 6 if is_rles else 5
    pos = 16
    headers = []
    for _ in range(mip_count):
        headers.append(list(struct.unpack_from('<%di' % fields, data, pos)))
        pos += fields * 4
    first = headers[0]
    # Секции лежат в порядке command, block2, block3, block0, block1, [block4],
    # поэтому смещения мипа 0 служат границами предыдущей секции.
    if is_rles:
        sentinel = [first[1], first[2], first[3], first[4], first[5], len(data)]
    else:
        sentinel = [first[1], first[2], first[3], first[4], len(data)]
    headers.append(sentinel)
    return headers


try:
    import numba
    from numba import njit
except ImportError:
    numba = None
    def njit(*args, **kwargs):
        def decorator(f):
            return f
        return decorator

import functools

@functools.lru_cache(maxsize=64)
def _get_morton_order(bx, by):
    X, Y = np.meshgrid(np.arange(bx, dtype=np.uint32), np.arange(by, dtype=np.uint32))
    def part1by1(n):
        n = n & 0x0000ffff
        n = (n | (n << 8)) & 0x00FF00FF
        n = (n | (n << 4)) & 0x0F0F0F0F
        n = (n | (n << 2)) & 0x33333333
        n = (n | (n << 1)) & 0x55555555
        return n
    morton_idx = part1by1(X) | (part1by1(Y) << 1)
    return np.argsort(morton_idx.flatten()).astype(np.int32)


@njit(fastmath=True, nogil=True, cache=True)
def _numba_rle_unpack(data, mh_cmd, nxt_cmd, off0, off1, off2, off3, off4, is_rles, want_specular, nblocks):
    out = np.zeros((nblocks, 16), dtype=np.uint8)
    cmd = mh_cmd
    cmd_end = nxt_cmd
    block_idx = 0
    alpha_trans = np.array([0, 5, 0, 0, 0, 0, 0, 0, 0, 5, 0, 0, 0, 0, 0, 0], dtype=np.uint8)
    alpha_opaque = np.array([0, 5, 255, 255, 255, 255, 255, 255, 0, 5, 255, 255, 255, 255, 255, 255], dtype=np.uint8)
    
    while cmd < cmd_end and block_idx < nblocks:
        command = data[cmd] | (data[cmd + 1] << 8)
        cmd += 2
        op = command & 3
        count = command >> 2
        
        if op == 0:
            for _ in range(count):
                if block_idx >= nblocks: break
                out[block_idx, :] = alpha_trans
                block_idx += 1
        elif op == 1:
            for _ in range(count):
                if block_idx >= nblocks: break
                if want_specular:
                    for i in range(16):
                        out[block_idx, i] = data[off4 + i]
                else:
                    out[block_idx, 0] = data[off0]
                    out[block_idx, 1] = data[off0 + 1]
                    for i in range(6): out[block_idx, 2 + i] = data[off1 + i]
                    for i in range(4): out[block_idx, 8 + i] = data[off2 + i]
                    for i in range(4): out[block_idx, 12 + i] = data[off3 + i]
                off0 += 2; off1 += 6; off2 += 4; off3 += 4; off4 += 16
                block_idx += 1
        elif op == 2:
            for _ in range(count):
                if block_idx >= nblocks: break
                if want_specular:
                    out[block_idx, :] = alpha_opaque
                elif is_rles:
                    out[block_idx, 0] = data[off0]
                    out[block_idx, 1] = data[off0 + 1]
                    for i in range(6): out[block_idx, 2 + i] = data[off1 + i]
                    for i in range(4): out[block_idx, 8 + i] = data[off2 + i]
                    for i in range(4): out[block_idx, 12 + i] = data[off3 + i]
                else:
                    out[block_idx, :8] = alpha_opaque[:8]
                    for i in range(4): out[block_idx, 8 + i] = data[off2 + i]
                    for i in range(4): out[block_idx, 12 + i] = data[off3 + i]
                if is_rles:
                    off0 += 2; off1 += 6
                off2 += 4; off3 += 4
                block_idx += 1
        else:
            break
            
    return out


@njit(fastmath=True, nogil=True, cache=True)
def _numba_rle_dual_unpack(data, mh_cmd, nxt_cmd, off0, off1, off2, off3, off4, is_rles, nblocks):
    out_diffuse = np.zeros((nblocks, 16), dtype=np.uint8)
    out_specular = np.zeros((nblocks, 16), dtype=np.uint8)
    cmd = mh_cmd
    cmd_end = nxt_cmd
    block_idx = 0
    alpha_trans = np.array([0, 5, 0, 0, 0, 0, 0, 0, 0, 5, 0, 0, 0, 0, 0, 0], dtype=np.uint8)
    alpha_opaque = np.array([0, 5, 255, 255, 255, 255, 255, 255, 0, 5, 255, 255, 255, 255, 255, 255], dtype=np.uint8)
    
    while cmd < cmd_end and block_idx < nblocks:
        command = data[cmd] | (data[cmd + 1] << 8)
        cmd += 2
        op = command & 3
        count = command >> 2
        
        if op == 0:
            for _ in range(count):
                if block_idx >= nblocks: break
                out_diffuse[block_idx, :] = alpha_trans
                out_specular[block_idx, :] = alpha_trans
                block_idx += 1
        elif op == 1:
            for _ in range(count):
                if block_idx >= nblocks: break
                out_diffuse[block_idx, 0] = data[off0]
                out_diffuse[block_idx, 1] = data[off0 + 1]
                for i in range(6): out_diffuse[block_idx, 2 + i] = data[off1 + i]
                for i in range(4): out_diffuse[block_idx, 8 + i] = data[off2 + i]
                for i in range(4): out_diffuse[block_idx, 12 + i] = data[off3 + i]
                
                for i in range(16): out_specular[block_idx, i] = data[off4 + i]
                
                off0 += 2; off1 += 6; off2 += 4; off3 += 4; off4 += 16
                block_idx += 1
        elif op == 2:
            for _ in range(count):
                if block_idx >= nblocks: break
                if is_rles:
                    out_diffuse[block_idx, 0] = data[off0]
                    out_diffuse[block_idx, 1] = data[off0 + 1]
                    for i in range(6): out_diffuse[block_idx, 2 + i] = data[off1 + i]
                    for i in range(4): out_diffuse[block_idx, 8 + i] = data[off2 + i]
                    for i in range(4): out_diffuse[block_idx, 12 + i] = data[off3 + i]
                    off0 += 2; off1 += 6
                else:
                    out_diffuse[block_idx, :8] = alpha_opaque[:8]
                    for i in range(4): out_diffuse[block_idx, 8 + i] = data[off2 + i]
                    for i in range(4): out_diffuse[block_idx, 12 + i] = data[off3 + i]
                
                out_specular[block_idx, :] = alpha_opaque
                off2 += 4; off3 += 4
                block_idx += 1
        else:
            break
            
    return out_diffuse, out_specular


@njit(fastmath=True, nogil=True, cache=True)
def _numba_morton_unswizzle(blocks, order):
    n = len(blocks)
    out = np.empty_like(blocks)
    for i in range(n):
        out[order[i]] = blocks[i]
    return out


@njit(fastmath=True, nogil=True, cache=True)
def _numba_clear_transparent(arr):
    h, w, _ = arr.shape
    for y in range(h):
        for x in range(w):
            if arr[y, x, 3] <= 8:
                arr[y, x, 0] = 0
                arr[y, x, 1] = 0
                arr[y, x, 2] = 0


@njit(fastmath=True, nogil=True, cache=True)
def _numba_specular_to_roughness(mask_arr, spec_arr, out_arr):
    h, w, _ = out_arr.shape
    has_mask = mask_arr is not None
    has_spec = spec_arr is not None
    
    mask_has_alpha = False
    if has_mask:
        for y in range(h):
            for x in range(w):
                if mask_arr[y, x, 3] < 255:
                    mask_has_alpha = True
                    break
            if mask_has_alpha:
                break
                
    for y in range(h):
        for x in range(w):
            if has_mask:
                if mask_has_alpha:
                    mask_val = mask_arr[y, x, 3] / 255.0
                else:
                    mask_val = mask_arr[y, x, 0] / 255.0
            else:
                mask_val = 1.0
                
            if has_spec:
                smoothness = spec_arr[y, x, 0]
                strength = spec_arr[y, x, 1] / 255.0
            else:
                smoothness = 128.0
                strength = 1.0
                
            rough_surf = 255.0 - smoothness
            active = mask_val * strength
            r = int(active * rough_surf + (1.0 - active) * 255.0)
            if r > 255: r = 255
            elif r < 0: r = 0
            
            out_arr[y, x, 0] = r
            out_arr[y, x, 1] = r
            out_arr[y, x, 2] = r
            out_arr[y, x, 3] = 255


def decode_rle_l8(data):
    """L8 RLE2 (PeltLayer 8-bit masks) -> 2D uint8 numpy array (height, width)."""
    if len(data) < 24 or bytes(data[0:4]) != b'L8  ' or bytes(data[4:8]) != b'RLE2':
        return None
    width, height, mip_count = struct.unpack_from('<HHH', data, 8)
    if width == 0 or height == 0 or mip_count == 0 or width > 8192 or height > 8192:
        return None
    if 16 + mip_count * 8 > len(data):
        return None
    cmd_off, data_off = struct.unpack_from('<II', data, 16)
    if mip_count > 1:
        next_cmd_off, _ = struct.unpack_from('<II', data, 24)
    else:
        next_cmd_off = data_off
    bx = (width + 3) // 4
    by = (height + 3) // 4
    nblocks = bx * by
    blocks = np.zeros((nblocks, 16), dtype=np.uint8)
    pos = cmd_off
    bi = 0
    dp = data_off
    dlen = len(data)
    while pos + 2 <= next_cmd_off and bi < nblocks:
        cmd = struct.unpack_from('<H', data, pos)[0]
        pos += 2
        op = cmd & 3
        cnt = cmd >> 2
        if cnt <= 0:
            continue
        if bi + cnt > nblocks:
            cnt = nblocks - bi
        if op == 0:
            bi += cnt
        elif op == 1:
            end_dp = dp + cnt * 16
            if end_dp > dlen:
                avail = max(0, (dlen - dp) // 16)
                if avail > 0:
                    blocks[bi:bi + avail] = np.frombuffer(data[dp:dp + avail * 16], dtype=np.uint8).reshape(avail, 16)
                break
            blocks[bi:bi + cnt] = np.frombuffer(data[dp:end_dp], dtype=np.uint8).reshape(cnt, 16)
            dp = end_dp
            bi += cnt
        elif op == 2:
            blocks[bi:bi + cnt] = 255
            bi += cnt
        else:
            break
    return blocks.reshape(by, bx, 4, 4).transpose(0, 2, 1, 3).reshape(by * 4, bx * 4)[:height, :width]


def decode_rle(data, want_specular=False):
    """RLE2/RLES -> RGBA numpy. want_specular отдаёт слой block4 (только RLES)."""
    if len(data) < 16:
        return None
    version = bytes(data[4:8])
    if version not in (b'RLE2', b'RLES'):
        return None
    if bytes(data[0:4]) == b'L8  ' and version == b'RLE2' and not want_specular:
        mask = decode_rle_l8(data)
        if mask is None:
            return None
        out = np.empty((mask.shape[0], mask.shape[1], 4), dtype=np.uint8)
        out[:, :, 0] = mask
        out[:, :, 1] = mask
        out[:, :, 2] = mask
        out[:, :, 3] = mask
        return out
    is_rles = version == b'RLES'
    if want_specular and not is_rles:
        return None
    width, height, mip_count = struct.unpack_from('<HHH', data, 8)
    if width == 0 or height == 0 or mip_count == 0:
        return None
    headers = _rle_mip_headers(data, mip_count, is_rles)
    mh = headers[0]
    nxt = headers[1]
    nblocks = ((width + 3) // 4) * ((height + 3) // 4)
    bx = (width + 3) // 4
    by = (height + 3) // 4
    off4 = mh[5] if is_rles else 0

    if numba is not None:
        data_np = np.frombuffer(data, dtype=np.uint8)
        blocks = _numba_rle_unpack(data_np, mh[0], nxt[0], mh[3], mh[4], mh[1], mh[2], off4, is_rles, want_specular, nblocks)
        return decode_bc(blocks.tobytes(), width, height, 'BC3')

    # Fallback to pure python loop
    out = bytearray(nblocks * 16)
    limit = len(out)
    cmd = mh[0]
    cmd_end = nxt[0]
    off2, off3, off0, off1 = mh[1], mh[2], mh[3], mh[4]
    o = 0
    while cmd < cmd_end and o < limit:
        command = struct.unpack_from('<H', data, cmd)[0]
        cmd += 2
        op = command & 3
        count = command >> 2
        if op == 0:
            for _ in range(count):
                if o + 16 > limit:
                    break
                out[o:o + 8] = _ALPHA_TRANSPARENT
                out[o + 8:o + 16] = _ALPHA_TRANSPARENT
                o += 16
        elif op == 1:
            for _ in range(count):
                if o + 16 > limit:
                    break
                if want_specular:
                    out[o:o + 16] = data[off4:off4 + 16]
                else:
                    out[o:o + 2] = data[off0:off0 + 2]
                    out[o + 2:o + 8] = data[off1:off1 + 6]
                    out[o + 8:o + 12] = data[off2:off2 + 4]
                    out[o + 12:o + 16] = data[off3:off3 + 4]
                off0 += 2
                off1 += 6
                off2 += 4
                off3 += 4
                off4 += 16
                o += 16
        elif op == 2:
            for _ in range(count):
                if o + 16 > limit:
                    break
                if want_specular:
                    out[o:o + 8] = _ALPHA_OPAQUE
                    out[o + 8:o + 16] = _ALPHA_OPAQUE
                elif is_rles:
                    out[o:o + 2] = data[off0:off0 + 2]
                    out[o + 2:o + 8] = data[off1:off1 + 6]
                    out[o + 8:o + 12] = data[off2:off2 + 4]
                    out[o + 12:o + 16] = data[off3:off3 + 4]
                else:
                    out[o:o + 8] = _ALPHA_OPAQUE
                    out[o + 8:o + 12] = data[off2:off2 + 4]
                    out[o + 12:o + 16] = data[off3:off3 + 4]
                if is_rles:
                    off0 += 2
                    off1 += 6
                off2 += 4
                off3 += 4
                o += 16
        else:
            return None

    return decode_bc(bytes(out), width, height, 'BC3')


def decode_rle_dual(data):
    """Декодирует RLES за один проход, возвращая (diffuse_rgba, spec_rgba)."""
    if len(data) < 16:
        return None, None
    version = bytes(data[4:8])
    if version != b'RLES':
        arr = decode_rle(data)
        return arr, None
    width, height, mip_count = struct.unpack_from('<HHH', data, 8)
    if width == 0 or height == 0 or mip_count == 0:
        return None, None
    headers = _rle_mip_headers(data, mip_count, True)
    mh = headers[0]
    nxt = headers[1]
    nblocks = ((width + 3) // 4) * ((height + 3) // 4)
    off4 = mh[5]
    
    if numba is not None:
        data_np = np.frombuffer(data, dtype=np.uint8)
        diff_blocks, spec_blocks = _numba_rle_dual_unpack(
            data_np, mh[0], nxt[0], mh[3], mh[4], mh[1], mh[2], off4, True, nblocks
        )
        diff_arr = decode_bc(diff_blocks.tobytes(), width, height, 'BC3')
        spec_arr = decode_bc(spec_blocks.tobytes(), width, height, 'BC3')
        return diff_arr, spec_arr
        
    diff_arr = decode_rle(data, want_specular=False)
    spec_arr = decode_rle(data, want_specular=True)
    return diff_arr, spec_arr


def _vlq(data, ptr, seed_shift, start_shift):
    """VLQ-счётчик LRLE. Возвращает (count, ptr последнего байта длины)."""
    count = (data[ptr] & 0x7F) >> seed_shift
    shift = start_shift
    while data[ptr] & 0x80:
        ptr += 1
        count += (data[ptr] & 0x7F) << shift
        shift += 7
    return count, ptr


@njit(fastmath=True, nogil=True, cache=True)
def _numba_lrle_untile(flat, width, height):
    out = np.zeros((height, width, 4), dtype=np.uint8)
    bx_count = (width + 3) // 4
    by_count = (height + 3) // 4
    idx = 0
    total = len(flat)
    for by in range(by_count):
        for bx in range(bx_count):
            for ty in range(4):
                for tx in range(4):
                    if idx < total:
                        y = by * 4 + ty
                        x = bx * 4 + tx
                        if y < height and x < width:
                            out[y, x, 0] = flat[idx, 2] # R
                            out[y, x, 1] = flat[idx, 1] # G
                            out[y, x, 2] = flat[idx, 0] # B
                            out[y, x, 3] = flat[idx, 3] # A
                        idx += 1
    return out


@njit(fastmath=True, nogil=True, cache=True)
def _numba_lrle_v002(mip, width, height, palette):
    total = width * height
    out = np.zeros((total, 4), dtype=np.uint8)
    pal_len = len(palette) if palette is not None else 0
    n = len(mip)
    px = 0
    ptr = 0
    while ptr < n and px < total:
        tag = mip[ptr]
        if tag & 3 == 3:
            count = (mip[ptr] & 0x7F) >> 2
            shift = 5
            while mip[ptr] & 0x80:
                ptr += 1
                count += (mip[ptr] & 0x7F) << shift
                shift += 7
            ptr += 1
            take = min(count, total - px)
            avail = min(take, max(0, (n - ptr) // 4))
            for i in range(avail):
                p = ptr + i * 4
                idx = px + i
                out[idx, 0] = mip[p]
                out[idx, 1] = mip[p + 1]
                out[idx, 2] = mip[p + 2]
                out[idx, 3] = mip[p + 3]
            ptr += avail * 4
            px += take
        elif tag & 7 == 6:
            count = (mip[ptr] & 0x7F) >> 3
            shift = 4
            while mip[ptr] & 0x80:
                ptr += 1
                count += (mip[ptr] & 0x7F) << shift
                shift += 7
            ptr += 1
            if ptr + 4 > n:
                break
            c0, c1, c2, c3 = mip[ptr], mip[ptr + 1], mip[ptr + 2], mip[ptr + 3]
            end = min(px + count, total)
            for k in range(px, end):
                out[k, 0] = c0
                out[k, 1] = c1
                out[k, 2] = c2
                out[k, 3] = c3
            px = end
            ptr += 4
        elif tag & 3 == 1:
            count = (mip[ptr] & 0x7F) >> 2
            shift = 5
            while mip[ptr] & 0x80:
                ptr += 1
                count += (mip[ptr] & 0x7F) << shift
                shift += 7
            ptr += 1
            end = min(px + count, total)
            for k in range(px, end):
                if ptr >= n:
                    break
                idx = mip[ptr] & 0x7F
                shift_idx = 7
                while mip[ptr] & 0x80:
                    ptr += 1
                    idx += (mip[ptr] & 0x7F) << shift_idx
                    shift_idx += 7
                ptr += 1
                if idx < pal_len:
                    out[k, 0] = palette[idx, 0]
                    out[k, 1] = palette[idx, 1]
                    out[k, 2] = palette[idx, 2]
                    out[k, 3] = palette[idx, 3]
            px = end
        elif tag & 7 == 2:
            count = (mip[ptr] & 0x7F) >> 3
            shift = 4
            while mip[ptr] & 0x80:
                ptr += 1
                count += (mip[ptr] & 0x7F) << shift
                shift += 7
            ptr += 1
            if ptr >= n:
                break
            idx = mip[ptr]
            end = min(px + count, total)
            if idx < pal_len:
                p0, p1, p2, p3 = palette[idx, 0], palette[idx, 1], palette[idx, 2], palette[idx, 3]
                for k in range(px, end):
                    out[k, 0] = p0
                    out[k, 1] = p1
                    out[k, 2] = p2
                    out[k, 3] = p3
            px = end
            ptr += 1
        elif tag & 7 == 4:
            count = (mip[ptr] & 0x7F) >> 3
            shift = 4
            while mip[ptr] & 0x80:
                ptr += 1
                count += (mip[ptr] & 0x7F) << shift
                shift += 7
            ptr += 1
            if ptr + 2 > n:
                break
            idx = mip[ptr] | (mip[ptr + 1] << 8)
            end = min(px + count, total)
            if idx < pal_len:
                p0, p1, p2, p3 = palette[idx, 0], palette[idx, 1], palette[idx, 2], palette[idx, 3]
                for k in range(px, end):
                    out[k, 0] = p0
                    out[k, 1] = p1
                    out[k, 2] = p2
                    out[k, 3] = p3
            px = end
            ptr += 2
        else:
            break
    return out


def _lrle_untile(flat, width, height):
    """Пиксели в порядке блоков 4x4 -> построчно."""
    total = width * height
    arr = np.frombuffer(bytes(flat[:total * 4]), dtype=np.uint8)
    if arr.size < total * 4:
        arr = np.concatenate([arr, np.zeros(total * 4 - arr.size, np.uint8)])
    if width % 4 or height % 4:
        return arr.reshape(height, width, 4)
    tiled = arr.reshape(height // 4, width // 4, 4, 4, 4)
    return tiled.transpose(0, 2, 1, 3, 4).reshape(height, width, 4)


def _lrle_v002(mip, width, height, palette):
    """LRLE V002: теги в младших 3 битах, палитра BGRA."""
    if numba is not None:
        mip_np = np.frombuffer(mip, dtype=np.uint8)
        pal_np = palette if palette is not None else np.zeros((0, 4), dtype=np.uint8)
        flat = _numba_lrle_v002(mip_np, width, height, pal_np)
        return _numba_lrle_untile(flat, width, height)

    total = width * height
    out = np.zeros((total, 4), dtype=np.uint8)
    pal_len = len(palette) if palette is not None else 0
    n = len(mip)
    px = 0
    ptr = 0
    while ptr < n and px < total:
        tag = mip[ptr]
        if tag & 3 == 3:
            count, ptr = _vlq(mip, ptr, 2, 5)
            ptr += 1
            take = min(count, total - px)
            avail = min(take, max(0, (n - ptr) // 4))
            if avail:
                chunk = np.frombuffer(mip[ptr:ptr + avail * 4], dtype=np.uint8)
                out[px:px + avail] = chunk.reshape(-1, 4)
            ptr += avail * 4
            px += take
        elif tag & 7 == 6:
            count, ptr = _vlq(mip, ptr, 3, 4)
            ptr += 1
            if ptr + 4 > n:
                break
            color = np.frombuffer(mip[ptr:ptr + 4], dtype=np.uint8)
            end = min(px + count, total)
            out[px:end] = color
            px = end
            ptr += 4
        elif tag & 3 == 1:
            count, ptr = _vlq(mip, ptr, 2, 5)
            ptr += 1
            end = min(px + count, total)
            for k in range(px, end):
                if ptr >= n:
                    break
                idx, ptr = _vlq(mip, ptr, 0, 7)
                ptr += 1
                if idx < pal_len:
                    out[k] = palette[idx]
            px = end
        elif tag & 7 == 2:
            count, ptr = _vlq(mip, ptr, 3, 4)
            ptr += 1
            if ptr >= n:
                break
            idx = mip[ptr]
            end = min(px + count, total)
            if idx < pal_len:
                out[px:end] = palette[idx]
            px = end
            ptr += 1
        elif tag & 7 == 4:
            count, ptr = _vlq(mip, ptr, 3, 4)
            ptr += 1
            if ptr + 2 > n:
                break
            idx = struct.unpack_from('<H', mip, ptr)[0]
            end = min(px + count, total)
            if idx < pal_len:
                out[px:end] = palette[idx]
            px = end
            ptr += 2
        else:
            break
    img = _lrle_untile(out.tobytes(), width, height)
    return img[:, :, [2, 1, 0, 3]].copy()


def _embedded_rle(data, byte_count, ptr):
    """Вложенный байтовый RLE версии 0 (расширение счётчика — один байт)."""
    out = bytearray(byte_count)
    o = 0
    n = len(data)
    while o < byte_count and ptr < n:
        ctl = data[ptr]
        if ctl & 1:
            count = (ctl & 0x7F) >> 1
            if ctl & 0x80:
                ptr += 1
                if ptr >= n:
                    break
                count += data[ptr] << 6
            ptr += 1
            take = min(count, byte_count - o, n - ptr)
            out[o:o + take] = data[ptr:ptr + take]
            ptr += count
            o += take
        elif ctl & 2:
            count = (ctl & 0x7F) >> 2
            if ctl & 0x80:
                ptr += 1
                if ptr >= n:
                    break
                count += data[ptr] << 5
            ptr += 1
            if ptr >= n:
                break
            val = data[ptr]
            ptr += 1
            take = min(count, byte_count - o)
            for i in range(take):
                out[o + i] = val
            o += take
        else:
            count = (ctl & 0x7F) >> 2
            if ctl & 0x80:
                ptr += 1
                if ptr >= n:
                    break
                count += data[ptr] << 5
            ptr += 1
            o += min(count, byte_count - o)
    return out, ptr


def _lrle_v000(mip, width, height):
    """LRLE версии 0: теги в младших 2 битах, тег 3 — планарные каналы."""
    total = width * height
    px_buf = bytearray(total * 4)
    px = 0
    ptr = 0
    n = len(mip)
    while ptr < n and px < total:
        tag = mip[ptr] & 3
        if tag == 1:
            count = mip[ptr] >> 2
            ptr += 1
            take = min(count, total - px, max(0, (n - ptr) // 4))
            px_buf[px * 4:(px + take) * 4] = mip[ptr:ptr + take * 4]
            ptr += count * 4
            px += take
        elif tag == 2:
            count, ptr = _vlq(mip, ptr, 2, 5)
            ptr += 1
            if ptr + 4 > n:
                break
            color = mip[ptr:ptr + 4]
            end = min(px + count, total)
            for k in range(px, end):
                px_buf[k * 4:k * 4 + 4] = color
            px = end
            ptr += 4
        elif tag == 0:
            count, ptr = _vlq(mip, ptr, 2, 5)
            ptr += 1
            px = min(px + count, total)
        else:
            count = mip[ptr] >> 2
            ptr += 1
            planes, ptr = _embedded_rle(mip, count * 4, ptr)
            end = min(px + count, total)
            for i in range(end - px):
                k = (px + i) * 4
                px_buf[k] = planes[i]
                px_buf[k + 1] = planes[i + count]
                px_buf[k + 2] = planes[i + 2 * count]
                px_buf[k + 3] = planes[i + 3 * count]
            px = end
    img = _lrle_untile(px_buf, width, height)
    return img[:, :, [2, 1, 0, 3]].copy()


LRLE_V002 = 0x32303056


def decode_lrle(data):
    """LRLE -> RGBA numpy."""
    if len(data) < 16 or data[:4] != b'LRLE':
        return None
    version = struct.unpack_from('<I', data, 4)[0]
    width, height = struct.unpack_from('<HH', data, 8)
    mip_count = struct.unpack_from('<I', data, 12)[0]
    if width <= 0 or height <= 0 or mip_count <= 0 or mip_count > 32:
        return None
    pos = 16 + mip_count * 4
    offsets = list(struct.unpack_from('<%di' % mip_count, data, 16))
    palette = None
    if version == LRLE_V002:
        if pos + 4 > len(data):
            return None
        count = struct.unpack_from('<I', data, pos)[0]
        pos += 4
        if count > 0x10000 or pos + count * 4 > len(data):
            return None
        palette = np.frombuffer(data[pos:pos + count * 4],
                                dtype=np.uint8).reshape(-1, 4)
        pos += count * 4
    elif version != 0:
        return None
    # Смещения относительны началу данных мипов; берём только мип 0.
    if mip_count > 1:
        mip0_len = offsets[1] - offsets[0]
        if mip0_len <= 0 or pos + mip0_len > len(data):
            mip0_len = len(data) - pos
    else:
        mip0_len = len(data) - pos
    mip0 = data[pos:pos + mip0_len]
    if version == LRLE_V002:
        return _lrle_v002(mip0, width, height, palette)
    return _lrle_v000(mip0, width, height)


def decode_texture(data):
    """Универсальный вход: RLE2/RLES, LRLE, DDS, PNG, JPEG. -> PIL.Image RGBA."""
    if not data or len(data) < 8:
        return None
    head4 = bytes(data[:4])
    if head4 == b'LRLE':
        arr = decode_lrle(data)
        if arr is not None:
            return Image.fromarray(arr, 'RGBA')
    if bytes(data[4:8]) in (b'RLE2', b'RLES'):
        arr = decode_rle(data)
        if arr is not None:
            return Image.fromarray(arr, 'RGBA')
    if head4 == b'DDS ':
        arr = decode_dds(data)
        if arr is not None:
            return Image.fromarray(arr, 'RGBA')
    if data[:8] == PNG_MAGIC or head4[:3] == JPG_MAGIC:
        try:
            return Image.open(BytesIO(bytes(data))).convert('RGBA')
        except Exception:
            pass
    # Некоторые ресурсы несут изображение со смещением.
    for magic in (PNG_MAGIC, JPG_MAGIC, b'DDS '):
        at = data.find(magic)
        if at > 0:
            sub = data[at:]
            if magic == b'DDS ':
                arr = decode_dds(sub)
                if arr is not None:
                    return Image.fromarray(arr, 'RGBA')
            else:
                try:
                    return Image.open(BytesIO(bytes(sub))).convert('RGBA')
                except Exception:
                    pass
    return None


def decode_specular_layer(data):
    """Слой block4 из RLES -> PIL.Image или None."""
    arr = decode_rle(data, want_specular=True)
    return Image.fromarray(arr, 'RGBA') if arr is not None else None


def unpack_normal_map(img):
    """Карта нормалей TS4 -> обычная RGB tangent-space.

    TS4 держит X в канале A, Y в канале G, а Z восстанавливается как
    sqrt(1 - x^2 - y^2). Проверено на корпусе модов: доля корректных
    векторов при такой трактовке 0.76-0.83, при чтении как RGB — 0.30-0.35.

    Незаполненные области карты (нули по всем каналам) заменяются
    нейтральной нормалью [128, 128, 255] — иначе освещение там ломается
    и на прядях волос появляется клетчатый узор.
    """
    if img is None:
        return None
    arr = np.asarray(img.convert('RGBA'), dtype=np.float32)
    norm = arr / 255.0
    x = norm[:, :, 3] * 2.0 - 1.0
    y = norm[:, :, 1] * 2.0 - 1.0
    length_sq = x * x + y * y
    # Пиксель считается незаполненным, если данные заведомо не описывают нормаль:
    #  * все каналы нулевые — область карты не используется;
    #  * вектор вне единичного круга — так нормаль задать нельзя;
    #  * A < 32 даёт x около -1, то есть нормаль смотрит вбок сильнее, чем
    #    возможно на реальной поверхности.
    # Прежний критерий проверял только нули, и 9-27% мусорных пикселей
    # (артефакты сжатия DXT) проходили дальше, давая чешуйчатый узор на ткани.
    empty = (arr[:, :, 0] < 16) & (arr[:, :, 1] < 16) & (arr[:, :, 3] < 16)
    empty |= length_sq > 1.02
    empty |= arr[:, :, 3] < 32
    x = np.clip(x, -1.0, 1.0)
    y = np.clip(y, -1.0, 1.0)
    z = np.sqrt(np.clip(1.0 - np.minimum(length_sq, 1.0), 0.0, 1.0))
    rgb = np.stack([(x + 1.0) * 0.5, (y + 1.0) * 0.5, (z + 1.0) * 0.5], axis=-1)
    out = (rgb * 255.0).astype(np.uint8)
    if empty.any():
        out[empty] = (128, 128, 255)
    return Image.fromarray(out, 'RGB')


def sniff_kind(data):
    """Короткая метка формата для отладки и отчётов."""
    if not data or len(data) < 8:
        return 'empty'
    if data[:8] == PNG_MAGIC:
        return 'PNG'
    if data[:3] == JPG_MAGIC:
        return 'JPEG'
    if data[:4] == b'DDS ':
        return 'DDS:' + bytes(data[84:88]).decode('latin1') if len(data) > 88 else 'DDS'
    if data[:4] == b'LRLE':
        return 'LRLE'
    if bytes(data[4:8]) in (b'RLE2', b'RLES'):
        return bytes(data[4:8]).decode('latin1')
    return 'raw:' + bytes(data[:4]).hex()


def warmup_jit():
    """Прогрев JIT компилятора Numba и кодеков imagecodecs для мгновенного первого отклика без блокировки UI."""
    import time
    if imagecodecs is not None:
        try:
            if hasattr(imagecodecs, 'bcn_decode'):
                _ = imagecodecs.bcn_decode(np.zeros(16, dtype=np.uint8).tobytes(), 1, shape=(4, 4, 4))
        except Exception:
            pass
    if numba is None:
        return
    dummy_data = np.zeros(64, dtype=np.uint8)
    warmup_steps = [
        lambda: _numba_clear_transparent(np.zeros((2, 2, 4), dtype=np.uint8)),
        lambda: _numba_rle_unpack(dummy_data, 0, 0, 0, 0, 0, 0, 0, False, False, 1),
        lambda: _numba_rle_dual_unpack(dummy_data, 0, 0, 0, 0, 0, 0, 0, False, 1),
        lambda: _numba_morton_unswizzle(np.zeros((1, 16), dtype=np.uint8), np.array([0], dtype=np.int32)),
        lambda: _numba_specular_to_roughness(np.zeros((2, 2, 4), dtype=np.uint8), np.zeros((2, 2, 4), dtype=np.uint8), np.zeros((2, 2, 4), dtype=np.uint8)),
        lambda: _numba_lrle_untile(np.zeros((16, 4), dtype=np.uint8), 4, 4),
        lambda: _numba_lrle_v002(dummy_data, 4, 4, np.zeros((0, 4), dtype=np.uint8)),
    ]
    for step in warmup_steps:
        try:
            step()
        except Exception:
            pass
        time.sleep(0.02)  # Уступаем GIL обработчикам HTTP-запросов Flask

# Асинхронный фоновый прогрев, чтобы не задерживать старт сервера
try:
    import threading
    threading.Thread(target=warmup_jit, daemon=True, name="JitWarmupThread").start()
except Exception:
    pass


