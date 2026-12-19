"""RCOL-контейнер, GEOM-меш и MTNF-параметры шейдера.

RCOL: version, publicChunks, external, delayLoad, internalChunkCount,
затем internalChunkCount x TGI (Instance-Group-Type), затем пары (pos, len),
затем данные чанков.

GEOM: tag, version (5, 12-15), tgiOffset/tgiSize, shader, [MTNF],
mergeGroup, sortOrder, vertexCount, формат вершин, вершины, грани, кости, TGI.
"""

import struct

from .dbpf import ResourceKey

GEOM_TAG = b'GEOM'
MTNF_TAG = b'MTNF'
MTRL_TAG = b'MTRL'

# Назначение элемента вершины (MeshFormatFlag).
USAGE_POSITION = 1
USAGE_NORMAL = 2
USAGE_UV = 3
USAGE_BONE_INDICES = 4
USAGE_BONE_WEIGHTS = 5
USAGE_TANGENT = 6
USAGE_COLOR = 7
USAGE_BINORMAL = 8
USAGE_WEIGHT_MAP = 9
USAGE_VERTEX_ID = 10

# Тип данных элемента (MeshFormatDatatype).
DT_FLOAT = 1
DT_BYTE4 = 2
DT_COLOR = 3
DT_UINT = 4

# Параметры шейдера MTNF (FNV-хэши имён).
SHADER_PARAMS = {
    0x6CC0FD85: 'DiffuseMap',
    0x88FE73F4: 'DiffuseMap', # DropShadow texture
    0x6E56548A: 'NormalMap',
    0xAD528A60: 'SpecularMap',
    0xF303D152: 'EmissionMap',
    0xC3FAAC4F: 'AlphaMap',
    0x9205DAA8: 'DetailMap',
    0xAFC3355F: 'uvTranslate',
    0x420520E9: 'uvScale',
    0xB01CBA60: 'AmbientOcclusionMap',
    0xCD869A45: 'MultiplyMap',
    0xF3F22AC4: 'RevealMap',
    0xE19FD579: 'NoiseMap',
    0x6E067554: 'SelfIlluminationMap',
    0x4DC0C8BC: 'OverlayTexture',
    0xD652FADE: 'SpecCompositeTexture',
    0x581835D6: 'ColorRamp',
    0x8EB9BF90: 'DirtOverlay',
    0xD270B6D0: 'DirtOverlay',
    0xB8F05424: 'MaterialLighttex',
    0x117DAC16: 'SpecularMap',
    0x0ABD6B56: 'SpecularMap',
    0xBE73C6E0: 'Specular',
    0xB584DB00: 'Specular',
    0x84F6E0FB: 'HaloRamp',
    0xE90599F6: 'RootColor',
    0xCEBA7E8A: 'SpecularMap',
    0x79C44C9B: 'AmbientOcclusionMap',
    0x48372E62: 'BurnMap',
    0x0C42181A: 'DirtOverlay',
    0xB8EB9DB4: 'MaterialLighttex',
}
# Шейдеры симов (SimShader).
SHADERS = {
    0x00000000: 'None',
    0x548394B9: 'SimSkin',
    0x5EDA9CDE: 'SimGlass',
    0x941695AE: 'SimWings',
    0x9516A357: 'SimGhost',
    0xB9105A6D: 'Phong',
}


def read_tgi_itg(data, pos):
    """TGI в порядке Instance(8) + Type(4) + Group(4) — порядок ITG в s4pi."""
    instance = struct.unpack_from('<Q', data, pos)[0]
    rtype, group = struct.unpack_from('<II', data, pos + 8)
    return ResourceKey(rtype, group, instance)


class RcolChunk(object):
    __slots__ = ('key', 'data')

    def __init__(self, key, data):
        self.key = key
        self.data = data

    @property
    def tag(self):
        return bytes(self.data[:4]) if len(self.data) >= 4 else b''


def parse_rcol(data):
    """RCOL -> список RcolChunk. Возвращает None при неверной структуре."""
    if not data or len(data) < 20:
        return None
    try:
        version = struct.unpack_from('<I', data, 0)[0]
        ext_count = struct.unpack_from('<I', data, 12)[0]
        int_count = struct.unpack_from('<I', data, 16)[0]
        total_count = ext_count + int_count
        if total_count == 0 or total_count > 4096:
            return None
        pos = 20
        keys = []
        for _ in range(total_count):
            keys.append(read_tgi_itg(data, pos))
            pos += 16
        chunks = []
        for i in range(ext_count):
            chunks.append(RcolChunk(keys[i], b''))
        for i in range(int_count):
            offset, length = struct.unpack_from('<II', data, pos)
            pos += 8
            if offset + length > len(data) or length <= 0:
                chunks.append(RcolChunk(keys[ext_count + i], b''))
                continue
            chunks.append(RcolChunk(keys[ext_count + i], data[offset:offset + length]))
        return chunks
    except (struct.error, IndexError):
        return None


def parse_mtnf(data):
    """MTNF/MTRL -> {имя параметра или хэш: значение}."""
    if not data or len(data) < 16:
        return {}
    tag = bytes(data[:4])
    
    # MATD chunks in RCOL often contain MTRL starting at offset 28
    if tag == b'MATD' and len(data) >= 32 and data[28:32] == b'MTRL':
        data = data[28:]
        tag = b'MTRL'

    if tag not in (MTNF_TAG, MTRL_TAG):
        return {}
    try:
        count = struct.unpack_from('<I', data, 12)[0]
        if count > 512:
            return {}
        params = {}
        for i in range(count):
            base = 16 + i * 16
            if base + 16 > len(data):
                break
            name_hash, dtype, cnt, offset = struct.unpack_from('<IIII', data, base)
            name = SHADER_PARAMS.get(name_hash, '0x%08X' % name_hash)
            values = _read_param(data, dtype, cnt, offset)
            if values is not None:
                params[name] = values
        return params
    except (struct.error, IndexError):
        return {}


def _read_param(data, dtype, count, offset):
    """Значение параметра MTNF: float, int или TGI-индекс текстуры."""
    if offset < 0 or count <= 0 or count > 64:
        return None
    base = 16 + offset if offset < 16 else offset
    kind = dtype & 0xFFFF
    try:
        if kind == 1:
            if base + count * 4 > len(data):
                return None
            return list(struct.unpack_from('<%df' % count, data, base))
        if kind in (2, 4):
            if base + count * 4 > len(data):
                return None
            vals = list(struct.unpack_from('<%dI' % count, data, base))
            # If it's a TGI reference, count is 4 (instance low, instance high, type, group)
            if count == 4 and kind == 4:
                instance = (vals[1] << 32) | vals[0]
                return instance
            return vals
    except struct.error:
        return None
    return None


class Geom(object):
    """Разобранный GEOM-чанк."""

    __slots__ = ('version', 'shader', 'shader_name', 'params', 'merge_group',
                 'sort_order', 'positions', 'normals', 'uvs', 'uv2s', 'has_uv2', 'indices',
                 'bones', 'bone_names', 'skin_indices', 'skin_weights', 'tgis', 'vertex_count',
                 'bounds', 'groups', 'materials', 'vertex_ids')

    def __init__(self):
        self.version = 0
        self.shader = 0
        self.shader_name = 'None'
        self.params = {}
        self.merge_group = 0
        self.sort_order = 0
        self.positions = []
        self.normals = []
        self.uvs = []
        self.uv2s = []
        self.has_uv2 = False
        self.indices = []
        self.bones = []
        self.bone_names = []
        self.skin_indices = []
        self.skin_weights = []
        self.tgis = []
        self.vertex_count = 0
        self.bounds = None
        self.groups = []
        self.materials = []
        self.vertex_ids = []

    @property
    def face_count(self):
        return len(self.indices) // 3


def generate_buildmode_mesh(build_type):
    g = Geom()
    g.version = 0x205
    g.shader_name = b'Phong'
    if build_type == 'wall':
        # 3 Vertical planes side-by-side
        # Short (2.1m), Medium (3.0m), Tall (4.0m)
        # Width: 1m each. Total width 3m. Centers at x=-1, 0, 1.
        
        # Segment 0: Short (height 2.1)
        v0 = [
            -1.5, 0.0, 0.0,
            -0.5, 0.0, 0.0,
            -1.5, 2.1, 0.0,
            -0.5, 2.1, 0.0
        ]
        # Segment 1: Medium (height 3.0)
        v1 = [
            -0.5, 0.0, 0.0,
             0.5, 0.0, 0.0,
            -0.5, 3.0, 0.0,
             0.5, 3.0, 0.0
        ]
        # Segment 2: Tall (height 4.0)
        v2 = [
             0.5, 0.0, 0.0,
             1.5, 0.0, 0.0,
             0.5, 4.0, 0.0,
             1.5, 4.0, 0.0
        ]
        
        g.positions = v0 + v1 + v2
        # Normals pointing forward (0, 0, 1)
        g.normals = [0.0, 0.0, 1.0] * 12
        # UVs (Standard 0..1 for each segment)
        uv_seg = [
            0.0, 1.0,
            1.0, 1.0,
            0.0, 0.0,
            1.0, 0.0
        ]
        g.uvs = uv_seg + uv_seg + uv_seg
        # Indices (2 triangles per segment)
        # 0-1-2, 2-1-3
        i0 = [0, 1, 2, 2, 1, 3]
        i1 = [4, 5, 6, 6, 5, 7]
        i2 = [8, 9, 10, 10, 9, 11]
        g.indices = i0 + i1 + i2
        g.vertex_count = 12
        g.bounds = {'minX': -1.5, 'maxX': 1.5, 'minY': 0.0, 'maxY': 4.0, 'minZ': 0.0, 'maxZ': 0.0}
        g.groups = [
            {'start': 0, 'count': 6, 'materialIndex': 0},
            {'start': 6, 'count': 6, 'materialIndex': 1},
            {'start': 12, 'count': 6, 'materialIndex': 2}
        ]
        
    elif build_type == 'floor':
        # Horizontal plane on XZ: 3x3 meters, Y=0
        # Centered at (0,0,0)
        g.positions = [
            -1.5, 0.0,  1.5,
             1.5, 0.0,  1.5,
            -1.5, 0.0, -1.5,
             1.5, 0.0, -1.5
        ]
        # Normals pointing UP (0, 1, 0)
        g.normals = [0.0, 1.0, 0.0] * 4
        # UVs tiled 3x3
        g.uvs = [
            0.0, 3.0,
            3.0, 3.0,
            0.0, 0.0,
            3.0, 0.0
        ]
        g.indices = [0, 1, 2, 2, 1, 3]
        g.vertex_count = 4
        g.bounds = {'minX': -1.5, 'maxX': 1.5, 'minY': 0.0, 'maxY': 0.0, 'minZ': -1.5, 'maxZ': 1.5}
        g.groups = [
            {'start': 0, 'count': 6, 'materialIndex': 0}
        ]
        
    elif build_type == 'terrain':
        # Large terrain patch: 6x6 meters, subtle elevation grid
        # 3x3 vertices (4 quads = 8 triangles)
        coords = [-3.0, 0.0, 3.0]
        pos = []
        norms = []
        uvs = []
        for z in coords:
            for x in coords:
                pos.extend([x, 0.0, z])
                norms.extend([0.0, 1.0, 0.0])
                uvs.extend([(x + 3.0) / 6.0 * 2.0, (z + 3.0) / 6.0 * 2.0])
        g.positions = pos
        g.normals = norms
        g.uvs = uvs
        # Grid indices:
        # 0-1-2
        # 3-4-5
        # 6-7-8
        ind = []
        for r in range(2):
            for c in range(2):
                p0 = r * 3 + c
                p1 = p0 + 1
                p2 = (r + 1) * 3 + c
                p3 = p2 + 1
                ind.extend([p0, p1, p2, p2, p1, p3])
        g.indices = ind
        g.vertex_count = 9
        g.bounds = {'minX': -3.0, 'maxX': 3.0, 'minY': 0.0, 'maxY': 0.0, 'minZ': -3.0, 'maxZ': 3.0}
        g.groups = [
            {'start': 0, 'count': len(ind), 'materialIndex': 0}
        ]
    return g

def parse_geom(data):
    """GEOM-чанк -> Geom. Возвращает None, если структура не сходится."""
    if not data or len(data) < 32 or bytes(data[:4]) != GEOM_TAG:
        return None
    g = Geom()
    try:
        p = 4
        g.version = struct.unpack_from('<I', data, p)[0]
        p += 4
        tgi_offset, tgi_size = struct.unpack_from('<II', data, p)
        tgi_pos = p + tgi_offset
        p += 8
        g.shader = struct.unpack_from('<I', data, p)[0]
        p += 4
        g.shader_name = SHADERS.get(g.shader, '0x%08X' % g.shader)
        if g.shader != 0:
            mtnf_size = struct.unpack_from('<I', data, p)[0]
            p += 4
            if mtnf_size > len(data):
                return None
            g.params = parse_mtnf(data[p:p + mtnf_size])
            p += mtnf_size
        g.merge_group, g.sort_order = struct.unpack_from('<II', data, p)
        p += 8
        vcount = struct.unpack_from('<I', data, p)[0]
        p += 4
        acount = struct.unpack_from('<I', data, p)[0]
        p += 4
        if vcount <= 0 or vcount > 4000000 or acount <= 0 or acount > 32:
            return None
        attrs = []
        stride = 0
        for _ in range(acount):
            usage, dtype, size = struct.unpack_from('<IIB', data, p)
            p += 9
            attrs.append((usage, dtype, size, stride))
            stride += size
        if stride <= 0 or stride > 256:
            return None
        vstart = p
        vend = vstart + vcount * stride
        if vend > len(data):
            return None
        g.vertex_count = vcount
        _read_vertices(g, data, attrs, vstart, stride, vcount)
        p = vend
        struct.unpack_from('<I', data, p)[0]  # faceItems, всегда 1
        p += 4
        index_bytes = data[p]
        p += 1
        index_count = struct.unpack_from('<I', data, p)[0]
        p += 4
        if index_bytes not in (2, 4) or index_count < 0:
            return None
        if p + index_count * index_bytes > len(data):
            return None
        fmt = 'H' if index_bytes == 2 else 'I'
        raw_indices = list(struct.unpack_from('<%d%s' % (index_count, fmt), data, p))
        p += index_count * index_bytes
        if raw_indices and max(raw_indices) >= vcount:
            return None

        # Deduplicate exact duplicate triangles (same vertices in same winding order) to eliminate GPU Z-fighting
        if len(raw_indices) >= 6 and g.positions:
            xs, ys, zs = g.positions[0::3], g.positions[1::3], g.positions[2::3]
            pos_int = [(int(xs[i] * 10000), int(ys[i] * 10000), int(zs[i] * 10000)) for i in range(len(xs))]
            clean_indices = []
            seen_tris = set()
            for f_i in range(0, len(raw_indices), 3):
                i0, i1, i2 = raw_indices[f_i], raw_indices[f_i + 1], raw_indices[f_i + 2]
                if i0 == i1 or i1 == i2 or i0 == i2:
                    continue  # skip degenerate triangles
                p0, p1, p2 = pos_int[i0], pos_int[i1], pos_int[i2]
                tri_key = min((p0, p1, p2), (p1, p2, p0), (p2, p0, p1))
                if tri_key not in seen_tris:
                    seen_tris.add(tri_key)
                    clean_indices.extend([i0, i1, i2])
            g.indices = clean_indices
        else:
            g.indices = raw_indices

        # Чтение таблицы костей (BONE HASHES)
        # В формате Sims 4 GEOM таблица хэшей костей находится перед блоком TGI (в самом конце чанка)
        try:
            from .deformers import BONE_HASH_MAP
            best_hashes = []
            tgi_start = len(data) - tgi_size if (tgi_size >= 16 and len(data) > tgi_size) else len(data)

            # 1. Точный поиск по заголовку количества костей перед блоком TGI
            for shift in (0, 4, 8):
                for count_cand in range(1, 256):
                    bstart = tgi_start - shift - count_cand * 4
                    if bstart < p + 4:
                        break
                    cnt_val = struct.unpack_from('<I', data, bstart - 4)[0]
                    if cnt_val == count_cand:
                        hashes = list(struct.unpack_from('<%dI' % count_cand, data, bstart))
                        matched = sum(1 for h in hashes if h in BONE_HASH_MAP)
                        if matched > 0 and (matched == count_cand or matched * 2 >= count_cand):
                            best_hashes = hashes
                            break
                if best_hashes:
                    break

            # 2. Обратный поиск цепочки хэшей перед tgi_start
            if not best_hashes:
                for align in (0, 2):
                    cur_hashes = []
                    for bpos in range(tgi_start - 4 - align, max(p, tgi_start - 5000), -4):
                        val = struct.unpack_from('<I', data, bpos)[0]
                        if val in BONE_HASH_MAP:
                            cur_hashes.append(val)
                        else:
                            if cur_hashes:
                                rev = list(reversed(cur_hashes))
                                if len(rev) > len(best_hashes):
                                    best_hashes = rev
                                cur_hashes = []
                    if cur_hashes and len(cur_hashes) > len(best_hashes):
                        rev = list(reversed(cur_hashes))
                        if len(rev) > len(best_hashes):
                            best_hashes = rev

            # 3. Если перед TGI не найдено, пробуем прочитать прямо за индексом
            if not best_hashes and p + 4 <= len(data):
                b_cnt = struct.unpack_from('<I', data, p)[0]
                if 0 < b_cnt <= 256 and p + 4 + b_cnt * 4 <= len(data):
                    candidate_hashes = list(struct.unpack_from('<%dI' % b_cnt, data, p + 4))
                    if any(bh in BONE_HASH_MAP for bh in candidate_hashes):
                        best_hashes = candidate_hashes

            if best_hashes:
                g.bones = best_hashes
                g.bone_names = [BONE_HASH_MAP.get(bh, f"b__bone_0x{bh:08x}__") for bh in best_hashes]
        except Exception:
            pass

        if 0 <= tgi_pos <= len(data) - tgi_size and tgi_size >= 16:
            for i in range(tgi_size // 16):
                g.tgis.append(read_tgi_itg(data, tgi_pos + i * 16))
        return g
    except (struct.error, IndexError):
        return None


def _read_vertices(g, data, attrs, vstart, stride, vcount):
    """Позиции, нормали, UV0 (текстура), UV1, VertexID, индексы и веса костей."""
    pos_attr = None
    norm_attr = None
    uv_attr = None
    uv2_attr = None
    id_attr = None
    bone_idx_attr = None
    bone_weight_attr = None

    for usage, dtype, size, offset in attrs:
        if usage == USAGE_POSITION and pos_attr is None:
            pos_attr = (dtype, size, offset)
        elif usage == USAGE_NORMAL and norm_attr is None:
            norm_attr = (dtype, size, offset)
        elif usage == USAGE_UV:
            if uv_attr is None:
                uv_attr = (dtype, size, offset)
            elif uv2_attr is None:
                uv2_attr = (dtype, size, offset)
        elif usage == USAGE_VERTEX_ID and id_attr is None:
            id_attr = (dtype, size, offset)
        elif usage == USAGE_BONE_INDICES and bone_idx_attr is None:
            bone_idx_attr = (dtype, size, offset)
        elif usage == USAGE_BONE_WEIGHTS and bone_weight_attr is None:
            bone_weight_attr = (dtype, size, offset)

    positions = []
    normals = []
    uvs = []
    uv2s = []
    vertex_ids = []
    skin_indices = []
    skin_weights = []

    minx = miny = minz = 1e30
    maxx = maxy = maxz = -1e30

    has_skin = (bone_idx_attr is not None and bone_weight_attr is not None)
    has_uv2 = (uv2_attr is not None)

    # Быстрый векторизованный путь на numpy (в 10-20x быстрее Python-цикла на больших мешах)
    try:
        import numpy as np
        raw_verts = np.frombuffer(data, dtype=np.uint8, count=vcount * stride, offset=vstart).reshape(vcount, stride)

        if pos_attr is not None:
            poff = pos_attr[2]
            pos_arr = np.ascontiguousarray(raw_verts[:, poff:poff + 12]).view('<f4').reshape(vcount, 3)
            g.positions = pos_arr.ravel().tolist()
            mins = pos_arr.min(axis=0)
            maxs = pos_arr.max(axis=0)
            g.bounds = {
                'minX': float(mins[0]), 'maxX': float(maxs[0]),
                'minY': float(mins[1]), 'maxY': float(maxs[1]),
                'minZ': float(mins[2]), 'maxZ': float(maxs[2]),
            }

        if norm_attr is not None:
            noff = norm_attr[2]
            norm_arr = np.ascontiguousarray(raw_verts[:, noff:noff + 12]).view('<f4').reshape(vcount, 3).astype(np.float64)
            nlen = np.sqrt((norm_arr * norm_arr).sum(axis=1, keepdims=True))
            valid = nlen[:, 0] > 1e-5
            out_norm = np.empty_like(norm_arr)
            out_norm[valid] = norm_arr[valid] / nlen[valid]
            out_norm[~valid] = (0.0, 0.0, 1.0)
            g.normals = out_norm.ravel().tolist()

        if uv_attr is not None:
            uoff = uv_attr[2]
            uv_arr = np.ascontiguousarray(raw_verts[:, uoff:uoff + 8]).view('<f4').reshape(vcount, 2).copy()
            uv_arr[:, 1] = 1.0 - uv_arr[:, 1]
            g.uvs = uv_arr.ravel().tolist()

        if uv2_attr is not None:
            u2off = uv2_attr[2]
            uv2_arr = np.ascontiguousarray(raw_verts[:, u2off:u2off + 8]).view('<f4').reshape(vcount, 2)
            g.uv2s = uv2_arr.ravel().tolist()
            g.has_uv2 = len(g.uv2s) == vcount * 2

        if id_attr is not None:
            idoff = id_attr[2]
            g.vertex_ids = np.ascontiguousarray(raw_verts[:, idoff:idoff + 4]).view('<u4').ravel().tolist()

        if has_skin:
            bi_dtype, bi_size, bi_offset = bone_idx_attr
            if bi_dtype == DT_BYTE4 or bi_size == 4:
                bi_arr = raw_verts[:, bi_offset:bi_offset + 4].astype(np.int32)
            elif bi_dtype == DT_UINT or bi_size == 16:
                bi_arr = np.ascontiguousarray(raw_verts[:, bi_offset:bi_offset + 16]).view('<u4').reshape(vcount, 4).astype(np.int32)
            elif bi_size == 8:
                bi_arr = np.ascontiguousarray(raw_verts[:, bi_offset:bi_offset + 8]).view('<u2').reshape(vcount, 4).astype(np.int32)
            else:
                bi_arr = np.zeros((vcount, 4), dtype=np.int32)

            bw_dtype, bw_size, bw_offset = bone_weight_attr
            if bw_dtype == DT_FLOAT or bw_size == 16:
                bw_arr = np.ascontiguousarray(raw_verts[:, bw_offset:bw_offset + 16]).view('<f4').reshape(vcount, 4).astype(np.float64)
            elif bw_dtype == DT_BYTE4 or bw_size == 4:
                bw_arr = raw_verts[:, bw_offset:bw_offset + 4].astype(np.float64) / 255.0
            else:
                bw_arr = np.zeros((vcount, 4), dtype=np.float64)
                bw_arr[:, 0] = 1.0

            w_sum = bw_arr.sum(axis=1, keepdims=True)
            valid_w = w_sum[:, 0] > 0.0001
            bw_norm = np.zeros_like(bw_arr)
            bw_norm[valid_w] = bw_arr[valid_w] / w_sum[valid_w]
            bw_norm[~valid_w] = (1.0, 0.0, 0.0, 0.0)
            bw_norm = np.round(bw_norm, 4)

            g.skin_indices = bi_arr.ravel().tolist()
            g.skin_weights = bw_norm.ravel().tolist()
        return
    except Exception:
        positions.clear()
        normals.clear()
        uvs.clear()
        uv2s.clear()
        vertex_ids.clear()
        skin_indices.clear()
        skin_weights.clear()

    for i in range(vcount):
        base = vstart + i * stride
        if pos_attr is not None:
            x, y, z = struct.unpack_from('<fff', data, base + pos_attr[2])
            positions.append(x)
            positions.append(y)
            positions.append(z)
            if x < minx:
                minx = x
            if x > maxx:
                maxx = x
            if y < miny:
                miny = y
            if y > maxy:
                maxy = y
            if z < minz:
                minz = z
            if z > maxz:
                maxz = z
        if norm_attr is not None:
            nx, ny, nz = struct.unpack_from('<fff', data, base + norm_attr[2])
            nlen = (nx * nx + ny * ny + nz * nz) ** 0.5
            if nlen > 1e-5:
                inv = 1.0 / nlen
                normals.extend([nx * inv, ny * inv, nz * inv])
            else:
                normals.extend([0.0, 0.0, 1.0])
        if uv_attr is not None:
            u, v = struct.unpack_from('<ff', data, base + uv_attr[2])
            uvs.append(u)
            # В glTF/three.js V растёт вверх, в TS4 — вниз.
            uvs.append(1.0 - v)
        if uv2_attr is not None:
            u2, v2 = struct.unpack_from('<ff', data, base + uv2_attr[2])
            uv2s.append(u2)
            uv2s.append(v2)
        if id_attr is not None:
            vid = struct.unpack_from('<I', data, base + id_attr[2])[0]
            vertex_ids.append(vid)

        if has_skin:
            bi_dtype, bi_size, bi_offset = bone_idx_attr
            if bi_dtype == DT_BYTE4 or bi_size == 4:
                b0, b1, b2, b3 = struct.unpack_from('<BBBB', data, base + bi_offset)
            elif bi_dtype == DT_UINT or bi_size == 16:
                b0, b1, b2, b3 = struct.unpack_from('<IIII', data, base + bi_offset)
            elif bi_size == 8:
                b0, b1, b2, b3 = struct.unpack_from('<HHHH', data, base + bi_offset)
            else:
                b0, b1, b2, b3 = 0, 0, 0, 0
            skin_indices.extend([b0, b1, b2, b3])

            bw_dtype, bw_size, bw_offset = bone_weight_attr
            if bw_dtype == DT_FLOAT or bw_size == 16:
                w0, w1, w2, w3 = struct.unpack_from('<ffff', data, base + bw_offset)
            elif bw_dtype == DT_BYTE4 or bw_size == 4:
                b0, b1, b2, b3 = struct.unpack_from('<BBBB', data, base + bw_offset)
                w0, w1, w2, w3 = b0 / 255.0, b1 / 255.0, b2 / 255.0, b3 / 255.0
            else:
                w0, w1, w2, w3 = 1.0, 0.0, 0.0, 0.0

            w_sum = w0 + w1 + w2 + w3
            if w_sum > 0.0001:
                inv = 1.0 / w_sum
                w0, w1, w2, w3 = w0 * inv, w1 * inv, w2 * inv, w3 * inv
            else:
                w0, w1, w2, w3 = 1.0, 0.0, 0.0, 0.0
            skin_weights.extend([round(w0, 4), round(w1, 4), round(w2, 4), round(w3, 4)])

    g.positions = positions
    g.normals = normals
    g.uvs = uvs
    g.has_uv2 = has_uv2 and len(uv2s) == vcount * 2
    g.uv2s = uv2s if g.has_uv2 else []
    g.vertex_ids = vertex_ids

    if has_skin and len(skin_indices) == vcount * 4 and len(skin_weights) == vcount * 4:
        g.skin_indices = skin_indices
        g.skin_weights = skin_weights

    if positions:
        g.bounds = {
            'minX': minx, 'maxX': maxx,
            'minY': miny, 'maxY': maxy,
            'minZ': minz, 'maxZ': maxz,
        }


def geoms_from_resource(data):
    """RCOL-ресурс -> список Geom (обычно один чанк)."""
    chunks = parse_rcol(data)
    if not chunks:
        # Некоторые ресурсы содержат «голый» GEOM без RCOL-обёртки.
        g = parse_geom(data)
        return [g] if g else []
    out = []
    for c in chunks:
        if c.tag == GEOM_TAG:
            g = parse_geom(c.data)
            if g:
                out.append(g)
    return out


def merge_geoms(geoms):
    """Объединение сабмешей в один буфер со сдвигом индексов и скиннингом."""
    if not geoms:
        return None
    if len(geoms) == 1:
        return geoms[0]
    out = Geom()
    out.version = geoms[0].version
    out.shader = geoms[0].shader
    out.shader_name = geoms[0].shader_name
    out.params = geoms[0].params

    has_skinning = any(bool(getattr(g, 'skin_indices', None)) for g in geoms)
    has_uv2 = all(bool(getattr(g, 'has_uv2', False)) for g in geoms) if geoms else False
    out.has_uv2 = has_uv2
    master_bone_names = []
    bone_name_to_master_idx = {}
    if has_skinning:
        for g in geoms:
            bnames = getattr(g, 'bone_names', []) or []
            for bn in bnames:
                if bn not in bone_name_to_master_idx:
                    bone_name_to_master_idx[bn] = len(master_bone_names)
                    master_bone_names.append(bn)
        if not master_bone_names:
            master_bone_names = ["b__ROOT__"]
            bone_name_to_master_idx["b__ROOT__"] = 0
        out.bone_names = master_bone_names

    for g in geoms:
        base = len(out.positions) // 3
        v_len = len(g.positions) // 3
        out.positions.extend(g.positions)
        if len(g.normals) == v_len * 3:
            out.normals.extend(g.normals)
        elif len(g.normals) < v_len * 3:
            out.normals.extend(g.normals)
            out.normals.extend([0.0, 1.0, 0.0] * (v_len - len(g.normals) // 3))
        else:
            out.normals.extend(g.normals[:v_len * 3])
        if len(g.uvs) == v_len * 2:
            out.uvs.extend(g.uvs)
        elif len(g.uvs) < v_len * 2:
            out.uvs.extend(g.uvs)
            out.uvs.extend([0.0, 0.0] * (v_len - len(g.uvs) // 2))
        else:
            out.uvs.extend(g.uvs[:v_len * 2])
        if has_uv2 and hasattr(g, 'uv2s') and g.uv2s:
            out.uv2s.extend(g.uv2s)
        if hasattr(g, 'vertex_ids') and g.vertex_ids:
            out.vertex_ids.extend(g.vertex_ids)
        out.indices.extend(i + base for i in g.indices)
        out.tgis.extend(g.tgis)

        if has_skinning:
            g_indices = getattr(g, 'skin_indices', []) or []
            g_weights = getattr(g, 'skin_weights', []) or []
            g_bnames = getattr(g, 'bone_names', []) or []
            v_cnt = len(g.positions) // 3
            if g_indices and g_weights and len(g_indices) == v_cnt * 4:
                for v_i in range(v_cnt):
                    for k in range(4):
                        local_bone_idx = g_indices[v_i * 4 + k]
                        bname = g_bnames[local_bone_idx] if local_bone_idx < len(g_bnames) else master_bone_names[0]
                        master_idx = bone_name_to_master_idx.get(bname, 0)
                        out.skin_indices.append(master_idx)
                        out.skin_weights.append(g_weights[v_i * 4 + k])
            else:
                for _ in range(v_cnt):
                    out.skin_indices.extend([0, 0, 0, 0])
                    out.skin_weights.extend([1.0, 0.0, 0.0, 0.0])

    out.vertex_count = len(out.positions) // 3
    if out.positions:
        xs = out.positions[0::3]
        ys = out.positions[1::3]
        zs = out.positions[2::3]
        out.bounds = {
            'minX': min(xs), 'maxX': max(xs),
            'minY': min(ys), 'maxY': max(ys),
            'minZ': min(zs), 'maxZ': max(zs),
        }
    return out

def parse_mtst(data):
    """
    Parses MTST chunk and returns a dictionary mapping state_value_hash to a list of target MATD chunk indices.
    Prioritizes state_name_hash == 0 (default / clean visual state) over burnt/dirty states.
    """
    if len(data) < 20:
        return {}
    
    count = struct.unpack_from('<I', data, 16)[0]
    p = 20
    entries = []
    for _ in range(count):
        if p + 12 > len(data):
            break
        chunk_idx, state_name_hash, state_value_hash = struct.unpack_from('<III', data, p)
        chunk_idx &= 0xFFFFFF
        entries.append((chunk_idx, state_name_hash, state_value_hash))
        p += 12
        
    groups = {}
    for chunk_idx, state_name_hash, state_value_hash in entries:
        if state_value_hash not in groups:
            groups[state_value_hash] = []
        groups[state_value_hash].append((chunk_idx, state_name_hash))
        
    result = {}
    for val_hash, target_tuples in groups.items():
        clean_targets = [idx for idx, s_name in target_tuples if s_name == 0]
        if clean_targets:
            result[val_hash] = clean_targets
        else:
            result[val_hash] = [idx for idx, s_name in target_tuples]
            
    return result


# TS4 Glass / Alpha-blended Shaders:
# 0x5EDA9CDE: SimGlass (CAS)
# 0x492ECA7C: GlassForObjects (Build/Buy)
# 0x849CF021: GlassForObjectsTranslucent
# 0x265FFAA1: GlassForRabbitHoles
# 0x52986C62: GlassForFences
# 0x81DD204D: GlassForPortals
# 0xFC5FC212: PhongAlpha (Glass / Transparent objects)
GLASS_SHADERS = (0x5EDA9CDE, 0x492ECA7C, 0x849CF021, 0x265FFAA1, 0x52986C62, 0x81DD204D, 0xFC5FC212)

# TS4 Mirror Shaders:
# 0xA68D9E29: FlatMirror
MIRROR_SHADERS = (0xA68D9E29,)


def extract_modl_swatches(data):
    """
    Extracts swatches from a MODL/MLOD.
    Returns (list of swatches, dict of swatches by val_hash).
    """
    chunks = parse_rcol(data)
    
    modl = None
    modl_chunk_idx = -1
    
    for i, c in enumerate(chunks):
        if c.tag in (b'MODL', b'MLOD'):
            modl = c.data
            modl_chunk_idx = i
            if c.tag == b'MLOD':
                break
            
    if modl is None:
        return [], {}
        
    try:
        list_len = struct.unpack_from('<I', modl, 8)[0]
        offset = 12
        if chunks[modl_chunk_idx].tag == b'MODL':
            if len(modl) >= 36:
                offset = 36  # Skip bounding box
            else:
                return [], {}
            
        submesh_mats = []
        for i in range(list_len):
            if offset + 4 > len(modl): break
            mesh_size = struct.unpack_from('<I', modl, offset)[0]
            mesh_start = offset + 4
            if mesh_start + 28 > len(modl): break
            
            mat_rel = struct.unpack_from('<I', modl, mesh_start + 4)[0] & 0xFFFFFF
            vfmt = struct.unpack_from('<I', modl, mesh_start + 8)[0] & 0xFFFFFF
            
            # Unpack v_count and p_count to apply the same filtering as parse_modl_mesh
            _, _, _, _, v_count, p_count = struct.unpack_from('<Iiiiii', modl, mesh_start + 24)
            
            vrtf_chunk_idx = vfmt + modl_chunk_idx
            is_valid = True
            if v_count <= 0 or p_count <= 0:
                is_valid = False
            elif vrtf_chunk_idx >= len(chunks) or chunks[vrtf_chunk_idx].tag != b'VRTF':
                # vfmt=0 may mean "use nearest VRTF" - search forward but validate VBUF size
                vbuf_idx_sw = struct.unpack_from('<I', modl, mesh_start + 12)[0] & 0xFFFFFF
                vbuf_c_sw = chunks[modl_chunk_idx + vbuf_idx_sw] if (modl_chunk_idx + vbuf_idx_sw) < len(chunks) else None
                vbuf_available = 0
                if vbuf_c_sw:
                    vbuf_hdr = 16 if vbuf_c_sw.data.startswith(b'VBUF') else 0
                    vbuf_available = len(vbuf_c_sw.data) - vbuf_hdr
                fallback_valid = False
                for ci in range(modl_chunk_idx + 1, len(chunks)):
                    if chunks[ci].tag == b'VRTF':
                        candidate_stride = struct.unpack_from('<I', chunks[ci].data, 8)[0]
                        if vbuf_available > 0 and v_count * candidate_stride <= vbuf_available:
                            fallback_valid = True
                        break
                if not fallback_valid:
                    is_valid = False

            if is_valid:
                submesh_mats.append(mat_rel + modl_chunk_idx)
                
            offset += mesh_size + 4
    except Exception as e:
        import logging
        logging.debug(f"Exception in extract_modl_swatches: {e}")
        return [], {}

    # Parse swatches from submeshes
    submesh_swatch_groups = []
    has_mtst = False
    for mat_idx in submesh_mats:
        groups = {}
        if mat_idx < len(chunks):
            c = chunks[mat_idx]
            if c.tag == b'MTST':
                groups = parse_mtst(c.data)
                has_mtst = True
            elif c.tag == b'MATD':
                groups = {0: [mat_idx - modl_chunk_idx]}
        submesh_swatch_groups.append(groups)
        
    if not has_mtst:
        swatch = []
        for mat_idx in submesh_mats:
            tex = {}
            if mat_idx < len(chunks) and chunks[mat_idx].tag == b'MATD':
                tc = chunks[mat_idx]
                params = parse_mtnf(tc.data)
                for k, v in params.items():
                    if isinstance(v, int):
                        tex[k] = v
                if len(tc.data) >= 16:
                    sh = struct.unpack_from('<I', tc.data, 12)[0]
                    if sh in GLASS_SHADERS:
                        tex['isGlass'] = True
                    elif sh in MIRROR_SHADERS:
                        tex['isMirror'] = True
            swatch.append(tex)
        return [swatch], {0: swatch}

    all_val_hashes = set()
    for groups in submesh_swatch_groups:
        all_val_hashes.update(groups.keys())
        
    if not all_val_hashes:
        all_val_hashes = {0}

    swatches_dict = {}
    for vh in all_val_hashes:
        swatch = []
        for sm_idx, groups in enumerate(submesh_swatch_groups):
            targets = groups.get(vh)
            if not targets and 0 in groups:
                targets = groups[0]
            elif not targets and groups:
                targets = list(groups.values())[0]
            else:
                targets = targets if targets else []
                
            tex = {}
            for t in targets:
                target_idx = modl_chunk_idx + t - (modl_chunk_idx if t >= 1000000 else 0) # Adjust if needed
                if target_idx < len(chunks) and chunks[target_idx].tag == b'MATD':
                    params = parse_mtnf(chunks[target_idx].data)
                    for k, v in params.items():
                        if isinstance(v, int):
                            tex[k] = v
                    if len(chunks[target_idx].data) >= 16:
                        sh = struct.unpack_from('<I', chunks[target_idx].data, 12)[0]
                        if sh in GLASS_SHADERS:
                            tex['isGlass'] = True
                        elif sh in MIRROR_SHADERS:
                            tex['isMirror'] = True
            swatch.append(tex)
        swatches_dict[vh] = swatch
        
    return list(swatches_dict.values()), swatches_dict

from collections import OrderedDict
import threading

_extract_modl_swatches_cache = OrderedDict()
_extract_modl_swatches_lock = threading.Lock()
_MAX_MODL_SWATCHES_CACHE = 512


def extract_best_materials(pkg, meshes_to_check, target_mesh=None):
    best_swatches_list = []
    best_swatches_dict = {}
    best_score = -1
    
    check_list = list(meshes_to_check)
    if target_mesh and target_mesh in check_list:
        check_list.remove(target_mesh)
        check_list.insert(0, target_mesh)
        
    for m in check_list:
        m_key = (getattr(pkg, 'path', ''), getattr(pkg, 'mtime', 0), m.key.as_tuple())
        with _extract_modl_swatches_lock:
            cached = _extract_modl_swatches_cache.get(m_key)
            if cached is not None:
                _extract_modl_swatches_cache.move_to_end(m_key)
                swatches_list, swatches_dict = cached
            else:
                swatches_list = None
        if swatches_list is None:
            swatches_list, swatches_dict = extract_modl_swatches(pkg.read(m))
            with _extract_modl_swatches_lock:
                _extract_modl_swatches_cache[m_key] = (swatches_list, swatches_dict)
                _extract_modl_swatches_cache.move_to_end(m_key)
                while len(_extract_modl_swatches_cache) > _MAX_MODL_SWATCHES_CACHE:
                    _extract_modl_swatches_cache.popitem(last=False)
            
        if not swatches_list: continue
        
        valid_count = sum(1 for s in swatches_list if any(s))
        empty_count = sum(1 for s in swatches_list if not any(s))
        
        score = valid_count * 1000 - empty_count
        if score > best_score:
            best_score = score
            best_swatches_list = swatches_list
            best_swatches_dict = swatches_dict
            
    return best_swatches_list, best_swatches_dict


_UV_SCALES_HASH = 0x420520E9  # FNV-1 32-bit of 'UVScales'
_DEFAULT_UV_SCALE = 1.0 / 32767.0


def _read_matd_uv_scales(chunk):
    """Extracts (scaleU, scaleV) from a MATD chunk's MTRL UVScales parameter if present."""
    if chunk is None or chunk.tag != b'MATD':
        return None
    cd = chunk.data
    m_off = cd.find(b'MTRL')
    if m_off < 0 or len(cd) < m_off + 16:
        return None
    try:
        _, _, count = struct.unpack_from('<III', cd, m_off + 4)
        for i in range(count):
            eb = m_off + 16 + i * 16
            if eb + 16 > len(cd):
                break
            nh, _dt, cnt, off = struct.unpack_from('<IIII', cd, eb)
            if nh == _UV_SCALES_HASH and cnt >= 2:
                vb = m_off + off
                if vb + 8 <= len(cd):
                    sx, sy = struct.unpack_from('<ff', cd, vb)
                    if 0.0 < sx < 1.0 and 0.0 < sy < 1.0:
                        return (sx, sy)
    except Exception:
        pass
    return None


def _resolve_submesh_uv_scales(chunks, modl_chunk_idx, mat_rel):
    """Resolves per-submesh (scaleU, scaleV) from MATD or MTST (default state 0 first)."""
    target_idx = modl_chunk_idx + mat_rel
    if 0 <= target_idx < len(chunks):
        mc = chunks[target_idx]
        if mc.tag == b'MATD':
            res = _read_matd_uv_scales(mc)
            if res:
                return res
        elif mc.tag == b'MTST':
            mtst = parse_mtst(mc.data)
            if mtst:
                idx_list = mtst.get(0) or next(iter(mtst.values()), [])
                for ci in idx_list:
                    rel_ci = modl_chunk_idx + ci
                    if 0 <= rel_ci < len(chunks):
                        res = _read_matd_uv_scales(chunks[rel_ci])
                        if res:
                            return res
                    if 0 <= ci < len(chunks):
                        res = _read_matd_uv_scales(chunks[ci])
                        if res:
                            return res
    return (_DEFAULT_UV_SCALE, _DEFAULT_UV_SCALE)


def parse_modl_mesh(data):
    """MODL (RCOL) -> Geom."""
    chunks = parse_rcol(data)
    if not chunks or len(chunks) < 1:
        return None
    
    out = Geom()
    modl = None
    modl_chunk_idx = -1
    
    modl_minx, modl_miny, modl_minz = -1.0, -1.0, -1.0
    modl_maxx, modl_maxy, modl_maxz = 1.0, 1.0, 1.0
    has_modl_bounds = False
    
    for c in chunks:
        if c.tag == b'MODL':
            if len(c.data) >= 36:
                modl_minx, modl_miny, modl_minz, modl_maxx, modl_maxy, modl_maxz = struct.unpack_from('<ffffff', c.data, 12)
                has_modl_bounds = True
            break
            
    for i, c in enumerate(chunks):
        if c.tag in (b'MODL', b'MLOD'):
            modl = c.data
            modl_chunk_idx = i
            if c.tag == b'MLOD':
                break
                
    if modl is None:
        return None
        
    list_len = struct.unpack_from('<I', modl, 8)[0]
    offset = 12
    
    minx = miny = minz = 1e30
    maxx = maxy = maxz = -1e30
    
    import math
    scale = 1.0
    if has_modl_bounds:
        max_bound = max(abs(modl_minx), abs(modl_maxx), abs(modl_miny), abs(modl_maxy), abs(modl_minz), abs(modl_maxz))
        if max_bound > 0:
            scale = float(math.ceil(max_bound))
    
    last_vrtf_c = None
    for i in range(list_len):
        mesh_size = struct.unpack_from('<I', modl, offset)[0]
        mesh_start = offset + 4
        if mesh_start + 24 > len(modl): break
        
        mat_rel = struct.unpack_from('<I', modl, mesh_start + 4)[0] & 0xFFFFFF
        vfmt = struct.unpack_from('<I', modl, mesh_start + 8)[0] & 0xFFFFFF
        vbuf_idx = struct.unpack_from('<I', modl, mesh_start + 12)[0] & 0xFFFFFF
        ibuf_idx = struct.unpack_from('<I', modl, mesh_start + 16)[0] & 0xFFFFFF
        
        _, _, _, _, v_count, p_count = struct.unpack_from('<Iiiiii', modl, mesh_start + 24)
        
        vrtf_c = None
        if v_count > 0 and p_count > 0:
            if (modl_chunk_idx + vfmt) < len(chunks) and chunks[modl_chunk_idx + vfmt].tag == b'VRTF':
                vrtf_c = chunks[modl_chunk_idx + vfmt]
                last_vrtf_c = vrtf_c
            elif last_vrtf_c is not None:
                # vfmt=0 doesn't point to a VRTF; try fallback but validate VBUF size first
                candidate_stride = struct.unpack_from('<I', last_vrtf_c.data, 8)[0]
                vbuf_candidate = chunks[modl_chunk_idx + vbuf_idx]
                vbuf_hdr = 16 if vbuf_candidate.data.startswith(b'VBUF') else 0
                vbuf_available = len(vbuf_candidate.data) - vbuf_hdr
                if v_count * candidate_stride <= vbuf_available:
                    vrtf_c = last_vrtf_c  # VBUF has enough data for this stride
                # else: VBUF too small for borrowed VRTF -> skip this mesh
            else:
                # Try to find any VRTF forward in chunks, with size validation
                for ci in range(modl_chunk_idx + 1, len(chunks)):
                    if chunks[ci].tag == b'VRTF':
                        candidate_stride = struct.unpack_from('<I', chunks[ci].data, 8)[0]
                        vbuf_candidate = chunks[modl_chunk_idx + vbuf_idx]
                        vbuf_hdr = 16 if vbuf_candidate.data.startswith(b'VBUF') else 0
                        if v_count * candidate_stride <= len(vbuf_candidate.data) - vbuf_hdr:
                            vrtf_c = chunks[ci]
                            last_vrtf_c = vrtf_c
                        break

            if vrtf_c is not None:
                vbuf_c = chunks[modl_chunk_idx + vbuf_idx]
                ibuf_c = chunks[modl_chunk_idx + ibuf_idx]
                
                vstart = struct.unpack_from('<I', modl, mesh_start + 24)[0]
                istart = struct.unpack_from('<i', modl, mesh_start + 32)[0]
                
                vbuf_header_size = 16 if vbuf_c.data.startswith(b'VBUF') else 0
                ibuf_header_size = 0
                i_format = 0
                if ibuf_c.data.startswith(b'IBUF'):
                    ibuf_header_size = 16
                    i_format = struct.unpack_from('<I', ibuf_c.data, 8)[0]
                    
                # Determine scale for this submesh from its bounding box
                submesh_scale = scale
                if len(modl) >= mesh_start + 48 + 24:
                    sm_minx, sm_miny, sm_minz, sm_maxx, sm_maxy, sm_maxz = struct.unpack_from('<ffffff', modl, mesh_start + 48)
                    sm_max_bound = max(abs(sm_minx), abs(sm_maxx), abs(sm_miny), abs(sm_maxy), abs(sm_minz), abs(sm_maxz))
                    if sm_max_bound > 0:
                        submesh_scale = float(math.ceil(sm_max_bound))

                stride = struct.unpack_from('<I', vrtf_c.data, 8)[0]
                elem_count = struct.unpack_from('<I', vrtf_c.data, 12)[0]
                
                import itertools
                attrs = []
                p = 16
                for _ in range(elem_count):
                    usage, index, dtype, offset_attr = struct.unpack_from('<BBBB', vrtf_c.data, p)
                    attrs.append((usage, index, dtype, 0, offset_attr))
                    p += 4
                    
                pos_attr = None
                norm_attr = None
                uv_attr = None
                for usage, index, dtype, _, offset_attr in attrs:
                    if dtype == 0: continue
                    if usage == 0 and pos_attr is None:
                        pos_attr = (dtype, offset_attr)
                    elif usage == 1 and norm_attr is None:
                        norm_attr = (dtype, offset_attr)
                    elif usage == 2 and (index == 0 or uv_attr is None):
                        uv_attr = (dtype, offset_attr)
                        
                vbuf_data = vbuf_c.data
                base_idx = len(out.positions) // 3
                
                if v_count > 0:
                    vbuf_mv = memoryview(vbuf_c.data)[vbuf_header_size + vstart : vbuf_header_size + vstart + v_count * stride]
                    
                    if pos_attr is not None:
                        dtype, offset_attr = pos_attr
                        if dtype == 7:
                            mv_h = vbuf_mv.cast('h')
                            stride_h = stride // 2
                            off_h = offset_attr // 2
                            X = mv_h[off_h :: stride_h]
                            Y = mv_h[off_h + 1 :: stride_h]
                            Z = mv_h[off_h + 2 :: stride_h]
                            scaled = [(x/32767.0)*submesh_scale for x in itertools.chain.from_iterable(zip(X, Y, Z))]
                            out.positions.extend(scaled)
                            if len(X) > 0:
                                minx, maxx = min(minx, min(X)/32767.0*submesh_scale), max(maxx, max(X)/32767.0*submesh_scale)
                                miny, maxy = min(miny, min(Y)/32767.0*submesh_scale), max(maxy, max(Y)/32767.0*submesh_scale)
                                minz, maxz = min(minz, min(Z)/32767.0*submesh_scale), max(maxz, max(Z)/32767.0*submesh_scale)
                        elif dtype == 2:
                            mv_f = vbuf_mv.cast('f')
                            stride_f = stride // 4
                            off_f = offset_attr // 4
                            X = mv_f[off_f :: stride_f]
                            Y = mv_f[off_f + 1 :: stride_f]
                            Z = mv_f[off_f + 2 :: stride_f]
                            out.positions.extend(itertools.chain.from_iterable(zip(X, Y, Z)))
                            if len(X) > 0:
                                minx, maxx = min(minx, min(X)), max(maxx, max(X))
                                miny, maxy = min(miny, min(Y)), max(maxy, max(Y))
                                minz, maxz = min(minz, min(Z)), max(maxz, max(Z))
                                
                    if norm_attr is not None:
                        dtype, offset_attr = norm_attr
                        if dtype == 8:
                            mv_b = vbuf_mv.cast('B')
                            stride_b = stride
                            off_b = offset_attr
                            NX = mv_b[off_b :: stride_b]
                            NY = mv_b[off_b + 1 :: stride_b]
                            NZ = mv_b[off_b + 2 :: stride_b]
                            out.normals.extend([(n-128)/127.0 for n in itertools.chain.from_iterable(zip(NX, NY, NZ))])
                        elif dtype == 2:
                            mv_f = vbuf_mv.cast('f')
                            stride_f = stride // 4
                            off_f = offset_attr // 4
                            NX = mv_f[off_f :: stride_f]
                            NY = mv_f[off_f + 1 :: stride_f]
                            NZ = mv_f[off_f + 2 :: stride_f]
                            out.normals.extend(itertools.chain.from_iterable(zip(NX, NY, NZ)))
                            
                    if uv_attr is not None:
                        dtype, offset_attr = uv_attr
                        if dtype == 6:
                            uv_scale_u, uv_scale_v = _resolve_submesh_uv_scales(chunks, modl_chunk_idx, mat_rel)
                            mv_h = vbuf_mv.cast('h')
                            stride_h = stride // 2
                            off_h = offset_attr // 2
                            U = mv_h[off_h :: stride_h]
                            V = mv_h[off_h + 1 :: stride_h]
                            out.uvs.extend(itertools.chain.from_iterable(zip((u * uv_scale_u for u in U), (1.0 - v * uv_scale_v for v in V))))
                        elif dtype == 0 or dtype == 1:
                            mv_f = vbuf_mv.cast('f')
                            stride_f = stride // 4
                            off_f = offset_attr // 4
                            U = mv_f[off_f :: stride_f]
                            V = mv_f[off_f + 1 :: stride_f]
                            out.uvs.extend(itertools.chain.from_iterable(zip(U, (1.0 - v for v in V))))

                    # Keep normals and UVs strictly aligned with positions even if a submesh lacks them
                    # (e.g. dropshadow/occluder quads with uv_attr=None or unsupported dtype).
                    total_v = len(out.positions) // 3
                    if len(out.normals) < total_v * 3:
                        out.normals.extend([0.0, 1.0, 0.0] * (total_v - len(out.normals) // 3))
                    elif len(out.normals) > total_v * 3:
                        del out.normals[total_v * 3:]
                    if len(out.uvs) < total_v * 2:
                        out.uvs.extend([0.0, 0.0] * (total_v - len(out.uvs) // 2))
                    elif len(out.uvs) > total_v * 2:
                        del out.uvs[total_v * 2:]
                        
                ibuf_data = ibuf_c.data
                decoded_indices = []
                if i_format == 3:
                    num_indices = (len(ibuf_data) - ibuf_header_size) // 4
                    if num_indices > 0:
                        raw_indices = struct.unpack_from('<%dI' % num_indices, ibuf_data, ibuf_header_size)
                        curr = 0
                        for v in raw_indices:
                            signed_v = v if v < 2147483648 else v - 4294967296
                            curr += signed_v
                            decoded_indices.append(curr)
                elif i_format == 1:
                    num_indices = (len(ibuf_data) - ibuf_header_size) // 2
                    if num_indices > 0:
                        raw_indices = struct.unpack_from('<%dH' % num_indices, ibuf_data, ibuf_header_size)
                        curr = 0
                        for v in raw_indices:
                            signed_v = v if v < 32768 else v - 65536
                            curr += signed_v
                            decoded_indices.append(curr)
                else:
                    # fallback to 16-bit raw for other formats (like 0 or 2, though 2 might be 32-bit raw)
                    num_indices = (len(ibuf_data) - ibuf_header_size) // 2
                    if num_indices > 0:
                        raw_indices = struct.unpack_from('<%dH' % num_indices, ibuf_data, ibuf_header_size)
                        decoded_indices = list(raw_indices)
                
                if decoded_indices:
                    
                    start_idx = istart
                    end_idx = istart + p_count * 3
                    if start_idx >= 0 and end_idx <= len(decoded_indices):
                        indices_slice = decoded_indices[start_idx:end_idx]
                        
                        shifted_indices = []
                        max_idx = len(out.positions) // 3
                        for k in range(0, len(indices_slice), 3):
                            if k + 2 < len(indices_slice):
                                i1 = indices_slice[k] + base_idx
                                i2 = indices_slice[k+1] + base_idx
                                i3 = indices_slice[k+2] + base_idx
                                if i1 < max_idx and i2 < max_idx and i3 < max_idx:
                                    # Keep Sims 4 CCW winding so FrontSide faces outward (matches stored normals).
                                    shifted_indices.extend([i1, i2, i3])
                        
                        group_start = len(out.indices)
                        out.indices.extend(shifted_indices)
                        
                        group_mat_idx = len(out.materials)
                        out.groups.append({
                            'start': group_start,
                            'count': len(shifted_indices),
                            'materialIndex': group_mat_idx
                        })
                        out.materials.append({
                            'transparent': False,
                            'opacity': 1.0,
                            'has_uvs': uv_attr is not None
                        })
                        
        offset += mesh_size + 4

    out.vertex_count = len(out.positions) // 3
    if out.positions:
        out.bounds = {
            'minX': minx, 'maxX': maxx,
            'minY': miny, 'maxY': maxy,
            'minZ': minz, 'maxZ': maxz,
        }

    return out


def _fast_geom_chunk_stats(data):
    """Быстрое извлечение (vertex_count, face_count) из бинарного чанка GEOM без распаковки вершин."""
    if not data or len(data) < 32 or bytes(data[:4]) != GEOM_TAG:
        return 0, 0
    try:
        p = 16  # version(4) + tgi_offset(4) + tgi_size(4) after 'GEOM'(4)
        shader = struct.unpack_from('<I', data, p)[0]
        p += 4
        if shader != 0:
            if p + 4 > len(data):
                return 0, 0
            mtnf_size = struct.unpack_from('<I', data, p)[0]
            p += 4 + mtnf_size
            if p > len(data):
                return 0, 0
        p += 8  # merge_group(4), sort_order(4)
        if p + 8 > len(data):
            return 0, 0
        vcount, acount = struct.unpack_from('<II', data, p)
        p += 8
        if vcount <= 0 or vcount > 4000000 or acount <= 0 or acount > 32:
            return 0, 0
        if p + acount * 9 > len(data):
            return 0, 0
        stride = 0
        for i in range(acount):
            stride += data[p + i * 9 + 8]
        if stride <= 0 or stride > 256:
            return 0, 0
        p += acount * 9 + vcount * stride
        if p + 9 > len(data):
            return 0, 0
        _, index_bytes, index_count = struct.unpack_from('<IBI', data, p)
        if index_bytes not in (2, 4) or index_count < 0:
            return 0, 0
        return int(vcount), int(index_count // 3)
    except Exception:
        return 0, 0


def fast_geom_poly_stats(raw_bytes):
    """Возвращает (vertex_count, face_count) для ресурса GEOM (0x015A1849)."""
    if not raw_bytes or len(raw_bytes) < 32:
        return 0, 0
    if raw_bytes[:4] == GEOM_TAG:
        return _fast_geom_chunk_stats(raw_bytes)
    chunks = parse_rcol(raw_bytes)
    if not chunks:
        return 0, 0
    tot_v = 0
    tot_f = 0
    for c in chunks:
        if c.tag == GEOM_TAG:
            vc, fc = _fast_geom_chunk_stats(c.data)
            tot_v += vc
            tot_f += fc
    return tot_v, tot_f


def fast_modl_poly_stats(raw_bytes):
    """Возвращает (vertex_count, face_count) для ресурса MODL/MLOD (0x01661233 / 0x01D10F34) по заголовкам сабмешей."""
    if not raw_bytes or len(raw_bytes) < 32:
        return 0, 0
    chunks = parse_rcol(raw_bytes)
    if not chunks:
        return 0, 0
    modl = None
    for c in chunks:
        if c.tag in (b'MODL', b'MLOD'):
            modl = c.data
            if c.tag == b'MLOD':
                break
    if not modl or len(modl) < 12:
        return 0, 0
    try:
        list_len = struct.unpack_from('<I', modl, 8)[0]
        if list_len <= 0 or list_len > 2048:
            return 0, 0
        offset = 12
        tot_v = 0
        tot_f = 0
        for _ in range(list_len):
            if offset + 4 > len(modl):
                break
            mesh_size = struct.unpack_from('<I', modl, offset)[0]
            mesh_start = offset + 4
            if mesh_start + 48 <= len(modl):
                _, _, _, _, v_count, p_count = struct.unpack_from('<Iiiiii', modl, mesh_start + 24)
                if 0 < v_count <= 4000000 and 0 < p_count <= 4000000:
                    tot_v += int(v_count)
                    tot_f += int(p_count)
            if mesh_size <= 0:
                break
            offset += mesh_size + 4
        return tot_v, tot_f
    except Exception:
        return 0, 0

