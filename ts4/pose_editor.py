# -*- coding: utf-8 -*-
"""
ts4.pose_editor
Модуль редактирования информации о позах в .package файлах The Sims 4:
- Редактирование названия позы (pose_display_name)
- Редактирование описания позы (pose_description)
- Встраивание/замена превью миниатюры позы (icon 0x2F7D0004)
- Синхронизация со строковыми таблицами STBL (0x220557DA) и манифестами merge-пакетов
"""

import os
import io
import base64
import random
import hashlib
import xml.etree.ElementTree as ET
from PIL import Image

from . import dbpf
from . import enums
from . import stbl
from . import merge
from . import cache_db
from .paths import CACHE_THUMB_DIR

SNIPPET_TYPES = (
    0x7DF2169C, 0x0166038C, 0x598F28E7, 0x03B33DDF,
    0xDEBAFB73, 0x0C772E27, 0x6E231154
)
TYPE_PNG_THUMB = 0x2F7D0004


def load_input_image(img_input):
    """Преобразует входные данные (base64, data URL, bytes или PIL Image) в объект PIL Image."""
    if isinstance(img_input, str):
        if img_input.startswith('data:'):
            img_input = img_input.split(',', 1)[1]
        raw_bytes = base64.b64decode(img_input)
        return Image.open(io.BytesIO(raw_bytes))
    elif isinstance(img_input, bytes):
        return Image.open(io.BytesIO(img_input))
    elif isinstance(img_input, Image.Image):
        return img_input
    raise ValueError("Invalid image input")


def save_pose_details(package_path, clip_name=None, new_name='', new_description='', image_input=None, pose_index=None, sub_index=None, is_pack_header=False):
    """
    Сохраняет измененные название, описание и превью для конкретной позы или для заголовка набора поз в .package файле.
    """
    if not os.path.isfile(package_path):
        raise FileNotFoundError(f"Package file not found: {package_path}")

    pkg = dbpf.Package(package_path)

    # 1. Проверяем, является ли пакет объединенным (Merge pack)
    manifest_entry = None
    sub_packages = []
    target_sub_keys = None
    for e in pkg.entries:
        if e.type == merge.MANIFEST_TYPE:
            manifest_entry = e
            raw_man = pkg.read(e)
            if raw_man:
                sub_packages = merge.parse_merge_manifest(raw_man)
            break

    if manifest_entry and sub_index is not None and 0 <= sub_index < len(sub_packages):
        target_sub_keys = sub_packages[sub_index]['keys']

    # 2. Находим запись сниппета с анимациями / позами
    target_snippet_entry = None
    snippet_xml_str = None

    for entry in pkg.entries:
        if target_sub_keys is not None and entry.key.as_tuple() not in target_sub_keys:
            continue
        if entry.type in SNIPPET_TYPES:
            raw = pkg.read(entry)
            if raw:
                text = raw.decode('utf-8', errors='ignore')
                low_text = text.lower()
                if 'pose_pack' in low_text or 'pose_list' in low_text or '<i c="animationpose' in low_text or 's4s_mod_type' in low_text:
                    if clip_name and clip_name in text:
                        target_snippet_entry = entry
                        snippet_xml_str = text
                        break
                    elif target_snippet_entry is None:
                        target_snippet_entry = entry
                        snippet_xml_str = text

    if not target_snippet_entry:
        raise ValueError("Pose snippet XML not found in package")

    # 3. Парсим XML сниппета
    root = ET.fromstring(snippet_xml_str)

    if is_pack_header:
        target_pose_node = root
        name_tag = 'display_name'
        desc_tag = 'description'
    else:
        name_tag = 'pose_display_name'
        desc_tag = 'pose_description'
        target_pose_node = None
        pose_list = root.find(".//L[@n='pose_list']")

        if pose_list is not None:
            poses = list(pose_list)
            if clip_name:
                for u in poses:
                    pn = u.find(".//T[@n='pose_name']")
                    if pn is not None and pn.text == clip_name:
                        target_pose_node = u
                        break
            if target_pose_node is None and pose_index is not None and 0 <= pose_index < len(poses):
                target_pose_node = poses[pose_index]
            if target_pose_node is None and poses:
                target_pose_node = poses[0]
        elif root.find(".//T[@n='pose_name']") is not None:
            # Одиночный сниппет позы
            target_pose_node = root

    if target_pose_node is None:
        raise ValueError(f"Pose not found in snippet: {clip_name or pose_index}")

    extra_data = {}

    # 4. Находим существующие STBL-таблицы пакета
    stbl_tables = stbl.get_package_stbl_tables(package_path, sub_index=sub_index)
    has_existing_stbl = bool(stbl_tables and len(stbl_tables) > 0)

    # 5. Обработка названия (pose_display_name или display_name)
    disp_node = target_pose_node.find(f".//T[@n='{name_tag}']")
    if disp_node is None:
        disp_node = ET.SubElement(target_pose_node, 'T', {'n': name_tag})

    h_name = None
    curr_disp_text = (disp_node.text or '').strip()
    if curr_disp_text.startswith('0x') or curr_disp_text.startswith('0X'):
        try:
            parsed_h = int(curr_disp_text, 16)
            if parsed_h != 0:
                h_name = parsed_h
        except ValueError:
            pass

    if h_name is None:
        seed = f"{'pack' if is_pack_header else (clip_name or 'pose')}_name_{random.randint(1000, 9999)}"
        h_name = stbl.fnv32(seed) & 0xFFFFFFFF
        if h_name == 0:
            h_name = random.getrandbits(32)

    disp_node.text = f"0x{h_name:08X}"

    # 6. Обработка описания (pose_description или description)
    desc_node = target_pose_node.find(f".//T[@n='{desc_tag}']")
    if desc_node is None:
        desc_node = ET.SubElement(target_pose_node, 'T', {'n': desc_tag})

    h_desc = None
    if new_description and new_description.strip():
        curr_desc_text = (desc_node.text or '').strip()
        if curr_desc_text.startswith('0x') or curr_desc_text.startswith('0X'):
            try:
                parsed_h = int(curr_desc_text, 16)
                if parsed_h != 0:
                    h_desc = parsed_h
            except ValueError:
                pass
        if h_desc is None:
            seed = f"{'pack' if is_pack_header else (clip_name or 'pose')}_desc_{random.randint(1000, 9999)}"
            h_desc = stbl.fnv32(seed) & 0xFFFFFFFF
            if h_desc == 0:
                h_desc = random.getrandbits(32)
        desc_node.text = f"0x{h_desc:08X}"
    else:
        desc_node.text = "0x00000000"

    # 7. Обновление STBL-таблиц
    if has_existing_stbl:
        for t in stbl_tables:
            entries = t.get('entries', [])
            # Ищем и обновляем h_name
            found_name = False
            for entry in entries:
                if entry.get('key') == h_name:
                    entry['value'] = new_name
                    found_name = True
                    break
            if not found_name:
                entries.append({'key': h_name, 'value': new_name, 'flags': 0})

            # Ищем и обновляем h_desc
            if h_desc is not None:
                found_desc = False
                for entry in entries:
                    if entry.get('key') == h_desc:
                        entry['value'] = new_description
                        found_desc = True
                        break
                if not found_desc:
                    entries.append({'key': h_desc, 'value': new_description, 'flags': 0})

            # Собираем байты STBL
            stbl_bytes = stbl.build_stbl(entries)
            t_inst = t['instance']
            if isinstance(t_inst, str):
                t_inst = int(t_inst, 16)
            key_tuple = (t['type'], t['group'], t_inst)
            extra_data[key_tuple] = stbl_bytes
    else:
        # Если STBL-таблиц в пакете не было, создаем базовую английскую STBL
        eng_inst = random.getrandbits(56) & 0x00FFFFFFFFFFFFFF
        entries = [{'key': h_name, 'value': new_name, 'flags': 0}]
        if h_desc is not None:
            entries.append({'key': h_desc, 'value': new_description, 'flags': 0})
        stbl_bytes = stbl.build_stbl(entries)
        key_tuple = (0x220557DA, 0x80000000, eng_inst)
        extra_data[key_tuple] = stbl_bytes
        if target_sub_keys is not None:
            target_sub_keys.add(key_tuple)

    # 8. Обработка загруженного превью (icon)
    new_icon_key_str = None
    if image_input:
        img = load_input_image(image_input)
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        from .dst1 import encode_dst1
        dst1_bytes = encode_dst1(img)

        if is_pack_header:
            icon_node = target_pose_node.find("./T[@n='icon']")
            if icon_node is None:
                icon_node = target_pose_node.find(".//T[@n='icon']")
        else:
            icon_node = target_pose_node.find("./T[@n='icon']")

        curr_icon_str = (icon_node.text or '').strip() if icon_node is not None else ''
        old_inst = None
        if ':' in curr_icon_str:
            parts = curr_icon_str.split(':')
            if len(parts) >= 3:
                try:
                    c_inst = int(parts[2], 16)
                    if c_inst not in (0x0, 0x95840C0388906FDD):
                        old_inst = c_inst
                except ValueError:
                    pass

        if icon_node is None:
            icon_node = ET.SubElement(target_pose_node, 'T', {'n': 'icon'})

        # Всегда генерируем уникальный 64-битный инстанс для нового изображения,
        # чтобы гарантировать немедленный сброс кэша браузера и исключить коллизии
        thumb_inst = random.getrandbits(64) & 0x7FFFFFFFFFFFFFFF

        new_icon_key_str = f"2f7d0004:00000000:{thumb_inst:016x}"
        icon_node.text = new_icon_key_str

        # Сохраняем ресурс в формате DST1 (DDS FourCC 'DST1'),
        # нативно поддерживаемом Sims 4 Studio и игрой The Sims 4.
        target_thumb_types = {0x00B2D882}
        if old_inst is not None:
            for e in pkg.entries:
                if e.instance == old_inst and e.type in (0x00B2D882, TYPE_PNG_THUMB, 0x3C2A8647, 0x3C1AF1F2):
                    target_thumb_types.add(e.type)

        for t_type in target_thumb_types:
            thumb_tuple = (t_type, 0x00000000, thumb_inst)
            extra_data[thumb_tuple] = dst1_bytes
            if target_sub_keys is not None:
                target_sub_keys.add(thumb_tuple)

    # 9. Сохраняем обновленный XML сниппета в extra_data
    new_xml_bytes = ET.tostring(root, encoding='utf-8', xml_declaration=True)
    extra_data[target_snippet_entry.key.as_tuple()] = new_xml_bytes

    # 10. Если был манифест merge-пака и добавились новые ключи, пересобираем манифест
    if manifest_entry and target_sub_keys is not None:
        new_manifest_bytes = merge.build_merge_manifest(sub_packages)
        extra_data[manifest_entry.key.as_tuple()] = bytes(new_manifest_bytes)

    # 11. Атомарно перезаписываем файл пакета
    entries_to_write = pkg.entries
    if image_input and 'old_inst' in locals() and old_inst is not None:
        entries_to_write = [e for e in entries_to_write if e.instance != old_inst]

    tmp_path = package_path + '.pose_tmp'
    try:
        merge.write_package(tmp_path, entries_to_write, package_path, extra_data=extra_data)
        if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 96:
            os.replace(tmp_path, package_path)
        else:
            raise RuntimeError("Failed to write updated package file")
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass

    # 12. Сбрасываем кэши
    try:
        cache_db.invalidate_cache(package_path)
    except Exception:
        pass

    # Очищаем кэшированные файлы миниатюр для данного пакета
    try:
        if os.path.isdir(CACHE_THUMB_DIR):
            pkg_base = os.path.splitext(os.path.basename(package_path))[0]
            for f in os.listdir(CACHE_THUMB_DIR):
                if pkg_base in f:
                    try:
                        os.remove(os.path.join(CACHE_THUMB_DIR, f))
                    except Exception:
                        pass
    except Exception:
        pass

    return {
        'success': True,
        'clip_name': clip_name,
        'name': new_name,
        'description': new_description,
        'icon': new_icon_key_str,
        'hasNewIcon': bool(new_icon_key_str)
    }
