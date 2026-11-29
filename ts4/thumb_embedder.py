# -*- coding: utf-8 -*-
"""
ts4.thumb_embedder
Встраивание превью миниатюр в файлы .package The Sims 4:
- Для объектов (Build/Buy): разрешение 128x128 px (и мип-размеры 116, 78, 64, 32),
  ресурс 0x3C2A8647 (Buy Build Thumbnail) ТОЛЬКО в первую раскраску (primary COBJ).
- Для CAS-предметов: разрешение 104x148 px, ресурс 0x3C1AF1F2 (CAS Part Thumbnail)
  ТОЛЬКО в первую раскраску (primary CASP).
- Формат миниатюр: Sims 4 JNG (JFIF JPEG с метатегом ALFA для прозрачности),
  полностью совместимый с Sims 4 Studio и игровым движком TS4.
"""
import os
import io
import base64
import struct
from PIL import Image

from . import dbpf
from . import enums
from . import merge
from . import cache_db

# Sims 4 Studio Thumbnail Resource Types:
# 0x3C2A8647: Buy Build Thumbnail (Objects & BuildBuy, 128x128 / 116 / 78 / 64 / 32)
# 0x3C1AF1F2: CAS Part Thumbnail (CAS Parts, 104x148)
T_THUMB_BUY_BUILD = 0x3C2A8647
T_THUMB_CAS = 0x3C1AF1F2


def make_jng(img: Image.Image) -> bytes:
    """
    Кодирует RGBA изображение в формат Sims 4 / Sims 4 Studio JNG:
    Стандартный JFIF JPEG с внедренным маркером APP0, содержащим ALFA-маску (PNG).
    Формат нативно декодируется S4Studio (TransformToPNG) с сохранением альфа-канала
    и валидируется игрой.
    """
    if img.mode != 'RGBA':
        img = img.convert('RGBA')

    # 1. Базовое изображение JPEG на белом фоне
    bg = Image.new('RGB', img.size, (255, 255, 255))
    bg.paste(img, mask=img.split()[3])

    jpg_buf = io.BytesIO()
    bg.save(jpg_buf, format='JPEG', quality=95)
    jpg_data = jpg_buf.getvalue()

    # 2. Альфа-канал как оттенки серого PNG
    alpha = img.split()[3]
    png_buf = io.BytesIO()
    alpha.save(png_buf, format='PNG')
    png_data = png_buf.getvalue()

    # Структура S4Studio BMP2JNG / TransformToPNG:
    # Байты 0..11 JPEG (SOI + APP0 length + 'JFIF\0' + version)
    # Далее 4 байта 16777217 (0x01000001)
    # Далее 4 байта 256 (0x00000100)
    # Далее 2 байта маркера 57599 (0xE0FF в LE = b'\xff\xe0')
    # Далее 2 байта длины маркера big-endian (len(png_data) + 10)
    # Далее 4 байта тега 1095126081 (b'ALFA')
    # Далее 4 байта длины PNG big-endian
    # Байты png_data
    # Оставшаяся часть исходного JPEG с 12 байта до конца
    part1 = jpg_data[:12]
    w1 = struct.pack('<I', 16777217)
    w2 = struct.pack('<I', 256)
    m_marker = struct.pack('<H', 57599)
    m_len = len(png_data) + 10
    m_len_bytes = struct.pack('>H', m_len)
    tag = struct.pack('<I', 1095126081)
    png_len_bytes = struct.pack('>I', len(png_data))
    part2 = jpg_data[12:]

    return part1 + w1 + w2 + m_marker + m_len_bytes + tag + png_len_bytes + png_data + part2


def load_input_image(img_input) -> Image.Image:
    """Загружает исходное изображение из bytes, base64 data-URL или PIL.Image в RGBA."""
    if isinstance(img_input, str):
        if ',' in img_input:
            img_input = img_input.split(',', 1)[1]
        raw_bytes = base64.b64decode(img_input)
        img = Image.open(io.BytesIO(raw_bytes))
    elif isinstance(img_input, bytes):
        img = Image.open(io.BytesIO(img_input))
    elif isinstance(img_input, Image.Image):
        img = img_input
    else:
        raise ValueError(f"Unsupported image input type: {type(img_input)}")

    return img.convert('RGBA')


def crop_and_resize(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Центральное кадрирование и качественное масштабирование под заданные размеры."""
    target_aspect = target_w / target_h
    src_w, src_h = img.size
    src_aspect = src_w / src_h

    if abs(src_aspect - target_aspect) > 0.001:
        if src_aspect > target_aspect:
            new_w = int(round(src_h * target_aspect))
            left = (src_w - new_w) // 2
            img = img.crop((left, 0, left + new_w, src_h))
        else:
            new_h = int(round(src_w / target_aspect))
            top = (src_h - new_h) // 2
            img = img.crop((0, top, src_w, top + new_h))

    return img.resize((target_w, target_h), Image.Resampling.LANCZOS)


def embed_thumbnail_into_package(package_path, img_input):
    """
    Встраивает превью в указанный .package файл:
    - Для объектов (Build/Buy): 128x128 px (+ 116, 78, 64, 32), тип 0x3C2A8647 (ТОЛЬКО первая раскраска).
    - Для CAS: 104x148 px, тип 0x3C1AF1F2 (ТОЛЬКО первая раскраска).
    - Без неизвестных ресурсов (UnknownResource 0x0D682928 исключен).
    - Перезаписывает пакет атомарно через временный файл.
    - Очищает кэши SQLite для данного файла.
    """
    if not os.path.isfile(package_path):
        raise FileNotFoundError(f"Package file not found: {package_path}")

    base_img = load_input_image(img_input)
    pkg = dbpf.Package(package_path)

    # Очищаем все предыдущие миниатюры из списка записей, чтобы заменить их начисто
    clean_entries = [e for e in pkg.entries if e.type not in enums.THUMBNAIL_TYPES and e.type != T_THUMB_BUY_BUILD]

    casps = list(pkg.by_type(enums.T_CASP))
    obj_catalog_types = (enums.T_COBJ, enums.T_CWAL, enums.T_CFLR, enums.T_OBJD)
    objs = list(pkg.by_type(*obj_catalog_types))

    extra_data = {}

    if objs and not casps:
        # ОБЪЕКТ / ПРЕДМЕТ СТРОИТЕЛЬСТВА:
        # Встраиваем ТОЛЬКО в первую раскраску (первый COBJ/OBJD)
        primary_obj = objs[0]
        inst = primary_obj.instance
        base_grp = (inst & 0x0FFFFFFF) << 4

        # Разрешение для объектов: 128x128 (а также размеры для S4Studio и каталога)
        img_128 = crop_and_resize(base_img, 128, 128)
        img_116 = crop_and_resize(base_img, 116, 116)
        img_78 = crop_and_resize(base_img, 78, 78)
        img_64 = crop_and_resize(base_img, 64, 64)
        img_32 = crop_and_resize(base_img, 32, 32)

        jng_128 = make_jng(img_128)
        jng_116 = make_jng(img_116)
        jng_78 = make_jng(img_78)
        jng_64 = make_jng(img_64)
        jng_32 = make_jng(img_32)

        # Тип 0x3C2A8647 (Buy Build Thumbnail в Sims 4 Studio)
        extra_data[(T_THUMB_BUY_BUILD, base_grp | 3, inst)] = jng_116  # Основной размер для превью в S4Studio
        extra_data[(T_THUMB_BUY_BUILD, base_grp | 2, inst)] = jng_78
        extra_data[(T_THUMB_BUY_BUILD, base_grp | 1, inst)] = jng_64
        extra_data[(T_THUMB_BUY_BUILD, base_grp | 0, inst)] = jng_32
        extra_data[(T_THUMB_BUY_BUILD, 0x00000000, inst)] = jng_128   # 128x128 стандарт каталога

    elif casps:
        # CAS-ПРЕДМЕТ:
        # Встраиваем ТОЛЬКО в первую раскраску (первый CAS Part)
        primary_casp = casps[0]
        inst = primary_casp.instance

        # Разрешение для CAS: 104x148
        img_cas = crop_and_resize(base_img, 104, 148)
        jng_cas = make_jng(img_cas)

        # Тип 0x3C1AF1F2 (CAS Part Thumbnail)
        extra_data[(T_THUMB_CAS, 0x00000002, inst)] = jng_cas  # Женский
        extra_data[(T_THUMB_CAS, 0x00000102, inst)] = jng_cas  # Мужской
        extra_data[(T_THUMB_CAS, 0x00000000, inst)] = jng_cas  # Общий

    else:
        # Прочие типы модов:
        first_inst = clean_entries[0].instance if clean_entries else 0x123456789ABCDEF0
        img_128 = crop_and_resize(base_img, 128, 128)
        img_104 = crop_and_resize(base_img, 104, 148)
        extra_data[(T_THUMB_BUY_BUILD, 0x00000000, first_inst)] = make_jng(img_128)
        extra_data[(T_THUMB_CAS, 0x00000000, first_inst)] = make_jng(img_104)

    tmp_path = package_path + '.thumb_tmp'
    try:
        merge.write_package(tmp_path, clean_entries, package_path, extra_data=extra_data)

        if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 96:
            os.replace(tmp_path, package_path)
        else:
            raise RuntimeError("Failed to generate updated package with embedded thumbnail")
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass

    # Очищаем кэши SQLite и файловый кэш превью
    try:
        cache_db.invalidate_cache(package_path)
    except Exception:
        pass

    return {
        'success': True,
        'entriesAdded': len(extra_data),
        'size': os.path.getsize(package_path),
        'isObject': bool(objs and not casps)
    }
