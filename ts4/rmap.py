"""RegionMap (0xAC16FBEC) — связь регионов CAS-части с мешами.

Это не растр: RCOL-обёртка содержит блоки «регион + слой + список ключей GEOM».
Структура по TS4SimRipper/RegionMap.cs.
"""

import struct

from . import enums
from .rcol import read_tgi_itg


def parse(data):
    """RegionMap -> {'version', 'blocks': [...]} или None."""
    if not data or len(data) < 24:
        return None
    try:
        pos = 0
        struct.unpack_from('<I', data, pos)[0]  # contextVersion, обычно 3
        pos += 4
        public_count, external_count, delay_count = struct.unpack_from(
            '<III', data, pos)
        pos += 12
        obj_count = struct.unpack_from('<I', data, pos)[0]
        pos += 4
        total_keys = public_count + external_count + delay_count
        if total_keys > 4096 or obj_count > 256:
            return None
        pos += total_keys * 16
        objects = []
        for _ in range(obj_count):
            offset, length = struct.unpack_from('<II', data, pos)
            pos += 8
            objects.append((offset, length))
        if not objects:
            return None
        offset, length = objects[0]
        if offset + length > len(data):
            return None
        return _parse_payload(data, offset)
    except (struct.error, IndexError):
        return None


def _parse_payload(data, pos):
    """Блок данных: version, meshBlockCount, затем блоки."""
    version = struct.unpack_from('<i', data, pos)[0]
    pos += 4
    block_count = struct.unpack_from('<i', data, pos)[0]
    pos += 4
    if block_count < 0 or block_count > 1024:
        return None
    blocks = []
    for _ in range(block_count):
        if pos + 13 > len(data):
            break
        region = struct.unpack_from('<I', data, pos)[0]
        pos += 4
        layer = struct.unpack_from('<f', data, pos)[0]
        pos += 4
        is_replacement = data[pos]
        pos += 1
        key_count = struct.unpack_from('<I', data, pos)[0]
        pos += 4
        if key_count > 512 or pos + key_count * 16 > len(data):
            break
        keys = []
        for i in range(key_count):
            keys.append(read_tgi_itg(data, pos))
            pos += 16
        blocks.append({
            'region': region,
            'regionName': enums.CAS_REGION.get(region, 'Unknown(%d)' % region),
            'layer': layer,
            'isReplacement': bool(is_replacement),
            'keys': keys,
        })
    return {'version': version, 'blocks': blocks}


def summary(data):
    """Компактное описание для API: регионы, слои и число мешей."""
    parsed = parse(data)
    if not parsed:
        return None
    return {
        'version': parsed['version'],
        'regions': [
            {
                'region': b['regionName'],
                'layer': round(b['layer'], 4),
                'isReplacement': b['isReplacement'],
                'meshCount': len(b['keys']),
            }
            for b in parsed['blocks']
        ],
    }
