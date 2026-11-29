"""WickedWhims (WW) Animation Package Parser & Inspector.

Распознает и извлекает структуру анимаций WickedWhims, WickedWoohoo и Strip Club Dance
из сниппетов тюнинга (Type 0x7DF2169C).
"""

import re
import xml.etree.ElementTree as ET
from collections import Counter

# Type Snippet Tuning
TYPE_SNIPPET = 0x7DF2169C

# WW Root Classes
WW_CLASSES = {
    'WickedWhimsAnimationPackage',
    'WickedWoohooAnimationPackage',
    'StripClubDanceAnimationPackage',
}

# WW Modules
WW_MODULES = {
    'wickedwhims.sex.animations.animations_tuning',
    'wickedwoohoo.utils_snippets',
    'wickedwhims.nudity.business.stripclub.dancing.dance_animations_tuning',
}

# Dictionary of standard furniture / locations
LOCATION_MAP = {
    'DOUBLE_BED': {'key': 'loc.double_bed', 'icon': '🛏️', 'name_en': 'Double Bed', 'name_ru': 'Двуспальная кровать'},
    'BED': {'key': 'loc.bed', 'icon': '🛏️', 'name_en': 'Bed', 'name_ru': 'Кровать'},
    'SINGLE_BED': {'key': 'loc.single_bed', 'icon': '🛌', 'name_en': 'Single Bed', 'name_ru': 'Односпальная кровать'},
    'SINGLE BED': {'key': 'loc.single_bed', 'icon': '🛌', 'name_en': 'Single Bed', 'name_ru': 'Односпальная кровать'},
    'BUNK_BED': {'key': 'loc.bunk_bed', 'icon': '🛌', 'name_en': 'Bunk Bed', 'name_ru': 'Двухъярусная кровать'},
    'MURPHY_DOUBLE_BED': {'key': 'loc.murphy_bed', 'icon': '🛏️', 'name_en': 'Murphy Bed', 'name_ru': 'Откидная кровать'},
    'BED_ROLL': {'key': 'loc.bed_roll', 'icon': '⛺', 'name_en': 'Bed Roll', 'name_ru': 'Спальный мешок'},
    'SOFA': {'key': 'loc.sofa', 'icon': '🛋️', 'name_en': 'Sofa', 'name_ru': 'Диван'},
    'COUCH': {'key': 'loc.sofa', 'icon': '🛋️', 'name_en': 'Sofa', 'name_ru': 'Диван'},
    'LOVESEAT': {'key': 'loc.loveseat', 'icon': '🛋️', 'name_en': 'Loveseat', 'name_ru': 'Двухместный диван'},
    'LOVE_SEAT': {'key': 'loc.loveseat', 'icon': '🛋️', 'name_en': 'Loveseat', 'name_ru': 'Двухместный диван'},
    'SECTIONAL_SOFA': {'key': 'loc.sectional_sofa', 'icon': '🛋️', 'name_en': 'Sectional Sofa', 'name_ru': 'Секционный диван'},
    'CORNER_LOVESEAT': {'key': 'loc.corner_loveseat', 'icon': '🛋️', 'name_en': 'Corner Loveseat', 'name_ru': 'Угловой диванчик'},
    'MURPHY_LOVESEAT': {'key': 'loc.murphy_loveseat', 'icon': '🛋️', 'name_en': 'Murphy Loveseat', 'name_ru': 'Откидной диван'},
    'CHAIR': {'key': 'loc.chair', 'icon': '🪑', 'name_en': 'Chair', 'name_ru': 'Стул'},
    'CHAIR_LIVING': {'key': 'loc.chair_living', 'icon': '🪑', 'name_en': 'Living Chair', 'name_ru': 'Кресло'},
    'CAIR_LIVING': {'key': 'loc.chair_living', 'icon': '🪑', 'name_en': 'Living Chair', 'name_ru': 'Кресло'},
    'LIVING_CHAIR': {'key': 'loc.chair_living', 'icon': '🪑', 'name_en': 'Living Chair', 'name_ru': 'Кресло'},
    'CHAIR_DINING': {'key': 'loc.chair_dining', 'icon': '🪑', 'name_en': 'Dining Chair', 'name_ru': 'Обеденный стул'},
    'CHAIR_DESK': {'key': 'loc.chair_desk', 'icon': '🪑', 'name_en': 'Desk Chair', 'name_ru': 'Офисное кресло'},
    'CHAIR_STOOL': {'key': 'loc.chair_stool', 'icon': '🪑', 'name_en': 'Barstool', 'name_ru': 'Барный табурет'},
    'CHAIR_LOUNGE': {'key': 'loc.chair_lounge', 'icon': '🪑', 'name_en': 'Lounge Chair', 'name_ru': 'Шезлонг'},
    'CHAIR_LOUNGE_SOFA': {'key': 'loc.chair_lounge', 'icon': '🪑', 'name_en': 'Lounge Chair', 'name_ru': 'Шезлонг'},
    'CHAIR_LOUNGE_FLOAT': {'key': 'loc.chair_lounge_float', 'icon': '🏖️', 'name_en': 'Pool Float Lounger', 'name_ru': 'Надувной матрас / Шезлонг'},
    'OTTOMAN': {'key': 'loc.ottoman', 'icon': '🪑', 'name_en': 'Ottoman', 'name_ru': 'Пуф'},
    'BENCH': {'key': 'loc.bench', 'icon': '🪑', 'name_en': 'Bench', 'name_ru': 'Скамья'},
    'BENCH_OUTDOOR': {'key': 'loc.bench_outdoor', 'icon': '🪑', 'name_en': 'Outdoor Bench', 'name_ru': 'Садовая скамья'},
    'BENCH_OUTDOORS': {'key': 'loc.bench_outdoor', 'icon': '🪑', 'name_en': 'Outdoor Bench', 'name_ru': 'Садовая скамья'},
    'OUTDOOR_BENCH': {'key': 'loc.bench_outdoor', 'icon': '🪑', 'name_en': 'Outdoor Bench', 'name_ru': 'Садовая скамья'},
    'TABLE_DINING_LONG': {'key': 'loc.table_dining_long', 'icon': '🪚', 'name_en': 'Long Dining Table', 'name_ru': 'Длинный обеденный стол'},
    'TABLE_DNING_LONG': {'key': 'loc.table_dining_long', 'icon': '🪚', 'name_en': 'Long Dining Table', 'name_ru': 'Длинный обеденный стол'},
    'TABLE_DINING_SHORT': {'key': 'loc.table_dining_short', 'icon': '🪚', 'name_en': 'Short Dining Table', 'name_ru': 'Короткий обеденный стол'},
    'TABLE_DINING_1X': {'key': 'loc.table_dining', 'icon': '🪚', 'name_en': 'Dining Table', 'name_ru': 'Обеденный стол'},
    'TABLE_DINING_2X': {'key': 'loc.table_dining', 'icon': '🪚', 'name_en': 'Dining Table', 'name_ru': 'Обеденный стол'},
    'TABLE_DINING_3X': {'key': 'loc.table_dining', 'icon': '🪚', 'name_en': 'Dining Table', 'name_ru': 'Обеденный стол'},
    'TABLE_DINING_TALL_2X': {'key': 'loc.table_dining', 'icon': '🪚', 'name_en': 'Dining Table', 'name_ru': 'Обеденный стол'},
    'TABLE_DINING_ROUND_BIG': {'key': 'loc.table_round', 'icon': '🪚', 'name_en': 'Round Dining Table', 'name_ru': 'Круглый обеденный стол'},
    'TABLE_COFFEE': {'key': 'loc.table_coffee', 'icon': '🪚', 'name_en': 'Coffee Table', 'name_ru': 'Журнальный столик'},
    'COFFEETABLE': {'key': 'loc.table_coffee', 'icon': '🪚', 'name_en': 'Coffee Table', 'name_ru': 'Журнальный столик'},
    'DESK': {'key': 'loc.desk', 'icon': '🖥️', 'name_en': 'Desk', 'name_ru': 'Письменный стол'},
    'TABLE_ACCENT': {'key': 'loc.table_accent', 'icon': '🪚', 'name_en': 'Accent Table', 'name_ru': 'Приставной столик'},
    'TABLE_OUTDOOR': {'key': 'loc.table_outdoor', 'icon': '🪚', 'name_en': 'Outdoor Table', 'name_ru': 'Уличный стол'},
    'TABLE_OUTDOOR_UMBRELLA': {'key': 'loc.table_outdoor', 'icon': '🪚', 'name_en': 'Outdoor Table', 'name_ru': 'Уличный стол'},
    'TABLE_OUTDOOR_UNBRELLA': {'key': 'loc.table_outdoor', 'icon': '🪚', 'name_en': 'Outdoor Table', 'name_ru': 'Уличный стол'},
    'TABLE_PICNIC': {'key': 'loc.table_picnic', 'icon': '🧺', 'name_en': 'Picnic Table', 'name_ru': 'Стол для пикника'},
    'CLOSET': {'key': 'loc.closet', 'icon': '🚪', 'name_en': 'Closet / Wardrobe', 'name_ru': 'Шкаф / Гардероб'},
    'NONE': {'key': 'loc.none', 'icon': '🪵', 'name_en': 'Floor / Standing', 'name_ru': 'На месте / Пол'},
    'COUNTER': {'key': 'loc.counter', 'icon': '🍸', 'name_en': 'Counter', 'name_ru': 'Тумба / Столешница'},
    'COUNTER_CORNER': {'key': 'loc.counter_corner', 'icon': '🍸', 'name_en': 'Corner Counter', 'name_ru': 'Угловая тумба'},
    'COUNTER_ISLAND': {'key': 'loc.counter_island', 'icon': '🍸', 'name_en': 'Kitchen Island', 'name_ru': 'Кухонный остров'},
    'BAR': {'key': 'loc.bar', 'icon': '🍸', 'name_en': 'Bar Counter', 'name_ru': 'Барная стойка'},
    'BAR_2X': {'key': 'loc.bar', 'icon': '🍸', 'name_en': 'Bar Counter', 'name_ru': 'Барная стойка'},
    'BAR_3X': {'key': 'loc.bar', 'icon': '🍸', 'name_en': 'Bar Counter', 'name_ru': 'Барная стойка'},
    'FLOOR': {'key': 'loc.floor', 'icon': '🪵', 'name_en': 'Floor', 'name_ru': 'Пол'},
    'DANCE_FLOOR': {'key': 'loc.dance_floor', 'icon': '💃', 'name_en': 'Dance Floor', 'name_ru': 'Танцпол'},
    'YOGA_MAT': {'key': 'loc.yoga_mat', 'icon': '🧘', 'name_en': 'Yoga Mat', 'name_ru': 'Коврик для йоги'},
    'BEACH_TOWEL': {'key': 'loc.beach_towel', 'icon': '🏖️', 'name_en': 'Beach Towel', 'name_ru': 'Пляжное полотенце'},
    'BLANKET': {'key': 'loc.blanket', 'icon': '🧺', 'name_en': 'Blanket', 'name_ru': 'Плед / Покрывало'},
    'WALL': {'key': 'loc.wall', 'icon': '🧱', 'name_en': 'Wall', 'name_ru': 'Стена'},
    'DOOR': {'key': 'loc.door', 'icon': '🚪', 'name_en': 'Door', 'name_ru': 'Дверь'},
    'WINDOW': {'key': 'loc.window', 'icon': '🪟', 'name_en': 'Window', 'name_ru': 'Окно'},
    'MIRROR': {'key': 'loc.mirror', 'icon': '🪞', 'name_en': 'Mirror', 'name_ru': 'Зеркало'},
    'BATHTUB': {'key': 'loc.bathtub', 'icon': '🛁', 'name_en': 'Bathtub', 'name_ru': 'Ванна'},
    'CORNER_BATHTUB': {'key': 'loc.corner_bathtub', 'icon': '🛁', 'name_en': 'Corner Bathtub', 'name_ru': 'Угловая ванна'},
    'SHOWER': {'key': 'loc.shower', 'icon': '🚿', 'name_en': 'Shower', 'name_ru': 'Душ'},
    'SHOWER_TUB': {'key': 'loc.shower_tub', 'icon': '🛁', 'name_en': 'Shower Tub', 'name_ru': 'Ванна с душем'},
    'OPEN_SHOWER': {'key': 'loc.open_shower', 'icon': '🚿', 'name_en': 'Open Shower', 'name_ru': 'Открытый душ'},
    'HOTTUB': {'key': 'loc.hottub', 'icon': '♨️', 'name_en': 'Hot Tub', 'name_ru': 'Джакузи'},
    'SAUNA': {'key': 'loc.sauna', 'icon': '🧖', 'name_en': 'Sauna', 'name_ru': 'Сауна'},
    'SINK': {'key': 'loc.sink', 'icon': '🚰', 'name_en': 'Sink', 'name_ru': 'Раковина'},
    'TOILET': {'key': 'loc.toilet', 'icon': '🚽', 'name_en': 'Toilet', 'name_ru': 'Унитаз'},
    'TOILET_STALL': {'key': 'loc.toilet_stall', 'icon': '🚽', 'name_en': 'Toilet Stall', 'name_ru': 'Кабинка туалета'},
    'SQUAT_TOILET': {'key': 'loc.squat_toilet', 'icon': '🚽', 'name_en': 'Squat Toilet', 'name_ru': 'Напольный унитаз'},
    'PUBLIC_BATHROOM': {'key': 'loc.public_bathroom', 'icon': '🚻', 'name_en': 'Public Restroom', 'name_ru': 'Общественный туалет'},
    'MASSAGE_TABLE': {'key': 'loc.massage_table', 'icon': '💆', 'name_en': 'Massage Table', 'name_ru': 'Массажный стол'},
    'WORKOUT_MACHINE': {'key': 'loc.workout_machine', 'icon': '🏋️', 'name_en': 'Workout Machine', 'name_ru': 'Тренажер'},
    'PUNCHING_BAG': {'key': 'loc.punching_bag', 'icon': '🥊', 'name_en': 'Punching Bag', 'name_ru': 'Боксерская груша'},
    'SWING_SET': {'key': 'loc.swing_set', 'icon': '🎪', 'name_en': 'Swings', 'name_ru': 'Качели'},
    'COFFIN': {'key': 'loc.coffin', 'icon': '⚰️', 'name_en': 'Coffin', 'name_ru': 'Гроб'},
    'STOVE': {'key': 'loc.stove', 'icon': '🍳', 'name_en': 'Stove', 'name_ru': 'Плита'},
    'STRIP_POLE': {'key': 'loc.strip_pole', 'icon': '💈', 'name_en': 'Dance Pole', 'name_ru': 'Пилон'},
    'POLE': {'key': 'loc.strip_pole', 'icon': '💈', 'name_en': 'Dance Pole', 'name_ru': 'Пилон'},
    'LAP_CHAIR': {'key': 'loc.lap_chair', 'icon': '🪑', 'name_en': 'Lap Dance Chair', 'name_ru': 'Стул для приватного танца'},
}

# Categories dictionary
CATEGORY_MAP = {
    'VAGINAL': {'key': 'ww_cat.vaginal', 'name_en': 'Vaginal', 'name_ru': 'Вагинальный'},
    'ANAL': {'key': 'ww_cat.anal', 'name_en': 'Anal', 'name_ru': 'Анальный'},
    'ORALJOB': {'key': 'ww_cat.oraljob', 'name_en': 'Oral', 'name_ru': 'Оральный'},
    'BLOWJOB': {'key': 'ww_cat.oraljob', 'name_en': 'Oral', 'name_ru': 'Оральный'},
    'CUNNILINGUS': {'key': 'ww_cat.oraljob', 'name_en': 'Oral', 'name_ru': 'Оральный'},
    'HANDJOB': {'key': 'ww_cat.handjob', 'name_en': 'Handjob', 'name_ru': 'Мастурбация / Руки'},
    'FOOTJOB': {'key': 'ww_cat.footjob', 'name_en': 'Footjob', 'name_ru': 'Футджоб'},
    'TEASING': {'key': 'ww_cat.teasing', 'name_en': 'Teasing', 'name_ru': 'Тизинг / Ласки'},
    'CLIMAX': {'key': 'ww_cat.climax', 'name_en': 'Climax', 'name_ru': 'Кульминация / Финал'},
    'CLIMAXL': {'key': 'ww_cat.climax', 'name_en': 'Climax', 'name_ru': 'Кульминация / Финал'},
    'POLE_DANCE': {'key': 'ww_cat.pole_dance', 'name_en': 'Pole Dance', 'name_ru': 'Танец на пилоне'},
    'LAP_DANCE': {'key': 'ww_cat.lap_dance', 'name_en': 'Lap Dance', 'name_ru': 'Приватный танец'},
    'STRIP_TEASE': {'key': 'ww_cat.strip_tease', 'name_en': 'Striptease', 'name_ru': 'Стриптиз'},
    'DANCE': {'key': 'ww_cat.dance', 'name_en': 'Dance', 'name_ru': 'Танец'},
    'MISSIONARY': {'key': 'ww_cat.missionary', 'name_en': 'Missionary', 'name_ru': 'Миссионерская'},
    'DOGGYSTYLE': {'key': 'ww_cat.doggystyle', 'name_en': 'Doggystyle', 'name_ru': 'Догги-стайл'},
    'COWGIRL': {'key': 'ww_cat.cowgirl', 'name_en': 'Cowgirl', 'name_ru': 'Наездница'},
    'STANDING': {'key': 'ww_cat.standing', 'name_en': 'Standing', 'name_ru': 'Стоя'},
    'KNEELING': {'key': 'ww_cat.kneeling', 'name_en': 'Kneeling', 'name_ru': 'На коленях'},
    'SITTING': {'key': 'ww_cat.sitting', 'name_en': 'Sitting', 'name_ru': 'Сидя'},
    'PRONE': {'key': 'ww_cat.prone', 'name_en': 'Prone', 'name_ru': 'Лежа'},
    'MASTURBATION': {'key': 'ww_cat.masturbation', 'name_en': 'Masturbation', 'name_ru': 'Мастурбация'},
    'TITJOB': {'key': 'ww_cat.titjob', 'name_en': 'Titjob', 'name_ru': 'Ласки грудью'},
    'KISSING': {'key': 'ww_cat.kissing', 'name_en': 'Kissing', 'name_ru': 'Поцелуи'},
    'SPOONING': {'key': 'ww_cat.spooning', 'name_en': 'Spooning', 'name_ru': 'В позе ложки'},
    'HANDJOB, SPOONING': {'key': 'ww_cat.handjob', 'name_en': 'Handjob / Spooning', 'name_ru': 'Мастурбация / В позе ложки'},
}


def is_ww_animation_snippet(raw_bytes_or_text):
    """Быстрая проверка: является ли сниппет тюнингом анимаций WickedWhims."""
    if isinstance(raw_bytes_or_text, bytes):
        low = raw_bytes_or_text[:4096].lower()
        if b'wickedwhims' in low or b'wickedwoohoo' in low or b'stripclub' in low or b'strip_club' in low or b'animationpackage' in low:
            return True
        return False
    elif isinstance(raw_bytes_or_text, str):
        low = raw_bytes_or_text[:4096].lower()
        return 'wickedwhims' in low or 'wickedwoohoo' in low or 'stripclub' in low or 'strip_club' in low or 'animationpackage' in low
    return False


def normalize_location_name(loc_str):
    """Нормализует строковый идентификатор локации."""
    if not loc_str:
        return None
    s = loc_str.strip().upper()
    # Замена дефисов и пробелов
    s = s.replace('-', '_').replace(' ', '_')
    # Специфические исправления: убираем префиксы LOC_ и LOCATION_
    if s.startswith('LOC_'):
        s = s[4:]
    elif s.startswith('LOCATION_'):
        s = s[9:]
    elif s.startswith('LOC.'):
        s = s[4:]
    if s == 'LO' or not s:
        return None
    if s.isdigit():
        return f'PROP_{s}'
    return s


def parse_ww_animation_xml(xml_content, stbl_lookup_fn=None):
    """Разбирает XML-сниппет WickedWhims и возвращает структурированный словарь."""
    if isinstance(xml_content, bytes):
        text = xml_content.decode('utf-8', errors='ignore')
    else:
        text = str(xml_content)

    try:
        root = ET.fromstring(text)
    except Exception as e:
        return None

    c = root.attrib.get('c', '')
    m = root.attrib.get('m', '')
    is_dance = 'StripClubDance' in c or 'stripclub' in m

    # Проверяем, что это поддерживаемый класс или модуль
    if not (c in WW_CLASSES or any(mod in m for mod in WW_MODULES) or 'WickedWhims' in c or 'WickedWoohoo' in c):
        # Дополнительная проверка тегов
        if root.find(".//T[@n='wickedwhims_animations']") is None and \
           root.find(".//T[@n='wickedwoohoo_animations']") is None and \
           root.find(".//T[@n='wickedwhims_dance_animations']") is None:
            return None

    def get_text(node):
        return (node.text or '').strip() if node is not None else ''

    def resolve_or_text(node):
        if node is None or not node.text:
            return ''
        t = node.text.strip()
        if (t.startswith('0x') or t.startswith('0X')) and stbl_lookup_fn:
            try:
                h = int(t, 16)
                res = stbl_lookup_fn(h)
                if res:
                    return res
            except ValueError:
                pass
        return t

    # Список анимаций
    anim_nodes = root.find(".//L[@n='animations_list']")
    if anim_nodes is None:
        anim_nodes = root.find(".//L[@n='dance_animations_list']")

    if anim_nodes is None:
        return None

    pkg_name = root.attrib.get('n', '')
    pkg_id = root.attrib.get('s', '')

    animations = []
    author_counts = Counter()
    category_counts = Counter()
    location_counts = Counter()
    custom_props = set()
    actor_gender_combos = Counter()

    for item in anim_nodes:
        name = resolve_or_text(item.find(".//T[@n='animation_raw_display_name']"))
        stage_name = get_text(item.find(".//T[@n='animation_stage_name']"))
        if not name:
            name = stage_name or get_text(item.find(".//T[@n='animation_clip_name']")) or f"Animation {len(animations) + 1}"

        author = get_text(item.find(".//T[@n='animation_author']"))
        if author:
            # Очистка имени автора (например, убираем восклицательные знаки)
            author = author.lstrip('!')
            author_counts[author] += 1

        cat_raw = get_text(item.find(".//T[@n='animation_category']")).strip().upper()
        if cat_raw.startswith('WW_CAT_') or cat_raw.startswith('WW_CAT.'):
            cat = cat_raw[7:]
        elif cat_raw.startswith('CAT_'):
            cat = cat_raw[4:]
        else:
            cat = cat_raw

        if not cat and is_dance:
            cat = 'POLE_DANCE' if 'pole' in name.lower() else 'LAP_DANCE'
        if cat:
            category_counts[cat] += 1

        tags_raw = get_text(item.find(".//T[@n='animation_tags']"))
        tags = [t.strip().upper() for t in tags_raw.split(',') if t.strip()] if tags_raw else []

        # Локации / объекты
        locs_raw = get_text(item.find(".//T[@n='animation_locations']"))
        locations = []
        if locs_raw:
            for part in locs_raw.split(','):
                norm = normalize_location_name(part)
                if norm:
                    locations.append(norm)
                    location_counts[norm] += 1

        # Кастомные объекты / пропсы локаций
        custom_locs_raw = get_text(item.find(".//T[@n='animation_custom_locations']"))
        custom_locations = []
        if custom_locs_raw:
            for part in custom_locs_raw.split(','):
                p = part.strip()
                if p:
                    custom_locations.append(p)
                    custom_props.add(p)
                    prop_key = f'PROP_{p}'
                    location_counts[prop_key] += 1

        # Предметы реквизита / переносные объекты / модовые пропсы (джойстик, телефон, бутылка и т.д.)
        item_props = []
        props_list_node = item.find(".//L[@n='animation_props_list']")
        if props_list_node is not None:
            for p_node in props_list_node.findall('./U'):
                p_id = get_text(p_node.find(".//T[@n='prop_id']"))
                p_type = get_text(p_node.find(".//T[@n='prop_type']")).upper()
                p_guids_raw = get_text(p_node.find(".//T[@n='prop_guids']"))
                p_clip = get_text(p_node.find(".//T[@n='prop_animation_clip_name']"))

                guids = [g.strip() for g in p_guids_raw.split(',') if g.strip()] if p_guids_raw else []
                if guids:
                    main_guid = guids[0]
                    for gid in guids:
                        custom_props.add(gid)
                    item_props.append({
                        'propId': main_guid,
                        'allGuids': guids,
                        'numericId': p_id,
                        'type': p_type,
                        'clip': p_clip,
                    })
                    location_counts[f'PROP_{main_guid}'] += 1
                elif p_clip:
                    gid = p_id or '0'
                    item_props.append({
                        'propId': gid,
                        'allGuids': [gid],
                        'numericId': p_id,
                        'type': p_type,
                        'clip': p_clip,
                    })

        loops_str = get_text(item.find(".//T[@n='animation_loops']"))
        loops = int(loops_str) if loops_str.isdigit() else 1

        next_stages_raw = get_text(item.find(".//T[@n='animation_next_stages']"))
        next_stages = [s.strip() for s in next_stages_raw.split(',') if s.strip()] if next_stages_raw else []

        # Актеры
        actors = []
        actors_list_node = item.find(".//L[@n='animation_actors_list']")
        if actors_list_node is None:
            actors_list_node = item.find(".//*[@n='animation_actors_list']")
        if actors_list_node is not None:
            for act_node in actors_list_node:
                act_id = get_text(act_node.find(".//T[@n='actor_id']"))
                clip = get_text(act_node.find(".//T[@n='animation_clip_name']"))
                genders = get_text(act_node.find(".//T[@n='animation_genders']")).upper() or 'ANY'
                pref_gender = get_text(act_node.find(".//T[@n='animation_pref_gender']")).upper()
                act_type = get_text(act_node.find(".//T[@n='animation_type']")).upper()
                naked_type = get_text(act_node.find(".//T[@n='animation_naked_type']")).upper()

                actors.append({
                    'id': act_id,
                    'clip': clip,
                    'gender': pref_gender or genders,
                    'genders': genders,
                    'role': act_type,
                    'naked': naked_type,
                })

        # Сводка по полу участников для этой анимации
        if actors:
            g_parts = []
            for a in actors:
                g = a['gender']
                if 'MALE' in g and 'FEMALE' not in g:
                    g_parts.append('M')
                elif 'FEMALE' in g:
                    g_parts.append('F')
                else:
                    g_parts.append('?')
            combo = '+'.join(sorted(g_parts))
            actor_gender_combos[f"{len(actors)}p ({combo})"] += 1
        elif is_dance:
            actor_gender_combos["1p (F)"] += 1

        animations.append({
            'name': name,
            'author': author,
            'category': cat,
            'tags': tags,
            'locations': locations,
            'customLocations': custom_locations,
            'itemProps': item_props,
            'loops': loops,
            'stageName': stage_name,
            'nextStages': next_stages,
            'actorsCount': len(actors),
            'actors': actors,
            'objectClip': get_text(item.find(".//T[@n='object_animation_clip_name']")),
        })

    # Формируем структурированные объекты / мебель
    unique_objects = []
    for loc_code, cnt in location_counts.most_common():
        if loc_code.startswith('PROP_'):
            prop_id = loc_code[5:]
            unique_objects.append({
                'id': loc_code,
                'propId': prop_id,
                'isCustom': True,
                'icon': '🧸',
                'name_en': f'Custom Prop #{prop_id}',
                'name_ru': f'Доп. объект #{prop_id}',
                'count': cnt,
            })
        elif loc_code in LOCATION_MAP:
            info = LOCATION_MAP[loc_code]
            unique_objects.append({
                'id': loc_code,
                'isCustom': False,
                'key': info['key'],
                'icon': info['icon'],
                'name_en': info['name_en'],
                'name_ru': info['name_ru'],
                'count': cnt,
            })
        else:
            # Неизвестная стандартная локация
            clean_name = loc_code.replace('_', ' ').title()
            unique_objects.append({
                'id': loc_code,
                'isCustom': False,
                'icon': '📍',
                'name_en': clean_name,
                'name_ru': clean_name,
                'count': cnt,
            })

    # Категории
    categories = []
    for cat_code, cnt in category_counts.most_common():
        info = CATEGORY_MAP.get(cat_code)
        if info:
            categories.append({
                'id': cat_code,
                'key': info['key'],
                'name_en': info['name_en'],
                'name_ru': info['name_ru'],
                'count': cnt,
            })
        else:
            clean_name = re.sub(r'^(WW_CAT_|CAT_|WW_CAT\.)', '', cat_code, flags=re.I).replace('_', ' ').title()
            categories.append({
                'id': cat_code,
                'name_en': clean_name,
                'name_ru': clean_name,
                'count': cnt,
            })

    # Основной автор
    primary_author = author_counts.most_common(1)[0][0] if author_counts else ''

    return {
        'packageName': pkg_name,
        'packageId': pkg_id,
        'isDance': is_dance,
        'primaryAuthor': primary_author,
        'authors': [a for a, _ in author_counts.most_common()],
        'animationsCount': len(animations),
        'objects': unique_objects,
        'categories': categories,
        'actorsSummary': [{'label': k, 'count': v} for k, v in actor_gender_combos.most_common()],
        'animations': animations,
    }

