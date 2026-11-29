# -*- coding: utf-8 -*-
"""
ts4.cas_editor
Редактирование категорий, тегов и параметров CAS-предметов (в стиле вкладки 'Categories' в Sims 4 Studio):
- Тип одежды (BodyType)
- Опции детали (AllowForRandom, RestrictOppositeGender, RestrictOppositeFrame)
- Возраст и гендерные настройки (AgeGender bitmask)
- Соответствие возрасту (AgeAppropriate tags)
- Модный выбор (GenderAppropriate tags)
- Оккультизм (Occult bitmask & tags)
- Категории наряда (OutfitCategory & Special tags)
Применяется ко всем расцветкам (CASP ресурсам) в .package файле.
"""

import os
import struct
from . import dbpf
from . import enums
from . import casp
from . import tags
from . import merge
from . import cache_db


# --- Tag Maps ---
AGE_APPROPRIATE_TAGS = {
    'Infant': (68, 2912),
    'Toddler': (68, 1657),
    'Child': (68, 85),
    'Teen': (68, 291),
    'YoungAdult': (68, 71),
    'Adult': (68, 84),
    'Elder': (68, 72),
}

FASHION_CHOICE_TAGS = {
    'Masculine': (111, 1529),
    'Feminine': (111, 1530),
}

OCCULT_TAGS = {
    'Human': (109, 1310),
    'Alien': (109, 3005),
    'Vampire': (109, 1677),
    'Mermaid': (109, 2208),
    'Spellcaster': (109, 2279),
    'Werewolf': (109, 2779),
    'Fairy': (109, 3305),
}

OCCULT_BITMASK = {
    'Human': 1,
    'Alien': 2,
    'Vampire': 4,
    'Mermaid': 8,
    'Spellcaster': 16,
    'Werewolf': 32,
    'Fairy': 64,
}

OUTFIT_CATEGORY_TAGS = {
    'Everyday': (70, 77),
    'Formal': (70, 78),
    'Athletic': (70, 80),
    'Sleep': (70, 81),
    'Party': (70, 83),
    'Swimwear': (70, 1229),
    'HotWeather': (70, 2053),
    'ColdWeather': (70, 2054),
    'Career': (70, 263),
    'Situation': (70, 335),
    'Special_Nude': (74, 127),      # Special_Nude tag
    'Batuu': (70, 2470),
    'RetailUniforms': (70, 1371),
    'Witch': (70, 8210),
}

AGE_BITMASK = {
    'Baby': 0x0001,
    'Toddler': 0x0002,
    'Child': 0x0004,
    'Teen': 0x0008,
    'YoungAdult': 0x0010,
    'Adult': 0x0020,
    'Elder': 0x0040,
    'Infant': 0x0080,
}


def get_available_body_types():
    """Словарь доступных типов одежды (BodyType) для выпадающего списка."""
    res = []
    # Отображаем наиболее популярные и основные типы в удобном порядке
    priority_order = [
        1, 2, 6, 7, 5, 8, 9, 10, 11, 12, 13, 14, 15,
        28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 42,
        45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 113,
        73, 74, 78, 79, 80, 81, 38, 39, 57, 58
    ]
    seen = set()
    for bt_id in priority_order:
        if bt_id in enums.BODY_TYPE:
            name = enums.BODY_TYPE[bt_id]
            res.append({
                'id': bt_id,
                'name': name,
                'labelRu': enums.BODY_TYPE_RU.get(name, name),
                'labelEn': name
            })
            seen.add(bt_id)

    # Добавляем все остальные
    for bt_id, name in sorted(enums.BODY_TYPE.items(), key=lambda x: x[0]):
        if bt_id not in seen and bt_id != 0:
            res.append({
                'id': bt_id,
                'name': name,
                'labelRu': enums.BODY_TYPE_RU.get(name, name),
                'labelEn': name
            })
    return res


def _extract_enabled_keys(val):
    """Извлекает активные строковые ключи из dict (где value truthy) или list/tuple."""
    if isinstance(val, dict):
        return [str(k) for k, v in val.items() if v]
    elif isinstance(val, (list, tuple, set)):
        return [str(k) for k in val if k]
    return []


def get_cas_meta(package_path, casp_instances=None):
    """
    Извлекает метаданные CAS-предмета из файла .package.
    Если передан casp_instances, извлекает метаданные для конкретного набора раскрасок (подмода в Merge-паке).
    Возвращает словарь параметров или None.
    """
    if not os.path.isfile(package_path):
        return None

    try:
        pkg = dbpf.Package(package_path)
    except Exception:
        return None

    casp_entries = list(pkg.by_type(enums.T_CASP))
    if not casp_entries:
        return None

    if casp_instances:
        target_insts = set()
        for inst in casp_instances:
            try:
                if isinstance(inst, str):
                    clean = inst.strip()
                    target_insts.add(int(clean, 16) if clean.lower().startswith('0x') else int(clean))
                elif isinstance(inst, (int, float)):
                    target_insts.add(int(inst))
            except (ValueError, TypeError):
                pass
        if target_insts:
            filtered = [e for e in casp_entries if e.instance in target_insts or (e.instance & 0xFFFFFFFFFFFFFFFF) in target_insts]
            if filtered:
                casp_entries = filtered

    # Читаем первую раскраску для базовых значений
    primary_entry = casp_entries[0]
    raw_data = pkg.read(primary_entry)
    part = casp.parse(raw_data)
    # Ищем первую раскраску, которая успешно парсится
    part = None
    for entry in casp_entries:
        try:
            raw_data = pkg.read(entry)
            p = casp.parse(raw_data)
            if p:
                part = p
                break
        except Exception:
            continue

    if not part:
        return None

    # Опции детали
    p_flags = part.param_flags or 0
    p_flags2 = part.param_flags2 or 0
    allow_for_random = bool(p_flags & 0x04 or p_flags & 0x40)
    restrict_opposite_gender = bool(p_flags & 0x80)
    restrict_opposite_frame = bool(p_flags2 & 0x01)

    # Пол и возраст (AgeGender)
    ag = part.age_gender or 0
    gender_male = bool(ag & enums.GENDER_MALE)
    gender_female = bool(ag & enums.GENDER_FEMALE)
    ages = [age for age, bit in AGE_BITMASK.items() if (ag & bit)]

    # Соответствие возрасту (AgeAppropriate теги)
    age_appropriate = []
    # Модный выбор (Fashion Choice теги)
    fashion_choice = []
    # Оккультизм (теги и флаги)
    occult = []
    # Категории одежды (OutfitCategory теги)
    outfit_categories = []

    # Разбор тегов
    for cat_id, val_id in (part.tags or []):
        if cat_id == 68:  # AgeAppropriate
            for name, (c, v) in AGE_APPROPRIATE_TAGS.items():
                if v == val_id and name not in age_appropriate:
                    age_appropriate.append(name)
        elif cat_id == 111:  # GenderAppropriate
            for name, (c, v) in FASHION_CHOICE_TAGS.items():
                if v == val_id and name not in fashion_choice:
                    fashion_choice.append(name)
        elif cat_id == 109:  # Occult
            for name, (c, v) in OCCULT_TAGS.items():
                if v == val_id and name not in occult:
                    occult.append(name)
        elif cat_id == 70:  # OutfitCategory
            for name, (c, v) in OUTFIT_CATEGORY_TAGS.items():
                if c == 70 and (v == val_id or (name == 'Swimwear' and val_id == 82)) and name not in outfit_categories:
                    outfit_categories.append(name)
        elif cat_id == 74 and val_id == 127:  # Special_Nude
            if 'Special_Nude' not in outfit_categories:
                outfit_categories.append('Special_Nude')

    # В CASPart поле occult — это HideForOccultFlags (OccultTypesDisabled):
    # 0 = разрешено для всех типов оккультизма. Бит = 1 означает СКРЫТЬ/ЗАПРЕТИТЬ для этого типа.
    # Тип разрешен, если его бит НЕ установлен (не скрыт).
    if part.occult is not None:
        hide_mask = part.occult
        for name, bit in OCCULT_BITMASK.items():
            if not (hide_mask & bit) and name not in occult:
                occult.append(name)

    # Страховка: если список оккультизма пуст, включаем хотя бы Human
    if not occult:
        occult.append('Human')

    # Если в CASP отсутствовали теги Fashion Choice (cat 111),
    # определяем разумные значения по умолчанию по полу (age_gender),
    # чтобы в интерфейсе сразу стояли нужные галочки и мод не скрывался дефолтным фильтром CAS
    if not fashion_choice:
        if gender_male:
            fashion_choice.append('Masculine')
        if gender_female:
            fashion_choice.append('Feminine')
        if not gender_male and not gender_female:
            fashion_choice.extend(['Masculine', 'Feminine'])

    meta_obj = {
        'bodyType': part.body_type or 0,
        'bodyTypeName': part.body_type_name or '',
        'bodyTypeLabel': part.body_type_label or '',
        'uvOverride': getattr(part, 'uv_override', None),
        'partOptions': {
            'allowForRandom': allow_for_random,
            'restrictOppositeGender': restrict_opposite_gender,
            'restrictOppositeFrame': restrict_opposite_frame,
        },
        'ageGender': {
            'gender': {
                'Male': gender_male,
                'Female': gender_female
            },
            'age': {
                'Baby': 'Baby' in ages,
                'Infant': 'Infant' in ages,
                'Toddler': 'Toddler' in ages,
                'Child': 'Child' in ages,
                'Teen': 'Teen' in ages,
                'YoungAdult': 'YoungAdult' in ages,
                'Adult': 'Adult' in ages,
                'Elder': 'Elder' in ages
            },
            'male': gender_male,
            'female': gender_female,
            'ages': ages,
        },
        'ageAppropriateness': {
            'Infant': 'Infant' in age_appropriate,
            'Toddler': 'Toddler' in age_appropriate,
            'Child': 'Child' in age_appropriate,
            'Teen': 'Teen' in age_appropriate,
            'YoungAdult': 'YoungAdult' in age_appropriate,
            'Adult': 'Adult' in age_appropriate,
            'Elder': 'Elder' in age_appropriate
        },
        'fashionChoice': {
            'Masculine': 'Masculine' in fashion_choice,
            'Feminine': 'Feminine' in fashion_choice
        },
        'occult': {
            'Human': 'Human' in occult,
            'Vampire': 'Vampire' in occult,
            'Alien': 'Alien' in occult,
            'Mermaid': 'Mermaid' in occult,
            'Spellcaster': 'Spellcaster' in occult,
            'Werewolf': 'Werewolf' in occult,
            'Fairy': 'Fairy' in occult
        },
        'outfitCategories': {
            'Everyday': 'Everyday' in outfit_categories,
            'Formal': 'Formal' in outfit_categories,
            'Athletic': 'Athletic' in outfit_categories,
            'Sleep': 'Sleep' in outfit_categories,
            'Party': 'Party' in outfit_categories,
            'Swimwear': 'Swimwear' in outfit_categories,
            'HotWeather': 'HotWeather' in outfit_categories,
            'ColdWeather': 'ColdWeather' in outfit_categories,
            'Career': 'Career' in outfit_categories,
            'Situation': 'Situation' in outfit_categories,
            'Special_Nude': 'Special_Nude' in outfit_categories,
            'Batuu': 'Batuu' in outfit_categories,
            'RetailUniforms': 'RetailUniforms' in outfit_categories,
            'Witch': 'Witch' in outfit_categories
        }
    }

    return {
        'success': True,
        'swatchesCount': len(casp_entries),
        'swatchCount': len(casp_entries),
        'availableBodyTypes': get_available_body_types(),
        'meta': meta_obj,
        # Flat properties for backward compatibility
        'bodyType': meta_obj['bodyType'],
        'bodyTypeName': meta_obj['bodyTypeName'],
        'bodyTypeLabel': meta_obj['bodyTypeLabel'],
        'partOptions': meta_obj['partOptions'],
        'ageGender': meta_obj['ageGender'],
        'ageAppropriateness': meta_obj['ageAppropriateness'],
        'ageAppropriate': age_appropriate,
        'fashionChoice': meta_obj['fashionChoice'],
        'occult': meta_obj['occult'],
        'outfitCategories': meta_obj['outfitCategories'],
    }


def patch_casp_data(raw_data, updates):
    """
    Применяет настройки к бинарным данным одного ресурса CASP:
    - Обновляет param_flags, param_flags2
    - Заменяет категории тегов (68, 70, 74 Nude, 109, 111) на новые, сохраняя все остальные
    - Обновляет body_type, age_gender, occult
    - Корректирует TGI offset и валидирует результат
    """
    data = bytearray(raw_data)
    v = struct.unpack_from('<I', data, 0)[0]
    old_tgi_pos = struct.unpack_from('<I', data, 4)[0]

    # Считываем имя (string7)
    p = 12
    n = 0
    shift = 0
    while True:
        b = data[p]
        p += 1
        n |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    name_end = p + n

    # Позиция param_flags
    param_flags_pos = name_end + 14
    param_flags2_pos = name_end + 15 if v >= 39 else None

    # Обновляем param_flags
    p_opts = updates.get('partOptions', {})
    cur_flags = data[param_flags_pos]
    if 'allowForRandom' in p_opts:
        if p_opts['allowForRandom']:
            cur_flags |= 0x04  # AllowForCASRandom
            cur_flags |= 0x40  # AllowForLiveRandom
        else:
            cur_flags &= ~0x04
            cur_flags &= ~0x40
    if 'restrictOppositeGender' in p_opts:
        if p_opts['restrictOppositeGender']:
            cur_flags |= 0x80  # RestrictOppositeGender
        else:
            cur_flags &= ~0x80
    data[param_flags_pos] = cur_flags

    # Обновляем param_flags2
    if param_flags2_pos is not None:
        cur_flags2 = data[param_flags2_pos]
        if 'restrictOppositeFrame' in p_opts:
            if p_opts['restrictOppositeFrame']:
                cur_flags2 |= 0x01  # RestrictOppositeFrame
            else:
                cur_flags2 &= ~0x01
        data[param_flags2_pos] = cur_flags2

    # Переходим к секции тегов
    p = name_end + 14 + (2 if v >= 39 else 1)
    if v >= 50:
        p += 2
    if v >= 51:
        cnt = struct.unpack_from('<i', data, p)[0]
        p += 4 + cnt * 8
    else:
        p += 16 if v >= 41 else 8
    p += 8 if v > 36 else 4

    tag_count_pos = p
    old_tag_count = struct.unpack_from('<i', data, p)[0]
    tag_size = 6 if v >= 37 else 4
    tags_start = p + 4
    tags_end = tags_start + old_tag_count * tag_size

    # Считываем старые теги
    old_tags = []
    tp = tags_start
    for _ in range(old_tag_count):
        cat = struct.unpack_from('<H', data, tp)[0]
        val = struct.unpack_from('<I' if v >= 37 else '<H', data, tp + 2)[0]
        old_tags.append((cat, val))
        tp += tag_size

    # Разбираем смещения полей после тегов в хвостовой части (до их конструирования)
    tail_data = bytearray(data[tags_end:])

    # Смещения внутри tail_data (относительно начала tail_data)
    tp2 = 12  # price, title, desc
    if v >= 0x2B:
        tp2 += 4
    tp2 += 1  # texture_space

    tail_body_type_pos = tp2
    tail_age_gender_pos = tp2 + 8

    # Определяем, какие категории тегов обновляются в этом запросе
    cats_to_replace = set()
    if 'ageAppropriateness' in updates or 'ageAppropriate' in updates:
        cats_to_replace.add(68)
    if 'fashionChoice' in updates:
        cats_to_replace.add(111)
    if 'occult' in updates:
        cats_to_replace.add(109)
    if 'outfitCategories' in updates:
        cats_to_replace.add(70)

    # Оставляем все теги, не относящиеся к редактируемым категориям
    filtered_tags = [
        (c, val) for (c, val) in old_tags
        if c not in cats_to_replace and not (70 in cats_to_replace and c == 74 and val == 127)
    ]

    # Добавляем новые теги из updates
    # 1. AgeAppropriate
    if 68 in cats_to_replace:
        req_age_app = _extract_enabled_keys(updates.get('ageAppropriateness') or updates.get('ageAppropriate'))
        if not req_age_app:
            # Страховка: если теги возраста не выбраны, сохраняем оригинальные или берем дефолтные для взрослых
            orig_68 = [(c, val) for (c, val) in old_tags if c == 68]
            if orig_68:
                filtered_tags.extend(orig_68)
            else:
                for a_name in ['Teen', 'YoungAdult', 'Adult', 'Elder']:
                    if a_name in AGE_APPROPRIATE_TAGS:
                        filtered_tags.append(AGE_APPROPRIATE_TAGS[a_name])
        else:
            for age_name in req_age_app:
                if age_name in AGE_APPROPRIATE_TAGS:
                    filtered_tags.append(AGE_APPROPRIATE_TAGS[age_name])

    # 2. GenderAppropriate (Fashion Choice)
    # Если категория 111 обновляется или в CASP отсутствовали теги 111
    if 111 in cats_to_replace or not any(c == 111 for (c, _) in filtered_tags):
        req_fashion = _extract_enabled_keys(updates.get('fashionChoice'))
        if not req_fashion:
            # Страховка: если выбор стиля пуст, определяем по полу (чтобы игра не скрывала предмет фильтром)
            ag_data = updates.get('ageGender', {})
            gender_data = ag_data.get('gender') if isinstance(ag_data.get('gender'), dict) else {}
            is_m = ag_data.get('male') or gender_data.get('Male') or gender_data.get('male')
            is_f = ag_data.get('female') or gender_data.get('Female') or gender_data.get('female')
            if is_m is None and is_f is None:
                cur_ag = struct.unpack_from('<I', tail_data, tail_age_gender_pos)[0]
                is_m = bool(cur_ag & enums.GENDER_MALE)
                is_f = bool(cur_ag & enums.GENDER_FEMALE)
            if is_m:
                req_fashion.append('Masculine')
            if is_f:
                req_fashion.append('Feminine')
            if not is_m and not is_f:
                req_fashion.extend(['Masculine', 'Feminine'])

        for f_name in req_fashion:
            if f_name in FASHION_CHOICE_TAGS:
                tag_entry = FASHION_CHOICE_TAGS[f_name]
                if tag_entry not in filtered_tags:
                    filtered_tags.append(tag_entry)

    # 3. Occult
    if 109 in cats_to_replace:
        req_occult = _extract_enabled_keys(updates.get('occult'))
        for occ_name in req_occult:
            if occ_name in OCCULT_TAGS:
                filtered_tags.append(OCCULT_TAGS[occ_name])

    # 4. OutfitCategory & Special_Nude
    if 70 in cats_to_replace:
        req_outfits = _extract_enabled_keys(updates.get('outfitCategories'))
        if not req_outfits:
            # Страховка: если выбор нарядов пуст, сохраняем оригинальные или ставим Everyday (70:77)
            orig_70 = [(c, val) for (c, val) in old_tags if c == 70 or (c == 74 and val == 127)]
            if orig_70:
                filtered_tags.extend(orig_70)
            else:
                filtered_tags.append(OUTFIT_CATEGORY_TAGS['Everyday'])
        else:
            for out_name in req_outfits:
                if out_name in OUTFIT_CATEGORY_TAGS:
                    filtered_tags.append(OUTFIT_CATEGORY_TAGS[out_name])
                    if out_name == 'Swimwear':
                        # Добавляем legacy тег для купального наряда, используемый в официальных CASP
                        if (70, 82) not in filtered_tags:
                            filtered_tags.append((70, 82))

    # Удаляем конфликтующие подкатегории одежды при смене типа детали (bodyType)
    if 'bodyType' in updates:
        new_bt = int(updates['bodyType'])
        conflicting_cats = set()
        if new_bt == 5:  # Top
            conflicting_cats.update([82, 83, 84])
        elif new_bt == 7:  # Bottom
            conflicting_cats.update([81, 83, 84])
        elif new_bt == 6:  # FullBody
            conflicting_cats.update([81, 82, 84])
        elif new_bt == 8:  # Shoes
            conflicting_cats.update([81, 82, 83])
        elif new_bt in (51, 52, 53, 54, 55, 56, 57, 58, 113, 114, 115, 116, 117, 118, 119, 120):  # Tattoos / Body Details
            conflicting_cats.update([81, 82, 83, 84])

        if conflicting_cats:
            filtered_tags = [(c, val) for (c, val) in filtered_tags if c not in conflicting_cats]

    # Собираем новые бинарные данные тегов
    new_tag_buf = bytearray(struct.pack('<i', len(filtered_tags)))
    for cat, val in filtered_tags:
        new_tag_buf += struct.pack('<H', cat)
        new_tag_buf += struct.pack('<I' if v >= 37 else '<H', val)

    # Дельта размера таблицы тегов
    old_tag_bytes_len = 4 + old_tag_count * tag_size
    diff = len(new_tag_buf) - old_tag_bytes_len

    # Обновляем body_type в tail_data
    if 'bodyType' in updates:
        tail_data[tail_body_type_pos:tail_body_type_pos + 4] = struct.pack('<I', int(updates['bodyType']))

    # Обновляем age_gender в tail_data
    if 'ageGender' in updates:
        ag_data = updates['ageGender']
        new_ag = 0
        gender_data = ag_data.get('gender') if isinstance(ag_data.get('gender'), dict) else {}
        is_male = ag_data.get('male') or gender_data.get('Male') or gender_data.get('male')
        is_female = ag_data.get('female') or gender_data.get('Female') or gender_data.get('female')
        if is_male:
            new_ag |= enums.GENDER_MALE
        if is_female:
            new_ag |= enums.GENDER_FEMALE

        age_data = ag_data.get('age') if isinstance(ag_data.get('age'), dict) else {}
        selected_ages = _extract_enabled_keys(age_data) if age_data else _extract_enabled_keys(ag_data.get('ages', []))
        for age_name in selected_ages:
            if age_name in AGE_BITMASK:
                new_ag |= AGE_BITMASK[age_name]
        if new_ag != 0:
            tail_data[tail_age_gender_pos:tail_age_gender_pos + 4] = struct.pack('<I', new_ag)

    # Смещение occult внутри tail_data
    tp2 += 12  # body_type (4), body_sub_type (4), age_gender (4)
    if v >= 32:
        tp2 += 4
    if v >= 34:
        tp2 += 12
    else:
        u2 = tail_data[tp2]
        tp2 += 1
        if u2 > 0:
            tp2 += 1

    color_count = tail_data[tp2]
    tp2 += 1 + color_count * 4 + 2  # buff_res_key, swatch_index
    if v >= 28:
        tp2 += 8
    if v >= 30:
        used_mat = tail_data[tp2]
        tp2 += 1
        if used_mat:
            tp2 += 12

    if v >= 31:
        tail_occult_pos = tp2
        if 'occult' in updates and tail_occult_pos + 4 <= len(tail_data):
            # В CASPart occult — это HideForOccultFlags (OccultTypesDisabled):
            # Бит = 1 означает СКРЫТЬ/ОТКЛЮЧИТЬ этот оккультизм.
            # Если все типы разрешены, disabled_mask = 0.
            enabled_occs = set(_extract_enabled_keys(updates['occult']))
            disabled_mask = 0
            for occ_name, occ_bit in OCCULT_BITMASK.items():
                if occ_name not in enabled_occs:
                    disabled_mask |= occ_bit
            tail_data[tail_occult_pos:tail_occult_pos + 4] = struct.pack('<I', disabled_mask)

    # Обновляем uv_override (sharedUVMapSpace / AdditionalTextureSpace) в tail_data (v >= 27)
    # Позиция uv_override расположена строго перед таблицей TGI в конце tail_data
    if v >= 27 and ('bodyType' in updates or 'uvOverride' in updates):
        tgi_in_tail = (old_tgi_pos + 8) - tags_end
        extra_tail_bytes = 0
        if v >= 29:
            extra_tail_bytes += 1
        if v >= 42:
            extra_tail_bytes += 1
        if v >= 49:
            extra_tail_bytes += 1
        if v >= 52:
            extra_tail_bytes += 1
        tail_uv_override_pos = tgi_in_tail - extra_tail_bytes - 4
        if tail_uv_override_pos >= 0 and tail_uv_override_pos + 4 <= len(tail_data):
            if 'bodyType' in updates:
                new_uv = int(updates['bodyType'])
            elif updates.get('uvOverride') is not None:
                new_uv = int(updates['uvOverride'])
            else:
                new_uv = None

            if new_uv is not None:
                tail_data[tail_uv_override_pos:tail_uv_override_pos + 4] = struct.pack('<I', new_uv)

    # Собираем результирующий блок
    part1 = bytearray(data[:tag_count_pos])
    new_tgi_pos = old_tgi_pos + diff
    part1[4:8] = struct.pack('<I', new_tgi_pos)

    new_full_data = bytes(part1 + new_tag_buf + tail_data)

    # Валидация через casp.parse: если структура нарушена, парсер вернет None
    reparsed = casp.parse(new_full_data)
    if not reparsed:
        raise ValueError("Failed to validate patched CASP structure (alignment or TGI mismatch)")

    return new_full_data


def save_cas_meta_to_package(package_path, updates, casp_instances=None):
    """
    Применяет изменения к раскраскам (CASP ресурсам) в .package файле.
    Если передан casp_instances, изменения применяются ТОЛЬКО к раскраскам конкретного мода в Merge-паке.
    """
    if isinstance(updates, dict) and 'updates' in updates and isinstance(updates['updates'], dict):
        if not casp_instances and 'casp_instances' in updates:
            casp_instances = updates['casp_instances']
        updates = updates['updates']

    if not casp_instances and isinstance(updates, dict) and 'casp_instances' in updates:
        casp_instances = updates.get('casp_instances')

    if not os.path.isfile(package_path):
        raise FileNotFoundError(f"Package not found: {package_path}")

    pkg = dbpf.Package(package_path)
    casp_entries = list(pkg.by_type(enums.T_CASP))
    if not casp_entries:
        raise ValueError("No CAS Parts found in package")

    entries_to_patch = casp_entries
    if casp_instances:
        target_insts = set()
        for inst in casp_instances:
            try:
                if isinstance(inst, str):
                    clean = inst.strip()
                    target_insts.add(int(clean, 16) if clean.lower().startswith('0x') else int(clean))
                elif isinstance(inst, (int, float)):
                    target_insts.add(int(inst))
            except (ValueError, TypeError):
                pass
        if target_insts:
            filtered = [e for e in casp_entries if e.instance in target_insts or (e.instance & 0xFFFFFFFFFFFFFFFF) in target_insts]
            if filtered:
                entries_to_patch = filtered

    extra_data = {}
    for entry in entries_to_patch:
        raw_casp = pkg.read(entry)
        patched_casp = patch_casp_data(raw_casp, updates)
        extra_data[entry.key.as_tuple()] = patched_casp

    tmp_path = package_path + '.cas_edit_tmp'
    try:
        merge.write_package(tmp_path, pkg.entries, package_path, extra_data=extra_data)
        if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 96:
            try:
                os.replace(tmp_path, package_path)
            except PermissionError:
                raise PermissionError(
                    f"Файл '{os.path.basename(package_path)}' заблокирован игрой или другой программой. "
                    "Пожалуйста, закройте The Sims 4 и повторите сохранение."
                )
        else:
            raise RuntimeError("Failed to generate updated package with modified CAS categories")
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass

    # Инвалидируем кеш мода
    try:
        cache_db.clear_package_cache(package_path)
    except Exception:
        pass

    return {
        'success': True,
        'swatchesUpdated': len(entries_to_patch),
        'updatedSwatches': len(entries_to_patch),
        'totalSwatchesInPackage': len(casp_entries),
        'packagePath': package_path
    }

