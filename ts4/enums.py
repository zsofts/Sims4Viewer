"""Перечисления The Sims 4 по TS4SimRipper/Enums.cs."""

# Типы ресурсов.
T_CASP = 0x034AEECB
T_GEOM = 0x015A1849
T_RLE2 = 0x3453CF95
T_RLES = 0xBA856C78
T_DDS = 0x00B2D882
T_DDS_RAW = 0xB6C8B6A0
T_LRLE = 0x2BC04EDF
T_RMAP = 0xAC16FBEC
T_DEFORMER_MAP = 0xDB43E069
T_BLEND_GEOMETRY = 0x067CAA11
T_BONE_DELTA = 0x0355E0A6
T_RIG = 0x8EAF13DE
T_TONE = 0x0354796A
T_SCULPT = 0x9D1AB874
T_NAME_MAP = 0x0166038C
T_SIM_MODIFIER = 0xC5F6763E
T_CAS_PRESET = 0xEAA32ADD
T_PELT_LAYER = 0x26AF8338
T_THUMBNAIL = 0x5B282D45
T_HOTSPOT = 0x8B18FF6E
T_CWAL = 0xD5F0F921
T_CFLR = 0xB4F762C9
T_COBJ = 0x319E4F1D
T_MATD = 0x01D0E75D
T_OBJD = 0xC0DB5AE7
T_MODL = 0x01661233
T_MLOD = 0x01D10F34

TEXTURE_TYPES = (T_RLE2, T_RLES, T_DDS, T_DDS_RAW, T_LRLE)

# Строковые таблицы.
STBL_TYPES = (0x220557DA, 0x5B0281AC, 0x5B02819E, 0x6017E896)

# Миниатюры CAS-частей, пресетов, слайдеров и объектов (СТРОГО без diffuse текстур!).
THUMBNAIL_TYPES = (
    T_THUMBNAIL, 0x3C2A8647, 0x3C1AF1F2, 0x0D682928,
    0x2F7D0004, 0x3C1D8799, 0x0D3386DA, 0x5B284474, 0x5B284475,
    0x0D04565C, 0x0D04F648, 0x0D338A3A, 0x16CCF748, 0x3BD45407,
    0x4D5B0931, 0x56278554, 0x8E71065D, 0x9C925813, 0xA1FF2FC4,
    0xB67673A2, 0xC1ED6D35, 0xCD9DE247, 0xE18CAEE2, 0xE254AE6E,
)

# Типы ресурсов для иконок поз (включая DDS-иконки в S4S pose pack).
POSE_THUMBNAIL_TYPES = (
    0x2F7D0004, 0x3C2A8647, 0x00B2D882, 0xB6C8B6A0, 0x3C1AF1F2, 0x0D682928,
)

RESOURCE_NAMES = {
    T_CASP: 'CASP', T_GEOM: 'GEOM', T_RLE2: 'RLE2', T_RLES: 'RLES',
    T_DDS: 'DDS', T_DDS_RAW: 'DDS (несжатый)', T_LRLE: 'LRLE',
    T_RMAP: 'RegionMap', T_DEFORMER_MAP: 'DeformerMap',
    T_BLEND_GEOMETRY: 'BlendGeometry', T_BONE_DELTA: 'BoneDelta',
    T_RIG: 'Rig', T_TONE: 'SkinTone', T_SCULPT: 'Sculpt',
    T_NAME_MAP: 'NameMap', T_SIM_MODIFIER: 'SimModifier',
    T_CAS_PRESET: 'CASPreset', T_PELT_LAYER: 'PeltLayer',
    T_THUMBNAIL: 'Thumbnail', T_HOTSPOT: 'HotSpotControl',
    0x220557DA: 'STBL', 0x3C2A8647: 'Thumbnail JPG',
    T_CWAL: 'CWAL (Обои)', T_CFLR: 'CFLR (Пол)', T_COBJ: 'COBJ (Объект)',
    T_MATD: 'MATD (Материал)', T_OBJD: 'OBJD (Объект)',
    T_MODL: 'MODL', T_MLOD: 'MLOD',
}

# Вид (Species).
SPECIES = {1: 'Human', 2: 'Dog', 3: 'Cat', 4: 'LittleDog', 5: 'Fox', 6: 'Horse'}
SPECIES_RU = {
    'Human': 'Человек', 'Dog': 'Собака', 'Cat': 'Кот',
    'LittleDog': 'Малая собака', 'Fox': 'Лиса', 'Horse': 'Лошадь',
}

# Возраст и пол (AgeGender, битовые флаги).
AGE_FLAGS = (
    (0x0001, 'Baby'), (0x0080, 'Infant'), (0x0002, 'Toddler'),
    (0x0004, 'Child'), (0x0008, 'Teen'), (0x0010, 'YoungAdult'),
    (0x0020, 'Adult'), (0x0040, 'Elder'),
)
AGE_RU = {
    'Baby': 'Младенец', 'Infant': 'Грудничок', 'Toddler': 'Тоддлер',
    'Child': 'Ребёнок', 'Teen': 'Подросток', 'YoungAdult': 'Молодой',
    'Adult': 'Взрослый', 'Elder': 'Пожилой',
}
GENDER_MALE = 0x1000
GENDER_FEMALE = 0x2000

# Оккультизм (SimOccult, битовые флаги).
OCCULT_FLAGS = (
    (1, 'Human'), (2, 'Alien'), (4, 'Vampire'), (8, 'Mermaid'),
    (16, 'Spellcaster'), (32, 'Werewolf'), (64, 'Fairy'),
)
OCCULT_RU = {
    'Human': 'Человек', 'Alien': 'Пришелец', 'Vampire': 'Вампир',
    'Mermaid': 'Русал', 'Spellcaster': 'Колдун',
    'Werewolf': 'Оборотень', 'Fairy': 'Фея',
}

# Подтип части тела (BodySubType).
BODY_SUBTYPE = {
    0: 'None', 1: 'EarsUp', 2: 'EarsDown',
    3: 'TailLong', 4: 'TailRing', 5: 'TailScrew', 6: 'TailStub',
}

# Категория части тела (BodyType) — полная таблица до 0x74.
BODY_TYPE = {
    0: 'All', 1: 'Hat', 2: 'Hair', 3: 'Head', 4: 'Face', 5: 'Body',
    6: 'Top', 7: 'Bottom', 8: 'Shoes', 9: 'Accessories', 10: 'Earrings',
    11: 'Glasses', 12: 'Necklace', 13: 'Gloves', 14: 'BraceletLeft',
    15: 'BraceletRight', 16: 'LipRingLeft', 17: 'LipRingRight',
    18: 'NoseRingLeft', 19: 'NoseRingRight', 20: 'BrowRingLeft',
    21: 'BrowRingRight', 22: 'RingIndexLeft', 23: 'RingIndexRight',
    24: 'RingThirdLeft', 25: 'RingThirdRight', 26: 'RingMidLeft',
    27: 'RingMidRight', 28: 'FacialHair', 29: 'Lipstick', 30: 'Eyeshadow',
    31: 'Eyeliner', 32: 'Blush', 33: 'Facepaint', 34: 'Eyebrows',
    35: 'Eyecolor', 36: 'Socks', 37: 'Mascara', 38: 'ForeheadCrease',
    39: 'Freckles', 40: 'DimpleLeft', 41: 'DimpleRight', 42: 'Tights',
    43: 'MoleLeftLip', 44: 'MoleRightLip', 45: 'TattooArmLowerLeft',
    46: 'TattooArmUpperLeft', 47: 'TattooArmLowerRight',
    48: 'TattooArmUpperRight', 49: 'TattooLegLeft', 50: 'TattooLegRight',
    51: 'TattooTorsoBackLower', 52: 'TattooTorsoBackUpper',
    53: 'TattooTorsoFrontLower', 54: 'TattooTorsoFrontUpper',
    55: 'MoleLeftCheek', 56: 'MoleRightCheek', 57: 'MouthCrease',
    58: 'SkinOverlay', 59: 'Fur', 60: 'Ears', 61: 'Tail', 62: 'NoseColor',
    63: 'SecondaryEyeColor', 64: 'OccultBrow', 65: 'OccultEyeSocket',
    66: 'OccultEyeLid', 67: 'OccultMouth', 68: 'OccultLeftCheek',
    69: 'OccultRightCheek', 70: 'OccultNeckScar', 71: 'SkinDetailScar',
    72: 'SkinDetailAcne', 73: 'Fingernails', 74: 'Toenails',
    75: 'HairColor', 76: 'Unknown1', 77: 'Unknown2', 78: 'BodyHairArm',
    79: 'BodyHairLeg', 80: 'BodyHairTorsoFront', 81: 'BodyHairTorsoBack',
    82: 'BodyScarArmLeft', 83: 'BodyScarArmRight', 84: 'BodyScarTorsoFront',
    85: 'BodyScarTorsoBack', 86: 'BodyScarLegLeft', 87: 'BodyScarLegRight',
    88: 'Unknown3', 89: 'TeenAcne', 90: 'Unknown4', 91: 'BirthmarkFace',
    92: 'BirthmarkTorsoBack', 93: 'BirthmarkTorsoFront', 94: 'BirthmarkArms',
    95: 'MoleFace', 96: 'MoleChestUpper', 97: 'MoleBackUpper',
    98: 'BirthmarkLegs', 99: 'StretchMarksFront', 100: 'StretchMarksBack',
    101: 'Saddle', 102: 'Bridle', 103: 'Reins', 104: 'Blanket',
    105: 'SkinDetailHoofColor', 106: 'HairMane', 107: 'HairTail',
    108: 'HairForelock', 109: 'HairFeathers', 110: 'Horn', 111: 'TailBase',
    112: 'BirthmarkOccult', 113: 'TattooHead', 114: 'Wings',
    115: 'HeadDeco', 116: 'SkinSpecularity',
}

# Русские названия категорий для интерфейса.
BODY_TYPE_RU = {
    'All': 'Любая', 'Hat': 'Шляпа', 'Hair': 'Причёска', 'Head': 'Голова',
    'Face': 'Лицо', 'Body': 'Костюм', 'Top': 'Верх', 'Bottom': 'Низ',
    'Shoes': 'Обувь', 'Accessories': 'Аксессуар', 'Earrings': 'Серьги',
    'Glasses': 'Очки', 'Necklace': 'Ожерелье', 'Gloves': 'Перчатки',
    'BraceletLeft': 'Браслет (лев.)', 'BraceletRight': 'Браслет (прав.)',
    'FacialHair': 'Борода', 'Lipstick': 'Помада', 'Eyeshadow': 'Тени',
    'Eyeliner': 'Подводка', 'Blush': 'Румяна', 'Facepaint': 'Макияж лица',
    'Eyebrows': 'Брови', 'Eyecolor': 'Цвет глаз', 'Socks': 'Носки',
    'Mascara': 'Тушь', 'Freckles': 'Веснушки', 'Tights': 'Колготки',
    'SkinOverlay': 'Оверлей кожи', 'Fur': 'Шерсть', 'Ears': 'Уши',
    'Tail': 'Хвост', 'Fingernails': 'Ногти', 'Toenails': 'Ногти (ноги)',
    'HairColor': 'Цвет волос', 'Wings': 'Крылья', 'Horn': 'Рог',
    'HairMane': 'Грива', 'HairTail': 'Хвост (волосы)', 'Saddle': 'Седло',
    'Bridle': 'Уздечка', 'Reins': 'Поводья', 'Blanket': 'Попона',
    'HeadDeco': 'Украшение головы', 'TattooHead': 'Тату на голове',
    'SkinDetailScar': 'Шрам', 'SkinDetailAcne': 'Акне',
    'TeenAcne': 'Акне (подросток)', 'MouthCrease': 'Складка рта',
    'ForeheadCrease': 'Морщины лба', 'NoseColor': 'Цвет носа',
    'SecondaryEyeColor': 'Второй цвет глаз',
    'SkinSpecularity': 'Блеск кожи',
    'BodyScarArmLeft': 'Шрам на руке (лев.)', 'BodyScarArmRight': 'Шрам на руке (прав.)',
    'BodyScarTorsoFront': 'Шрам на торсе (спереди)', 'BodyScarTorsoBack': 'Шрам на торсе (сзади)',
    'BodyScarLegLeft': 'Шрам на ноге (лев.)', 'BodyScarLegRight': 'Шрам на ноге (прав.)',
    'TattooArmLowerLeft': 'Тату на руке (лев. низ)', 'TattooArmUpperLeft': 'Тату на руке (лев. верх)',
    'TattooArmLowerRight': 'Тату на руке (прав. низ)', 'TattooArmUpperRight': 'Тату на руке (прав. верх)',
    'TattooLegLeft': 'Тату на ноге (лев.)', 'TattooLegRight': 'Тату на ноге (прав.)',
    'TattooTorsoBackLower': 'Тату на спине (низ)', 'TattooTorsoBackUpper': 'Тату на спине (верх)',
    'TattooTorsoFrontLower': 'Тату на торсе (низ)', 'TattooTorsoFrontUpper': 'Тату на торсе (верх)',
}

# Категории без меша — оверлеи, накладываемые на кожу манекена.
FACE_OVERLAYS = frozenset((
    'Lipstick', 'Eyeshadow', 'Eyeliner', 'Blush', 'Facepaint', 'Eyebrows',
    'Eyecolor', 'Mascara', 'ForeheadCrease', 'Freckles', 'DimpleLeft',
    'DimpleRight', 'MoleLeftLip', 'MoleRightLip', 'MoleLeftCheek',
    'MoleRightCheek', 'MouthCrease', 'FacialHair', 'BirthmarkFace',
    'MoleFace', 'TattooHead', 'SecondaryEyeColor', 'OccultBrow',
    'OccultEyeSocket', 'OccultEyeLid', 'OccultMouth', 'OccultLeftCheek',
    'OccultRightCheek', 'SkinDetailScar', 'SkinDetailAcne', 'TeenAcne',
))
BODY_OVERLAYS = frozenset((
    'SkinOverlay', 'Tights', 'Socks', 'TattooArmLowerLeft',
    'TattooArmUpperLeft', 'TattooArmLowerRight', 'TattooArmUpperRight',
    'TattooLegLeft', 'TattooLegRight', 'TattooTorsoBackLower',
    'TattooTorsoBackUpper', 'TattooTorsoFrontLower', 'TattooTorsoFrontUpper',
    'BodyHairArm', 'BodyHairLeg', 'BodyHairTorsoFront', 'BodyHairTorsoBack',
    'BodyScarArmLeft', 'BodyScarArmRight', 'BodyScarTorsoFront',
    'BodyScarTorsoBack', 'BodyScarLegLeft', 'BodyScarLegRight',
    'BirthmarkTorsoBack', 'BirthmarkTorsoFront', 'BirthmarkArms',
    'BirthmarkLegs', 'BirthmarkOccult', 'MoleChestUpper', 'MoleBackUpper',
    'StretchMarksFront', 'StretchMarksBack', 'Fingernails', 'Toenails',
    'SkinSpecularity', 'OccultNeckScar', 'Fur', 'HairColor', 'NoseColor',
))

# Регионы CAS-части (CASPartRegionTS4) для RegionMap.
CAS_REGION = {
    0: 'Base', 1: 'Ankle', 2: 'Calf', 3: 'Knee', 4: 'HandLeft',
    5: 'WristLeft', 6: 'BicepLeft', 7: 'BeltLow', 8: 'BeltHigh',
    9: 'HairHatA', 10: 'HairHatB', 11: 'HairHatC', 12: 'HairHatD',
    13: 'Neck', 14: 'Chest', 15: 'Stomach', 16: 'HandRight',
    17: 'WristRight', 18: 'BicepRight', 19: 'NecklaceShadow',
    20: 'EarsDown', 21: 'EarsUp', 22: 'TailLong', 23: 'TailRing',
    24: 'TailScrew', 25: 'TailStub',
}

# Флаги параметров CAS-части.
PARAM_FLAGS = (
    (0x01, 'DefaultForBodyType'), (0x02, 'DefaultThumbnailPart'),
    (0x04, 'AllowForCASRandom'), (0x08, 'ShowInUI'),
    (0x10, 'ShowInSimInfoPanel'), (0x20, 'ShowInCASDemo'),
    (0x40, 'AllowForLiveRandom'), (0x80, 'RestrictOppositeGender'),
)
PARAM_FLAGS2 = (
    (0x01, 'RestrictOppositeFrame'), (0x02, 'DefaultForBodyTypeMale'),
    (0x04, 'DefaultForBodyTypeFemale'),
)


def decode_flags(value, table):
    """Список имён установленных битов."""
    return [name for bit, name in table if value & bit]


def body_type_name(value):
    return BODY_TYPE.get(value, 'Unknown(%d)' % value)


def body_type_ru(value):
    name = BODY_TYPE.get(value)
    if name is None:
        return 'Неизвестно (%d)' % value
    return BODY_TYPE_RU.get(name, name)


def ages_from_flags(value):
    return [name for bit, name in AGE_FLAGS if value & bit]


def gender_from_flags(value):
    male = bool(value & GENDER_MALE)
    female = bool(value & GENDER_FEMALE)
    if male and female:
        return 'Unisex'
    if male:
        return 'Male'
    if female:
        return 'Female'
    return None


def overlay_target(body_type_name_value):
    """Куда накладывать безмешевый мод: face / body / unknown."""
    if not body_type_name_value:
        return 'unknown'
    val_str = str(body_type_name_value).strip()
    val_lower = val_str.lower()
    if 'tattoo' in val_lower:
        return 'face' if val_lower == 'tattoohead' else 'body'
    if val_str in FACE_OVERLAYS or any(o.lower() == val_lower for o in FACE_OVERLAYS):
        return 'face'
    if val_str in BODY_OVERLAYS or any(o.lower() == val_lower for o in BODY_OVERLAYS):
        return 'body'
    return 'unknown'
