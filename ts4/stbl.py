"""Модуль работы со строковыми таблицами STBL (String Table) The Sims 4.

Поддерживает чтение, запись, парсинг, сборку бинарных данных STBL,
сравнение языковых таблиц и выявление непереведенных строк.
"""

import io
import os
import struct
import shutil
from collections import OrderedDict
from .dbpf import open_package, ResourceKey, IndexEntry, COMP_NONE, MAGIC

STBL_TYPES = (0x220557DA,)

# Карта поддерживаемых языков The Sims 4 (строго согласно EA / Sims 4 Studio Locale enum)
SIMS4_LANGUAGES = {
    0x00: {'locale': 'ENG_US', 'code': 'en-US', 'name_ru': 'Английский (US)', 'name_en': 'English (US)', 'flag': '🇺🇸'},
    0x01: {'locale': 'CHS_CN', 'code': 'zh-CN', 'name_ru': 'Китайский (Упрощенный)', 'name_en': 'Chinese (Simplified)', 'flag': '🇨🇳'},
    0x02: {'locale': 'CHT_CN', 'code': 'zh-TW', 'name_ru': 'Китайский (Традиционный)', 'name_en': 'Chinese (Traditional)', 'flag': '🇹🇼'},
    0x03: {'locale': 'CZE_CZ', 'code': 'cs-CZ', 'name_ru': 'Чешский', 'name_en': 'Czech', 'flag': '🇨🇿'},
    0x04: {'locale': 'DAN_DK', 'code': 'da-DK', 'name_ru': 'Датский', 'name_en': 'Danish', 'flag': '🇩🇰'},
    0x05: {'locale': 'DUT_NL', 'code': 'nl-NL', 'name_ru': 'Нидерландский', 'name_en': 'Dutch', 'flag': '🇳🇱'},
    0x06: {'locale': 'FIN_FI', 'code': 'fi-FI', 'name_ru': 'Финский', 'name_en': 'Finnish', 'flag': '🇫🇮'},
    0x07: {'locale': 'FRE_FR', 'code': 'fr-FR', 'name_ru': 'Французский', 'name_en': 'French', 'flag': '🇫🇷'},
    0x08: {'locale': 'GER_DE', 'code': 'de-DE', 'name_ru': 'Немецкий', 'name_en': 'German', 'flag': '🇩🇪'},
    0x0B: {'locale': 'ITA_IT', 'code': 'it-IT', 'name_ru': 'Итальянский', 'name_en': 'Italian', 'flag': '🇮🇹'},
    0x0C: {'locale': 'JPN_JP', 'code': 'ja-JP', 'name_ru': 'Японский', 'name_en': 'Japanese', 'flag': '🇯🇵'},
    0x0D: {'locale': 'KOR_KR', 'code': 'ko-KR', 'name_ru': 'Корейский', 'name_en': 'Korean', 'flag': '🇰🇷'},
    0x0E: {'locale': 'NOR_NO', 'code': 'no-NO', 'name_ru': 'Норвежский', 'name_en': 'Norwegian', 'flag': '🇳🇴'},
    0x0F: {'locale': 'POL_PL', 'code': 'pl-PL', 'name_ru': 'Польский', 'name_en': 'Polish', 'flag': '🇵🇱'},
    0x11: {'locale': 'POR_BR', 'code': 'pt-BR', 'name_ru': 'Португальский (Бразилия)', 'name_en': 'Portuguese (Brazil)', 'flag': '🇧🇷'},
    0x12: {'locale': 'RUS_RU', 'code': 'ru-RU', 'name_ru': 'Русский', 'name_en': 'Russian', 'flag': '🇷🇺'},
    0x13: {'locale': 'SPA_ES', 'code': 'es-ES', 'name_ru': 'Испанский (Испания)', 'name_en': 'Spanish (Spain)', 'flag': '🇪🇸'},
    0x15: {'locale': 'SWE_SE', 'code': 'sv-SE', 'name_ru': 'Шведский', 'name_en': 'Swedish', 'flag': '🇸🇪'},
}


def get_lang_info(lang_code):
    """Возвращает информацию о языке по его коду (0..255)."""
    if lang_code in SIMS4_LANGUAGES:
        info = SIMS4_LANGUAGES[lang_code]
        return {
            'lang_code': lang_code,
            'lang_hex': f'0x{lang_code:02X}',
            'locale': info.get('locale', f'LOC_{lang_code:02X}'),
            'code': info['code'],
            'name_ru': info['name_ru'],
            'name_en': info['name_en'],
            'flag': info['flag']
        }
    return {
        'lang_code': lang_code,
        'lang_hex': f'0x{lang_code:02X}',
        'locale': f'UNK_{lang_code:02X}',
        'code': f'unk-{lang_code:02X}',
        'name_ru': f'Язык 0x{lang_code:02X}',
        'name_en': f'Language 0x{lang_code:02X}',
        'flag': '🌐'
    }


def fnv32(text):
    """Вычисляет 32-битный FNV-1 хеш для строки (The Sims 4 string hash)."""
    if not text:
        return 0
    h = 0x811C9DC5
    for b in text.lower().encode('utf-8'):
        h = (h * 0x01000193) & 0xFFFFFFFF
        h ^= b
    return h


def parse_stbl(raw_data):
    """Разбирает бинарные данные STBL и возвращает список записей строк."""
    if not raw_data or len(raw_data) < 21:
        return []
    if raw_data[:4] != b'STBL':
        return []

    entries = []
    try:
        version = struct.unpack_from('<H', raw_data, 4)[0]
        # is_compressed = raw_data[6]
        num_entries = struct.unpack_from('<I', raw_data, 7)[0]
        # string_length = struct.unpack_from('<I', raw_data, 17)[0]

        offset = 21
        total_len = len(raw_data)
        for _ in range(num_entries):
            if offset + 7 > total_len:
                break
            key_hash = struct.unpack_from('<I', raw_data, offset)[0]
            flags = raw_data[offset + 4]
            str_len = struct.unpack_from('<H', raw_data, offset + 5)[0]
            offset += 7

            if offset + str_len > total_len:
                break

            string_bytes = raw_data[offset:offset + str_len]
            string_val = string_bytes.decode('utf-8', errors='ignore')
            offset += str_len

            entries.append({
                'key': key_hash,
                'key_hex': f'0x{key_hash:08X}',
                'flags': flags,
                'value': string_val
            })
    except Exception:
        pass

    return entries


def build_stbl(entries):
    """Собирает список записей строк в бинарный формат STBL The Sims 4."""
    out = bytearray()
    
    # Сначала подготовим тело записей и вычислим их общую длину
    entries_body = bytearray()
    valid_count = 0
    for e in entries:
        if isinstance(e, dict):
            key = int(e.get('key', 0)) & 0xFFFFFFFF
            flags = int(e.get('flags', 0)) & 0xFF
            val = str(e.get('value', ''))
        elif isinstance(e, (list, tuple)):
            key = int(e[0]) & 0xFFFFFFFF
            val = str(e[1])
            flags = int(e[2]) if len(e) > 2 else 0
        else:
            continue

        val_bytes = val.encode('utf-8')
        val_len = len(val_bytes)
        if val_len > 0xFFFF:
            val_bytes = val_bytes[:0xFFFF]
            val_len = 0xFFFF

        entries_body.extend(struct.pack('<IBH', key, flags, val_len))
        entries_body.extend(val_bytes)
        valid_count += 1

    total_string_len = len(entries_body)

    # Заголовок STBL (21 байт):
    # Magic (4): 'STBL'
    # Version (2): 5
    # isCompressed (1): 0
    # numEntries (8): uint64
    # Reserved (2): 0
    # StringLength (4): uint32
    out.extend(b'STBL')
    out.extend(struct.pack('<HBQ', 5, 0, valid_count))
    out.extend(b'\x00\x00')
    out.extend(struct.pack('<I', total_string_len))
    out.extend(entries_body)

    return bytes(out)


def get_package_stbl_tables(pkg_or_path, sub_name=None, sub_index=None):
    """
    Извлекает STBL-таблицы из пакета, сгруппированные по языкам.
    Если указан sub_name или sub_index, извлекает STBL таблицы конкретного подмода из манифеста merge-пака.
    """
    if isinstance(pkg_or_path, str):
        pkg = open_package(pkg_or_path)
    else:
        pkg = pkg_or_path

    if not pkg:
        return []

    # Проверяем, передан ли запрос для конкретного подмода в merge паке
    target_stbl_keys = None
    target_entry_keys = None
    if sub_name or sub_index is not None:
        try:
            from .merge import MANIFEST_TYPE, parse_merge_manifest
            manifest_entries = pkg.by_type(MANIFEST_TYPE)
            if manifest_entries:
                sub_packages = parse_merge_manifest(pkg.read(manifest_entries[0]))
                matched_sub = None
                if sub_index is not None and 0 <= sub_index < len(sub_packages):
                    matched_sub = sub_packages[sub_index]
                elif sub_name:
                    s_name_lower = sub_name.strip().lower()
                    for sub in sub_packages:
                        if sub['name'].strip().lower() == s_name_lower:
                            matched_sub = sub
                            break
                    if not matched_sub:
                        for sub in sub_packages:
                            sub_n_clean = sub['name'].strip().lower()
                            if sub_n_clean.startswith(s_name_lower) or s_name_lower.startswith(sub_n_clean):
                                matched_sub = sub
                                break

                if matched_sub and 'keys' in matched_sub:
                    sub_keys = matched_sub['keys']
                    stbl_keys = set(k for k in sub_keys if k[0] in STBL_TYPES)
                    if stbl_keys:
                        target_stbl_keys = stbl_keys
                    else:
                        # Проверяем, есть ли COBJ / OBJD с name_hash / desc_hash
                        cobj_keys = [k for k in sub_keys if k[0] in (0x319E4F1D, 0xD5F0F921, 0xB4F762C9)]
                        obj_hashes = set()
                        for ck in cobj_keys:
                            try:
                                entry = pkg.get_entry(ResourceKey(*ck))
                                if entry:
                                    cdata = pkg.read(entry)
                                    if len(cdata) >= 16:
                                        nh = struct.unpack_from('<I', cdata, 8)[0]
                                        dh = struct.unpack_from('<I', cdata, 12)[0]
                                        if nh: obj_hashes.add(nh)
                                        if dh: obj_hashes.add(dh)
                            except Exception:
                                pass
                        if obj_hashes:
                            target_entry_keys = obj_hashes
                        else:
                            # У подмода нет явных STBL и нет строковых хешей COBJ
                            target_stbl_keys = set()
        except Exception:
            pass

    tables = []
    seen_keys = set()

    for rtype in STBL_TYPES:
        entries = pkg.by_type(rtype)
        for entry in entries:
            key_tup = (entry.type, entry.group, entry.instance)
            if key_tup in seen_keys:
                continue
            if target_stbl_keys is not None and key_tup not in target_stbl_keys:
                continue
            seen_keys.add(key_tup)

            raw = pkg.read(entry)
            if not raw or len(raw) < 21 or raw[:4] != b'STBL':
                continue

            parsed_entries = parse_stbl(raw)
            if target_entry_keys is not None:
                parsed_entries = [e for e in parsed_entries if e['key'] in target_entry_keys]
                if not parsed_entries:
                    continue

            lang_code = (entry.instance >> 56) & 0xFF
            base_instance = entry.instance & 0x00FFFFFFFFFFFFFF

            lang_info = get_lang_info(lang_code)

            tables.append({
                'type': entry.type,
                'type_hex': f'0x{entry.type:08X}',
                'group': entry.group,
                'group_hex': f'0x{entry.group:08X}',
                'instance': f'0x{entry.instance:016X}',
                'instance_hex': f'0x{entry.instance:016X}',
                'base_instance': base_instance,
                'base_instance_hex': f'0x{base_instance:014X}',
                'lang_code': lang_code,
                'lang_hex': f'0x{lang_code:02X}',
                'lang_info': lang_info,
                'entries_count': len(parsed_entries),
                'entries': parsed_entries
            })

    # Сортировка строго в порядке возрастания номера байта языка (0x00, 0x01, 0x02 и т.д.)
    tables.sort(key=lambda item: item['lang_code'])
    return tables


def compare_stbl_tables(source_entries, target_entries):
    """
    Сравнивает список строк источника (например, английского) со строками перевода (например, русского).
    Возвращает объединенный список строк с метками статуса:
    - 'translated': строка есть в переводе и отличается от оригинала (не пустая)
    - 'untranslated': строка есть в переводе, но пустая или совпадает с оригиналом
    - 'missing': строки нет в переводе (есть только в оригинале)
    - 'extra': строка есть в переводе, но отсутствует в оригинале
    """
    source_map = OrderedDict((e['key'], e['value']) for e in source_entries)
    target_map = OrderedDict((e['key'], e['value']) for e in target_entries)

    all_keys = list(source_map.keys())
    for k in target_map.keys():
        if k not in source_map:
            all_keys.append(k)

    result = []
    for k in all_keys:
        in_src = k in source_map
        in_tgt = k in target_map

        src_val = source_map.get(k, '')
        tgt_val = target_map.get(k, '')

        if in_src and in_tgt:
            if not tgt_val or tgt_val.strip() == '':
                status = 'untranslated'
            elif tgt_val == src_val:
                status = 'same'
            else:
                status = 'translated'
        elif in_src and not in_tgt:
            status = 'missing'
        else:
            status = 'extra'

        result.append({
            'key': k,
            'key_hex': f'0x{k:08X}',
            'source_value': src_val,
            'target_value': tgt_val,
            'status': status,
            'in_target': in_tgt,
            'in_source': in_src
        })

    return result


def save_package_stbl_tables(pkg_path, tables_data, backup=True):
    """
    Сохраняет измененные или добавленные STBL-таблицы в .package файл.
    tables_data: список словарей вида:
    [
      {
        'type': 0x220557DA,
        'group': 0x80000000,
        'instance': '0x0F123456789ABCDE',
        'entries': [ { 'key': 0x123, 'value': 'Текст' }, ... ]
      },
      ...
    ]
    """
    if not os.path.isfile(pkg_path):
        return False, 'Файл пакета не найден'

    # Создаем резервную копию при необходимости
    if backup:
        try:
            bak_path = pkg_path + '.bak'
            if not os.path.exists(bak_path):
                shutil.copy2(pkg_path, bak_path)
        except Exception:
            pass

    pkg = open_package(pkg_path)
    if not pkg:
        return False, 'Не удалось прочитать пакет'

    # Подготовим байты для всех обновляемых STBL
    extra_data = {}
    updated_keys = set()

    for tbl in tables_data:
        # Parse rtype
        raw_type = tbl.get('type_hex') or tbl.get('type', 0x220557DA)
        if isinstance(raw_type, str):
            rtype = int(raw_type, 16 if raw_type.lower().startswith('0x') else 10)
        else:
            rtype = int(raw_type)

        # Parse group
        raw_group = tbl.get('group_hex') or tbl.get('group', 0x80000000)
        if isinstance(raw_group, str):
            group = int(raw_group, 16 if raw_group.lower().startswith('0x') else 10)
        else:
            group = int(raw_group)

        # Parse 64-bit instance (prefer instance_hex or string to avoid float precision loss)
        raw_inst = tbl.get('instance_hex') or tbl.get('instance')
        if isinstance(raw_inst, str):
            instance = int(raw_inst, 16 if raw_inst.lower().startswith('0x') else 10)
        elif isinstance(raw_inst, int):
            instance = raw_inst
        else:
            instance = int(str(raw_inst), 16 if str(raw_inst).lower().startswith('0x') else 10)

        entries = tbl.get('entries', [])
        stbl_bytes = build_stbl(entries)
        key_tuple = (rtype, group, instance)
        extra_data[key_tuple] = stbl_bytes
        updated_keys.add(key_tuple)

    # Проверим, какие записи уже есть в пакете, а какие новые
    current_entries = list(pkg.entries)
    existing_keys = set(e.key.as_tuple() for e in current_entries)

    # Добавляем новые записи, которых не было в оригинальном пакете
    for key_tuple in updated_keys:
        if key_tuple not in existing_keys:
            rtype, group, instance = key_tuple
            # Создаем фейковый IndexEntry для нового ресурса
            new_entry = IndexEntry(ResourceKey(rtype, group, instance), 0, 0, 0, COMP_NONE, 1, False)
            current_entries.append(new_entry)

    # Собираем новый пакет во временный файл
    import threading
    tmp_path = f"{pkg_path}.{os.getpid()}.{threading.get_ident()}.stbl_tmp"
    try:
        from .merge import write_package, _get_package_write_lock
        with _get_package_write_lock(pkg_path):
            write_package(tmp_path, current_entries, pkg_path, extra_data=extra_data)

            # Проверим валидность временного файла
            if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) < 96:
                if os.path.exists(tmp_path): os.remove(tmp_path)
                return False, 'Ошибка при записи временного файла'

            # Атомарная замена через os.replace (MoveFileExW на Windows)
            os.replace(tmp_path, pkg_path)

            # Инвалидируем кэш пакетов
            from .dbpf import CACHE
            CACHE.clear()

        return True, 'Успешно сохранено'
    except Exception as exc:
        if os.path.exists(tmp_path):
            try: os.remove(tmp_path)
            except Exception: pass
        import traceback
        traceback.print_exc()
        return False, str(exc)
