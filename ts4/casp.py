"""Парсер ресурса CASP (CAS Part) версий 27–52.

Порядок полей — по TS4SimRipper/CASP.cs. Разбор последовательный, с проверкой
выравнивания: позиция после последнего поля обязана совпасть с началом
таблицы TGI (`tgiPos`), а таблица — закончиться на конце ресурса.
"""

import struct

from . import enums
from .dbpf import ResourceKey


class _Reader(object):
    """Последовательное чтение little-endian."""

    __slots__ = ('b', 'p')

    def __init__(self, data):
        self.b = data
        self.p = 0

    def u8(self):
        v = self.b[self.p]
        self.p += 1
        return v

    def u16(self):
        v = struct.unpack_from('<H', self.b, self.p)[0]
        self.p += 2
        return v

    def u32(self):
        v = struct.unpack_from('<I', self.b, self.p)[0]
        self.p += 4
        return v

    def i32(self):
        v = struct.unpack_from('<i', self.b, self.p)[0]
        self.p += 4
        return v

    def u64(self):
        v = struct.unpack_from('<Q', self.b, self.p)[0]
        self.p += 8
        return v

    def f32(self):
        v = struct.unpack_from('<f', self.b, self.p)[0]
        self.p += 4
        return v

    def skip(self, n):
        self.p += n

    def string7(self):
        """Длина в 7-битной кодировке + строка UTF-16BE."""
        n = 0
        shift = 0
        while True:
            byte = self.b[self.p]
            self.p += 1
            n |= (byte & 0x7F) << shift
            if not byte & 0x80:
                break
            shift += 7
        raw = self.b[self.p:self.p + n]
        self.p += n
        return raw.decode('utf-16-be', 'replace')


class CasPart(object):
    """Разобранная CAS-часть."""

    __slots__ = (
        'version', 'name', 'sort_priority', 'swatch_order', 'outfit_id',
        'material_hash', 'param_flags', 'param_flags2', 'layer_id',
        'exclude_part_flags', 'exclude_modifier_region', 'tags',
        'price', 'title_key', 'desc_key', 'texture_space',
        'body_type', 'body_sub_type', 'age_gender', 'species',
        'pack_id', 'pack_flags', 'swatch_colors', 'buff_res_key',
        'swatch_index', 'voice_effect', 'materials', 'occult',
        'opposite_gender_part', 'fallback_part', 'opacity', 'hue',
        'saturation', 'brightness', 'naked_key', 'parent_key', 'sort_layer',
        'lods', 'slot_keys', 'diffuse_index', 'shadow_index',
        'composition_method', 'region_map_index', 'overrides',
        'normal_map_index', 'specular_index', 'uv_override',
        'emission_index', 'tgis', 'aligned',
    )

    def __init__(self):
        for slot in self.__slots__:
            setattr(self, slot, None)
        self.tags = []
        self.swatch_colors = []
        self.lods = []
        self.slot_keys = []
        self.overrides = []
        self.tgis = []
        self.materials = []
        self.exclude_part_flags = []
        self.aligned = False

    # --- производные свойства ---

    @property
    def body_type_name(self):
        return enums.body_type_name(self.body_type or 0)

    @property
    def body_type_label(self):
        return enums.body_type_ru(self.body_type or 0)

    @property
    def sub_type_name(self):
        return enums.BODY_SUBTYPE.get(self.body_sub_type or 0)

    @property
    def species_name(self):
        return enums.SPECIES.get(self.species or 1, 'Human')

    @property
    def ages(self):
        return enums.ages_from_flags(self.age_gender or 0)

    @property
    def gender(self):
        return enums.gender_from_flags(self.age_gender or 0)

    @property
    def occult_types(self):
        return enums.decode_flags(self.occult or 0, enums.OCCULT_FLAGS)

    @property
    def has_mesh(self):
        return any(lod.get('keys') for lod in self.lods)

    def key_at(self, index):
        """TGI по байтовому индексу, 0 — «не задано»."""
        if not index or index >= len(self.tgis):
            return None
        key = self.tgis[index]
        if key.type == 0 and key.instance == 0:
            return None
        return key

    def texture_keys(self):
        """Роли карт -> TGI по байтовым индексам CASP."""
        roles = (
            ('DiffuseMap', self.diffuse_index),
            ('ShadowMap', self.shadow_index),
            ('NormalMap', self.normal_map_index),
            ('SpecularMap', self.specular_index),
            ('SpecularMask', self.specular_index),
            ('EmissionMap', self.emission_index),
        )
        out = {}
        for role, idx in roles:
            key = self.key_at(idx)
            if key is not None:
                out[role] = key
        return out

    def region_map_key(self):
        """TGI ресурса RegionMap (структура, не текстура)."""
        return self.key_at(self.region_map_index)

    def mesh_keys(self):
        """Ключи GEOM по уровням детализации."""
        out = []
        for lod in self.lods:
            keys = [self.key_at(i) for i in lod.get('keys', ())]
            out.append({
                'level': lod.get('level'),
                'keys': [k for k in keys if k is not None],
                'assets': lod.get('assets', []),
            })
        return out


def parse(data):
    """CASP -> CasPart. Возвращает None при несовпадении структуры."""
    if not data or len(data) < 32:
        return None
    try:
        return _parse_unsafe(data)
    except (struct.error, IndexError, ValueError, UnicodeDecodeError):
        return None


def peek_swatch_order(data):
    """Быстрое чтение только поля swatch_order (u16) из заголовка CASP без полного разбора."""
    if not data or len(data) < 20:
        return 0xFFFF
    try:
        r = _Reader(data)
        r.skip(12)  # version (4) + tgi_pos (4) + presetCount (4)
        n = 0
        shift = 0
        while True:
            byte = r.b[r.p]
            r.p += 1
            n |= (byte & 0x7F) << shift
            if not (byte & 0x80):
                break
            shift += 7
        r.p += n + 4  # UTF-16BE name bytes + sort_priority (f32)
        return r.u16()
    except (struct.error, IndexError):
        return 0xFFFF


def _parse_unsafe(data):
    r = _Reader(data)
    c = CasPart()
    v = c.version = r.u32()
    tgi_pos = r.u32() + 8
    if tgi_pos < 0 or tgi_pos >= len(data):
        return None
    r.u32()  # presetCount, в TS4 не используется
    c.name = r.string7()
    c.sort_priority = r.f32()
    c.swatch_order = r.u16()
    c.outfit_id = r.u32()
    c.material_hash = r.u32()
    c.param_flags = r.u8()
    if v >= 39:
        c.param_flags2 = r.u8()
    if v >= 50:
        c.layer_id = r.u16()
    if v >= 51:
        count = r.i32()
        if count < 0 or count > 256:
            return None
        c.exclude_part_flags = [r.u64() for _ in range(count)]
    else:
        flags = [r.u64()]
        if v >= 41:
            flags.append(r.u64())
        c.exclude_part_flags = flags
    c.exclude_modifier_region = r.u64() if v > 36 else r.u32()
    tag_count = r.i32()
    if tag_count < 0 or tag_count > 8192:
        return None
    tags = []
    for _ in range(tag_count):
        category = r.u16()
        value = r.u32() if v >= 37 else r.u16()
        tags.append((category, value))
    c.tags = tags
    c.price = r.u32()
    c.title_key = r.u32()
    c.desc_key = r.u32()
    if v >= 0x2B:
        r.u32()  # неизвестное поле, добавлено в v43
    c.texture_space = r.u8()
    c.body_type = r.u32()
    c.body_sub_type = r.u32()
    c.age_gender = r.u32()
    if v >= 32:
        c.species = r.u32()
    else:
        c.species = 1
    if v >= 34:
        c.pack_id = r.u16()
        c.pack_flags = r.u8()
        r.skip(9)
    else:
        unused2 = r.u8()
        if unused2 > 0:
            r.u8()
    color_count = r.u8()
    if color_count > 64:
        return None
    colors = []
    for _ in range(color_count):
        argb = r.u32()
        colors.append('#%02X%02X%02X' % ((argb >> 16) & 0xFF,
                                         (argb >> 8) & 0xFF, argb & 0xFF))
    c.swatch_colors = colors
    c.buff_res_key = r.u8()
    c.swatch_index = r.u8()
    if v >= 28:
        c.voice_effect = r.u64()
    if v >= 30:
        used_materials = r.u8()
        if used_materials:
            c.materials = [r.u32(), r.u32(), r.u32()]
    if v >= 31:
        c.occult = r.u32()
    if v >= 0x2E:
        r.u64()  # неизвестное поле, добавлено в v46
    if v >= 38:
        c.opposite_gender_part = r.u64()
    if v >= 39:
        c.fallback_part = r.u64()
    if v >= 44:
        c.opacity = [r.f32(), r.f32()]
        c.hue = [r.f32(), r.f32(), r.f32()]
        c.saturation = [r.f32(), r.f32(), r.f32()]
        c.brightness = [r.f32(), r.f32(), r.f32()]
        if v >= 0x2E:
            r.skip(r.u8())
    return _parse_tail(r, c, v, data, tgi_pos)


def _parse_tail(r, c, v, data, tgi_pos):
    """Меши, ключи текстур и таблица TGI."""
    c.naked_key = r.u8()
    c.parent_key = r.u8()
    c.sort_layer = r.i32()
    lod_count = r.u8()
    if lod_count > 16:
        return None
    lods = []
    for _ in range(lod_count):
        level = r.u8()
        r.u32()  # unused
        asset_count = r.u8()
        if asset_count > 64:
            return None
        assets = []
        for _ in range(asset_count):
            sorting, spec_level, cast_shadow = struct.unpack_from(
                '<iii', r.b, r.p)
            r.skip(12)
            assets.append({'sorting': sorting, 'specLevel': spec_level,
                           'castShadow': cast_shadow})
        key_count = r.u8()
        if key_count > 64:
            return None
        keys = [r.u8() for _ in range(key_count)]
        lods.append({'level': level, 'assets': assets, 'keys': keys})
    c.lods = lods
    slot_count = r.u8()
    if slot_count > 64:
        return None
    c.slot_keys = [r.u8() for _ in range(slot_count)]
    c.diffuse_index = r.u8()
    c.shadow_index = r.u8()
    c.composition_method = r.u8()
    c.region_map_index = r.u8()
    override_count = r.u8()
    if override_count > 64:
        return None
    overrides = []
    for _ in range(override_count):
        region = r.u8()
        layer = r.f32()
        overrides.append({'region': region,
                          'regionName': enums.CAS_REGION.get(region),
                          'layer': layer})
    c.overrides = overrides
    c.normal_map_index = r.u8()
    c.specular_index = r.u8()
    if v >= 27:
        c.uv_override = r.u32()
    if v >= 29:
        c.emission_index = r.u8()
    if v >= 42:
        r.u8()
    if v >= 49:
        r.u8()
    if v >= 52:
        r.u8()
    c.aligned = (r.p == tgi_pos)
    count = data[tgi_pos]
    tgis = []
    for i in range(count):
        at = tgi_pos + 1 + i * 16
        if at + 16 > len(data):
            return None
        # В CASP таблица идёт в порядке IGT: Instance, Group, Type.
        instance = struct.unpack_from('<Q', data, at)[0]
        group, rtype = struct.unpack_from('<II', data, at + 8)
        tgis.append(ResourceKey(rtype, group, instance))
    c.tgis = tgis
    if not c.aligned:
        return None
    if tgi_pos + 1 + count * 16 != len(data):
        return None
    return c


def parse_all(package):
    """Все CAS-части пакета в порядке индекса."""
    out = []
    for entry in package.by_type(enums.T_CASP):
        part = parse(package.read(entry))
        if part is not None:
            out.append((entry, part))
    return out
