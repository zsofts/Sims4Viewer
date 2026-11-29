import struct
import numpy as np
from PIL import Image


def prepare_tattoo_image(image, alpha_threshold=4, bleed_radius=16):
    """
    Устраняет грязь и пиксельные пятна на границах татуировок/наложений:
    1. Отсекает микрошум прозрачности (alpha < alpha_threshold -> 0).
    2. Расширяет цвет непрозрачных пикселей в окружающую прозрачную область (Color Bleed / Alpha Dilation).
       Это предотвращает темные каймы (dark halos) и артефакты билинейной фильтрации на GPU в Sims 4.
    """
    if image is None:
        return None
    if isinstance(image, np.ndarray):
        arr = image.copy()
    else:
        arr = np.array(image.convert('RGBA')).copy()

    if arr.ndim != 3 or arr.shape[2] != 4:
        return Image.fromarray(arr) if isinstance(image, np.ndarray) else image

    alpha = arr[:, :, 3]

    # 1. Подавление субпиксельного шума альфа-канала
    if alpha_threshold > 0:
        arr[alpha < alpha_threshold, 3] = 0
        alpha = arr[:, :, 3]

    mask = alpha > 0
    if not np.any(mask) or np.all(mask):
        return Image.fromarray(arr, 'RGBA')

    h, w = arr.shape[:2]
    rows = np.any(mask, axis=1)
    cols = np.any(mask, axis=0)
    rmin, rmax = np.where(rows)[0][[0, -1]]
    cmin, cmax = np.where(cols)[0][[0, -1]]

    pad = bleed_radius * 2
    rmin = max(0, rmin - pad)
    rmax = min(h, rmax + pad + 1)
    cmin = max(0, cmin - pad)
    cmax = min(w, cmax + pad + 1)

    sub_mask = mask[rmin:rmax, cmin:cmax]
    sub_rgb = arr[rmin:rmax, cmin:cmax, :3]

    try:
        from scipy.ndimage import distance_transform_edt
        indices = distance_transform_edt(~sub_mask, return_distances=False, return_indices=True)
        dilated_rgb = sub_rgb[indices[0], indices[1]]
        arr[rmin:rmax, cmin:cmax, :3] = dilated_rgb
    except Exception:
        pass

    return Image.fromarray(arr, 'RGBA')


def encode_dxt5(image):
    # image is PIL Image
    w, h = image.size
    
    # Pad to multiple of 4
    pad_w = (w + 3) & ~3
    pad_h = (h + 3) & ~3
    
    if w != pad_w or h != pad_h:
        padded = Image.new('RGBA', (pad_w, pad_h), (0,0,0,0))
        padded.paste(image, (0,0))
        image = padded
        w, h = pad_w, pad_h
        
    img_data = np.array(image)
    blocks_y = h // 4
    blocks_x = w // 4
    N = blocks_y * blocks_x
    
    blocks = img_data.reshape(blocks_y, 4, blocks_x, 4, 4).transpose(0, 2, 1, 3, 4).reshape(N, 16, 4)
    
    alphas = blocks[:, :, 3].astype(np.float32)
    max_a = np.max(alphas, axis=1)
    min_a = np.min(alphas, axis=1)
    
    alpha_out = np.zeros((N, 8), dtype=np.uint8)
    alpha_out[:, 0] = max_a
    alpha_out[:, 1] = min_a
    
    range_a = max_a - min_a
    range_a[range_a == 0] = 1.0 
    
    # Точный расчет 8-значной палитры DXT5 по расстоянию argmin (устраняет скачки малых альфа-значений)
    step_k = np.clip(np.round((alphas - min_a[:, None]) * 7.0 / range_a[:, None]), 0, 7).astype(int)
    alpha_lookup = np.array([1, 7, 6, 5, 4, 3, 2, 0], dtype=np.uint64)
    idx = alpha_lookup[step_k]
    idx[range_a == 1.0] = 0
    
    packed_a = np.zeros(N, dtype=np.uint64)
    for i in range(16):
        packed_a |= (idx[:, i] << (3 * i))
        
    alpha_out[:, 2] = (packed_a & 0xFF).astype(np.uint8)
    alpha_out[:, 3] = ((packed_a >> 8) & 0xFF).astype(np.uint8)
    alpha_out[:, 4] = ((packed_a >> 16) & 0xFF).astype(np.uint8)
    alpha_out[:, 5] = ((packed_a >> 24) & 0xFF).astype(np.uint8)
    alpha_out[:, 6] = ((packed_a >> 32) & 0xFF).astype(np.uint8)
    alpha_out[:, 7] = ((packed_a >> 40) & 0xFF).astype(np.uint8)
    
    color_out = np.zeros((N, 8), dtype=np.uint8)
    active = np.where(max_a > 0)[0]
    
    if len(active) > 0:
        rgb = blocks[active, :, :3].astype(np.float32) 
        
        diffs = rgb[:, :, None, :] - rgb[:, None, :, :] 
        dists = np.sum(diffs**2, axis=-1) 
        
        dists_flat = dists.reshape(len(active), 256)
        max_idx = np.argmax(dists_flat, axis=1)
        i = max_idx // 16
        j = max_idx % 16
        
        max_c = rgb[np.arange(len(active)), i] 
        min_c = rgb[np.arange(len(active)), j] 
        
        def to_rgb565(c):
            return (((c[:, 0].astype(np.uint16) >> 3) << 11) | 
                    ((c[:, 1].astype(np.uint16) >> 2) << 5) | 
                     (c[:, 2].astype(np.uint16) >> 3))
                     
        c0 = to_rgb565(max_c)
        c1 = to_rgb565(min_c)
        
        swap = c0 < c1
        c0[swap], c1[swap] = c1[swap], c0[swap]
        
        c_out = np.zeros((len(active), 8), dtype=np.uint8)
        c_out[:, 0] = c0 & 0xFF
        c_out[:, 1] = (c0 >> 8) & 0xFF
        c_out[:, 2] = c1 & 0xFF
        c_out[:, 3] = (c1 >> 8) & 0xFF
        
        r0 = (c0 >> 11) << 3
        g0 = ((c0 >> 5) & 0x3F) << 2
        b0 = (c0 & 0x1F) << 3
        
        r1 = (c1 >> 11) << 3
        g1 = ((c1 >> 5) & 0x3F) << 2
        b1 = (c1 & 0x1F) << 3
        
        p0 = np.stack([r0, g0, b0], axis=1) 
        p1 = np.stack([r1, g1, b1], axis=1)
        p2 = (2 * p0 + p1) // 3
        p3 = (p0 + 2 * p1) // 3
        
        palette = np.stack([p0, p1, p2, p3], axis=1) 
        
        diffs_pal = rgb[:, :, None, :] - palette[:, None, :, :] 
        dists_pal = np.sum(diffs_pal**2, axis=-1) 
        color_idx = np.argmin(dists_pal, axis=2).astype(np.uint32) 
        
        packed_c = np.zeros(len(active), dtype=np.uint32)
        for k in range(16):
            packed_c |= (color_idx[:, k] << (2 * k))
            
        c_out[:, 4] = packed_c & 0xFF
        c_out[:, 5] = (packed_c >> 8) & 0xFF
        c_out[:, 6] = (packed_c >> 16) & 0xFF
        c_out[:, 7] = (packed_c >> 24) & 0xFF
        
        color_out[active] = c_out
    
    out = np.concatenate([alpha_out, color_out], axis=1).reshape(-1)
    return bytearray(out)


def create_rle2(image):
    # Предобработка: устранение микрошума альфы и цветовая дилатация (Color Bleed)
    image = prepare_tattoo_image(image, alpha_threshold=4, bleed_radius=16)
    w, h = image.size
    
    commandData = bytearray()
    block0Data = bytearray()
    mip_count = 0
    curr = image
    
    # We will accumulate data for each mipmap separately
    commands_arr = []
    b0_arr = []
    b1_arr = []
    b2_arr = []
    b3_arr = []
    
    while True:
        mip_count += 1
        dxt_data = encode_dxt5(curr)
        num_blocks = len(dxt_data) // 16
        
        offset = 0
        cmd_mip = bytearray()
        b0_mip = bytearray()
        b1_mip = bytearray()
        b2_mip = bytearray()
        b3_mip = bytearray()
        
        while offset < num_blocks:
            transparentCount = 0
            while transparentCount < 0x3FFF and offset + transparentCount < num_blocks:
                idx = (offset + transparentCount) * 16
                max_a = dxt_data[idx]
                min_a = dxt_data[idx+1]
                if max_a == 0 and min_a == 0:
                    transparentCount += 1
                else:
                    break
            if transparentCount > 0:
                cmd = (transparentCount << 2) | 0
                cmd_mip.extend(struct.pack('<H', cmd))
                offset += transparentCount
                continue

            opaqueCount = 0
            while opaqueCount < 0x3FFF and offset + opaqueCount < num_blocks:
                idx = (offset + opaqueCount) * 16
                max_a = dxt_data[idx]
                min_a = dxt_data[idx+1]
                if max_a == 255 and min_a == 255:
                    opaqueCount += 1
                else:
                    break
            if opaqueCount > 0:
                for i in range(opaqueCount):
                    idx = (offset + i) * 16
                    b2_mip.extend(dxt_data[idx+8:idx+12])
                    b3_mip.extend(dxt_data[idx+12:idx+16])
                cmd = (opaqueCount << 2) | 2  # MODE 2 IS OPAQUE!
                cmd_mip.extend(struct.pack('<H', cmd))
                offset += opaqueCount
                continue

            mixedCount = 0
            while mixedCount < 0x3FFF and offset + mixedCount < num_blocks:
                idx = (offset + mixedCount) * 16
                max_a = dxt_data[idx]
                min_a = dxt_data[idx+1]
                if (max_a == 0 and min_a == 0) or (max_a == 255 and min_a == 255):
                    break
                mixedCount += 1
            if mixedCount > 0:
                for i in range(mixedCount):
                    idx = (offset + i) * 16
                    b0_mip.extend(dxt_data[idx:idx+2]) # ONLY 2 BYTES FOR b0
                    b1_mip.extend(dxt_data[idx+2:idx+8]) # 6 BYTES FOR b1
                    b2_mip.extend(dxt_data[idx+8:idx+12])
                    b3_mip.extend(dxt_data[idx+12:idx+16])
                cmd = (mixedCount << 2) | 1  # MODE 1 IS MIXED!
                cmd_mip.extend(struct.pack('<H', cmd))
                offset += mixedCount
                
        commands_arr.append(cmd_mip)
        b0_arr.append(b0_mip)
        b1_arr.append(b1_mip)
        b2_arr.append(b2_mip)
        b3_arr.append(b3_mip)
                
        cw, ch = curr.size
        if cw == 1 and ch == 1:
            break
        nw = max(1, cw // 2)
        nh = max(1, ch // 2)
        curr = curr.resize((nw, nh), Image.Resampling.BILINEAR)
        curr = prepare_tattoo_image(curr, alpha_threshold=1, bleed_radius=4)
        
    # Now build the absolute offsets and payload
    header = bytearray(16)
    header[0:4] = b'DXT5'
    header[4:8] = b'RLE2'
    header[8:10] = struct.pack('<H', w)
    header[10:12] = struct.pack('<H', h)
    header[12:14] = struct.pack('<H', mip_count)
    header[14:16] = struct.pack('<H', 0)
    
    mip_headers = bytearray()
    payload = bytearray()
    
    current_offset = 16 + mip_count * 20
    
    # 1. Commands
    cmd_offsets = []
    for cmd in commands_arr:
        cmd_offsets.append(current_offset)
        payload.extend(cmd)
        current_offset += len(cmd)
        
    # 2. Block 2
    b2_offsets = []
    for b2 in b2_arr:
        b2_offsets.append(current_offset)
        payload.extend(b2)
        current_offset += len(b2)
        
    # 3. Block 3
    b3_offsets = []
    for b3 in b3_arr:
        b3_offsets.append(current_offset)
        payload.extend(b3)
        current_offset += len(b3)
        
    # 4. Block 0
    b0_offsets = []
    for b0 in b0_arr:
        b0_offsets.append(current_offset)
        payload.extend(b0)
        current_offset += len(b0)
        
    # 5. Block 1
    b1_offsets = []
    for b1 in b1_arr:
        b1_offsets.append(current_offset)
        payload.extend(b1)
        current_offset += len(b1)
        
    for i in range(mip_count):
        mip_headers.extend(struct.pack('<IIIII', cmd_offsets[i], b2_offsets[i], b3_offsets[i], b0_offsets[i], b1_offsets[i]))
    
    res = bytearray()
    res.extend(header)
    res.extend(mip_headers)
    res.extend(payload)
    return res
