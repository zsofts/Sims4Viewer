# -*- coding: utf-8 -*-
"""
ts4.buildbuy_editor
Редактирование категорий, тегов и цены предметов режима покупки и строительства (Build/Buy)
(в строгом соответствии с категориями и тегами Sims 4 Studio):
- Цена (§ Price)
- Категории комнат (Room Categories - BuyCatMAG tags)
- Категории по функциям (Function Categories - Comfort, Surfaces, Storage, Plumbing,
  Appliances, Lights, Decorative, Entertainment, Electronics, Build, GameplayEffects, OffTheGrid, Venue)
- Стили (Style tags - Build_Style tags)
Применяется ко всем расцветкам (COBJ ресурсам) или конкретному моду в .package файле.
"""

import os
import struct
from . import dbpf
from . import enums
from . import tags
from . import merge
from . import cache_db

# --- ROOM TAGS (BuyCatMAG) ---
ROOM_TAGS = {
    'Kitchen': 274,
    'Bathroom': 271,
    'Bedroom': 272,
    'LivingRoom': 270,
    'DiningRoom': 273,
    'Study': 276,
    'Kids': 864,
    'Outdoor': 275,
    'Career': 468,
    'Misc': 407,
    # Full tag names from Sims 4 Studio
    'BuyCatMAG_Kitchen': 274,
    'BuyCatMAG_Bathroom': 271,
    'BuyCatMAG_Bedroom': 272,
    'BuyCatMAG_LivingRoom': 270,
    'BuyCatMAG_DiningRoom': 273,
    'BuyCatMAG_Study': 276,
    'BuyCatMAG_Kids': 864,
    'BuyCatMAG_Outdoor': 275,
    'BuyCatMAG_Career': 468,
    'BuyCatMAG_Misc': 407,
}

# --- STYLE TAGS (Build_Style) ---
STYLE_TAGS = {
    'Contemporary': 2535,
    'Modern': 2543,
    'Scandinavian': 2550,
    'Vintage': 2826,
    'Industrial': 2727,
    'FrenchCountry': 2540,
    'GothicFarmhouse': 2541,
    'Island': 2548,
    'Luxe': 2841,
    'Mission': 2542,
    'Patio': 2538,
    'QueenAnne': 2544,
    'Boho': 2534,
    'ArtDeco': 2825,
    'Tudor': 2547,
    'MidCentury': 2555,
    'SuburbanContempo': 2546,
    'Basics': 2537,
    'Cosmoluxe': 2536,
    'DoubleGallery': 2539,
    'Shotgun': 2545,
    'Garden': 2549,
    'Holidays': 2744,
    'Events': 2745,
    'Cute': 2908,
    'Africana': 3423,
    'Regal': 3424,
    # Full tag names
    'Build_StyleContemporary': 2535,
    'Build_StyleModern': 2543,
    'Build_StyleScandinavianContemporary': 2550,
    'Build_StyleVintage': 2826,
    'Build_StyleIndustrial': 2727,
    'Build_StyleFrenchCountry': 2540,
    'Build_StyleGothicFarmhouse': 2541,
    'Build_StyleIsland': 2548,
    'Build_StyleLuxe': 2841,
    'Build_StyleMission': 2542,
    'Build_StylePatio': 2538,
    'Build_StyleQueenAnne': 2544,
    'Build_StyleBoho': 2534,
    'Build_StyleArtDeco': 2825,
    'Build_StyleTudor': 2547,
    'Build_StyleMidCentury': 2555,
    'Build_StyleSuburbanContempo': 2546,
    'Build_StyleBasics': 2537,
    'Build_StyleCosmoluxe': 2536,
    'Build_StyleDoubleGallery': 2539,
    'Build_StyleShotgun': 2545,
    'Build_StyleGarden': 2549,
    'Build_StyleHolidays': 2744,
    'Build_StyleEvents': 2745,
    'Build_StyleCute': 2908,
    'Build_StyleAfricana': 3423,
    'Build_StyleRegal': 3424,
}

# --- FUNCTION TAGS (Grouped strictly by Sims 4 Studio catalog categories) ---
FUNCTION_GROUPS = {
    "Comfort": {
        "BuyCatSS_Barstool": 224,
        "BuyCatSS_Bed": 225,
        "BuyCatSS_BedDouble": 914,
        "BuyCatSS_BedSingle": 971,
        "BuyCatSS_BunkBed": 2526,
        "BuyCatSS_PetBed": 1977,
        "BuyCatSS_ScratchingPost": 1979,
        "BuyCatSS_PetFurniture": 1946,
        "BuyCatSS_DeskChair": 222,
        "BuyCatSS_DiningChair": 217,
        "BuyCatSS_LivingChair": 221,
        "BuyCatSS_LoveSeat": 219,
        "BuyCatSS_MiscComfort": 229,
        "BuyCatSS_OutdoorBench": 916,
        "BuyCatSS_OutdoorChair": 220,
        "BuyCatSS_OutdoorSeating": 223,
        "BuyCatSS_Sofa": 218,
        "BuyCatSS_NobleThrone": 294956
    },
    "Surfaces": {
        "BuyCatSS_AccentTable": 1123,
        "BuyCatSS_CoffeeTable": 214,
        "BuyCatSS_EndTable": 213,
        "BuyCatSS_HallwayTable": 1126,
        "BuyCatSS_OutdoorTable": 917,
        "BuyCatSS_DiningTable": 212,
        "BuyCatSS_DiningTableLong": 963,
        "BuyCatSS_DiningTableShort": 962,
        "BuyCatSS_Counter": 210,
        "BuyCatSS_Desk": 215,
        "BuyCatSS_Display": 216,
        "BuyCatSS_ElementDisplay": 1072,
        "BuyCatSS_MiscSurface": 228,
        "BuyCatSS_ModularShelving": 2527
    },
    "Storage": {
        "BuyCatSS_Bookshelf": 226,
        "BuyCatSS_Cabinet": 211,
        "BuyCatSS_Dresser": 227,
        "BuyCatSS_Dresser_Clothes": 2553,
        "BuyCatSS_MiscStorage": 230,
        "BuyCatSS_PostcardBoard": 1071
    },
    "Entertainment": {
        "BuyCatEE_ActiveActivity": 970,
        "BuyCatEE_CreativeActivity": 968,
        "BuyCatEE_KnowledgeActivity": 969,
        "BuyCatEE_LifeEventActivity": 3132,
        "BuyCatEE_KidActivity": 174,
        "BuyCatEE_IndoorActivity": 173,
        "BuyCatEE_OutdoorActivity": 175,
        "BuyCatEE_Gardening": 2075,
        "BuyCatEE_Bar": 176,
        "BuyCatEE_Basketball": 456,
        "BuyCatEE_Chess_Table": 457,
        "BuyCatEE_HobbySkill": 165,
        "BuyCatEE_KidFurniture": 167,
        "BuyCatEE_KidToy": 168,
        "BuyCatEE_Toddlers": 172,
        "BuyCatEE_MiscEntertainment": 178,
        "BuyCatEE_MiscKids": 179,
        "BuyCatEE_MonkeyBars": 458,
        "BuyCatEE_Party": 166,
        "BuyCatEE_PetActivityToys": 2014,
        "BuyCatEE_PetMisc": 1948,
        "BuyCatEE_PetToys": 1944,
        "BuyCatEE_PetVet": 1947,
        "BuyCatEE_Transportation": 2237,
        "BuyCat_Easel": 440,
        "BUYCAT_EE_SMALL_BUSINESS": 3196
    },
    "Electronics": {
        "BuyCatEE_Alarm": 169,
        "BuyCatEE_Audio": 163,
        "BuyCatEE_Clock": 171,
        "BuyCatEE_Computer": 162,
        "BuyCatEE_MiscElectronics": 177,
        "BuyCatEE_TV": 161,
        "BuyCatEE_TVSets": 164,
        "BuyCatEE_TVStand": 1122,
        "BuyCatEE_VideoGameConsole": 3184
    },
    "Plumbing": {
        "BuyCatPA_MiscPlumbing": 192,
        "BuyCatPA_Shower": 183,
        "BuyCatPA_Sink": 180,
        "BuyCatPA_SinkCounter": 920,
        "BuyCatPA_SinkFreestanding": 182,
        "BuyCatPA_Toilet": 181,
        "BuyCatPA_Tub": 184,
        "BuyCatPA_PublicRestroom": 2042
    },
    "Appliances": {
        "BuyCatPA_CoffeeMaker": 966,
        "BuyCatPA_Disposable": 188,
        "BuyCatPA_DisposalIndoor": 972,
        "BuyCatPA_DisposalOutdoor": 973,
        "BuyCatPA_LargeAppliance": 185,
        "BuyCatPA_SmallAppliance": 186,
        "BuyCatPA_Microwave": 967,
        "BuyCatPA_MiscAppliance": 193,
        "BuyCatPA_MiscSmallAppliance": 191,
        "BuyCatPA_OutdoorCooking": 190,
        "BuyCatPA_Refrigerator": 189,
        "BuyCatPA_Stove": 187,
        "BuyCatPA_StoveHood": 913,
        "BuyCatPA_LitterBox": 1978,
        "BuyCatPA_PetCare": 1945,
        "BuyCatPA_PetFood": 1976
    },
    "Lights": {
        "BuyCatLD_CeilingLight": 205,
        "BuyCatLD_WallLight": 310,
        "BuyCatLD_FloorLamp": 204,
        "BuyCatLD_MiscLight": 208,
        "BuyCatLD_OutdoorLight": 206,
        "BuyCatLD_TableLamp": 203,
        "BuyCatLD_NightLight": 1718
    },
    "Decorative": {
        "BuyCatLD_MirrorWall": 964,
        "BuyCatLD_Mirror": 207,
        "BuyCatLD_MirrorFreestanding": 965,
        "BuyCatLD_WallSculpture": 824,
        "BuyCat_Painting": 446,
        "BuyCatLD_LawnOrnament": 195,
        "BuyCatLD_Sculpture": 200,
        "BuyCatLD_WallDecoration": 201,
        "BuyCatLD_Fireplace": 785,
        "BuyCatLD_FountainDecoration": 199,
        "BuyCatLD_FountainEmitter": 231,
        "BuyCatLD_BathroomAccent": 194,
        "BuyCatLD_CeilingDecoration": 2188,
        "BuyCatLD_Clutter": 823,
        "BuyCatLD_MiscDecoration": 209,
        "BuyCatLD_KidDecoration": 196,
        "BuyCatLD_Awning": 979,
        "BuyCatLD_PoolObjects": 1228,
        "BuyCatLD_Rug": 198,
        "BuyCatLD_RugManaged": 1496,
        "BuyCatLD_CurtainBlind": 978,
        "BuyCatLD_WindowTreatment": 197,
        "BuyCatLD_Plant": 202,
        "BuyCatLD_FountainObjects": 252,
        "BuyCatLD_PoolDecorations": 1246
    },
    "Build": {
        "Build_Arch": 561,
        "Build_Door": 535,
        "Build_DoorCurved": 2827,
        "Build_DoorCurvedSmall": 2830,
        "Build_DoorDouble": 918,
        "Build_DoorSingle": 974,
        "Build_Shrub": 557,
        "Build_Shrub_Bush": 1065,
        "Build_Shrub_Cactus": 1066,
        "Build_Flower": 556,
        "Build_Flower_Bush": 1068,
        "Build_Flower_GroundCover": 1067,
        "Build_Flower_Misc": 1069,
        "Build_Tree": 558,
        "Build_WallAttachment": 555,
        "Build_WeddingArch": 981,
        "Build_Window": 536,
        "Build_WindowCurved": 2828,
        "Build_WindowCurvedSmall": 2831,
        "Build_Rock": 560,
        "Build_Buy_World_Objects": 787
    },
    "Venue": {
        "BuyCat_Venue_ArtsCenter": 1604,
        "BuyCat_Venue_Bar": 1353,
        "BuyCat_Venue_Backroom": 294938,
        "BuyCat_Venue_Beach": 2199,
        "BuyCat_Venue_Bluffs": 24612,
        "BuyCat_Venue_Cafe": 24578,
        "BuyCat_Venue_Cafe_BG": 2731,
        "BuyCat_Venue_Chalet": 24611,
        "BuyCat_Venue_Club": 1354,
        "BuyCat_Venue_DoctorClinic": 1362,
        "BuyCat_Venue_DambeleMarket": 294939,
        "BuyCat_Venue_ForestPark": 1355,
        "BuyCat_Venue_Gym": 1356,
        "BuyCat_Venue_Karaoke": 1579,
        "BuyCat_Venue_Library": 1357,
        "BuyCat_Venue_Lounge": 1358,
        "BuyCat_Venue_Museum": 1359,
        "BuyCat_Venue_Park": 1360,
        "BuyCat_Venue_Penthouse": 55373,
        "BuyCat_Venue_Penthouse_BG": 2239,
        "BuyCat_Venue_PoliceStation": 1363,
        "BuyCat_Venue_Pool": 1459,
        "BuyCat_Venue_RelaxationCenter": 18436,
        "BuyCat_Venue_Reccenter": 116755,
        "BuyCat_Venue_Restaurant": 26625,
        "BuyCat_Venue_Restaurant_BG": 2730,
        "BuyCat_Venue_Retail": 1361,
        "BuyCat_Venue_Ruins": 24613,
        "BuyCat_Venue_ScientistLab": 1364,
        "BuyCat_Venue_StarGarden": 1580,
        "BuyCat_Venue_Vet": 57401,
        "BuyCat_Venue_Vet_BG": 2729,
        "BuyCat_Venue_UniversityHousing": 2229,
        "BuyCat_Venue_ScienceCommons": 2272,
        "BuyCat_Venue_ArtsCommons": 2273,
        "BuyCat_Venue_Onsen": 69662,
        "BuyCat_Venue_Wedding": 2746,
        "BuyCat_Venue_Auditorium": 114756,
        "BuyCat_Venue_Auditorium_CareerDay": 114759,
        "BuyCat_Venue_Auditorium_FormalDance": 114758,
        "BuyCat_Venue_Auditorium_Graduation": 114760,
        "BuyCat_Venue_HighSchool": 114752,
        "BuyCat_Venue_ThriftStore": 114757,
        "BuyCat_Venue_Cemetery": 124929
    },
    "CommunitySpace": {
        "BuyCat_Venue_CommunitySpace_Default": 2438,
        "BuyCat_Venue_CommunitySpace_Garden": 2440,
        "BuyCat_Venue_CommunitySpace_MakerSpace": 2439,
        "BuyCat_Venue_CommunitySpace_Marketplace": 2441,
        "BuyCat_Community": 1352
    },
    "GameplayEffects": {
        "Build_BBGameplayEffect_Object_DecreaseBills": 2327,
        "Build_BBGameplayEffect_Object_IncreaseBills": 2326,
        "Build_BBGameplayEffect_Object_EnvironmentScore_Plus1": 2286,
        "Build_BBGameplayEffect_Object_EnvironmentScore_Plus2": 2287,
        "Build_BBGameplayEffect_Object_EnvironmentScore_Minus1": 2288,
        "Build_BBGameplayEffect_Object_EnvironmentScore_Minus2": 2289,
        "Build_BBGameplayEffect_Object_EcoFootprint_Plus1": 2298,
        "Build_BBGameplayEffect_Object_EcoFootprint_Plus2": 2299,
        "Build_BBGameplayEffect_Object_EcoFootprint_Minus1": 2300,
        "Build_BBGameplayEffect_Object_EcoFootprint_Minus2": 2301,
        "Build_BBGameplayEffect_Object_PowerConsumer": 2314,
        "Build_BBGameplayEffect_Object_PowerProducer": 2316,
        "Build_BBGameplayEffect_Object_WaterConsumer": 2315,
        "Build_BBGameplayEffect_Object_WaterProducer": 2317
    },
    "OffTheGrid": {
        "BuyCat_OTG_Appliances": 2380,
        "BuyCat_OTG_Crafting": 2381,
        "BuyCat_OTG_Lighting": 2382,
        "BuyCat_OTG_Misc": 2383,
        "BuyCat_OTG_OutdoorActivities": 2384,
        "BuyCat_OTG_Plumbing": 2385,
        "BuyCat_CleanPower": 67591
    },
    "WaterObjects": {
        "BuyCat_WaterObjects_BuildMode_Attractors": 2637,
        "BuyCat_WaterObjects_ByFunction_Attractors": 2644,
        "BuyCat_WaterObjects_BuildMode_FountainDecorations": 2633,
        "BuyCat_WaterObjects_ByFunction_FountainDecorations": 2639,
        "BuyCat_WaterObjects_BuildMode_PondItems": 2632,
        "BuyCat_WaterObjects_BuildMode_PoolObjects": 2635,
        "BuyCat_WaterObjects_ByFunction_PoolObjects": 2641
    },
    "Collection": {
        "BuyCat_Collection_Apothecary": 129064,
        "BuyCat_Collection_Alien": 1044,
        "BuyCat_Collection_Axolotl": 122930,
        "BuyCat_Collection_Capsule": 69729,
        "BuyCat_Collection_CityPoster": 55378,
        "BuyCat_Collection_Crystal": 1041,
        "BuyCat_Collection_Element": 1042,
        "BuyCat_Collection_Fish": 1051,
        "BuyCat_Collection_Fossil": 1043,
        "BuyCat_Collection_Frog": 1052,
        "BuyCat_Collection_Gachapon": 69728,
        "BuyCat_Collection_Gardening": 1159,
        "BuyCat_Collection_Metal": 1045,
        "BuyCat_Collection_MySim": 1046,
        "BuyCat_Collection_Postcard": 1049,
        "BuyCat_Collection_Slide": 1048,
        "BuyCat_Collection_Snowglobe": 55377,
        "BuyCat_Collection_SpacePrint": 1047,
        "BuyCat_Collection_SpaceRock": 1050,
        "BuyCat_Collection_Treasure": 2043
    },
    "LotRequirement": {
        "BuyCat_LotReq_Elevator": 55374,
        "BuyCat_LotReq_Elevator_BG": 2240,
        "BuyCat_LotReq_Mailbox": 55375,
        "BuyCat_LotReq_Mailbox_BG": 2241,
        "BuyCat_LotReq_TrashChute": 55376,
        "BuyCat_LotReq_TrashChute_BG": 2242
    }
}

ALL_FUNCTION_TAGS = {}
for group_name, group_dict in FUNCTION_GROUPS.items():
    ALL_FUNCTION_TAGS.update(group_dict)

# Все теги, управляемые нашим редактором
MANAGED_TAG_IDS = (
    set(ROOM_TAGS.values()) |
    set(STYLE_TAGS.values()) |
    set(ALL_FUNCTION_TAGS.values())
)

PRICE_PROP_ID = 0xE4F4FAA4  # SimoleonPrice property ID in OBJD (FNV32("SimoleonPrice") ^ FNV32("uint32"))


def _find_cobj_tag_array(data):
    """
    Находит смещение, количество и список тегов в данных COBJ.
    Возвращает (tag_offset, tag_count, list_of_tag_ids) или (None, 0, []).
    """
    if len(data) < 36:
        return None, 0, []

    # 1. Быстрый и точный расчет по структуре CommonBlock v11:
    # offset 32 = количество расцветок N (uint8)
    # offset 33 + N*16 + 12 = смещение tag_count
    swatch_count = data[32]
    expected_offset = 33 + swatch_count * 16 + 12
    if expected_offset + 4 <= len(data):
        cnt = struct.unpack_from('<I', data, expected_offset)[0]
        if 0 <= cnt <= 180 and expected_offset + 4 + cnt * 4 <= len(data):
            tag_list = [
                struct.unpack_from('<I', data, expected_offset + 4 + i * 4)[0]
                for i in range(cnt)
            ]
            if cnt == 0 or any(t in tags.TAGS for t in tag_list):
                return expected_offset, cnt, tag_list

    # 2. Резервный поиск скользящим окном при нестандартной структуре
    for offset in range(24, len(data) - 8):
        cnt = struct.unpack_from('<I', data, offset)[0]
        if 1 <= cnt <= 180 and offset + 4 + cnt * 4 <= len(data):
            cand_tags = [
                struct.unpack_from('<I', data, offset + 4 + i * 4)[0]
                for i in range(cnt)
            ]
            if all(t in tags.TAGS for t in cand_tags):
                return offset, cnt, cand_tags

    return None, 0, []


def get_object_meta(package_path, cobj_instances=None, sub_index=None, sub_mod_name=None):
    """
    Считывает метаданные объекта (цена, комнаты, функции, стили) из пакета.
    Поддерживает изолирование расцветок конкретного подмода внутри Merge-пака
    по sub_index, sub_mod_name или списку cobj_instances.
    """
    if not os.path.isfile(package_path):
        raise FileNotFoundError(f"Package not found: {package_path}")

    pkg = dbpf.Package(package_path)
    cobjs = list(pkg.by_type(0x319E4F1D))
    if not cobjs:
        return {'success': False, 'error': 'No Catalog Object (COBJ) resources found'}

    target_cobjs = cobjs

    # 1. Если это Merge-пак (манифест 0x7FB6AD8A), пробуем изолировать COBJ конкретного подмода
    m_entries = pkg.by_type(0x7FB6AD8A)
    if m_entries and (sub_index is not None or sub_mod_name):
        try:
            raw_m = pkg.read(m_entries[0])
            subs = merge.parse_merge_manifest(raw_m)
            matched_sub = None
            if sub_index is not None:
                try:
                    s_idx = int(sub_index)
                    if 0 <= s_idx < len(subs):
                        matched_sub = subs[s_idx]
                except (ValueError, TypeError):
                    pass
            if not matched_sub and sub_mod_name:
                clean_name = os.path.splitext(os.path.basename(str(sub_mod_name).strip().lower()))[0]
                for s in subs:
                    s_name = os.path.splitext(os.path.basename((s.get('name') or '').strip().lower()))[0]
                    if clean_name == s_name or clean_name in s_name or s_name in clean_name:
                        matched_sub = s
                        break
            if matched_sub:
                sub_keys = matched_sub.get('keys', [])
                sub_cobj_insts = {k[2] for k in sub_keys if k[0] == 0x319E4F1D}
                if not sub_cobj_insts:
                    sub_cobj_insts = {k[2] for k in sub_keys if k[0] in (0x319E4F1D, 0xC0DB5AE7)}
                sub_matched_cobjs = [e for e in cobjs if e.instance in sub_cobj_insts]
                if sub_matched_cobjs:
                    target_cobjs = sub_matched_cobjs
        except Exception as e:
            import logging
            logging.warning(f"Error resolving subpackage in get_object_meta: {e}")

    # 2. Если передан список конкретных инстансов (для Merge-паков или выбора расцветок)
    if cobj_instances:
        target_insts = set()
        for inst in cobj_instances:
            try:
                if isinstance(inst, str):
                    clean = inst.strip()
                    target_insts.add(int(clean, 16) if clean.lower().startswith('0x') else int(clean))
                elif isinstance(inst, (int, float)):
                    target_insts.add(int(inst))
            except (ValueError, TypeError):
                pass
        if target_insts:
            filtered = [e for e in target_cobjs if e.instance in target_insts or (e.instance & 0xFFFFFFFFFFFFFFFF) in target_insts]
            if not filtered and target_cobjs is not cobjs:
                filtered = [e for e in cobjs if e.instance in target_insts or (e.instance & 0xFFFFFFFFFFFFFFFF) in target_insts]
            if filtered:
                target_cobjs = filtered

    first_cobj = target_cobjs[0]
    data = pkg.read(first_cobj)
    if len(data) < 20:
        return {'success': False, 'error': 'COBJ data too short'}

    price = struct.unpack_from('<I', data, 16)[0]
    tag_offset, tag_count, tag_ids = _find_cobj_tag_array(data)

    selected_rooms = []
    selected_functions = []
    selected_styles = []
    all_tags = []

    # Обратные карты ID -> Название
    room_id_map = {v: k for k, v in ROOM_TAGS.items()}
    func_id_map = {v: k for k, v in ALL_FUNCTION_TAGS.items()}
    style_id_map = {v: k for k, v in STYLE_TAGS.items()}

    for tag_id in tag_ids:
        tag_name = tags.TAGS.get(tag_id, f"Tag_{tag_id}")
        all_tags.append({'id': tag_id, 'name': tag_name})

        if tag_id in room_id_map:
            selected_rooms.append(room_id_map[tag_id])
        if tag_id in func_id_map:
            selected_functions.append(func_id_map[tag_id])
        if tag_id in style_id_map:
            selected_styles.append(style_id_map[tag_id])

    cobj_inst_hexes = [hex(e.instance) for e in target_cobjs]

    return {
        'success': True,
        'packagePath': package_path,
        'swatchCount': len(target_cobjs),
        'totalPackageCobjs': len(cobjs),
        'price': price,
        'rooms': selected_rooms,
        'functions': selected_functions,
        'styles': selected_styles,
        'allTags': all_tags,
        'cobjInstances': cobj_inst_hexes,
    }


def patch_cobj_data(cobj_data, updates):
    """
    Модифицирует двоичные данные COBJ:
    - Обновляет цену (offset 16)
    - Обновляет управляемые теги, сохраняя системные теги.
    """
    if len(cobj_data) < 20:
        raise ValueError("COBJ data is corrupted or too short")

    data = bytearray(cobj_data)

    # 1. Обновление цены
    if 'price' in updates:
        try:
            new_price = int(updates['price'])
            if new_price < 0:
                new_price = 0
            if new_price > 0xFFFFFFFF:
                new_price = 0xFFFFFFFF
            struct.pack_into('<I', data, 16, new_price)
        except (ValueError, TypeError):
            pass

    # 2. Нахождение тегов
    tag_offset, tag_count, old_tags = _find_cobj_tag_array(data)
    if tag_offset is None:
        return bytes(data)

    # Оставляем системные теги и теги тех категорий, которые не переданы для изменения
    managed_ids_to_remove = set(ROOM_TAGS.values()) | set(STYLE_TAGS.values()) | set(ALL_FUNCTION_TAGS.values())
    new_tag_ids = [t for t in old_tags if t not in managed_ids_to_remove]

    # Добавляем новые выбранные комнаты
    req_rooms = updates.get('rooms') or []
    for r_name in req_rooms:
        if r_name in ROOM_TAGS:
            new_tag_ids.append(ROOM_TAGS[r_name])

    # Добавляем новые выбранные функции
    req_funcs = updates.get('functions') or []
    for f_name in req_funcs:
        if f_name in ALL_FUNCTION_TAGS:
            new_tag_ids.append(ALL_FUNCTION_TAGS[f_name])

    # Добавляем новые выбранные стили
    req_styles = updates.get('styles') or []
    for s_name in req_styles:
        if s_name in STYLE_TAGS:
            new_tag_ids.append(STYLE_TAGS[s_name])

    # Сортируем и удаляем дубликаты
    new_tag_ids = sorted(list(set(new_tag_ids)))

    # Собираем результирующий блок
    head = data[:tag_offset]
    tail = data[tag_offset + 4 + tag_count * 4:]
    tag_block = struct.pack('<I', len(new_tag_ids)) + b''.join(struct.pack('<I', t) for t in new_tag_ids)

    return bytes(head + tag_block + tail)


def patch_objd_price(objd_data, new_price):
    """
    Безопасно обновляет цену в ресурсе OBJD (Object Definition),
    находя свойство SimoleonPrice (ID = 0xE4F4FAA4) в таблице свойств.
    Никогда не производит слепой поиск байтов!
    """
    if len(objd_data) < 12:
        return objd_data

    data = bytearray(objd_data)
    version, table_offset = struct.unpack_from('<HI', data, 0)
    if table_offset + 2 > len(data):
        return objd_data

    pointer_count = struct.unpack_from('<H', data, table_offset)[0]
    for p in range(pointer_count):
        entry_offset = table_offset + 2 + p * 8
        if entry_offset + 8 > len(data):
            break
        pid, poff = struct.unpack_from('<II', data, entry_offset)
        if pid == PRICE_PROP_ID:
            if poff + 4 <= len(data):
                struct.pack_into('<I', data, poff, int(new_price))
            break

    return bytes(data)


def save_object_meta_to_package(package_path, updates, cobj_instances=None, sub_index=None, sub_mod_name=None):
    """
    Применяет изменения к расцветкам (COBJ) и определениям (OBJD) в .package файле.
    Поддерживает изолирование и сохранение конкретного подмода внутри Merge-пака
    по sub_index, sub_mod_name или списку cobj_instances.
    """
    if isinstance(updates, dict):
        if sub_index is None and 'sub_index' in updates:
            sub_index = updates.get('sub_index')
        if sub_mod_name is None:
            sub_mod_name = updates.get('sub_name') or updates.get('submod_name')
        if not cobj_instances and 'cobj_instances' in updates:
            cobj_instances = updates.get('cobj_instances')
        if 'updates' in updates and isinstance(updates['updates'], dict):
            inner = updates['updates']
            if sub_index is None and 'sub_index' in inner:
                sub_index = inner.get('sub_index')
            if sub_mod_name is None:
                sub_mod_name = inner.get('sub_name') or inner.get('submod_name')
            if not cobj_instances and 'cobj_instances' in inner:
                cobj_instances = inner.get('cobj_instances')
            updates = inner

    if not os.path.isfile(package_path):
        raise FileNotFoundError(f"Package not found: {package_path}")

    pkg = dbpf.Package(package_path)
    cobj_entries = list(pkg.by_type(0x319E4F1D))
    if not cobj_entries:
        raise ValueError("No COBJ resources found in package")

    target_cobjs = cobj_entries
    target_objd_insts = set()

    # 1. Если это Merge-пак (манифест 0x7FB6AD8A), пробуем изолировать конкретный подмод
    m_entries = pkg.by_type(0x7FB6AD8A)
    if m_entries and (sub_index is not None or sub_mod_name):
        try:
            raw_m = pkg.read(m_entries[0])
            subs = merge.parse_merge_manifest(raw_m)
            matched_sub = None
            if sub_index is not None:
                try:
                    s_idx = int(sub_index)
                    if 0 <= s_idx < len(subs):
                        matched_sub = subs[s_idx]
                except (ValueError, TypeError):
                    pass
            if not matched_sub and sub_mod_name:
                clean_name = os.path.splitext(os.path.basename(str(sub_mod_name).strip().lower()))[0]
                for s in subs:
                    s_name = os.path.splitext(os.path.basename((s.get('name') or '').strip().lower()))[0]
                    if clean_name == s_name or clean_name in s_name or s_name in clean_name:
                        matched_sub = s
                        break
            if matched_sub:
                sub_keys = matched_sub.get('keys', [])
                sub_cobj_insts = {k[2] for k in sub_keys if k[0] == 0x319E4F1D}
                target_objd_insts = {k[2] for k in sub_keys if k[0] == 0xC0DB5AE7}
                if not sub_cobj_insts:
                    sub_cobj_insts = {k[2] for k in sub_keys if k[0] in (0x319E4F1D, 0xC0DB5AE7)}
                sub_matched_cobjs = [e for e in cobj_entries if e.instance in sub_cobj_insts]
                if sub_matched_cobjs:
                    target_cobjs = sub_matched_cobjs
        except Exception as e:
            import logging
            logging.warning(f"Error resolving subpackage in save_object_meta_to_package: {e}")

    # 2. Если передан список конкретных инстансов (для Merge-паков или выбора расцветок)
    if cobj_instances:
        target_insts = set()
        for inst in cobj_instances:
            try:
                if isinstance(inst, str):
                    clean = inst.strip()
                    target_insts.add(int(clean, 16) if clean.lower().startswith('0x') else int(clean))
                elif isinstance(inst, (int, float)):
                    target_insts.add(int(inst))
            except (ValueError, TypeError):
                pass
        if target_insts:
            filtered = [e for e in target_cobjs if e.instance in target_insts or (e.instance & 0xFFFFFFFFFFFFFFFF) in target_insts]
            if not filtered and target_cobjs is not cobj_entries:
                filtered = [e for e in cobj_entries if e.instance in target_insts or (e.instance & 0xFFFFFFFFFFFFFFFF) in target_insts]
            if filtered:
                target_cobjs = filtered

    first_data = pkg.read(target_cobjs[0])
    old_price = struct.unpack_from('<I', first_data, 16)[0] if len(first_data) >= 20 else 0
    new_price = int(updates.get('price', old_price))

    extra_data = {}
    for entry in target_cobjs:
        raw_cobj = pkg.read(entry)
        patched_cobj = patch_cobj_data(raw_cobj, updates)
        extra_data[entry.key.as_tuple()] = patched_cobj

    # Безопасно обновляем цену в OBJD ресурсах при совпадении Instance ID
    target_inst_ids = {e.instance for e in target_cobjs} | target_objd_insts
    objd_entries = list(pkg.by_type(0xC0DB5AE7))
    for objd in objd_entries:
        if objd.instance in target_inst_ids or (len(target_cobjs) == len(cobj_entries) and not m_entries):
            raw_objd = pkg.read(objd)
            patched_objd = patch_objd_price(raw_objd, new_price)
            if patched_objd != raw_objd:
                extra_data[objd.key.as_tuple()] = patched_objd

    merge._evict_dbpf_cache(package_path)
    tmp_path = package_path + '.buildbuy_tmp'
    with merge._get_package_write_lock(package_path):
        try:
            merge.write_package(tmp_path, pkg.entries, package_path, extra_data=extra_data)
            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 96:
                try:
                    os.replace(tmp_path, package_path)
                except OSError:
                    import time
                    time.sleep(0.15)
                    os.replace(tmp_path, package_path)
                merge._evict_dbpf_cache(package_path)
            else:
                raise IOError("Temporary package file is corrupted or too small")
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    return {
        'success': True,
        'patchedSwatches': len(target_cobjs),
        'totalSwatches': len(cobj_entries),
        'newPrice': new_price,
    }
