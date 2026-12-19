# -*- coding: utf-8 -*-
"""
ts4.game_catalog — Игровой каталог модов (CAS и Build/Buy) с распределением по категориям The Sims 4.

Индексирует .package и .packageoff в папке Mods (включая вложенные предметы внутри Merge-паков),
кэширует результаты инкрементально в SQLite (таблица catalog_index) и предоставляет:
- многоуровневое дерево игровых категорий CAS (Голова -> Тело -> Оккультные -> Питомцы)
  и Build/Buy (по функциям и комнатам) с живыми счётчиками;
- фильтрацию по полу, возрасту, наряду, комнате, стилю, статусу, поиску;
- сортировку и пагинацию.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import struct
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from . import buildbuy_editor
from . import cache_db
from . import casp
from . import dbpf
from . import enums
from . import merge
from . import modinfo

# =========================================================================
# 1. Многоуровневая иерархия категорий CAS (в точном игровом порядке)
# =========================================================================

def _n(nid: str, icon: str, children: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    return {
        'id': nid,
        'icon': icon,
        'i18nKey': f'catalog.cas_tree.{nid}',
        'children': children or [],
    }


CAS_TREE: List[Dict[str, Any]] = [
    _n('head', '🗣️', [
        _n('head_skintone', '🎨'),
        _n('head_face', '👤'),
        _n('head_skin_details', '✨', [
            _n('sd_forehead', '〰️'),
            _n('sd_mouth_crease', '〰️'),
            _n('sd_freckles', '✨'),
            _n('sd_dimple_l', '🫧'),
            _n('sd_dimple_r', '🫧'),
            _n('sd_mole_lip_l', '⚫'),
            _n('sd_mole_lip_r', '⚫'),
            _n('sd_mole_cheek_l', '⚫'),
            _n('sd_mole_cheek_r', '⚫'),
            _n('sd_acne', '🔴'),
            _n('sd_scars', '🩹'),
            _n('sd_face_scars', '🩹'),
            _n('sd_mole_face', '⚫'),
            _n('sd_birthmark_face', '🌙'),
        ]),
        _n('head_teeth', '🦷'),
        _n('head_brow_details', '🤨'),
        _n('head_cheek_details', '🫥', [
            _n('cheek_left', '◀️'),
            _n('cheek_right', '▶️'),
        ]),
        _n('head_eye_socket', '👁️'),
        _n('head_eye_lid', '👁️'),
        _n('head_mouth_details', '👄'),
        _n('head_eyes', '👀'),
        _n('head_hair', '💇', [
            _n('hair_short', '✂️'),
            _n('hair_medium', '💇'),
            _n('hair_long', '👱‍♀️'),
            _n('hair_updo', '🎀'),
        ]),
        _n('head_facial_hair', '🧔', [
            _n('fh_beard', '🧔'),
            _n('fh_goatee', '🐐'),
            _n('fh_mustache', '👨'),
        ]),
        _n('head_hats', '👒', [
            _n('hat_brim', '👒'),
            _n('hat_brimless', '🧶'),
            _n('hat_cap', '🧢'),
            _n('hat_deco', '👑'),
            _n('hat_other', '🎩'),
        ]),
        _n('head_accessories', '💎', [
            _n('head_earrings', '💎'),
            _n('head_piercing', '📍', [
                _n('piercing_brow_l', '📍'),
                _n('piercing_brow_r', '📍'),
                _n('piercing_nose_l', '📍'),
                _n('piercing_nose_r', '📍'),
                _n('piercing_lip_l', '📍'),
                _n('piercing_lip_r', '📍'),
                _n('piercing_other', '📍'),
            ]),
            _n('head_glasses', '👓'),
            _n('head_necklaces', '📿'),
            _n('head_medical', '🩺'),
        ]),
        _n('head_makeup', '💄', [
            _n('makeup_eyes', '👁️'),
            _n('makeup_eyeliner', '✒️'),
            _n('makeup_eyelashes', '🪄'),
            _n('makeup_blush', '🌸'),
            _n('makeup_lips', '💋'),
            _n('makeup_facepaint', '🎭'),
        ]),
        _n('head_face_presets', '🎭', [
            _n('preset_cheeks', '🫧'),
            _n('preset_nose', '👃'),
            _n('preset_eyes', '👀'),
            _n('preset_head', '🗣️'),
            _n('preset_mouth', '👄'),
            _n('preset_chin', '🧑'),
            _n('preset_ears', '👂'),
            _n('preset_jaw', '🧱'),
            _n('preset_eyebrows', '🤨'),
            _n('preset_other_face', '🎭'),
        ]),
        _n('head_eyebrows', '🤨'),
    ]),
    _n('body', '🧍', [
        _n('body_skintone', '🎨'),
        _n('body_presets', '🧬'),
        _n('body_tattoos', '🐉', [
            _n('tat_arm_ll', '💪'),
            _n('tat_arm_lr', '💪'),
            _n('tat_arm_ul', '💪'),
            _n('tat_arm_ur', '💪'),
            _n('tat_leg_l', '🦵'),
            _n('tat_leg_r', '🦵'),
            _n('tat_back_low', '🐉'),
            _n('tat_back_up', '🐉'),
            _n('tat_front_low', '🐉'),
            _n('tat_front_up', '🐉'),
            _n('tat_head', '🗣️'),
        ]),
        _n('body_hair', '🪒', [
            _n('bh_arms', '💪'),
            _n('bh_front', '🧍'),
            _n('bh_back', '🧍'),
            _n('bh_legs', '🦵'),
        ]),
        _n('body_scars', '🩹', [
            _n('bs_arm_l', '🩹'),
            _n('bs_arm_r', '🩹'),
            _n('bs_front', '🩹'),
            _n('bs_back', '🩹'),
            _n('bs_leg_l', '🩹'),
            _n('bs_leg_r', '🩹'),
        ]),
        _n('body_skin_details', '✨', [
            _n('bsd_freckles', '✨'),
            _n('bsd_bm_back', '🌙'),
            _n('bsd_bm_front', '🌙'),
            _n('bsd_bm_arms', '🌙'),
            _n('bsd_mole_front', '⚫'),
            _n('bsd_mole_back', '⚫'),
            _n('bsd_bm_legs', '🌙'),
            _n('bsd_stretch_front', '〰️'),
            _n('bsd_stretch_back', '〰️'),
            _n('bsd_other', '✨'),
        ]),
        _n('body_medical', '🩺'),
        _n('body_tops', '👚', [
            _n('top_blouse', '👚'),
            _n('top_jacket', '🧥'),
            _n('top_tshirt', '👕'),
            _n('top_sweater', '🧶'),
            _n('top_tank', '🎽'),
            _n('top_buttonup', '👔'),
            _n('top_sweatshirt', '🧥'),
            _n('top_suitjacket', '🤵'),
            _n('top_polo', '👕'),
            _n('top_bra', '👙'),
            _n('top_swim', '👙'),
            _n('top_vest', '🦺'),
            _n('top_other', '👚'),
        ]),
        _n('body_fullbody', '👗', [
            _n('fb_jumpsuit', '🤸'),
            _n('fb_longdress', '👗'),
            _n('fb_shortdress', '👗'),
            _n('fb_suits', '🤵'),
            _n('fb_outerwear', '🧥'),
            _n('fb_costume', '🎭'),
            _n('fb_robe', '🛁'),
            _n('fb_lingerie', '👙'),
            _n('fb_apron', '👩‍🍳'),
            _n('fb_overall', '👖'),
            _n('fb_swimsuit', '🩱'),
            _n('fb_other', '👗'),
        ]),
        _n('body_bottoms', '👖', [
            _n('bot_pants', '👖'),
            _n('bot_skirt', '👗'),
            _n('bot_shorts', '🩳'),
            _n('bot_leggings', '🩰'),
            _n('bot_jeans', '👖'),
            _n('bot_cropped', '👖'),
            _n('bot_underwear_f', '🩲'),
            _n('bot_underwear_m', '🩲'),
            _n('bot_swimwear', '🩱'),
            _n('bot_other', '👖'),
        ]),
        _n('body_accessories', '💍', [
            _n('acc_bracelets', '⌚', [
                _n('bracelet_l', '◀️'),
                _n('bracelet_r', '▶️'),
            ]),
            _n('acc_gloves', '🧤'),
            _n('acc_rings', '💍', [
                _n('ring_idx_l', '💍'),
                _n('ring_idx_r', '💍'),
                _n('ring_mid_l', '💍'),
                _n('ring_mid_r', '💍'),
                _n('ring_third_l', '💍'),
                _n('ring_third_r', '💍'),
            ]),
            _n('acc_fingernails', '💅'),
            _n('acc_toenails', '🦶'),
            _n('acc_tights', '🩰'),
            _n('acc_socks', '🧦'),
            _n('acc_skin_spec', '💧'),
            _n('acc_base_layer', '👕'),
            _n('acc_other', '🎀'),
        ]),
        _n('body_shoes', '👠', [
            _n('shoes_sandals', '👡'),
            _n('shoes_flats', '🥿'),
            _n('shoes_laceup_adult', '👞'),
            _n('shoes_loafers', '👞'),
            _n('shoes_slippers', '🩴'),
            _n('shoes_heels', '👠'),
            _n('shoes_wedges', '👠'),
            _n('shoes_sneakers', '👟'),
            _n('shoes_laceup_child', '👟'),
            _n('shoes_boots', '🥾'),
            _n('shoes_other', '👞'),
        ]),
    ]),
    _n('occult_special', '🧛', [
        _n('occ_wings', '🦋'),
        _n('occ_horns', '😈'),
        _n('occ_tails_ears', '🧝'),
        _n('occ_vampire', '🧛'),
        _n('occ_mermaid', '🧜‍♀️'),
        _n('occ_werewolf', '🐺'),
        _n('occ_alien', '👽'),
        _n('occ_spellcaster', '🔮'),
        _n('occ_fairy', '🧚'),
    ]),
    _n('pets_horses', '🐾', [
        _n('pets_dogs_cats', '🐕', [
            _n('pet_clothing', '🧥'),
            _n('pet_collars', '📿'),
            _n('pet_hats', '🎩'),
            _n('pet_accessories', '🎀'),
            _n('pet_coat_fur', '🐾'),
            _n('pet_head_eyes', '👀'),
            _n('pet_ears_tail', '🦊'),
            _n('pet_other', '🐾'),
        ]),
        _n('pets_horses_group', '🐴', [
            _n('horse_saddles', '🏇'),
            _n('horse_bridles_reins', '🐎'),
            _n('horse_blankets', '🧣'),
            _n('horse_hats_acc', '👑'),
            _n('horse_hair', '🐴'),
            _n('horse_horn', '🦄'),
            _n('horse_coat_hooves', '🎨'),
            _n('horse_other', '🐎'),
        ]),
    ]),
    _n('other_cas', '🧩', [
        _n('cas_sliders', '🎚️'),
        _n('cas_haircolor', '🎨'),
        _n('cas_other', '🧩'),
    ]),
]


def _build_cas_index_maps(nodes: List[Dict[str, Any]]) -> Tuple[Dict[str, Set[str]], Dict[str, str], Dict[str, str]]:
    desc_map: Dict[str, Set[str]] = {}
    i18n_map: Dict[str, str] = {}
    icon_map: Dict[str, str] = {}

    def _walk(node: Dict[str, Any]) -> Set[str]:
        nid = node['id']
        i18n_map[nid] = node['i18nKey']
        icon_map[nid] = node['icon']
        s: Set[str] = {nid}
        for ch in node.get('children') or ():
            s |= _walk(ch)
        desc_map[nid] = s
        return s

    for n in nodes:
        _walk(n)
    return desc_map, i18n_map, icon_map


_CAS_DESCENDANTS, _CAS_NODE_I18N, _CAS_NODE_ICON = _build_cas_index_maps(CAS_TREE)
CAS_ROOT_IDS: Set[str] = {n['id'] for n in CAS_TREE}

# Маппинг BodyType int -> листовой node_id (кроме динамических Hair / FacialHair / Hat / Top / FullBody / Bottom / Shoes)
_DIRECT_BT_TO_CAS_NODE: Dict[int, str] = {
    3: 'head_face',
    4: 'head_teeth',
    9: 'acc_other',
    10: 'head_earrings',
    11: 'head_glasses',
    12: 'head_necklaces',
    13: 'acc_gloves',
    14: 'bracelet_l',
    15: 'bracelet_r',
    16: 'piercing_lip_l',
    17: 'piercing_lip_r',
    18: 'piercing_nose_l',
    19: 'piercing_nose_r',
    20: 'piercing_brow_l',
    21: 'piercing_brow_r',
    22: 'ring_idx_l',
    23: 'ring_idx_r',
    24: 'ring_third_l',
    25: 'ring_third_r',
    26: 'ring_mid_l',
    27: 'ring_mid_r',
    29: 'makeup_lips',
    30: 'makeup_eyes',
    31: 'makeup_eyeliner',
    32: 'makeup_blush',
    33: 'makeup_facepaint',
    34: 'head_eyebrows',
    35: 'head_eyes',
    36: 'acc_socks',
    37: 'makeup_eyelashes',
    38: 'sd_forehead',
    39: 'sd_freckles',
    40: 'sd_dimple_l',
    41: 'sd_dimple_r',
    42: 'acc_tights',
    43: 'sd_mole_lip_l',
    44: 'sd_mole_lip_r',
    45: 'tat_arm_ll',
    46: 'tat_arm_ul',
    47: 'tat_arm_lr',
    48: 'tat_arm_ur',
    49: 'tat_leg_l',
    50: 'tat_leg_r',
    51: 'tat_back_low',
    52: 'tat_back_up',
    53: 'tat_front_low',
    54: 'tat_front_up',
    55: 'sd_mole_cheek_l',
    56: 'sd_mole_cheek_r',
    57: 'sd_mouth_crease',
    58: 'body_skintone',
    59: 'pet_coat_fur',
    62: 'pet_head_eyes',
    63: 'head_eyes',
    64: 'head_brow_details',
    65: 'head_eye_socket',
    66: 'head_eye_lid',
    67: 'head_mouth_details',
    68: 'cheek_left',
    69: 'cheek_right',
    70: 'sd_scars',
    71: 'sd_scars',
    72: 'sd_acne',
    73: 'acc_fingernails',
    74: 'acc_toenails',
    75: 'cas_haircolor',
    76: 'sd_scars',
    77: 'bsd_freckles',
    78: 'bh_arms',
    79: 'bh_legs',
    80: 'bh_front',
    81: 'bh_back',
    82: 'bs_arm_l',
    83: 'bs_arm_r',
    84: 'bs_front',
    85: 'bs_back',
    86: 'bs_leg_l',
    87: 'bs_leg_r',
    88: 'acc_other',
    89: 'sd_acne',
    90: 'sd_face_scars',
    91: 'sd_birthmark_face',
    92: 'bsd_bm_back',
    93: 'bsd_bm_front',
    94: 'bsd_bm_arms',
    95: 'sd_mole_face',
    96: 'bsd_mole_front',
    97: 'bsd_mole_back',
    98: 'bsd_bm_legs',
    99: 'bsd_stretch_front',
    100: 'bsd_stretch_back',
    101: 'horse_saddles',
    102: 'horse_bridles_reins',
    103: 'horse_bridles_reins',
    104: 'horse_blankets',
    105: 'horse_coat_hooves',
    106: 'horse_hair',
    107: 'horse_hair',
    108: 'horse_hair',
    109: 'horse_hair',
    110: 'occ_horns',
    111: 'horse_hair',
    112: 'bsd_other',
    113: 'tat_head',
    114: 'occ_wings',
    115: 'hat_deco',
    116: 'acc_skin_spec',
    117: 'acc_base_layer',
}

_TAG_SUBTYPE_MAP: Dict[int, Dict[int, str]] = {
    # 2 = Hair
    2: {
        149: 'hair_short', 662: 'hair_short',
        150: 'hair_medium', 820: 'hair_medium',
        151: 'hair_long', 664: 'hair_long',
        2173: 'hair_updo',
    },
    # 28 = FacialHair
    28: {
        378: 'fh_beard',
        379: 'fh_goatee',
        380: 'fh_mustache',
    },
    # 1 = Hat
    1: {
        371: 'hat_brim',
        372: 'hat_brimless', 2428: 'hat_brimless',
        373: 'hat_cap',
        3302: 'hat_deco',
    },
    # 6 = Top
    6: {
        155: 'top_blouse',
        295: 'top_jacket',
        296: 'top_tshirt',
        297: 'top_sweater',
        360: 'top_tank',
        395: 'top_buttonup',
        941: 'top_sweatshirt',
        942: 'top_suitjacket',
        943: 'top_polo',
        944: 'top_bra',
        1236: 'top_swim',
        156: 'top_vest',
    },
    # 5 = FullBody
    5: {
        374: 'fb_jumpsuit',
        375: 'fb_longdress',
        376: 'fb_shortdress',
        377: 'fb_suits',
        947: 'fb_outerwear',
        948: 'fb_costume', 124958: 'fb_costume',
        949: 'fb_robe',
        950: 'fb_lingerie',
        951: 'fb_apron',
        952: 'fb_overall',
        1237: 'fb_swimsuit',
    },
    # 7 = Bottom
    7: {
        152: 'bot_pants',
        153: 'bot_skirt',
        154: 'bot_shorts',
        381: 'bot_leggings',
        382: 'bot_jeans',
        945: 'bot_cropped',
        946: 'bot_underwear_f', 1543: 'bot_underwear_f',
        1040: 'bot_underwear_m',
        1235: 'bot_swimwear', 1238: 'bot_swimwear', 1544: 'bot_swimwear',
    },
    # 8 = Shoes
    8: {
        390: 'shoes_sandals',
        385: 'shoes_flats',
        387: 'shoes_laceup_adult',
        389: 'shoes_loafers',
        391: 'shoes_slippers',
        386: 'shoes_heels',
        393: 'shoes_wedges',
        392: 'shoes_sneakers',
        388: 'shoes_laceup_child',
        384: 'shoes_boots',
    },
}

_DYNAMIC_BT_FALLBACK: Dict[int, str] = {
    2: 'head_hair',
    28: 'fh_goatee',
    1: 'hat_other',
    6: 'top_other',
    5: 'fb_other',
    7: 'bot_other',
    8: 'shoes_other',
}

_TEETH_TAG_IDS: Set[int] = {1647, 1648, 1649, 1652}
_OCCULT_TAG_TO_NODE: Dict[int, str] = {
    1677: 'occ_vampire',
    2208: 'occ_mermaid',
    2779: 'occ_werewolf',
    3005: 'occ_alien',
    2279: 'occ_spellcaster',
    3305: 'occ_fairy',
}
_OCCULT_BIT_TO_NODE: Tuple[Tuple[int, str], ...] = (
    (2, 'occ_alien'),
    (4, 'occ_vampire'),
    (8, 'occ_mermaid'),
    (16, 'occ_spellcaster'),
    (32, 'occ_werewolf'),
    (64, 'occ_fairy'),
)

_PRESET_REGION_TO_NODE: Dict[int, str] = {
    0: 'preset_eyes',
    1: 'preset_nose',
    2: 'preset_mouth',
    3: 'preset_cheeks',
    4: 'preset_head',
    5: 'preset_jaw',
    6: 'preset_chin',
    9: 'preset_ears',
    28: 'body_presets',
    29: 'body_presets',
    30: 'body_presets',
    31: 'body_presets',
    32: 'body_presets',
    33: 'body_presets',
    34: 'body_presets',
    35: 'body_presets',
    36: 'body_presets',
}

OUTFIT_TAGS: Dict[int, str] = {
    77: 'Everyday',
    78: 'Formal',
    80: 'Athletic',
    81: 'Sleep',
    83: 'Party',
    82: 'Swimwear',
    1229: 'Swimwear',
    2053: 'HotWeather',
    2054: 'ColdWeather',
}

# =========================================================================
# 2. Иерархия категорий Build/Buy (по функциям, комнатам и стилям)
# =========================================================================

BB_FUNC_GROUPS: List[Dict[str, Any]] = [
    {
        'id': 'Comfort',
        'icon': '🛋️',
        'i18nKey': 'catalog.bb_group.Comfort',
        'subcats': [
            {'id': 'Sofas', 'icon': '🛋️', 'i18nKey': 'catalog.bb.Sofas', 'tagNames': ['BuyCatSS_Sofa', 'BuyCatSS_LoveSeat', 'BuyCatSS_OutdoorSeating']},
            {'id': 'Chairs', 'icon': '🪑', 'i18nKey': 'catalog.bb.Chairs', 'tagNames': ['BuyCatSS_DiningChair', 'BuyCatSS_LivingChair', 'BuyCatSS_DeskChair', 'BuyCatSS_Barstool', 'BuyCatSS_OutdoorChair', 'BuyCatSS_OutdoorBench', 'BuyCatSS_NobleThrone']},
            {'id': 'Beds', 'icon': '🛏️', 'i18nKey': 'catalog.bb.Beds', 'tagNames': ['BuyCatSS_Bed', 'BuyCatSS_BedDouble', 'BuyCatSS_BedSingle', 'BuyCatSS_BunkBed']},
            {'id': 'PetComfort', 'icon': '🐾', 'i18nKey': 'catalog.bb.PetComfort', 'tagNames': ['BuyCatSS_PetBed', 'BuyCatSS_ScratchingPost', 'BuyCatSS_PetFurniture']},
            {'id': 'MiscComfort', 'icon': '💺', 'i18nKey': 'catalog.bb.MiscComfort', 'tagNames': ['BuyCatSS_MiscComfort']},
        ],
    },
    {
        'id': 'Surfaces',
        'icon': '🍽️',
        'i18nKey': 'catalog.bb_group.Surfaces',
        'subcats': [
            {'id': 'DiningTables', 'icon': '🍽️', 'i18nKey': 'catalog.bb.DiningTables', 'tagNames': ['BuyCatSS_DiningTable', 'BuyCatSS_DiningTableLong', 'BuyCatSS_DiningTableShort', 'BuyCatSS_OutdoorTable']},
            {'id': 'CoffeeEndTables', 'icon': '☕', 'i18nKey': 'catalog.bb.CoffeeEndTables', 'tagNames': ['BuyCatSS_CoffeeTable', 'BuyCatSS_EndTable', 'BuyCatSS_AccentTable', 'BuyCatSS_HallwayTable']},
            {'id': 'Desks', 'icon': '🖥️', 'i18nKey': 'catalog.bb.Desks', 'tagNames': ['BuyCatSS_Desk']},
            {'id': 'Counters', 'icon': '🍳', 'i18nKey': 'catalog.bb.Counters', 'tagNames': ['BuyCatSS_Counter']},
            {'id': 'Displays', 'icon': '🖼️', 'i18nKey': 'catalog.bb.Displays', 'tagNames': ['BuyCatSS_Display', 'BuyCatSS_ElementDisplay', 'BuyCatSS_ModularShelving']},
            {'id': 'MiscSurface', 'icon': '📦', 'i18nKey': 'catalog.bb.MiscSurface', 'tagNames': ['BuyCatSS_MiscSurface']},
        ],
    },
    {
        'id': 'Storage',
        'icon': '🗄️',
        'i18nKey': 'catalog.bb_group.Storage',
        'subcats': [
            {'id': 'Bookshelves', 'icon': '📚', 'i18nKey': 'catalog.bb.Bookshelves', 'tagNames': ['BuyCatSS_Bookshelf']},
            {'id': 'Dressers', 'icon': '👕', 'i18nKey': 'catalog.bb.Dressers', 'tagNames': ['BuyCatSS_Dresser', 'BuyCatSS_Dresser_Clothes']},
            {'id': 'Cabinets', 'icon': '🗄️', 'i18nKey': 'catalog.bb.Cabinets', 'tagNames': ['BuyCatSS_Cabinet']},
            {'id': 'MiscStorage', 'icon': '📦', 'i18nKey': 'catalog.bb.MiscStorage', 'tagNames': ['BuyCatSS_MiscStorage', 'BuyCatSS_PostcardBoard']},
        ],
    },
    {
        'id': 'Decorative',
        'icon': '🌿',
        'i18nKey': 'catalog.bb_group.Decorative',
        'subcats': [
            {'id': 'Plants', 'icon': '🪴', 'i18nKey': 'catalog.bb.Plants', 'tagNames': ['BuyCatLD_Plant']},
            {'id': 'Rugs', 'icon': '🧶', 'i18nKey': 'catalog.bb.Rugs', 'tagNames': ['BuyCatLD_Rug', 'BuyCatLD_RugManaged']},
            {'id': 'PaintingsWall', 'icon': '🖼️', 'i18nKey': 'catalog.bb.PaintingsWall', 'tagNames': ['BuyCat_Painting', 'BuyCatLD_WallDecoration', 'BuyCatLD_WallSculpture']},
            {'id': 'Mirrors', 'icon': '🪞', 'i18nKey': 'catalog.bb.Mirrors', 'tagNames': ['BuyCatLD_Mirror', 'BuyCatLD_MirrorWall', 'BuyCatLD_MirrorFreestanding']},
            {'id': 'Curtains', 'icon': '🪟', 'i18nKey': 'catalog.bb.Curtains', 'tagNames': ['BuyCatLD_CurtainBlind', 'BuyCatLD_WindowTreatment', 'BuyCatLD_Awning']},
            {'id': 'SculpturesClutter', 'icon': '🏺', 'i18nKey': 'catalog.bb.SculpturesClutter', 'tagNames': ['BuyCatLD_Sculpture', 'BuyCatLD_Clutter', 'BuyCatLD_BathroomAccent', 'BuyCatLD_KidDecoration', 'BuyCatLD_LawnOrnament', 'BuyCatLD_CeilingDecoration']},
            {'id': 'Fireplaces', 'icon': '🔥', 'i18nKey': 'catalog.bb.Fireplaces', 'tagNames': ['BuyCatLD_Fireplace']},
            {'id': 'MiscDecor', 'icon': '✨', 'i18nKey': 'catalog.bb.MiscDecor', 'tagNames': ['BuyCatLD_MiscDecoration', 'BuyCatLD_FountainDecoration', 'BuyCatLD_FountainEmitter', 'BuyCatLD_FountainObjects', 'BuyCatLD_PoolObjects', 'BuyCatLD_PoolDecorations']},
        ],
    },
    {
        'id': 'Lights',
        'icon': '💡',
        'i18nKey': 'catalog.bb_group.Lights',
        'subcats': [
            {'id': 'CeilingLight', 'icon': '🏮', 'i18nKey': 'catalog.bb.CeilingLight', 'tagNames': ['BuyCatLD_CeilingLight']},
            {'id': 'TableLamp', 'icon': '🛋️', 'i18nKey': 'catalog.bb.TableLamp', 'tagNames': ['BuyCatLD_TableLamp', 'BuyCatLD_NightLight']},
            {'id': 'FloorLamp', 'icon': '🪔', 'i18nKey': 'catalog.bb.FloorLamp', 'tagNames': ['BuyCatLD_FloorLamp']},
            {'id': 'WallLight', 'icon': '🕯️', 'i18nKey': 'catalog.bb.WallLight', 'tagNames': ['BuyCatLD_WallLight']},
            {'id': 'OutdoorLight', 'icon': '🔦', 'i18nKey': 'catalog.bb.OutdoorLight', 'tagNames': ['BuyCatLD_OutdoorLight']},
            {'id': 'MiscLight', 'icon': '💡', 'i18nKey': 'catalog.bb.MiscLight', 'tagNames': ['BuyCatLD_MiscLight']},
        ],
    },
    {
        'id': 'Electronics',
        'icon': '📺',
        'i18nKey': 'catalog.bb_group.Electronics',
        'subcats': [
            {'id': 'TV', 'icon': '📺', 'i18nKey': 'catalog.bb.TV', 'tagNames': ['BuyCatEE_TV', 'BuyCatEE_TVSets', 'BuyCatEE_TVStand', 'BuyCatEE_VideoGameConsole']},
            {'id': 'Computer', 'icon': '💻', 'i18nKey': 'catalog.bb.Computer', 'tagNames': ['BuyCatEE_Computer']},
            {'id': 'Audio', 'icon': '🔊', 'i18nKey': 'catalog.bb.Audio', 'tagNames': ['BuyCatEE_Audio']},
            {'id': 'ClockAlarm', 'icon': '⏰', 'i18nKey': 'catalog.bb.ClockAlarm', 'tagNames': ['BuyCatEE_Clock', 'BuyCatEE_Alarm', 'BuyCatEE_MiscElectronics']},
        ],
    },
    {
        'id': 'Appliances',
        'icon': '🍳',
        'i18nKey': 'catalog.bb_group.Appliances',
        'subcats': [
            {'id': 'Refrigerator', 'icon': '🧊', 'i18nKey': 'catalog.bb.Refrigerator', 'tagNames': ['BuyCatPA_Refrigerator']},
            {'id': 'Stove', 'icon': '🔥', 'i18nKey': 'catalog.bb.Stove', 'tagNames': ['BuyCatPA_Stove', 'BuyCatPA_StoveHood', 'BuyCatPA_OutdoorCooking']},
            {'id': 'SmallAppliances', 'icon': '☕', 'i18nKey': 'catalog.bb.SmallAppliances', 'tagNames': ['BuyCatPA_SmallAppliance', 'BuyCatPA_MiscSmallAppliance', 'BuyCatPA_CoffeeMaker', 'BuyCatPA_Microwave']},
            {'id': 'Trash', 'icon': '🗑️', 'i18nKey': 'catalog.bb.Trash', 'tagNames': ['BuyCatPA_Disposable', 'BuyCatPA_DisposalIndoor', 'BuyCatPA_DisposalOutdoor']},
            {'id': 'MiscAppliance', 'icon': '🧼', 'i18nKey': 'catalog.bb.MiscAppliance', 'tagNames': ['BuyCatPA_LargeAppliance', 'BuyCatPA_MiscAppliance', 'BuyCatPA_LitterBox', 'BuyCatPA_PetCare', 'BuyCatPA_PetFood']},
        ],
    },
    {
        'id': 'Plumbing',
        'icon': '🚿',
        'i18nKey': 'catalog.bb_group.Plumbing',
        'subcats': [
            {'id': 'Sinks', 'icon': '🚰', 'i18nKey': 'catalog.bb.Sinks', 'tagNames': ['BuyCatPA_Sink', 'BuyCatPA_SinkCounter', 'BuyCatPA_SinkFreestanding']},
            {'id': 'Toilets', 'icon': '🚽', 'i18nKey': 'catalog.bb.Toilets', 'tagNames': ['BuyCatPA_Toilet', 'BuyCatPA_PublicRestroom']},
            {'id': 'ShowersTubs', 'icon': '🛁', 'i18nKey': 'catalog.bb.ShowersTubs', 'tagNames': ['BuyCatPA_Shower', 'BuyCatPA_Tub']},
            {'id': 'MiscPlumbing', 'icon': '🚿', 'i18nKey': 'catalog.bb.MiscPlumbing', 'tagNames': ['BuyCatPA_MiscPlumbing']},
        ],
    },
    {
        'id': 'Entertainment',
        'icon': '🎮',
        'i18nKey': 'catalog.bb_group.Entertainment',
        'subcats': [
            {'id': 'Kids', 'icon': '🧸', 'i18nKey': 'catalog.bb.Kids', 'tagNames': ['BuyCatEE_KidFurniture', 'BuyCatEE_KidToy', 'BuyCatEE_KidActivity', 'BuyCatEE_MiscKids', 'BuyCatEE_Toddlers', 'BuyCatEE_MonkeyBars']},
            {'id': 'Activities', 'icon': '🎨', 'i18nKey': 'catalog.bb.Activities', 'tagNames': ['BuyCatEE_HobbySkill', 'BuyCatEE_CreativeActivity', 'BuyCatEE_KnowledgeActivity', 'BuyCatEE_ActiveActivity', 'BuyCatEE_IndoorActivity', 'BuyCatEE_OutdoorActivity', 'BuyCatEE_Gardening', 'BuyCat_Easel', 'BuyCatEE_Chess_Table', 'BuyCatEE_Basketball', 'BuyCatEE_Transportation']},
            {'id': 'BarsParty', 'icon': '🍹', 'i18nKey': 'catalog.bb.BarsParty', 'tagNames': ['BuyCatEE_Bar', 'BuyCatEE_Party', 'BuyCatEE_LifeEventActivity', 'BUYCAT_EE_SMALL_BUSINESS']},
            {'id': 'Pets', 'icon': '🦴', 'i18nKey': 'catalog.bb.Pets', 'tagNames': ['BuyCatEE_PetToys', 'BuyCatEE_PetActivityToys', 'BuyCatEE_PetMisc', 'BuyCatEE_PetVet']},
            {'id': 'MiscEntertainment', 'icon': '🎡', 'i18nKey': 'catalog.bb.MiscEntertainment', 'tagNames': ['BuyCatEE_MiscEntertainment']},
        ],
    },
    {
        'id': 'Build',
        'icon': '🏗️',
        'i18nKey': 'catalog.bb_group.Build',
        'subcats': [
            {'id': 'Doors', 'icon': '🚪', 'i18nKey': 'catalog.bb.Doors', 'tagNames': ['Build_Door', 'Build_DoorSingle', 'Build_DoorDouble', 'Build_DoorCurved', 'Build_DoorCurvedSmall', 'Build_Arch', 'Build_WeddingArch']},
            {'id': 'Windows', 'icon': '🪟', 'i18nKey': 'catalog.bb.Windows', 'tagNames': ['Build_Window', 'Build_WindowCurved', 'Build_WindowCurvedSmall']},
            {'id': 'Landscaping', 'icon': '🌳', 'i18nKey': 'catalog.bb.Landscaping', 'tagNames': ['Build_Tree', 'Build_Shrub', 'Build_Shrub_Bush', 'Build_Shrub_Cactus', 'Build_Flower', 'Build_Flower_Bush', 'Build_Flower_GroundCover', 'Build_Flower_Misc', 'Build_Rock']},
            {'id': 'WallAttachments', 'icon': '🧱', 'i18nKey': 'catalog.bb.WallAttachments', 'tagNames': ['Build_WallAttachment', 'Build_Buy_World_Objects']},
            {'id': 'Walls', 'icon': '🎨', 'i18nKey': 'catalog.bb.Walls', 'tagNames': []},
            {'id': 'Floors', 'icon': '🪵', 'i18nKey': 'catalog.bb.Floors', 'tagNames': []},
        ],
    },
    {
        'id': 'OtherBB',
        'icon': '📦',
        'i18nKey': 'catalog.bb_group.OtherBB',
        'subcats': [
            {'id': 'UncategorizedBB', 'icon': '📦', 'i18nKey': 'catalog.bb.UncategorizedBB', 'tagNames': []},
        ],
    },
]

_TAG_ID_TO_BB_FUNC: Dict[int, List[str]] = {}
for _bgrp in BB_FUNC_GROUPS:
    for _bsub in _bgrp['subcats']:
        _full_key = f"{_bgrp['id']}:{_bsub['id']}"
        for _tname in _bsub['tagNames']:
            _tid = buildbuy_editor.ALL_FUNCTION_TAGS.get(_tname)
            if _tid is not None:
                _TAG_ID_TO_BB_FUNC.setdefault(_tid, [])
                if _full_key not in _TAG_ID_TO_BB_FUNC[_tid]:
                    _TAG_ID_TO_BB_FUNC[_tid].append(_full_key)

_GROUP_FALLBACK_SUBCAT = {
    'Comfort': 'Comfort:MiscComfort',
    'Surfaces': 'Surfaces:MiscSurface',
    'Storage': 'Storage:MiscStorage',
    'Decorative': 'Decorative:MiscDecor',
    'Lights': 'Lights:MiscLight',
    'Electronics': 'Electronics:ClockAlarm',
    'Appliances': 'Appliances:MiscAppliance',
    'Plumbing': 'Plumbing:MiscPlumbing',
    'Entertainment': 'Entertainment:MiscEntertainment',
    'Build': 'Build:WallAttachments',
}
for _fg_name, _fg_dict in buildbuy_editor.FUNCTION_GROUPS.items():
    _fb_cat = _GROUP_FALLBACK_SUBCAT.get(_fg_name)
    if _fb_cat:
        for _tid in _fg_dict.values():
            if _tid not in _TAG_ID_TO_BB_FUNC:
                _TAG_ID_TO_BB_FUNC[_tid] = [_fb_cat]

BB_ROOM_CATS: List[Dict[str, Any]] = [
    {'id': 'LivingRoom', 'icon': '🛋️', 'i18nKey': 'catalog.room.LivingRoom', 'tagId': buildbuy_editor.ROOM_TAGS['LivingRoom']},
    {'id': 'Kitchen', 'icon': '🍳', 'i18nKey': 'catalog.room.Kitchen', 'tagId': buildbuy_editor.ROOM_TAGS['Kitchen']},
    {'id': 'Bedroom', 'icon': '🛏️', 'i18nKey': 'catalog.room.Bedroom', 'tagId': buildbuy_editor.ROOM_TAGS['Bedroom']},
    {'id': 'Bathroom', 'icon': '🚿', 'i18nKey': 'catalog.room.Bathroom', 'tagId': buildbuy_editor.ROOM_TAGS['Bathroom']},
    {'id': 'DiningRoom', 'icon': '🍽️', 'i18nKey': 'catalog.room.DiningRoom', 'tagId': buildbuy_editor.ROOM_TAGS['DiningRoom']},
    {'id': 'Study', 'icon': '💻', 'i18nKey': 'catalog.room.Study', 'tagId': buildbuy_editor.ROOM_TAGS['Study']},
    {'id': 'Kids', 'icon': '🧸', 'i18nKey': 'catalog.room.Kids', 'tagId': buildbuy_editor.ROOM_TAGS['Kids']},
    {'id': 'Outdoor', 'icon': '🌳', 'i18nKey': 'catalog.room.Outdoor', 'tagId': buildbuy_editor.ROOM_TAGS['Outdoor']},
    {'id': 'Career', 'icon': '💼', 'i18nKey': 'catalog.room.Career', 'tagId': buildbuy_editor.ROOM_TAGS['Career']},
    {'id': 'Misc', 'icon': '📦', 'i18nKey': 'catalog.room.Misc', 'tagId': buildbuy_editor.ROOM_TAGS['Misc']},
]
_TAG_ID_TO_ROOM: Dict[int, str] = {r['tagId']: r['id'] for r in BB_ROOM_CATS}

BB_STYLE_LIST: List[str] = [
    'Contemporary', 'Modern', 'Scandinavian', 'Vintage', 'Industrial',
    'FrenchCountry', 'GothicFarmhouse', 'Island', 'Luxe', 'Mission',
    'Patio', 'QueenAnne', 'Boho', 'ArtDeco', 'Tudor', 'MidCentury',
    'SuburbanContempo', 'Basics', 'Cosmoluxe', 'DoubleGallery', 'Shotgun',
    'Garden', 'Holidays', 'Events', 'Cute', 'Africana', 'Regal',
]
_TAG_ID_TO_STYLE: Dict[int, str] = {}
for _sname in BB_STYLE_LIST:
    if _sname in buildbuy_editor.STYLE_TAGS:
        _TAG_ID_TO_STYLE[buildbuy_editor.STYLE_TAGS[_sname]] = _sname

# =========================================================================
# 3. Внутреннее состояние индексатора и потокобезопасность
# =========================================================================

_STATE_LOCK = threading.Lock()
_LOADED_FROM_DB = False
_ITEMS_BY_PATH: Dict[str, List[Dict[str, Any]]] = {}
_SCAN_THREAD: Optional[threading.Thread] = None
_CANCEL_EVENT = threading.Event()

_PROGRESS: Dict[str, Any] = {
    'running': False,
    'phase': 'idle',
    'processed': 0,
    'total': 0,
    'percent': 0,
    'currentFile': '',
    'scannedCount': 0,
    'cachedCount': 0,
    'itemCount': 0,
    'error': '',
}

VALID_PKG_EXTS = ('.package', '.packageoff')
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', 'venv', '.venv'}
AGE_ORDER = ('Infant', 'Toddler', 'Child', 'Teen', 'YoungAdult', 'Adult', 'Elder', 'Baby')


def _clean_display_name(raw_name: str) -> str:
    name = os.path.basename(str(raw_name or '').strip())
    low = name.lower()
    for ext in ('.packageoff', '.ts4scriptoff', '.package', '.ts4script'):
        if low.endswith(ext):
            name = name[:len(name) - len(ext)]
            break
    return name or 'Untitled'


def _classify_hair_by_name(name: str) -> Optional[str]:
    """Определяет длину причёски по внутреннему названию CASP, если отсутствуют HairLength-теги."""
    low = (name or '').lower()
    if not low:
        return None
    if any(w in low for w in ('updo', 'bun', 'ponytail', 'highpony', 'chignon', 'pigtail', 'topknot')):
        return 'hair_updo'
    if any(w in low for w in ('medium', 'med_', '_med', 'shoulder', 'bob', 'lob')):
        return 'hair_medium'
    if any(w in low for w in ('short', 'buzz', 'pixie', 'fade', 'afro', 'crew', 'crop')):
        return 'hair_short'
    if 'long' in low:
        return 'hair_long'
    return None


def _classify_pet_or_horse_node(species_id: int, bt: int) -> str:
    """Классифицирует предметы питомцев (собаки/кошки/лисы) и лошадей строго внутри раздела pets_horses."""
    if species_id == 6 or bt in (101, 102, 103, 104, 105, 106, 107, 108, 109, 111):
        if bt == 101:
            return 'horse_saddles'
        if bt in (102, 103):
            return 'horse_bridles_reins'
        if bt == 104:
            return 'horse_blankets'
        if bt in (2, 106, 107, 108, 109, 111):
            return 'horse_hair'
        if bt == 110:
            return 'horse_horn'
        if bt in (1, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 36, 42, 88, 115):
            return 'horse_hats_acc'
        if bt in (3, 4, 34, 35, 58, 59, 60, 61, 62, 63, 105):
            return 'horse_coat_hooves'
        return 'horse_other'

    if bt in (5, 6, 7):
        return 'pet_clothing'
    if bt == 12:
        return 'pet_collars'
    if bt in (1, 115):
        return 'pet_hats'
    if bt in (8, 9, 10, 11, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 36, 42, 88):
        return 'pet_accessories'
    if bt in (60, 61):
        return 'pet_ears_tail'
    if bt in (3, 4, 34, 35, 62, 63):
        return 'pet_head_eyes'
    if bt in (58, 59, 38, 39, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 71, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 112, 113, 116):
        return 'pet_coat_fur'
    return 'pet_other'


def _classify_casp_nodes(part: casp.CasPart) -> List[str]:
    """Определяет список листовых узлов CAS_TREE для одной CASP-части."""
    bt = int(part.body_type or 0)
    species_id = int(part.species or 1)
    tag_vals = [int(v) for _c, v in (part.tags or ())]
    nodes: List[str] = []

    def add_node(nid: str) -> None:
        if nid and nid not in nodes:
            nodes.append(nid)

    # 1. Питомцы и лошади (не смешиваются с человеческими и оккультными разделами)
    if species_id in (2, 3, 4, 5, 6) or bt in (101, 102, 103, 104, 105, 106, 107, 108, 109, 111):
        return [_classify_pet_or_horse_node(species_id, bt)]

    # 2. Предметы только для оккультов (HideForOccultFlags: бит 1 = скрыто для обычного сима)
    hide_mask = int(part.occult or 0)
    if (hide_mask & 1) and hide_mask != 0x7F:
        enabled_occ = [onode for bit, onode in _OCCULT_BIT_TO_NODE if not (hide_mask & bit)]
        if not enabled_occ and 1310 not in tag_vals:
            for tv in tag_vals:
                if tv in _OCCULT_TAG_TO_NODE:
                    occ_n = _OCCULT_TAG_TO_NODE[tv]
                    if occ_n not in enabled_occ:
                        enabled_occ.append(occ_n)
        if enabled_occ:
            if bt == 114:
                add_node('occ_wings')
            elif bt == 110:
                add_node('occ_horns')
            elif bt in (60, 61):
                add_node('occ_tails_ears')
            for onode in enabled_occ:
                add_node(onode)
            return nodes

    # 3. Обычная классификация CAS для людей
    if bt in (60, 61):
        add_node('occ_tails_ears')
    elif bt == 2:
        sub_map = _TAG_SUBTYPE_MAP[2]
        matched_any = False
        for tv in tag_vals:
            mapped = sub_map.get(tv)
            if mapped:
                add_node(mapped)
                matched_any = True
        if not matched_any:
            by_name = _classify_hair_by_name(getattr(part, 'name', '') or '')
            add_node(by_name or 'head_hair')
    elif bt in _TAG_SUBTYPE_MAP:
        sub_map = _TAG_SUBTYPE_MAP[bt]
        matched_any = False
        for tv in tag_vals:
            mapped = sub_map.get(tv)
            if mapped:
                add_node(mapped)
                matched_any = True
        if not matched_any:
            add_node(_DYNAMIC_BT_FALLBACK[bt])
    elif bt in _DIRECT_BT_TO_CAS_NODE:
        add_node(_DIRECT_BT_TO_CAS_NODE[bt])
    else:
        add_node('cas_other')

    # Дополнительные теги (медицинские предметы, зубы, скинтоны)
    for tv in tag_vals:
        if tv == 2910:
            add_node('head_medical')
        elif tv == 2911:
            add_node('body_medical')
        elif tv in _TEETH_TAG_IDS:
            add_node('head_teeth')

    if bt == 58:
        add_node('head_skintone')

    return nodes or ['cas_other']


def _classify_preset_node(pkg: dbpf.Package, preset_entries: List[dbpf.IndexEntry], name_hint: str) -> str:
    """Определяет точный узел CAS_TREE для CASPreset."""
    region_node: Optional[str] = None
    for pe in preset_entries[:3]:
        try:
            raw = pkg.read(pe)
            if len(raw) >= 20:
                _v, _ag, _g, _sp, reg = struct.unpack('<IIIII', raw[:20])
                if reg in _PRESET_REGION_TO_NODE:
                    region_node = _PRESET_REGION_TO_NODE[reg]
                    break
        except Exception:
            pass
    if region_node:
        return region_node

    low = (name_hint or '').lower()
    if 'body' in low or 'hip' in low or 'waist' in low or 'chest' in low or 'butt' in low or 'shoulder' in low:
        return 'body_presets'
    if 'ear' in low and 'earring' not in low:
        return 'preset_ears'
    if 'nose' in low:
        return 'preset_nose'
    if 'eye' in low and 'brow' not in low:
        return 'preset_eyes'
    if 'mouth' in low or 'lip' in low:
        return 'preset_mouth'
    if 'cheek' in low:
        return 'preset_cheeks'
    if 'chin' in low:
        return 'preset_chin'
    if 'jaw' in low:
        return 'preset_jaw'
    if 'brow' in low or 'forehead' in low:
        return 'preset_eyebrows'
    if 'head' in low:
        return 'preset_head'
    return 'preset_other_face'


def _extract_items_from_entries(
    pkg: dbpf.Package,
    entries: List[dbpf.IndexEntry],
    rel_path: str,
    file_name: str,
    mtime: float,
    size: int,
    author: str,
    is_disabled: bool,
    is_merged: bool = False,
    sub_index: Optional[int] = None,
    sub_name: Optional[str] = None,
    pack_size: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Извлекает элементы каталога (CAS и Build/Buy) из набора записей одного мода или субмода."""
    pack_size_val = int(pack_size) if (is_merged and pack_size) else 0
    casp_entries: List[dbpf.IndexEntry] = []
    cobj_entries: List[dbpf.IndexEntry] = []
    cwal_entries: List[dbpf.IndexEntry] = []
    cflr_entries: List[dbpf.IndexEntry] = []
    objd_entries: List[dbpf.IndexEntry] = []
    preset_entries: List[dbpf.IndexEntry] = []
    tone_entries: List[dbpf.IndexEntry] = []
    modl_count = 0
    geom_count = 0
    has_hotspot = False
    has_sim_mod = False
    has_deformer = False

    for e in entries:
        t = e.type
        if t == enums.T_CASP:
            casp_entries.append(e)
        elif t == enums.T_COBJ:
            cobj_entries.append(e)
        elif t == enums.T_CWAL:
            cwal_entries.append(e)
        elif t == enums.T_CFLR:
            cflr_entries.append(e)
        elif t == enums.T_OBJD:
            objd_entries.append(e)
        elif t in (enums.T_MODL, enums.T_MLOD):
            modl_count += 1
        elif t == enums.T_GEOM:
            geom_count += 1
        elif t == enums.T_CAS_PRESET:
            preset_entries.append(e)
        elif t == enums.T_TONE:
            tone_entries.append(e)
        elif t in (0x8B18CA4F, 0x8B18FF6E, enums.T_HOTSPOT):
            has_hotspot = True
        elif t == enums.T_SIM_MODIFIER:
            has_sim_mod = True
        elif t in (enums.T_DEFORMER_MAP, enums.T_BONE_DELTA, enums.T_BLEND_GEOMETRY):
            has_deformer = True

    base_display = _clean_display_name(sub_name if (is_merged and sub_name) else file_name)
    out: List[Dict[str, Any]] = []

    # --- A. CAS части ---
    if casp_entries:
        thumb_insts: Set[int] = set()
        for te in pkg.by_type(*enums.THUMBNAIL_TYPES):
            thumb_insts.add(te.instance)
            thumb_insts.add(((te.instance & 0xFFFFFFFF) << 32) | (te.instance >> 32))

        casp_raw_cache: Dict[int, bytes] = {}
        if len(casp_entries) > 1:
            casp_raw_map = pkg.read_many(casp_entries)
            sortable = []
            for orig_idx, ce in enumerate(casp_entries):
                raw = casp_raw_map.get(ce) or b''
                if raw:
                    casp_raw_cache[id(ce)] = raw
                ord_val = casp.peek_swatch_order(raw) if raw else 0xFFFF
                has_emb = 0 if ce.instance in thumb_insts else 1
                sortable.append((ord_val, has_emb, orig_idx, ce))
            sortable.sort(key=lambda x: (x[0], x[1], x[2]))
            casp_entries = [x[3] for x in sortable]

        grouped_by_bt: Dict[int, Dict[str, Any]] = {}
        sample_step = 1 if len(casp_entries) <= 16 else max(1, len(casp_entries) // 12)
        sampled = casp_entries[::sample_step][:16]
        if casp_entries[0] not in sampled:
            sampled.insert(0, casp_entries[0])

        for ce in sampled:
            try:
                raw = casp_raw_cache.get(id(ce))
                if raw is None:
                    raw = pkg.read(ce)
                part = casp.parse(raw)
            except Exception:
                part = None
            if not part:
                continue

            node_ids = _classify_casp_nodes(part) or ['cas_other']
            bt_val = int(getattr(part, 'body_type', 0) or 0)
            bucket = grouped_by_bt.get(bt_val)
            if bucket is None:
                bucket = {
                    'primaryCounts': {},
                    'nodeOrder': [],
                    'firstInst': f"0x{ce.instance:016X}",
                    'ages': set(),
                    'genders': set(),
                    'species': set(),
                    'outfits': set(),
                    'count': 0,
                    'bodyTypes': set(),
                }
                grouped_by_bt[bt_val] = bucket

            p_candidate = node_ids[0]
            bucket['primaryCounts'][p_candidate] = bucket['primaryCounts'].get(p_candidate, 0) + 1
            for n_id in node_ids:
                if n_id not in bucket['nodeOrder']:
                    bucket['nodeOrder'].append(n_id)

            bucket['count'] += 1
            bucket['bodyTypes'].add(part.body_type_name or 'All')
            for a in (part.ages or ()):
                bucket['ages'].add(a)
            if part.gender:
                bucket['genders'].add(part.gender)
            if part.species_name:
                bucket['species'].add(part.species_name)
            for tag_cat, tag_val in (part.tags or ()):
                if tag_cat == 70 and tag_val in OUTFIT_TAGS:
                    bucket['outfits'].add(OUTFIT_TAGS[tag_val])

        if not grouped_by_bt:
            grouped_by_bt[0] = {
                'primaryCounts': {'cas_other': len(casp_entries)},
                'nodeOrder': ['cas_other'],
                'firstInst': f"0x{casp_entries[0].instance:016X}",
                'ages': set(),
                'genders': set(),
                'species': {'Human'},
                'outfits': set(),
                'count': len(casp_entries),
                'bodyTypes': set(),
            }

        # Сначала выбираем основной узел для каждого body_type (самый частый узел среди расцветок),
        # затем объединяем разные body_type, попавшие в один и тот же листовой узел (например 35/63 -> head_eyes)
        merged_by_primary: Dict[str, Dict[str, Any]] = {}
        for info_b in grouped_by_bt.values():
            node_order = info_b['nodeOrder'] or ['cas_other']
            p_counts = info_b['primaryCounts']
            pnode = max(
                p_counts.keys(),
                key=lambda n: (p_counts[n], -node_order.index(n) if n in node_order else -999),
            )
            ordered_nodes = [pnode] + [n for n in node_order if n != pnode]
            mb = merged_by_primary.get(pnode)
            if mb is None:
                merged_by_primary[pnode] = {
                    'nodes': ordered_nodes,
                    'firstInst': info_b['firstInst'],
                    'ages': set(info_b['ages']),
                    'genders': set(info_b['genders']),
                    'species': set(info_b['species']),
                    'outfits': set(info_b['outfits']),
                    'count': info_b['count'],
                    'bodyTypes': set(info_b['bodyTypes']),
                }
            else:
                for n_id in ordered_nodes:
                    if n_id not in mb['nodes']:
                        mb['nodes'].append(n_id)
                mb['ages'] |= info_b['ages']
                mb['genders'] |= info_b['genders']
                mb['species'] |= info_b['species']
                mb['outfits'] |= info_b['outfits']
                mb['bodyTypes'] |= info_b['bodyTypes']
                mb['count'] += info_b['count']

        total_swatches = len(casp_entries)
        multi_cat = len(merged_by_primary) > 1
        for pnode, info_b in merged_by_primary.items():
            genders = info_b['genders']
            if 'Unisex' in genders or ('Male' in genders and 'Female' in genders):
                gender_str = 'Unisex'
            elif 'Female' in genders:
                gender_str = 'Female'
            elif 'Male' in genders:
                gender_str = 'Male'
            else:
                gender_str = 'Unisex'

            ages_sorted = [a for a in AGE_ORDER if a in info_b['ages']]
            swatches = total_swatches if not multi_cat else max(1, round(total_swatches * info_b['count'] / max(1, len(sampled))))
            out.append({
                'id': f"{rel_path}::{sub_index if is_merged else 'main'}::CAS::{pnode}",
                'section': 'CAS',
                'relPath': rel_path,
                'fileName': file_name,
                'displayName': base_display,
                'author': author,
                'mtime': mtime,
                'size': size,
                'packSize': pack_size_val,
                'isDisabled': is_disabled,
                'isMerged': is_merged,
                'subIndex': sub_index,
                'subName': sub_name if is_merged else None,
                'casNodes': info_b['nodes'],
                'casCat': pnode,
                'bodyType': next(iter(info_b['bodyTypes']), ''),
                'ages': ages_sorted,
                'gender': gender_str,
                'species': sorted(info_b['species']) if info_b['species'] else ['Human'],
                'outfits': sorted(info_b['outfits']),
                'swatchCount': swatches,
                'isOverlay': (geom_count == 0),
                'instanceHex': info_b['firstInst'],
                'geomCount': geom_count,
                'casCount': len(casp_entries),
                'entryCount': len(entries),
            })

    # --- B. Build/Buy объекты (COBJ / CWAL / CFLR / MODL) ---
    is_bb_unit = bool(cobj_entries or cwal_entries or cflr_entries or (not casp_entries and (objd_entries or modl_count > 0)))
    if is_bb_unit:
        bb_cats: List[str] = []
        bb_rooms: List[str] = []
        bb_styles: List[str] = []
        price = 0
        first_inst = ''
        swatches = len(cobj_entries) or len(cwal_entries) or len(cflr_entries) or 1

        if cwal_entries:
            bb_cats.append('Build:Walls')
            first_inst = f"0x{cwal_entries[0].instance:016X}"
        if cflr_entries:
            bb_cats.append('Build:Floors')
            if not first_inst:
                first_inst = f"0x{cflr_entries[0].instance:016X}"

        if cobj_entries:
            first_inst = first_inst or f"0x{cobj_entries[0].instance:016X}"
            try:
                raw_cobj = pkg.read(cobj_entries[0])
                if len(raw_cobj) >= 20:
                    price = int(struct.unpack_from('<I', raw_cobj, 16)[0])
                _, _, tag_ids = buildbuy_editor._find_cobj_tag_array(raw_cobj)
                for tid in tag_ids:
                    if tid in _TAG_ID_TO_BB_FUNC:
                        for fcat in _TAG_ID_TO_BB_FUNC[tid]:
                            if fcat not in bb_cats:
                                bb_cats.append(fcat)
                    if tid in _TAG_ID_TO_ROOM:
                        r_id = _TAG_ID_TO_ROOM[tid]
                        if r_id not in bb_rooms:
                            bb_rooms.append(r_id)
                    if tid in _TAG_ID_TO_STYLE:
                        s_id = _TAG_ID_TO_STYLE[tid]
                        if s_id not in bb_styles:
                            bb_styles.append(s_id)
            except Exception:
                pass

        if not first_inst and objd_entries:
            first_inst = f"0x{objd_entries[0].instance:016X}"

        if not bb_cats:
            bb_cats = ['OtherBB:UncategorizedBB']
        if not bb_rooms:
            bb_rooms = ['Misc']

        out.append({
            'id': f"{rel_path}::{sub_index if is_merged else 'main'}::BB",
            'section': 'BuildBuy',
            'relPath': rel_path,
            'fileName': file_name,
            'displayName': base_display,
            'author': author,
            'mtime': mtime,
            'size': size,
            'packSize': pack_size_val,
            'isDisabled': is_disabled,
            'isMerged': is_merged,
            'subIndex': sub_index,
            'subName': sub_name if is_merged else None,
            'bbCats': bb_cats,
            'bbRooms': bb_rooms,
            'bbStyles': bb_styles,
            'price': price,
            'swatchCount': swatches,
            'buildModeType': 'wall' if cwal_entries else ('floor' if cflr_entries else None),
            'instanceHex': first_inst,
            'geomCount': geom_count,
            'casCount': len(casp_entries),
            'entryCount': len(entries),
        })

    # --- C. Тон кожи (SkinTone T_TONE), Пресеты и Слайдеры (если нет CASP и BuildBuy) ---
    if not casp_entries and not is_bb_unit:
        if tone_entries:
            out.append({
                'id': f"{rel_path}::{sub_index if is_merged else 'main'}::CAS::SkinTone",
                'section': 'CAS',
                'relPath': rel_path,
                'fileName': file_name,
                'displayName': base_display,
                'author': author,
                'mtime': mtime,
                'size': size,
                'packSize': pack_size_val,
                'isDisabled': is_disabled,
                'isMerged': is_merged,
                'subIndex': sub_index,
                'subName': sub_name if is_merged else None,
                'casNodes': ['head_skintone', 'body_skintone'],
                'casCat': 'head_skintone',
                'bodyType': 'SkinTone',
                'ages': [],
                'gender': 'Unisex',
                'species': ['Human'],
                'outfits': [],
                'swatchCount': len(tone_entries),
                'isOverlay': True,
                'instanceHex': f"0x{tone_entries[0].instance:016X}",
                'geomCount': geom_count,
                'casCount': len(casp_entries),
                'entryCount': len(entries),
            })
        elif preset_entries:
            pnode = _classify_preset_node(pkg, preset_entries, base_display)
            out.append({
                'id': f"{rel_path}::{sub_index if is_merged else 'main'}::CAS::{pnode}",
                'section': 'CAS',
                'relPath': rel_path,
                'fileName': file_name,
                'displayName': base_display,
                'author': author,
                'mtime': mtime,
                'size': size,
                'packSize': pack_size_val,
                'isDisabled': is_disabled,
                'isMerged': is_merged,
                'subIndex': sub_index,
                'subName': sub_name if is_merged else None,
                'casNodes': [pnode],
                'casCat': pnode,
                'bodyType': 'Preset',
                'ages': [],
                'gender': 'Unisex',
                'species': ['Human'],
                'outfits': [],
                'swatchCount': len(preset_entries),
                'isOverlay': False,
                'instanceHex': f"0x{preset_entries[0].instance:016X}",
                'geomCount': geom_count,
                'casCount': len(casp_entries),
                'entryCount': len(entries),
            })
        elif has_hotspot or (has_sim_mod and has_deformer):
            out.append({
                'id': f"{rel_path}::{sub_index if is_merged else 'main'}::CAS::cas_sliders",
                'section': 'CAS',
                'relPath': rel_path,
                'fileName': file_name,
                'displayName': base_display,
                'author': author,
                'mtime': mtime,
                'size': size,
                'packSize': pack_size_val,
                'isDisabled': is_disabled,
                'isMerged': is_merged,
                'subIndex': sub_index,
                'subName': sub_name if is_merged else None,
                'casNodes': ['cas_sliders'],
                'casCat': 'cas_sliders',
                'bodyType': 'Slider',
                'ages': [],
                'gender': 'Unisex',
                'species': ['Human'],
                'outfits': [],
                'swatchCount': 1,
                'isOverlay': False,
                'instanceHex': '',
                'geomCount': geom_count,
                'casCount': len(casp_entries),
                'entryCount': len(entries),
            })

    return out


def _inspect_package(full_path: str, rel_path: str, mtime: float, size: int) -> List[Dict[str, Any]]:
    """Читает один .package/.packageoff файл и возвращает список элементов каталога."""
    norm_rel = rel_path.replace('\\', '/')
    file_name = os.path.basename(full_path)
    is_disabled = full_path.lower().endswith('.packageoff')
    author = modinfo.detect_author(norm_rel, file_name)

    try:
        pkg = dbpf.Package(full_path)
    except Exception:
        return []

    with pkg.open_stream():
        manifest_entries = list(pkg.by_type(0x7FB6AD8A))
        if manifest_entries:
            try:
                subs = merge.parse_merge_manifest(pkg.read(manifest_entries[0]))
            except Exception:
                subs = []
            if subs:
                entry_map: Dict[Tuple[int, int, int], dbpf.IndexEntry] = {}
                inst_map: Dict[Tuple[int, int], dbpf.IndexEntry] = {}
                for e in pkg.entries:
                    entry_map[(e.type, e.group, e.instance)] = e
                    inst_map[(e.type, e.instance)] = e

                all_sub_items: List[Dict[str, Any]] = []
                for s_idx, sub in enumerate(subs):
                    s_name = (sub.get('name') or '').strip()
                    sub_entries: List[dbpf.IndexEntry] = []
                    seen_ids: Set[Tuple[int, int, int]] = set()
                    for kt in (sub.get('keys') or ()):
                        if len(kt) < 3:
                            continue
                        rtype, rgroup, rinst = kt[0], kt[1], kt[2]
                        ent = entry_map.get((rtype, rgroup, rinst)) or inst_map.get((rtype, rinst))
                        if ent is not None:
                            ek = ent.key.as_tuple()
                            if ek not in seen_ids:
                                seen_ids.add(ek)
                                sub_entries.append(ent)
                    if sub_entries:
                        sub_size = sum(int(e.filesize or e.memsize or 0) for e in sub_entries)
                        if sub_size <= 0:
                            sub_size = size
                        all_sub_items.extend(_extract_items_from_entries(
                            pkg=pkg,
                            entries=sub_entries,
                            rel_path=norm_rel,
                            file_name=file_name,
                            mtime=mtime,
                            size=sub_size,
                            author=author,
                            is_disabled=is_disabled,
                            is_merged=True,
                            sub_index=s_idx,
                            sub_name=s_name,
                            pack_size=size,
                        ))
                return all_sub_items

        return _extract_items_from_entries(
            pkg=pkg,
            entries=list(pkg.entries),
            rel_path=norm_rel,
            file_name=file_name,
            mtime=mtime,
            size=size,
            author=author,
            is_disabled=is_disabled,
            is_merged=False,
            sub_index=None,
            sub_name=None,
        )


def _coalesce_duplicate_cas_items(items: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], bool]:
    """Схлопывает устаревшие дубликаты CAS-карточек (один мод/субмод + одинаковый bodyType)."""
    if not isinstance(items, list) or len(items) <= 1:
        return items, False

    cas_groups: Dict[Tuple[Any, ...], List[int]] = {}
    cas_unit_counts: Dict[Tuple[bool, Any], int] = {}
    for idx, it in enumerate(items):
        if not isinstance(it, dict) or it.get('section') != 'CAS':
            continue
        bt = (it.get('bodyType') or '').strip()
        if not bt:
            continue
        is_m = bool(it.get('isMerged'))
        sub_k = it.get('subIndex') if is_m else None
        cas_unit_counts[(is_m, sub_k)] = cas_unit_counts.get((is_m, sub_k), 0) + 1
        cas_groups.setdefault((is_m, sub_k, bt), []).append(idx)

    if not any(len(idxs) > 1 for idxs in cas_groups.values()):
        return items, False

    merged_by_first_idx: Dict[int, Dict[str, Any]] = {}
    skip_indices: Set[int] = set()
    for (is_m, sub_k, _bt), idxs in cas_groups.items():
        if len(idxs) <= 1:
            continue
        group = [items[i] for i in idxs]
        # Оставляем карточку с максимальным swatchCount как основную (при равенстве — первую по порядку)
        best_pos = max(range(len(idxs)), key=lambda j: (int(group[j].get('swatchCount') or 0), -j))
        primary = dict(group[best_pos])

        all_nodes: List[str] = []
        primary_cat = primary.get('casCat')
        if primary_cat:
            all_nodes.append(primary_cat)
        ages_set: Set[str] = set()
        species_set: Set[str] = set()
        outfits_set: Set[str] = set()
        genders_set: Set[str] = set()
        total_sw = 0
        cas_count = 0
        all_overlay = True

        for g in group:
            for n in (g.get('casNodes') or ()):
                if n and n not in all_nodes:
                    all_nodes.append(n)
            g_cat = g.get('casCat')
            if g_cat and g_cat not in all_nodes:
                all_nodes.append(g_cat)
            ages_set.update(g.get('ages') or ())
            species_set.update(g.get('species') or ())
            outfits_set.update(g.get('outfits') or ())
            g_str = g.get('gender')
            if g_str:
                genders_set.add(g_str)
            total_sw += int(g.get('swatchCount') or 0)
            cas_count = max(cas_count, int(g.get('casCount') or 0))
            if not g.get('isOverlay'):
                all_overlay = False

        if 'Unisex' in genders_set or ('Male' in genders_set and 'Female' in genders_set):
            gender_str = 'Unisex'
        elif 'Female' in genders_set:
            gender_str = 'Female'
        elif 'Male' in genders_set:
            gender_str = 'Male'
        else:
            gender_str = primary.get('gender') or 'Unisex'

        if cas_count > 0 and cas_unit_counts.get((is_m, sub_k), 0) == len(group):
            total_sw = cas_count

        primary['casNodes'] = all_nodes or ([primary_cat] if primary_cat else ['cas_other'])
        primary['ages'] = [a for a in AGE_ORDER if a in ages_set]
        primary['species'] = sorted(species_set) if species_set else ['Human']
        primary['outfits'] = sorted(outfits_set)
        primary['gender'] = gender_str
        primary['swatchCount'] = max(1, total_sw)
        primary['isOverlay'] = all_overlay

        first_idx = idxs[0]
        merged_by_first_idx[first_idx] = primary
        for idx in idxs[1:]:
            skip_indices.add(idx)

    result: List[Dict[str, Any]] = []
    for idx, it in enumerate(items):
        if idx in skip_indices:
            continue
        result.append(merged_by_first_idx.get(idx, it))
    return result, True


def ensure_loaded_from_db() -> None:
    """Однократно загружает кэшированный индекс каталога из SQLite в память."""
    global _LOADED_FROM_DB
    healed_rows: List[Tuple[str, float, int, str, float]] = []
    with _STATE_LOCK:
        if _LOADED_FROM_DB:
            return
        cached = cache_db.get_all_catalog_entries()
        loaded: Dict[str, List[Dict[str, Any]]] = {}
        now_ts = time.time()
        for rp, (mt, sz, ijson) in cached.items():
            try:
                parsed = json.loads(ijson or '[]')
                if isinstance(parsed, list):
                    parsed, changed = _coalesce_duplicate_cas_items(parsed)
                    loaded[rp] = parsed
                    if changed:
                        healed_rows.append((rp, mt, sz, json.dumps(parsed, ensure_ascii=False), now_ts))
            except Exception:
                pass
        _ITEMS_BY_PATH.clear()
        _ITEMS_BY_PATH.update(loaded)
        _PROGRESS['itemCount'] = sum(len(v) for v in _ITEMS_BY_PATH.values())
        _LOADED_FROM_DB = True
    if healed_rows:
        try:
            cache_db.upsert_catalog_entries(healed_rows)
        except Exception:
            pass


def get_status() -> Dict[str, Any]:
    ensure_loaded_from_db()
    with _STATE_LOCK:
        st = dict(_PROGRESS)
        st['hasData'] = len(_ITEMS_BY_PATH) > 0
        st['itemCount'] = sum(len(v) for v in _ITEMS_BY_PATH.values())
        return st


def cancel_scan() -> None:
    _CANCEL_EVENT.set()


def sync_deleted(rel_path: str) -> None:
    """Синхронно удаляет файл из кэша в памяти и в SQLite."""
    if not rel_path:
        return
    norm = rel_path.replace('\\', '/')
    ensure_loaded_from_db()
    with _STATE_LOCK:
        _ITEMS_BY_PATH.pop(norm, None)
        _PROGRESS['itemCount'] = sum(len(v) for v in _ITEMS_BY_PATH.values())
    cache_db.sync_catalog_file_deleted(norm)


def sync_renamed(old_rel: str, new_rel: str, new_full: Optional[str] = None) -> None:
    """Синхронно обновляет путь/статус мода в памяти и в SQLite."""
    if not old_rel or not new_rel:
        return
    old_norm = old_rel.replace('\\', '/')
    new_norm = new_rel.replace('\\', '/')
    new_base = os.path.basename(new_norm)
    new_disabled = new_base.lower().endswith(('.packageoff', '.ts4scriptoff'))
    ensure_loaded_from_db()
    with _STATE_LOCK:
        items = _ITEMS_BY_PATH.pop(old_norm, None)
        if items is not None:
            for it in items:
                it['relPath'] = new_norm
                it['fileName'] = new_base
                it['isDisabled'] = new_disabled
                if not it.get('isMerged'):
                    it['displayName'] = _clean_display_name(new_base)
            _ITEMS_BY_PATH[new_norm] = items
    cache_db.sync_catalog_file_renamed(old_norm, new_norm, new_full=new_full)


def reindex_single_file(mods_dir: str, rel_path: str) -> List[Dict[str, Any]]:
    """Перечитывает один .package файл после редактирования тегов/категорий."""
    if not mods_dir or not rel_path:
        return []
    norm = rel_path.replace('\\', '/')
    full = os.path.join(mods_dir, norm.replace('/', os.sep))
    if not os.path.isfile(full):
        if os.path.isabs(rel_path) and os.path.isfile(rel_path):
            full = rel_path
            try:
                norm = os.path.relpath(full, mods_dir).replace('\\', '/')
            except ValueError:
                pass
        else:
            sync_deleted(norm)
            return []

    try:
        st = os.stat(full)
        mtime, size = float(st.st_mtime), int(st.st_size)
    except OSError:
        return []

    items = _inspect_package(full, norm, mtime, size)
    ensure_loaded_from_db()
    with _STATE_LOCK:
        _ITEMS_BY_PATH[norm] = items
        _PROGRESS['itemCount'] = sum(len(v) for v in _ITEMS_BY_PATH.values())
    cache_db.upsert_catalog_entries([(norm, mtime, size, json.dumps(items, ensure_ascii=False), time.time())])
    return items


def start_scan(mods_dir: str, force: bool = False) -> Dict[str, Any]:
    """Запускает фоновое инкрементальное сканирование папки Mods."""
    global _SCAN_THREAD
    ensure_loaded_from_db()
    with _STATE_LOCK:
        if _PROGRESS['running']:
            return dict(_PROGRESS)
        _CANCEL_EVENT.clear()
        _PROGRESS.update({
            'running': True,
            'phase': 'walking',
            'processed': 0,
            'total': 0,
            'percent': 0,
            'currentFile': '',
            'scannedCount': 0,
            'cachedCount': 0,
            'error': '',
        })

    def _worker() -> None:
        try:
            if not mods_dir or not os.path.isdir(mods_dir):
                with _STATE_LOCK:
                    _PROGRESS.update({'running': False, 'phase': 'error', 'error': 'Папка Mods не найдена.'})
                return

            if force:
                cache_db.clear_catalog_index()

            cached_map = {} if force else cache_db.get_all_catalog_entries()
            disk_files: List[Tuple[str, str, float, int]] = []
            seen_rels: Set[str] = set()

            for root, dirs, files in os.walk(mods_dir):
                if _CANCEL_EVENT.is_set():
                    break
                dirs[:] = [d for d in dirs if not d.startswith('.') and d not in SKIP_DIRS]
                for fname in files:
                    if not fname.lower().endswith(VALID_PKG_EXTS):
                        continue
                    full_p = os.path.join(root, fname)
                    try:
                        st = os.stat(full_p)
                    except OSError:
                        continue
                    rel_p = os.path.relpath(full_p, mods_dir).replace('\\', '/')
                    seen_rels.add(rel_p)
                    disk_files.append((full_p, rel_p, float(st.st_mtime), int(st.st_size)))

            if _CANCEL_EVENT.is_set():
                with _STATE_LOCK:
                    _PROGRESS.update({'running': False, 'phase': 'canceled'})
                return

            stale_paths = [rp for rp in list(cached_map.keys()) if rp not in seen_rels]
            if stale_paths:
                cache_db.delete_catalog_entries(stale_paths)
                with _STATE_LOCK:
                    for rp in stale_paths:
                        _ITEMS_BY_PATH.pop(rp, None)

            to_scan: List[Tuple[str, str, float, int]] = []
            reused_count = 0
            reused_map: Dict[str, List[Dict[str, Any]]] = {}
            healed_reuse: List[Tuple[str, float, int, str, float]] = []
            now_ts = time.time()

            for full_p, rel_p, mtime, size in disk_files:
                cached_row = cached_map.get(rel_p)
                if cached_row is not None:
                    cmtime, csize, cjson = cached_row
                    if abs(cmtime - mtime) < 0.01 and csize == size:
                        try:
                            parsed, changed = _coalesce_duplicate_cas_items(json.loads(cjson or '[]'))
                            reused_map[rel_p] = parsed
                            if changed:
                                healed_reuse.append((rel_p, cmtime, csize, json.dumps(parsed, ensure_ascii=False), now_ts))
                            reused_count += 1
                            continue
                        except Exception:
                            pass
                to_scan.append((full_p, rel_p, mtime, size))

            if healed_reuse:
                try:
                    cache_db.upsert_catalog_entries(healed_reuse)
                except Exception:
                    pass

            with _STATE_LOCK:
                if reused_map:
                    _ITEMS_BY_PATH.update(reused_map)
                for existing_rp in list(_ITEMS_BY_PATH.keys()):
                    if existing_rp not in seen_rels:
                        _ITEMS_BY_PATH.pop(existing_rp, None)
                total_files = len(disk_files)
                _PROGRESS.update({
                    'phase': 'scanning' if to_scan else 'done',
                    'processed': reused_count,
                    'total': total_files,
                    'percent': 100 if total_files == 0 else int(round((reused_count / total_files) * 100)),
                    'cachedCount': reused_count,
                    'scannedCount': 0,
                    'itemCount': sum(len(v) for v in _ITEMS_BY_PATH.values()),
                })

            if not to_scan:
                with _STATE_LOCK:
                    _PROGRESS.update({'running': False, 'phase': 'done', 'percent': 100})
                return

            batch_rows: List[Tuple[str, float, int, str, float]] = []
            scanned_done = 0
            max_workers = min(8, max(2, os.cpu_count() or 4))

            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                fut_map = {
                    pool.submit(_inspect_package, fp, rp, mt, sz): (rp, mt, sz)
                    for fp, rp, mt, sz in to_scan
                }
                for fut in as_completed(fut_map):
                    if _CANCEL_EVENT.is_set():
                        break
                    rp, mt, sz = fut_map[fut]
                    try:
                        items = fut.result()
                    except Exception:
                        items = []
                    now_ts = time.time()
                    batch_rows.append((rp, mt, sz, json.dumps(items, ensure_ascii=False), now_ts))
                    scanned_done += 1

                    with _STATE_LOCK:
                        _ITEMS_BY_PATH[rp] = items
                        proc = reused_count + scanned_done
                        tot = max(1, total_files)
                        _PROGRESS.update({
                            'processed': proc,
                            'percent': min(99, int(round((proc / tot) * 100))),
                            'currentFile': os.path.basename(rp),
                            'scannedCount': scanned_done,
                            'itemCount': sum(len(v) for v in _ITEMS_BY_PATH.values()),
                        })

                    if len(batch_rows) >= 80:
                        cache_db.upsert_catalog_entries(batch_rows)
                        batch_rows.clear()

            if batch_rows:
                cache_db.upsert_catalog_entries(batch_rows)
                batch_rows.clear()

            with _STATE_LOCK:
                _PROGRESS.update({
                    'running': False,
                    'phase': 'canceled' if _CANCEL_EVENT.is_set() else 'done',
                    'percent': 100 if not _CANCEL_EVENT.is_set() else _PROGRESS['percent'],
                    'currentFile': '',
                    'itemCount': sum(len(v) for v in _ITEMS_BY_PATH.values()),
                })
        except Exception as exc:
            with _STATE_LOCK:
                _PROGRESS.update({'running': False, 'phase': 'error', 'error': str(exc)})

    t = threading.Thread(target=_worker, daemon=True)
    _SCAN_THREAD = t
    t.start()
    return get_status()


def _matches_status(item: Dict[str, Any], status: str) -> bool:
    if status == 'enabled':
        return not item.get('isDisabled')
    if status == 'disabled':
        return bool(item.get('isDisabled'))
    if status == 'merged':
        return bool(item.get('isMerged'))
    return True


def _serialize_cas_tree(nodes: List[Dict[str, Any]], leaf_item_sets: Dict[str, Set[int]]) -> Tuple[List[Dict[str, Any]], Set[int]]:
    """Рекурсивно строит CAS-дерево с точным подсчётом уникальных предметов в каждом узле."""
    out: List[Dict[str, Any]] = []
    combined: Set[int] = set()
    for node in nodes:
        nid = node['id']
        own_set = set(leaf_item_sets.get(nid) or ())
        ch_list, ch_set = _serialize_cas_tree(node.get('children') or (), leaf_item_sets)
        node_set = own_set | ch_set
        combined |= node_set
        out.append({
            'id': nid,
            'icon': node['icon'],
            'i18nKey': node['i18nKey'],
            'count': len(node_set),
            'children': ch_list,
        })
    return out, combined


def get_catalog_tree(status: str = 'all') -> Dict[str, Any]:
    """Возвращает структуру категорий CAS и Build/Buy с живыми счётчиками."""
    ensure_loaded_from_db()
    with _STATE_LOCK:
        all_items = [it for lst in _ITEMS_BY_PATH.values() for it in lst]

    cas_node_item_sets: Dict[str, Set[int]] = {}
    bb_cat_counts: Dict[str, int] = {}
    bb_grp_counts: Dict[str, int] = {}
    bb_room_counts: Dict[str, int] = {}
    cas_total = 0
    bb_total = 0
    disabled_total = 0
    cas_disabled_total = 0
    bb_disabled_total = 0

    for idx, it in enumerate(all_items):
        sec = it.get('section')
        if it.get('isDisabled'):
            disabled_total += 1
            if sec == 'CAS':
                cas_disabled_total += 1
            elif sec == 'BuildBuy':
                bb_disabled_total += 1
        if not _matches_status(it, status):
            continue
        if sec == 'CAS':
            cas_total += 1
            nodes_list = it.get('casNodes')
            if not nodes_list:
                fallback_cat = it.get('casCat') or 'cas_other'
                nodes_list = [fallback_cat if fallback_cat in _CAS_DESCENDANTS else 'cas_other']
            for nid in nodes_list:
                target_nid = nid if nid in _CAS_DESCENDANTS else 'cas_other'
                cas_node_item_sets.setdefault(target_nid, set()).add(idx)
        elif sec == 'BuildBuy':
            bb_total += 1
            seen_grps: Set[str] = set()
            for fkey in (it.get('bbCats') or ['OtherBB:UncategorizedBB']):
                bb_cat_counts[fkey] = bb_cat_counts.get(fkey, 0) + 1
                g_id = fkey.split(':', 1)[0]
                if g_id not in seen_grps:
                    seen_grps.add(g_id)
                    bb_grp_counts[g_id] = bb_grp_counts.get(g_id, 0) + 1
            for r_id in (it.get('bbRooms') or ['Misc']):
                bb_room_counts[r_id] = bb_room_counts.get(r_id, 0) + 1

    cas_tree, _ = _serialize_cas_tree(CAS_TREE, cas_node_item_sets)

    bb_func_tree = []
    for grp in BB_FUNC_GROUPS:
        g_id = grp['id']
        subs = []
        for sub in grp['subcats']:
            s_key = f"{g_id}:{sub['id']}"
            subs.append({
                'id': sub['id'],
                'groupId': g_id,
                'icon': sub['icon'],
                'i18nKey': sub['i18nKey'],
                'count': bb_cat_counts.get(s_key, 0),
            })
        bb_func_tree.append({
            'id': g_id,
            'icon': grp['icon'],
            'i18nKey': grp['i18nKey'],
            'count': bb_grp_counts.get(g_id, 0),
            'subcats': subs,
        })

    bb_room_tree = [
        {
            'id': r['id'],
            'icon': r['icon'],
            'i18nKey': r['i18nKey'],
            'count': bb_room_counts.get(r['id'], 0),
        }
        for r in BB_ROOM_CATS
    ]

    return {
        'success': True,
        'casTotal': cas_total,
        'bbTotal': bb_total,
        'allTotal': cas_total + bb_total,
        'disabledTotal': disabled_total,
        'casDisabledTotal': cas_disabled_total,
        'bbDisabledTotal': bb_disabled_total,
        'casTree': cas_tree,
        'bbFuncGroups': bb_func_tree,
        'bbRooms': bb_room_tree,
        'bbStyles': BB_STYLE_LIST,
        'ages': list(AGE_ORDER),
        'outfits': ['Everyday', 'Formal', 'Athletic', 'Sleep', 'Party', 'Swimwear', 'HotWeather', 'ColdWeather'],
    }


def query_catalog_items(
    section: str = 'CAS',
    group_id: str = '',
    cat_id: str = '',
    bb_mode: str = 'function',
    search: str = '',
    gender: str = 'all',
    age: str = 'all',
    outfit: str = 'all',
    room: str = 'all',
    style: str = 'all',
    status: str = 'all',
    sort: str = 'name_asc',
    offset: int = 0,
    limit: Optional[int] = 120,
) -> Dict[str, Any]:
    """Фильтрует, сортирует и возвращает страницу элементов каталога."""
    ensure_loaded_from_db()
    with _STATE_LOCK:
        all_items = [it for lst in _ITEMS_BY_PATH.values() for it in lst]

    sec_raw = str(section or '').strip().lower()
    if sec_raw == 'all':
        sec_norm = 'ALL'
    elif sec_raw in ('buildbuy', 'bb', 'object'):
        sec_norm = 'BuildBuy'
    else:
        sec_norm = 'CAS'
    q = (search or '').strip().lower()
    cas_filter_set: Optional[Set[str]] = None
    if sec_norm == 'CAS':
        target_cas = (cat_id or group_id or '').strip()
        if target_cas:
            cas_filter_set = _CAS_DESCENDANTS.get(target_cas, {target_cas})

    matched: List[Dict[str, Any]] = []

    for it in all_items:
        if sec_norm != 'ALL' and it.get('section') != sec_norm:
            continue
        if not _matches_status(it, status):
            continue

        if sec_norm == 'CAS':
            if cas_filter_set is not None:
                it_nodes = set(it.get('casNodes') or ([it.get('casCat')] if it.get('casCat') else []))
                if not (it_nodes & cas_filter_set):
                    continue
            if gender and gender != 'all' and it.get('gender') != gender:
                continue
            if age and age != 'all' and age not in (it.get('ages') or ()):
                continue
            if outfit and outfit != 'all' and outfit not in (it.get('outfits') or ()):
                continue
        elif sec_norm == 'BuildBuy':
            if bb_mode == 'room':
                if cat_id and cat_id not in (it.get('bbRooms') or ()):
                    continue
            else:
                if cat_id:
                    target_key = f"{group_id}:{cat_id}" if group_id else None
                    cats_list = it.get('bbCats') or ()
                    if target_key:
                        if target_key not in cats_list:
                            continue
                    elif not any(c.endswith(':' + cat_id) for c in cats_list):
                        continue
                elif group_id:
                    prefix = group_id + ':'
                    if not any(c.startswith(prefix) for c in (it.get('bbCats') or ())):
                        continue
            if room and room != 'all' and room not in (it.get('bbRooms') or ()):
                continue
            if style and style != 'all' and style not in (it.get('bbStyles') or ()):
                continue

        if q:
            hay = f"{it.get('displayName', '')} {it.get('fileName', '')} {it.get('author', '')} {it.get('relPath', '')}".lower()
            if q not in hay:
                continue

        matched.append(it)

    if sort == 'name_desc':
        matched.sort(key=lambda x: (x.get('displayName') or '').lower(), reverse=True)
    elif sort == 'newest':
        matched.sort(key=lambda x: float(x.get('mtime') or 0.0), reverse=True)
    elif sort == 'size_desc':
        matched.sort(key=lambda x: int(x.get('size') or 0), reverse=True)
    elif sort == 'price_asc':
        matched.sort(key=lambda x: (int(x.get('price') or 0), (x.get('displayName') or '').lower()))
    elif sort == 'price_desc':
        matched.sort(key=lambda x: (-int(x.get('price') or 0), (x.get('displayName') or '').lower()))
    elif sort == 'author':
        matched.sort(key=lambda x: ((x.get('author') or 'zzz').lower(), (x.get('displayName') or '').lower()))
    else:
        matched.sort(key=lambda x: (x.get('displayName') or '').lower())

    total = len(matched)
    off = max(0, int(offset or 0))
    if limit is None or int(limit) <= 0:
        sliced = matched[off:]
        lim = len(sliced)
    else:
        lim = max(1, min(500, int(limit)))
        sliced = matched[off:off + lim]

    # Прикрепляем флаг отсутствующей текстуры (из SQLite-кэша и результатов Диагностики)
    try:
        from . import modcheck
        mc_files, mc_submods = modcheck.get_missing_texture_sets()
        mt_entries = []
        for it in sliced:
            if not it.get('isMerged'):
                rp = (it.get('relPath') or '').strip()
                if rp:
                    mt_entries.append((rp, float(it.get('mtime') or 0.0), int(it.get('size') or 0)))
        cached_mt = cache_db.get_missing_tex_cache_batch(mt_entries) if mt_entries else {}

        enriched_sliced = []
        for it in sliced:
            rp_norm = (it.get('relPath') or '').replace('\\', '/').strip().lower()
            is_missing = None
            if it.get('isMerged'):
                sub_name = (it.get('subName') or '').strip().lower()
                if sub_name and f"{rp_norm}:::{sub_name}" in mc_submods:
                    is_missing = True
            else:
                if rp_norm in mc_files:
                    is_missing = True
                elif rp_norm in cached_mt:
                    is_missing = bool(cached_mt[rp_norm])

            if is_missing is not None:
                copy_it = dict(it)
                copy_it['hasMissingTexture'] = is_missing
                enriched_sliced.append(copy_it)
            else:
                enriched_sliced.append(it)
        sliced = enriched_sliced
    except Exception:
        pass

    return {
        'success': True,
        'items': sliced,
        'total': total,
        'offset': off,
        'limit': lim,
        'hasMore': (off + len(sliced)) < total,
    }
