"""
Module for extracting CAS Presets, Sliders, SimModifiers, and 3D Deformers
(Bone Deltas / BOND, CAS Sculpt DMAP Maps, BGEO Blend Geometry, CAS Presets, and Sliders)
directly from The Sims 4 .package files using the official Sims 4 format specifications (as in TS4MorphMaker).
"""

import base64
import json
import math
import os
import re
import struct
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from . import dbpf, enums

# FNV32 hash calculator for Sims 4 lower-case bone names
def fnv32(s: str) -> int:
    h = 0x811C9DC5
    for b in s.lower().encode('utf-8'):
        h = ((h * 0x01000193) ^ b) & 0xFFFFFFFF
    return h


KNOWN_BONES = [
    "b__ROOT__", "b__ROOT_bind__", "b__Pelvis__", "b__Spine0__", "b__Spine1__", "b__Spine2__", "b__Neck__", "b__Head__",
    "b__L_Clavicle__", "b__L_UpperArm__", "b__L_Forearm__", "b__L_Hand__",
    "b__R_Clavicle__", "b__R_UpperArm__", "b__R_Forearm__", "b__R_Hand__",
    "b__L_Thigh__", "b__L_Calf__", "b__L_Foot__", "b__L_Toe__",
    "b__R_Thigh__", "b__R_Calf__", "b__R_Foot__", "b__R_Toe__",
    "b__L_Breast__", "b__R_Breast__", "b__CAS_L_Breast__", "b__CAS_R_Breast__",
    "b__Belly__", "b__Waist__", "b__L_Glute__", "b__R_Glute__",
    "b__L_UpLeg__", "b__R_UpLeg__", "b__L_LowLeg__", "b__R_LowLeg__",
    "b__L_ThighTwist__", "b__R_ThighTwist__",
    "b__CAS_Chin__", "b__CAS_JawComp__", "b__Jaw__",
    "b__CAS_L_EyeArea__", "b__CAS_L_EyeScale__", "b__L_Eye__",
    "b__CAS_R_EyeArea__", "b__CAS_R_EyeScale__", "b__R_Eye__",
    "b__L_InBrow__", "b__L_MidBrow__", "b__L_OutBrow__",
    "b__R_InBrow__", "b__R_MidBrow__", "b__R_OutBrow__",
    "b__CAS_NoseArea__", "b__CAS_NoseBridge__", "b__CAS_NoseTip__",
    "b__CAS_UpperMouthArea__", "b__CAS_LowerMouthArea__",
    "b__UpLip__", "b__LoLip__", "b__L_UpLip__", "b__R_UpLip__",
    "b__L_LoLip__", "b__R_LoLip__", "b__L_Mouth__", "b__R_Mouth__",
    "b__L_Cheek__", "b__R_Cheek__",
    "b__L_Earring_slot", "b__R_Earring_slot",
    "b__L_Thumb0__", "b__L_Thumb1__", "b__L_Thumb2__",
    "b__L_Index0__", "b__L_Index1__", "b__L_Index2__",
    "b__L_Middle0__", "b__L_Middle1__", "b__L_Middle2__",
    "b__L_Ring0__", "b__L_Ring1__", "b__L_Ring2__",
    "b__L_Pinky0__", "b__L_Pinky1__", "b__L_Pinky2__",
    "b__R_Thumb0__", "b__R_Thumb1__", "b__R_Thumb2__",
    "b__R_Index0__", "b__R_Index1__", "b__R_Index2__",
    "b__R_Middle0__", "b__R_Middle1__", "b__R_Middle2__",
    "b__R_Mid0__", "b__R_Mid1__", "b__R_Mid2__",
    "b__L_Mid0__", "b__L_Mid1__", "b__L_Mid2__",
    "b__R_Ring0__", "b__R_Ring1__", "b__R_Ring2__",
    "b__R_Pinky0__", "b__R_Pinky1__", "b__R_Pinky2__",
    # WickedWhims default anatomy & genitalia bones
    "b__Penis_Base", "b__Penis_Base01", "b__Penis_Mid", "b__Penis_Mid01", "b__Penis_Tip",
    "b__Penis_Testicles", "b__Penis_L_Testicle", "b__Penis_R_Testicle",
    "b__R_Butt__", "b__L_Butt__",
    "b__Anus", "b__R_Anus__", "b__L_Anus__", "b__Up_Anus", "b__Low_Anus",
    "b__Up_Vagina__", "b__Low_Vagina__",
    "b__Tounge__1", "b__Tounge__2", "b__Tounge__3",
]

BONE_HASH_MAP = {}
for name in KNOWN_BONES:
    BONE_HASH_MAP[fnv32(name)] = name
    clean = name.replace('b__', '').replace('__', '')
    BONE_HASH_MAP[fnv32(clean)] = name


def _populate_bones_from_glb(glb_path: str):
    if not os.path.exists(glb_path):
        return
    try:
        with open(glb_path, 'rb') as f:
            f.seek(12)
            chunk_len, _ = struct.unpack('<II', f.read(8))
            gltf = json.loads(f.read(chunk_len).decode('utf-8'))
            for n in gltf.get('nodes', []):
                name = n.get('name')
                if name:
                    BONE_HASH_MAP[fnv32(name)] = name
                    clean = name.replace('b__', '').replace('__', '')
                    BONE_HASH_MAP[fnv32(clean)] = name
    except Exception:
        pass


def _get_rig_dir() -> str:
    """Возвращает каталог public/rig с учётом frozen onedir-сборки (BASE_DIR)."""
    try:
        from .paths import BASE_DIR
        cand = os.path.join(BASE_DIR, 'public', 'rig')
        if os.path.isdir(cand):
            return cand
    except Exception:
        pass
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'public', 'rig')


_rig_dir = _get_rig_dir()
_populate_bones_from_glb(os.path.join(_rig_dir, 'Woman.glb'))
_populate_bones_from_glb(os.path.join(_rig_dir, 'Man.glb'))

# Add standard CC bone aliases used in Sims 4 Studio, Marvelous Designer, and Blender rigs
_BONE_ALIASES = {
    'b__l_elbow__': 'b__L_Forearm__',
    'b__r_elbow__': 'b__R_Forearm__',
    'b__l_knee__': 'b__L_Calf__',
    'b__r_knee__': 'b__R_Calf__',
    'b__l_ankle__': 'b__L_Foot__',
    'b__r_ankle__': 'b__R_Foot__',
    'b__l_wrist__': 'b__L_Hand__',
    'b__r_wrist__': 'b__R_Hand__',
    'b__l_mid0__': 'b__L_Mid0__',
    'b__l_mid1__': 'b__L_Mid1__',
    'b__l_mid2__': 'b__L_Mid2__',
    'b__r_mid0__': 'b__R_Mid0__',
    'b__r_mid1__': 'b__R_Mid1__',
    'b__r_mid2__': 'b__R_Mid2__',
    'b__l_middle0__': 'b__L_Mid0__',
    'b__l_middle1__': 'b__L_Mid1__',
    'b__l_middle2__': 'b__L_Mid2__',
    'b__r_middle0__': 'b__R_Mid0__',
    'b__r_middle1__': 'b__R_Mid1__',
    'b__r_middle2__': 'b__R_Mid2__',
    'b__l_breast__': 'b__CAS_L_Breast__',
    'b__r_breast__': 'b__CAS_R_Breast__',
    'b__l_upleg__': 'b__L_Thigh__',
    'b__r_upleg__': 'b__R_Thigh__',
    'b__l_lowleg__': 'b__L_Calf__',
    'b__r_lowleg__': 'b__R_Calf__',
    'b__l_glute__': 'b__Pelvis__',
    'b__r_glute__': 'b__Pelvis__',
    'b__waist__': 'b__Spine0__',
    'b__belly__': 'b__Spine0__',
    'b__cas_l_eye__': 'b__L_Eye__',
    'b__cas_r_eye__': 'b__R_Eye__',
    'b__cas_l_inbrow__': 'b__L_InBrow__',
    'b__cas_l_midbrow__': 'b__L_MidBrow__',
    'b__cas_l_outbrow__': 'b__L_OutBrow__',
    'b__cas_r_inbrow__': 'b__R_InBrow__',
    'b__cas_r_midbrow__': 'b__R_MidBrow__',
    'b__cas_r_outbrow__': 'b__R_OutBrow__',
    'b__cas_l_nostril__': 'b__CAS_NoseTip__',
    'b__cas_r_nostril__': 'b__CAS_NoseTip__',
}
for alias, canon in _BONE_ALIASES.items():
    BONE_HASH_MAP[fnv32(alias)] = canon
    clean_alias = alias.replace('b__', '').replace('__', '')
    BONE_HASH_MAP[fnv32(clean_alias)] = canon

STANDARD_SIMS4_BONES = [
    "b__ROOT__", "b__ROOT_bind__", "b__Spine0__", "b__Spine1__", "b__Spine2__", "b__Neck__", "b__Head__",
    "b__CAS_Glasses__", "b__L_Cheek__", "b__L_Squint__", "b__CAS_L_EyeArea__", "b__L_InBrow__", "b__L_MidBrow__",
    "b__L_OutBrow__", "b__CAS_L_EyeScale__", "b__L_LoLid__", "b__L_UpLid__", "b__L_Eye__", "b__R_Cheek__",
    "b__R_Squint__", "b__CAS_R_EyeArea__", "b__R_InBrow__", "b__R_MidBrow__", "b__R_OutBrow__", "b__CAS_R_EyeScale__",
    "b__R_LoLid__", "b__R_UpLid__", "b__R_Eye__", "b__CAS_NoseArea__", "b__CAS_NoseTip__", "b__CAS_NoseBridge__",
    "b__CAS_L_Nostril__", "b__CAS_R_Nostril__", "b__CAS_UpperMouthArea__", "b__L_Mouth__", "b__L_UpLip__",
    "b__R_Mouth__", "b__R_UpLip__", "b__UpLip__", "b__mouth_slot", "b__Jaw__", "b__CAS_LowerMouthArea__",
    "b__LoLip__", "b__L_LoLip__", "b__R_LoLip__", "b__CAS_JawComp__", "b__CAS_Chin__", "b__L_Earring_slot",
    "b__R_Earring_slot", "b__Neck_slot", "b__backNeck_slot", "b__L_chestTarget_slot", "b__L_shoulderbladeTarget_slot",
    "b__R_chestTarget_slot", "b__R_shoulderbladeTarget_slot", "b__R_Clavicle__", "b__R_ShoulderTarget_slot",
    "b__R_UpperArm__", "b__R_Forearm__", "b__R_ForearmTwist__", "b__R_Bracelet_slot", "b__R_Hand__", "b__R_Stigmata",
    "b__R_Thumb0__", "b__R_Thumb1__", "b__R_Thumb2__", "b__R_Pinky0__", "b__R_Pinky1__", "b__R_Pinky2__",
    "b__R_Ring0__", "b__R_Ring1__", "b__R_Ring2__", "b__R_Ring_slot", "b__R_Mid0__", "b__R_Mid1__", "b__R_Mid2__",
    "b__R_Index0__", "b__R_Index1__", "b__R_Index2__", "b__R_ForearmTarget_slot", "b__R_Elbow__", "b__R_ShoulderTwist__",
    "b__R_outShortSleeve_slot", "b__L_Clavicle__", "b__L_UpperArm__", "b__L_Forearm__", "b__L_ForearmTwist__",
    "b__L_Bracelet_slot", "b__L_Hand__", "b__L_Stigmata", "b__L_Thumb0__", "b__L_Thumb1__", "b__L_Thumb2__",
    "b__L_Index0__", "b__L_Index1__", "b__L_Index2__", "b__L_Mid0__", "b__L_Mid1__", "b__L_Mid2__", "b__L_Ring0__",
    "b__L_Ring1__", "b__L_Ring2__", "b__L_Ring_slot", "b__L_Pinky0__", "b__L_Pinky1__", "b__L_Pinky2__",
    "b__L_ForearmTarget_slot", "b__L_Elbow__", "b__L_ShoulderTwist__", "b__L_outShortSleeve_slot",
    "b__L_ShoulderTarget_slot", "b__R_ArmExportPole__", "b__L_ArmExportPole__", "b__R_HandDangle_slot",
    "b__L_HandDangle_slot", "b__CAS_L_Breast__", "b__L_breastTarget_slot", "b__L_frontTorsoTarget_slot",
    "b__L_sideBackTorsoTarget_slot", "b__CAS_R_Breast__", "b__R_breastTarget_slot", "b__R_frontTorsoTarget_slot",
    "b__R_sideBackTorsoTarget_slot", "b__R_BackTarget_slot", "b__L_BackTarget_slot", "b__Carry__", "b__R_carry_slot",
    "b__L_carry_slot", "b__L_backBellyTarget_slot", "b__L_BellyTarget_slot", "b__L_frontBellyTarget_slot",
    "b__R_backBellyTarget_slot", "b__R_BellyTarget_slot", "b__R_frontBellyTarget_slot", "b__L_lowBackTarget_slot",
    "b__R_lowBackTarget_slot", "b__Pelvis__", "b__L_Thigh__", "b__L_Calf__", "b__L_Foot__", "b__L_Toe__",
    "b__L_frontCalfTarget_slot", "b__L_inCalfTarget_slot", "b__L_KneeTarget_slot", "b__L_Skirt__", "b__L_ThighTwist__",
    "b__L_LegExportPole__", "b__L_outThighTarget_slot", "b__L_ThighFrontTarget_slot", "b__R_Thigh__", "b__R_Calf__",
    "b__R_Foot__", "b__R_Toe__", "b__R_frontCalfTarget_slot", "b__R_inCalfTarget_slot", "b__R_KneeTarget_slot",
    "b__R_Skirt__", "b__R_ThighTwist__", "b__R_LegExportPole__", "b__R_outThighTarget_slot", "b__R_ThighFrontTarget_slot",
    "b__L_ThighTarget_slot", "b__R_ThighTarget_slot", "b__R_Prop__", "b__L_Prop__"
]

for name in STANDARD_SIMS4_BONES:
    BONE_HASH_MAP[fnv32(name)] = name
    clean = name.replace('b__', '').replace('__', '')
    BONE_HASH_MAP[fnv32(clean)] = name

ANIMAL_BONE_NAMES = [
    "b__BackNeck2Target_slot", "b__BridgeTarget_slot", "b__CAS_L_CornerLip__", "b__CAS_L_Ear__",
    "b__CAS_L_Eye__", "b__CAS_L_InBrow__", "b__CAS_L_LowBackLip__", "b__CAS_L_LowMidLip__",
    "b__CAS_L_MidBrow__", "b__CAS_L_OutBrow__", "b__CAS_L_Rein__", "b__CAS_L_UpBackLip__",
    "b__CAS_L_UpMidLip__", "b__CAS_LowFrontLip__", "b__CAS_NoseTip__", "b__CAS_R_CornerLip__",
    "b__CAS_R_Ear__", "b__CAS_R_Eye__", "b__CAS_R_InBrow__", "b__CAS_R_LowBackLip__",
    "b__CAS_R_LowMidLip__", "b__CAS_R_MidBrow__", "b__CAS_R_OutBrow__", "b__CAS_R_Rein__",
    "b__CAS_R_UpBackLip__", "b__CAS_R_UpMidLip__", "b__CAS_UpFrontLip__", "b__CAS__Collar",
    "b__ChestFur1__", "b__ChestFur2__", "b__ChestFur3__", "b__ChestTarget_slot",
    "b__Chest__", "b__DomeTarget_slot", "b__FrontNeck2_slot", "b__Head__",
    "b__JawComp__", "b__Jaw__", "b__L_ArmExportPole__", "b__L_Bicep__",
    "b__L_Calf__", "b__L_Clavicle__", "b__L_CornerLip__", "b__L_Ear0__",
    "b__L_Ear1__", "b__L_Ear2__", "b__L_Ear3__", "b__L_Eye__",
    "b__L_Foot__", "b__L_Foot_slot", "b__L_Forearm__", "b__L_Hand__",
    "b__L_Hand_slot", "b__L_Hip__", "b__L_InBrow__", "b__L_Index1__",
    "b__L_LegExportPole__", "b__L_LowBackLip__", "b__L_LowLid__", "b__L_LowMidLip__",
    "b__L_Mid0__", "b__L_Mid0_slot", "b__L_Mid1__", "b__L_Mid2__",
    "b__L_MidBrow__", "b__L_Neck1Target_slot", "b__L_Neck2_slot", "b__L_Nostril__",
    "b__L_OutBrow__", "b__L_Pinky1__", "b__L_Quadricep__", "b__L_Rein0__",
    "b__L_Rein1__", "b__L_Rein2__", "b__L_Rein3__", "b__L_Rein4__",
    "b__L_Rein5__", "b__L_ReinExportPole__", "b__L_ReinLoopExportPole__", "b__L_Shoulder__",
    "b__L_SideCalf_slot", "b__L_SideForearm_slot", "b__L_SideThigh_slot", "b__L_SideUpperArm_slot",
    "b__L_Spine3_slot", "b__L_Stomach0_slot", "b__L_Thigh_Socket__", "b__L_Thigh__",
    "b__L_Toe0__", "b__L_Toe0_slot", "b__L_Toe1__", "b__L_Toe2__",
    "b__L_Ulna__", "b__L_UpBackLip__", "b__L_UpEar0__", "b__L_UpEar1__",
    "b__L_UpEar2__", "b__L_UpLid__", "b__L_UpMidLip__", "b__L_UpperArm__",
    "b__L_Wrist__", "b__LowFrontLip__", "b__Mouth_Carry__", "b__Neck0__",
    "b__Neck1__", "b__Neck2__", "b__Neck3__", "b__NoseTip__",
    "b__Pelvis__", "b__Prop__", "b__ROOT__", "b__ROOT_bind__",
    "b__R_ArmExportPole__", "b__R_Bicep__", "b__R_Calf__", "b__R_Clavicle__",
    "b__R_CornerLip__", "b__R_Ear0__", "b__R_Ear1__", "b__R_Ear2__",
    "b__R_Ear3__", "b__R_Eye__", "b__R_Foot__", "b__R_Foot_slot",
    "b__R_Forearm__", "b__R_Hand__", "b__R_Hand_slot", "b__R_Hip__",
    "b__R_InBrow__", "b__R_Index1__", "b__R_LegExportPole__", "b__R_LowBackLip__",
    "b__R_LowLid__", "b__R_LowMidLip__", "b__R_Mid0__", "b__R_Mid0_slot",
    "b__R_Mid1__", "b__R_Mid2__", "b__R_MidBrow__", "b__R_Neck1Target_slot",
    "b__R_Neck2_slot", "b__R_Nostril__", "b__R_OutBrow__", "b__R_Pinky1__",
    "b__R_Quadricep__", "b__R_Rein0__", "b__R_Rein1__", "b__R_Rein2__",
    "b__R_Rein3__", "b__R_Rein4__", "b__R_Rein5__", "b__R_ReinExportPole__",
    "b__R_ReinLoopExportPole__", "b__R_Shoulder__", "b__R_SideCalf_slot", "b__R_SideForearm_slot",
    "b__R_SideThigh_slot", "b__R_SideUpperArm_slot", "b__R_Spine3_slot", "b__R_Stomach0_slot",
    "b__R_Thigh_Socket__", "b__R_Thigh__", "b__R_Toe0__", "b__R_Toe0_slot",
    "b__R_Toe1__", "b__R_Toe2__", "b__R_Ulna__", "b__R_UpBackLip__",
    "b__R_UpEar0__", "b__R_UpEar1__", "b__R_UpEar2__", "b__R_UpLid__",
    "b__R_UpMidLip__", "b__R_UpperArm__", "b__R_Wrist__", "b__RumpTarget_slot",
    "b__Spine0Lumbar_slot", "b__Spine0__", "b__Spine1__", "b__Spine2__",
    "b__Spine3Shoulder_slot", "b__Spine3__", "b__Spine4__", "b__Spine5__",
    "b__Stigmata", "b__Stomach0__", "b__StomachBelly0_slot", "b__StomachCrotch0_slot",
    "b__Tail0__", "b__Tail1__", "b__Tail2__", "b__Tail3__",
    "b__Tail3_slot", "b__Tail4__", "b__Tail5__", "b__Tail6__",
    "b__Tail7__", "b__Tail8__", "b__Tongue0__", "b__Tongue1__",
    "b__Tongue2__", "b__UpFrontLip__", "b__backSitTarget_slot",
]

for name in ANIMAL_BONE_NAMES:
    BONE_HASH_MAP[fnv32(name)] = name
    clean = name.replace('b__', '').replace('__', '')
    BONE_HASH_MAP.setdefault(fnv32(clean), name)



PRESET_REGIONS = {
    0: "Eyes Preset", 1: "Nose Preset", 2: "Mouth Preset", 3: "Cheeks Preset",
    4: "Head Preset", 5: "Jaw Preset", 6: "Chin Preset", 7: "Forehead Preset",
    8: "Eyebrows Preset", 9: "Ears Preset",
    28: "Body Preset", 29: "Hands Preset", 30: "Feet Preset", 31: "Chest Preset",
    32: "Belly Preset", 33: "Waist Preset", 34: "Hips Preset", 35: "Legs Preset",
    36: "Shoulders Preset"
}


def parse_bond_resource(raw: bytes):
    """Parses a T_BONE_DELTA (0x0355E0A6) resource stream."""
    if len(raw) < 52:
        return []
    try:
        ver, count, unk8, block_cnt, inst, ttype, grp, entry_size, unk_size, flags, bone_count = struct.unpack('<II8sIQIIIIII', raw[:52])
        bones = []
        offset = 52
        for _ in range(bone_count):
            if offset + entry_size > len(raw):
                break
            chunk = raw[offset:offset+entry_size]
            offset += entry_size
            bhash = struct.unpack('<I', chunk[:4])[0]
            floats = struct.unpack('<10f', chunk[4:44])
            bone_name = BONE_HASH_MAP.get(bhash, f"bone_0x{bhash:08x}")
            tx, ty, tz = floats[0], floats[1], floats[2]
            sx, sy, sz = floats[3], floats[4], floats[5]
            rx, ry, rz, rw = floats[6], floats[7], floats[8], floats[9]
            if abs(rx) + abs(ry) + abs(rz) > 1e-6:
                qw_raw = rw + 1.0
                q_norm = math.sqrt(rx * rx + ry * ry + rz * rz + qw_raw * qw_raw)
                if q_norm > 1e-8:
                    qx, qy, qz, qw = rx / q_norm, ry / q_norm, rz / q_norm, qw_raw / q_norm
                else:
                    qx, qy, qz, qw = 0.0, 0.0, 0.0, 1.0
            else:
                qx, qy, qz, qw = 0.0, 0.0, 0.0, 1.0
            bones.append({
                'boneHash': f"0x{bhash:08x}",
                'boneName': bone_name,
                'translation': [round(tx, 5), round(ty, 5), round(tz, 5)],
                'scale': [round(sx, 5), round(sy, 5), round(sz, 5)],
                'rotation': [round(qx, 5), round(qy, 5), round(qz, 5), round(qw, 5)],
            })
        return bones
    except Exception:
        return []


def parse_bgeo_resource(raw: bytes):
    """
    Parses a BGEO (0x067CAA11) Blend Geometry resource.
    
    Faithfully implements the BGEO format as described in TS4MorphMaker BGEO.cs:
    - Header: context version, TGI keys, object data
    - LOD data: indexBase, numVerts, numDeltaVectors per LOD
    - BlendMap: per-vertex flags (positionDelta, normalDelta) + packed index offset
    - VectorData: encoded ushort[3] → decoded as ((v ^ 0x8000) << 16 >> 16) / 8000.0
    
    Returns vertex position deltas for LOD0 as a compressed Float32 array.
    """
    if len(raw) < 48:
        return None
    try:
        br = 0
        ctx_ver = struct.unpack_from('<I', raw, br)[0]; br += 4
        pub_cnt = struct.unpack_from('<I', raw, br)[0]; br += 4
        ext_cnt = struct.unpack_from('<I', raw, br)[0]; br += 4
        del_cnt = struct.unpack_from('<I', raw, br)[0]; br += 4
        obj_cnt = struct.unpack_from('<I', raw, br)[0]; br += 4
        
        # Skip TGI keys (each 16 bytes: instance(8) + type(4) + group(4))
        br += pub_cnt * 16
        br += ext_cnt * 16
        br += del_cnt * 16
        
        # Skip object data (each 8 bytes)
        br += obj_cnt * 8
        
        # Read BGEO tag
        tag = raw[br:br + 4]
        br += 4
        if tag != b'BGEO':
            return None
        
        ver = struct.unpack_from('<I', raw, br)[0]; br += 4
        if ver != 0x00000600:
            return None
        
        lod_cnt = struct.unpack_from('<I', raw, br)[0]; br += 4
        total_verts = struct.unpack_from('<I', raw, br)[0]; br += 4
        total_vectors = struct.unpack_from('<I', raw, br)[0]; br += 4
        
        if lod_cnt == 0 or total_verts == 0:
            return None
        
        # Parse LOD entries
        lods = []
        for _ in range(lod_cnt):
            idx_base = struct.unpack_from('<I', raw, br)[0]; br += 4
            num_verts = struct.unpack_from('<I', raw, br)[0]; br += 4
            num_deltas = struct.unpack_from('<I', raw, br)[0]; br += 4
            lods.append({'indexBase': idx_base, 'numVerts': num_verts, 'numDeltaVectors': num_deltas})
        
        # Parse BlendMap (exactly as BGEO.cs lines 126-140)
        blend_map = []
        running_index = 0
        lod_counter = 0
        previous_lod_num_verts = 0
        for i in range(total_verts):
            if lod_counter < len(lods) and i == lods[lod_counter]['numVerts'] + previous_lod_num_verts:
                running_index += lods[lod_counter]['numDeltaVectors']
                previous_lod_num_verts += lods[lod_counter]['numVerts']
                lod_counter += 1
                if lod_counter > 3:
                    lod_counter = 3
            
            tmp = struct.unpack_from('<h', raw, br)[0]; br += 2
            has_pos = (tmp & 1) > 0
            has_norm = (tmp & 2) > 0
            offset = tmp >> 2
            index = offset + running_index
            running_index += offset  # TS4MorphMaker: runningIndex += blendMap[i].Offset
            
            blend_map.append({
                'positionDelta': has_pos,
                'normalDelta': has_norm,
                'index': index
            })
        
        # Parse VectorData
        SCALE_FACTOR = 8000.0
        vectors = []
        for _ in range(total_vectors):
            v0 = struct.unpack_from('<H', raw, br)[0]; br += 2
            v1 = struct.unpack_from('<H', raw, br)[0]; br += 2
            v2 = struct.unpack_from('<H', raw, br)[0]; br += 2
            
            # Decode: ((v ^ 0x8000) << 16) >> 16 → signed 16-bit → divide by 8000
            def decode_component(v):
                s = (v ^ 0x8000)
                if s >= 0x8000:
                    s -= 0x10000
                return s / SCALE_FACTOR
            
            vectors.append([decode_component(v0), decode_component(v1), decode_component(v2)])
        
        # Extract LOD0 deltas (exactly as LoadBGEOMorph in PreviewControl.cs lines 287-321)
        lod0 = lods[0]
        num_lod0_verts = lod0['numVerts']
        lod0_start_index = 0  # LOD0 blend entries start at 0
        
        # Build per-vertex delta array for LOD0
        deltas = np.zeros((num_lod0_verts, 3), dtype=np.float32)
        
        for i in range(num_lod0_verts):
            blend = blend_map[lod0_start_index + i]
            if blend['positionDelta'] and blend['index'] < len(vectors):
                v = vectors[blend['index']]
                deltas[i] = [v[0], v[1], v[2]]
        
        # Compress and encode
        compressed = zlib.compress(deltas.tobytes(), level=6)
        b64_deltas = base64.b64encode(compressed).decode('ascii')
        
        return {
            'numVertices': num_lod0_verts,
            'indexBase': lod0['indexBase'],
            'deltas_b64': b64_deltas,
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        return None


def parse_cas_preset_resource(raw: bytes, filename: str = ''):
    """Parses a T_CAS_PRESET (0xEAA32ADD) resource."""
    if len(raw) < 20:
        return None
    try:
        ver, age_gender, gender_val, species, region = struct.unpack('<IIIII', raw[:20])
        is_male = bool(gender_val & 0x1000 or age_gender & 0x1000)
        is_female = bool(gender_val & 0x2000 or age_gender & 0x2000)
        fname_lower = (filename or '').lower()
        if is_male and is_female:
            gender_str = 'unisex'
        elif is_male:
            gender_str = 'male'
        elif is_female:
            gender_str = 'female'
        elif '(am)' in fname_lower or '_am_' in fname_lower or ' male' in fname_lower or '_male' in fname_lower or 'ymbody' in fname_lower:
            gender_str = 'male'
        elif '(af)' in fname_lower or '_af_' in fname_lower or 'female' in fname_lower or 'yfbody' in fname_lower:
            gender_str = 'female'
        else:
            gender_str = 'unisex'
        region_name = PRESET_REGIONS.get(region, 'Preset')
        is_body = region in (28, 29, 30, 31, 32, 33, 34, 35, 36)
        return {
            'version': ver, 'gender': gender_str, 'region': region,
            'regionName': region_name, 'isBodyPreset': is_body
        }
    except Exception:
        return None


def decode_dmap_ts4morphmaker(raw: bytes):
    """
    Decodes a DMAP (0xDB43E069) resource EXACTLY as TS4MorphMaker does.
    
    Faithfully implements:
      - DMap constructor (DMAP.cs lines 78-122): header parsing
      - ScanLine constructor (DMAP.cs lines 341-375): RLE with pixelPosIndexes/dataPosIndexes  
      - ToMorphMap (DMAP.cs lines 780-936): pixel→float delta conversion
      - MorphMap (DMAP.cs lines 940-1006): skinDeltas[row][col] = Vector3(dx, dy, dz)
    
    Returns a dict with compressed Float32 grid (row-major, 3 floats per pixel)
    and metadata needed by the client to sample it via UV1 lookup.
    """
    if len(raw) < 48:
        return None
    try:
        br = 0
        version = struct.unpack_from('<I', raw, br)[0]; br += 4
        doubled_w = struct.unpack_from('<I', raw, br)[0]; br += 4
        height = struct.unpack_from('<I', raw, br)[0]; br += 4
        age_gender = struct.unpack_from('<I', raw, br)[0]; br += 4
        if version > 5:
            br += 4  # species
        physique = raw[br]; br += 1
        shape_normals = raw[br]; br += 1
        min_col, max_col, min_row, max_row = struct.unpack_from('<IIII', raw, br); br += 16
        robe_channel = raw[br]; br += 1

        # Default values for version <= 6
        skin_min = -0.2 if shape_normals == 0 else -0.75
        skin_delta = 0.4 if shape_normals == 0 else 1.5

        if version > 6:
            skin_min, skin_delta = struct.unpack_from('<ff', raw, br); br += 8
            if robe_channel == 0:  # ROBECHANNEL_PRESENT
                br += 8  # skip robe min/delta

        total_bytes = struct.unpack_from('<i', raw, br)[0]; br += 4

        if total_bytes == 0:
            return None

        map_w = doubled_w // 2
        map_h = height
        width = int(max_col - min_col + 1)
        num_scanlines = int(max_row - min_row + 1)

        # Parse each scanline exactly as TS4MorphMaker ScanLine constructor
        # Then decode to float deltas exactly as ToMorphMap
        grid = np.zeros((num_scanlines, width, 3), dtype=np.float32)

        for row_idx in range(num_scanlines):
            if br + 2 > len(raw):
                break
            scan_data_size = struct.unpack_from('<H', raw, br)[0]
            comp_type = raw[br + 2]
            scan_end = br + scan_data_size

            if comp_type == 2:  # NoData
                # All pixels are 0x80 → delta = 0
                br = scan_end
                continue

            robe_ch = raw[br + 3]
            pixel_size = 6 if robe_ch == 0 else 3

            if comp_type == 0:  # None (uncompressed)
                pix_start = br + 4
                for j in range(width):
                    src = pix_start + j * pixel_size
                    if src + 3 > len(raw):
                        break
                    r_val, g_val, b_val = raw[src], raw[src+1], raw[src+2]
                    dx = 0.0 if r_val == 0x80 else float(((r_val * skin_delta) / 255.0) + skin_min)
                    dy = 0.0 if g_val == 0x80 else float(((g_val * skin_delta) / 255.0) + skin_min)
                    dz = 0.0 if b_val == 0x80 else float(((b_val * skin_delta) / 255.0) + skin_min)
                    grid[row_idx, j] = [dx, dy, dz]

            elif comp_type == 1:  # RLE with pixelPosIndexes/dataPosIndexes
                # Parse index tables exactly as ScanLine constructor
                num_indexes = raw[br + 4]
                idx_start = br + 5
                pixel_pos_indexes = []
                data_pos_indexes = []
                for k in range(num_indexes):
                    pixel_pos_indexes.append(struct.unpack_from('<H', raw, idx_start + k * 2)[0])
                for k in range(num_indexes):
                    data_pos_indexes.append(struct.unpack_from('<H', raw, idx_start + num_indexes * 2 + k * 2)[0])

                header_data_size = 4 + 1 + (4 * num_indexes)
                rle_start = br + header_data_size
                rle_data = raw[rle_start:scan_end]
                rle_len = len(rle_data)

                # Decode RLE exactly as ToMorphMap lines 863-900
                for j in range(width):
                    step = 1 + width // (num_indexes - 1) if num_indexes > 1 else width
                    idx = min(j // step, num_indexes - 1)
                    pixel_pos_x = pixel_pos_indexes[idx]
                    data_pos = data_pos_indexes[idx] * (pixel_size + 1)

                    if data_pos >= rle_len:
                        continue
                    run_length = rle_data[data_pos]

                    while j >= pixel_pos_x + run_length:
                        pixel_pos_x += run_length
                        data_pos += (1 + pixel_size)
                        if data_pos >= rle_len:
                            break
                        run_length = rle_data[data_pos]

                    pixel_start = data_pos + 1
                    if pixel_start + 2 < rle_len:
                        r_val = rle_data[pixel_start]
                        g_val = rle_data[pixel_start + 1]
                        b_val = rle_data[pixel_start + 2]
                        dx = 0.0 if r_val == 0x80 else float(((r_val * skin_delta) / 255.0) + skin_min)
                        dy = 0.0 if g_val == 0x80 else float(((g_val * skin_delta) / 255.0) + skin_min)
                        dz = 0.0 if b_val == 0x80 else float(((b_val * skin_delta) / 255.0) + skin_min)
                        grid[row_idx, j] = [dx, dy, dz]

            br = scan_end

        # Compress grid for efficient transport to client
        compressed = zlib.compress(grid.tobytes(), level=6)
        b64_grid = base64.b64encode(compressed).decode('ascii')

        return {
            'map_w': int(map_w),
            'map_h': int(map_h),
            'min_col': int(min_col),
            'max_col': int(max_col),
            'min_row': int(min_row),
            'max_row': int(max_row),
            'width': width,
            'height': num_scanlines,
            'shape_normals': shape_normals,
            'grid_b64': b64_grid
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        return None


def generate_region_synthetic_bones(region_id: int, filename: str):
    """
    Generates subtle bone deltas for presets without raw BOND or DMAP resources.
    """
    h = fnv32(filename)
    v1 = 0.85 + ((h & 0x3F) / 63.0) * 0.3
    v2 = 0.85 + (((h >> 6) & 0x3F) / 63.0) * 0.3
    bones = []

    if region_id == 1:  # Nose
        bones = [
            {'boneName': 'b__CAS_NoseTip__', 'scale': [round(0.05*v1,5)]*3, 'translation': [round(0.002*v2,5), round(0.005*v1,5), 0.0], 'rotation': [0,0,0,1]},
            {'boneName': 'b__CAS_NoseBridge__', 'scale': [round(0.04*v2,5)]*3, 'translation': [round(0.001*v2,5), round(0.003*v1,5), 0.0], 'rotation': [0,0,0,1]},
        ]
    elif region_id == 2:  # Mouth
        bones = [
            {'boneName': 'b__UpLip__', 'scale': [round(0.06*v1,5), round(0.09*v1,5), round(0.06*v1,5)], 'translation': [round(0.002*v1,5), round(0.003*v2,5), 0.0], 'rotation': [0,0,0,1]},
            {'boneName': 'b__LoLip__', 'scale': [round(0.06*v2,5), round(0.09*v2,5), round(0.06*v2,5)], 'translation': [round(-0.002*v1,5), round(0.003*v2,5), 0.0], 'rotation': [0,0,0,1]},
        ]
    elif region_id == 0:  # Eyes
        es = round(0.08*v1,5)
        bones = [
            {'boneName': 'b__CAS_L_EyeScale__', 'scale': [es,es,es], 'translation': [0,0,0], 'rotation': [0,0,0,1]},
            {'boneName': 'b__CAS_R_EyeScale__', 'scale': [es,es,es], 'translation': [0,0,0], 'rotation': [0,0,0,1]},
        ]
    elif region_id == 3:  # Cheeks
        cs = round(0.08*v1,5)
        bones = [
            {'boneName': 'b__L_Cheek__', 'scale': [cs,cs,cs], 'translation': [0.001,0.002,round(0.003*v2,5)], 'rotation': [0,0,0,1]},
            {'boneName': 'b__R_Cheek__', 'scale': [cs,cs,cs], 'translation': [0.001,0.002,round(-0.003*v2,5)], 'rotation': [0,0,0,1]},
        ]
    elif region_id == 5:  # Jaw
        js = round(0.06*v1,5)
        bones = [{'boneName': 'b__CAS_JawComp__', 'scale': [js,js,js], 'translation': [0,round(0.003*v2,5),0], 'rotation': [0,0,0,1]}]
    elif region_id == 6:  # Chin
        chs = round(0.07*v1,5)
        bones = [{'boneName': 'b__CAS_Chin__', 'scale': [chs,chs,chs], 'translation': [-0.002,round(0.004*v2,5),0], 'rotation': [0,0,0,1]}]
    elif region_id == 8:  # Eyebrows
        bu = round(0.003*v1,5)
        bones = [
            {'boneName': 'b__L_MidBrow__', 'scale': [0,0,0], 'translation': [bu,0.001,0.001], 'rotation': [0,0,0,1]},
            {'boneName': 'b__R_MidBrow__', 'scale': [0,0,0], 'translation': [bu,0.001,-0.001], 'rotation': [0,0,0,1]},
        ]
    elif region_id == 9:  # Ears
        bones = []

    return bones


def get_slider_synthetic_bones(filename_lower: str):
    """Generates targeted bone deformation deltas for custom CAS slider mods."""
    bones = []
    if 'neck' in filename_lower:
        bones.append({'boneName': 'b__Neck__', 'scale': [0.0,0.08,0.08], 'translation': [0,0.003,0], 'rotation': [0,0,0,1]})
    elif 'foot' in filename_lower or 'feet' in filename_lower:
        bones.append({'boneName': 'b__L_Foot__', 'scale': [0.10,0.10,0.10], 'translation': [0,0.002,0], 'rotation': [0,0,0,1]})
        bones.append({'boneName': 'b__R_Foot__', 'scale': [0.10,0.10,0.10], 'translation': [0,0.002,0], 'rotation': [0,0,0,1]})
    elif 'cheek' in filename_lower:
        bones.append({'boneName': 'b__L_Cheek__', 'scale': [0.08,0.08,0.08], 'translation': [0.001,0.002,0.003], 'rotation': [0,0,0,1]})
        bones.append({'boneName': 'b__R_Cheek__', 'scale': [0.08,0.08,0.08], 'translation': [0.001,0.002,-0.003], 'rotation': [0,0,0,1]})
    elif 'chin' in filename_lower:
        bones.append({'boneName': 'b__CAS_Chin__', 'scale': [0.08,0.08,0.08], 'translation': [-0.002,0.004,0.0], 'rotation': [0,0,0,1]})
    elif 'head' in filename_lower:
        bones.append({'boneName': 'b__Head__', 'scale': [0.05,0.05,0.05], 'translation': [0,0.002,0], 'rotation': [0,0,0,1]})
    return bones


DEFORMER_SCAN_TYPES = {
    enums.T_BONE_DELTA,      # 0x0355E0A6
    0x067CAA11,              # BGEO
    0xDB43E069,              # DMAP
    0xC5F6763E,              # SimModifier
    0x8B18CA4F,              # Hotspot Control
    0x8B18FF6E,              # Hotspot Control
    0x9D1AB874,              # CAS Face Sculpt
    enums.T_CAS_PRESET,      # 0xEAA32ADD
    0x545AC67A,              # SimData
    0x5B282D45,              # SimData
}


DIRECT_MOD_TYPES = {
    enums.T_BONE_DELTA,      # 0x0355E0A6
    0x067CAA11,              # BGEO
    0xDB43E069,              # DMAP
    0xC5F6763E,              # SimModifier
    0x9D1AB874,              # CAS Face Sculpt
}


def get_linked_instances_in_package(pkg, target_inst):
    """
    Finds all resource instances linked to target_inst within the package
    by scanning 64-bit instance references in deformer resource payloads.
    Restricted strictly to deformer types to avoid reading huge textures or meshes.
    """
    if not target_inst:
        return None
    
    # Filter candidate entries strictly to deformer types
    deformer_entries = [e for e in pkg.entries if e.key.type in DEFORMER_SCAN_TYPES and e.key.instance != 0]
    all_pkg_insts = set(e.key.instance for e in deformer_entries)
    if target_inst not in all_pkg_insts:
        all_pkg_insts = set(e.key.instance for e in pkg.entries if e.key.instance != 0)
        if target_inst not in all_pkg_insts:
            return None

    is_direct_mod_target = any(
        e.key.instance == target_inst and e.key.type in DIRECT_MOD_TYPES
        for e in pkg.entries
    )

    if is_direct_mod_target:
        # Fast lazy outgoing-only BFS: only read container/modifier entries along the graph,
        # never decompressing thousands of unrelated DMAP/BGEO/BOND entries in merged packages.
        direct_by_inst = {}
        for e in deformer_entries:
            if e.key.type in DIRECT_MOD_TYPES:
                direct_by_inst.setdefault(e.key.instance, []).append(e)
        container_types = {0xC5F6763E, 0x9D1AB874, enums.T_CAS_PRESET}
        linked = {target_inst}
        queue = [target_inst]
        hops = 0
        while queue and hops < 10:
            hops += 1
            next_queue = []
            for cur in queue:
                for e in direct_by_inst.get(cur, ()):
                    if e.key.type not in container_types:
                        continue
                    try:
                        raw = pkg.read(e)
                    except Exception:
                        raw = None
                    if not raw or len(raw) < 8:
                        continue
                    for off in range(0, len(raw) - 7):
                        val = struct.unpack_from('<Q', raw, off)[0]
                        if val in direct_by_inst and val not in linked:
                            linked.add(val)
                            next_queue.append(val)
            queue = next_queue
        return linked

    # Pre-read and cache deformer entries ONCE for non-direct targets (e.g. CASPreset / HotspotControl)
    raw_cache = {}
    for e in deformer_entries:
        if e.key.instance not in raw_cache:
            try:
                data = pkg.read(e)
                if data:
                    raw_cache[e.key.instance] = data
            except Exception:
                pass

    scan_insts = all_pkg_insts
    inst_byte_map = {inst: struct.pack('<Q', inst) for inst in scan_insts}

    linked = {target_inst}
    # Outgoing references from target_inst (if cached)
    if target_inst in raw_cache:
        raw = raw_cache[target_inst]
        for other_inst, b_val in inst_byte_map.items():
            if b_val in raw:
                linked.add(other_inst)
    else:
        for e in pkg.entries:
            if e.key.instance == target_inst:
                try:
                    raw = pkg.read(e)
                    if raw:
                        for other_inst, b_val in inst_byte_map.items():
                            if b_val in raw:
                                linked.add(other_inst)
                except Exception:
                    pass
                break

    # Multi-hop references
    changed = True
    hops = 0
    while changed and hops < 10:
        changed = False
        hops += 1
        for inst, raw_e in raw_cache.items():
            if inst in linked:
                for other_inst, b_val in inst_byte_map.items():
                    if other_inst not in linked and b_val in raw_e:
                        linked.add(other_inst)
                        changed = True
            else:
                for l_inst in list(linked):
                    if inst_byte_map[l_inst] in raw_e:
                        linked.add(inst)
                        changed = True
                        break
    return linked


def _detect_region_from_name(fname_lower: str):
    """Detects CAS deformer region from package/subpackage name without false positives on author names."""
    if not fname_lower:
        return None
    # Check body / chest / limb terms before cranial keywords (avoids matching 'head' in 'Redheadsims')
    if re.search(r'chest|breast|boob|cleavage|nipple', fname_lower):
        return 31
    if re.search(r'(?:^|[^a-z])hand(?:s)?(?:$|[^a-z])', fname_lower):
        return 29
    if re.search(r'(?:^|[^a-z])(?:foot|feet|ankle)(?:$|[^a-z])', fname_lower):
        return 30
    if re.search(r'body|butt|glute|hip|waist|thigh|belly|torso|shoulder|neck|upperarm|lowerarm|calf|calves|arm\s*slider|leg\s*slider', fname_lower):
        return 28
    if 'forehead' in fname_lower:
        return 7
    if re.search(r'(?:eyebrow|brow)(?:s)?(?:$|[^a-z])', fname_lower) and 'brown' not in fname_lower:
        return 8
    if re.search(r'nose|nostril|septum', fname_lower):
        return 1
    if re.search(r'(?:^|[^a-z])(?:eye|eyes|eyelid|eyelids|eyeball)(?:$|[^a-z])', fname_lower):
        return 0
    if re.search(r'(?:^|[^a-z])(?:mouth|lip|lips)(?:$|[^a-z])', fname_lower):
        return 2
    if re.search(r'(?:^|[^a-z])(?:cheek|cheeks)(?:$|[^a-z])', fname_lower):
        return 3
    if re.search(r'(?:^|[^a-z])(?:head|face|cranium)(?:$|[^a-z])', fname_lower):
        return 4
    if re.search(r'(?:^|[^a-z])(?:jaw|jawline)(?:$|[^a-z])', fname_lower):
        return 5
    if re.search(r'(?:^|[^a-z])chin(?:$|[^a-z])', fname_lower):
        return 6
    if (
        re.search(r'(?:^|[^a-z])ears?(?:$|[^a-z])', fname_lower)
        and 'earring' not in fname_lower
        and 'wearable' not in fname_lower
        and 'heart' not in fname_lower
        and 'bear' not in fname_lower
    ):
        return 9
    return None


def _resolve_modifier_targets(pkg, target_inst: int, game_dir: str = None, linked=None, pkg_entries_by_inst=None, pkg_insts=None):
    """
    Resolves local (package) and external EA (IN_GAME) BOND, DMAP, and BGEO targets
    for a given modifier instance inside pkg.
    Returns (local_bonds, local_dmaps, local_bgeos, game_bonds, game_dmaps, game_bgeos).
    """
    local_bonds = []
    local_dmaps = []
    local_bgeos = []
    game_bonds = []
    game_dmaps = []
    game_bgeos = []

    if not pkg or not target_inst:
        return local_bonds, local_dmaps, local_bgeos, game_bonds, game_dmaps, game_bgeos

    if linked is None:
        linked = get_linked_instances_in_package(pkg, target_inst) or {target_inst}

    container_entries = []
    if pkg_entries_by_inst is not None:
        for l_inst in linked:
            for e in pkg_entries_by_inst.get(l_inst, ()):
                t = e.key.type
                if t == enums.T_BONE_DELTA:
                    local_bonds.append(e)
                elif t == 0xDB43E069:
                    local_dmaps.append(e)
                elif t == 0x067CAA11:
                    local_bgeos.append(e)
                elif t in (0xC5F6763E, 0x9D1AB874, enums.T_CAS_PRESET):
                    container_entries.append(e)
    else:
        local_bonds = [e for e in pkg.by_type(enums.T_BONE_DELTA) if e.key.instance in linked]
        local_dmaps = [e for e in pkg.by_type(0xDB43E069) if e.key.instance in linked]
        local_bgeos = [e for e in pkg.by_type(0x067CAA11) if e.key.instance in linked]
        container_entries = [
            e for e in pkg.entries
            if e.key.instance in linked and e.key.type in (0xC5F6763E, 0x9D1AB874, enums.T_CAS_PRESET)
        ]

    if game_dir:
        with _GAME_DEFORMER_LOCK:
            if not _GAME_DEFORMER_INDEX:
                _build_game_deformer_index(game_dir)

    if _GAME_DEFORMER_INDEX:
        if pkg_insts is None:
            pkg_insts = {e.key.instance for e in pkg.entries if e.key.instance != 0}
        seen_game_b, seen_game_d, seen_game_bg = set(), set(), set()
        for e in container_entries:
            try:
                raw = pkg.read(e)
            except Exception:
                raw = None
            if not raw or len(raw) < 16:
                continue
            for off in range(0, len(raw) - 11):
                t = struct.unpack_from('<I', raw, off)[0]
                if t not in (enums.T_BONE_DELTA, 0xDB43E069, 0x067CAA11):
                    continue
                cands = []
                if off >= 8:
                    cands.append(struct.unpack_from('<Q', raw, off - 8)[0])
                if off + 16 <= len(raw):
                    cands.append(struct.unpack_from('<Q', raw, off + 8)[0])
                for ref_inst in cands:
                    if not ref_inst or ref_inst in pkg_insts:
                        continue
                    g_hit = _GAME_DEFORMER_INDEX.get(ref_inst)
                    if not g_hit or g_hit[1] != t:
                        continue
                    if t == enums.T_BONE_DELTA and ref_inst not in seen_game_b:
                        seen_game_b.add(ref_inst)
                        game_bonds.append(ref_inst)
                    elif t == 0xDB43E069 and ref_inst not in seen_game_d:
                        seen_game_d.add(ref_inst)
                        game_dmaps.append(ref_inst)
                    elif t == 0x067CAA11 and ref_inst not in seen_game_bg:
                        seen_game_bg.add(ref_inst)
                        game_bgeos.append(ref_inst)

    return local_bonds, local_dmaps, local_bgeos, game_bonds, game_dmaps, game_bgeos


def _load_game_bond(b_inst: int):
    if b_inst not in _PARSED_GAME_BONDS and b_inst in _GAME_DEFORMER_INDEX:
        p_path, e_type = _GAME_DEFORMER_INDEX[b_inst]
        if e_type == enums.T_BONE_DELTA:
            try:
                pkg = dbpf.open_package(p_path)
                e = next(x for x in pkg.entries if x.key.type == enums.T_BONE_DELTA and x.key.instance == b_inst)
                _PARSED_GAME_BONDS[b_inst] = parse_bond_resource(pkg.read(e))
            except Exception:
                pass
    return _PARSED_GAME_BONDS.get(b_inst) or []


def _load_game_dmap(d_inst: int):
    if d_inst in _GAME_DMAPS_PARSED_CACHE:
        return _GAME_DMAPS_PARSED_CACHE[d_inst]
    if d_inst in _GAME_DEFORMER_INDEX:
        p_path, e_type = _GAME_DEFORMER_INDEX[d_inst]
        if e_type == 0xDB43E069:
            try:
                pkg = dbpf.open_package(p_path)
                e = next(x for x in pkg.entries if x.key.type == 0xDB43E069 and x.key.instance == d_inst)
                dm = decode_dmap_ts4morphmaker(pkg.read(e))
                _GAME_DMAPS_PARSED_CACHE[d_inst] = dm
                return dm
            except Exception:
                pass
    _GAME_DMAPS_PARSED_CACHE[d_inst] = None
    return None


def _load_game_bgeo(bg_inst: int):
    if bg_inst in _GAME_BGEOS_PARSED_CACHE:
        return _GAME_BGEOS_PARSED_CACHE[bg_inst]
    if bg_inst in _GAME_DEFORMER_INDEX:
        p_path, e_type = _GAME_DEFORMER_INDEX[bg_inst]
        if e_type == 0x067CAA11:
            try:
                pkg = dbpf.open_package(p_path)
                e = next(x for x in pkg.entries if x.key.type == 0x067CAA11 and x.key.instance == bg_inst)
                bg = parse_bgeo_resource(pkg.read(e))
                _GAME_BGEOS_PARSED_CACHE[bg_inst] = bg
                return bg
            except Exception:
                pass
    _GAME_BGEOS_PARSED_CACHE[bg_inst] = None
    return None


_GAME_DMAPS_PARSED_CACHE = {}
_GAME_BGEOS_PARSED_CACHE = {}


def extract_package_weighted_modifiers(pkg_path: str, modifier_specs, sub_name=None, game_dir=None):
    """
    Extracts exact per-instance weighted BOND, DMAP, and BGEO deformers for a list of
    (instance_int, weight_float) pairs from a single CC/merged package, including
    references to official EA game DMAP/BOND/BGEO resources.
    """
    pkg = dbpf.open_package(pkg_path)
    if not pkg:
        return {'success': False, 'error': 'Could not open package'}

    fname = os.path.basename(pkg_path)
    fname_lower = (sub_name.lower() if sub_name else fname.lower())

    bone_scale_deltas = {}
    bone_trans_deltas = {}
    bone_rot_deltas = {}
    bone_hash_map = {}

    def _accum_bones(b_list, val):
        for b in b_list:
            bn = b['boneName']
            if bn not in bone_scale_deltas:
                bone_scale_deltas[bn] = [0.0, 0.0, 0.0]
                bone_trans_deltas[bn] = [0.0, 0.0, 0.0]
                bone_rot_deltas[bn] = [0.0, 0.0, 0.0, 1.0]
                if b.get('boneHash'):
                    bone_hash_map[bn] = b['boneHash']
            bone_scale_deltas[bn][0] += b['scale'][0] * val
            bone_scale_deltas[bn][1] += b['scale'][1] * val
            bone_scale_deltas[bn][2] += b['scale'][2] * val
            bone_trans_deltas[bn][0] += b['translation'][0] * val
            bone_trans_deltas[bn][1] += b['translation'][1] * val
            bone_trans_deltas[bn][2] += b['translation'][2] * val
            r = b.get('rotation')
            if r and (abs(r[0]) + abs(r[1]) + abs(r[2]) > 1e-6):
                q_scaled = _quat_scale_angle(r, val)
                bone_rot_deltas[bn] = _quat_norm(_quat_mul(bone_rot_deltas[bn], q_scaled))

    dmaps_out = []
    bgeos_out = []
    preset_info = None
    region_id = None
    all_linked = set()

    pkg_entries_by_inst = {}
    pkg_insts = set()
    for e in pkg.entries:
        if e.key.instance != 0:
            pkg_insts.add(e.key.instance)
            pkg_entries_by_inst.setdefault(e.key.instance, []).append(e)

    for m_inst, m_val in (modifier_specs or []):
        if not m_inst:
            continue
        all_linked.add(m_inst)
        linked = get_linked_instances_in_package(pkg, m_inst) or {m_inst}
        all_linked.update(linked)

        if preset_info is None:
            tp_entry = None
            for l_inst in linked:
                for ce in pkg_entries_by_inst.get(l_inst, ()):
                    if ce.key.type == enums.T_CAS_PRESET:
                        tp_entry = ce
                        break
                if tp_entry:
                    break
            if tp_entry:
                preset_info = parse_cas_preset_resource(pkg.read(tp_entry), fname)
                if preset_info and preset_info.get('region') is not None:
                    region_id = preset_info['region']

        local_bonds, local_dmaps, local_bgeos, game_bonds, game_dmaps, game_bgeos = _resolve_modifier_targets(
            pkg, m_inst, game_dir=game_dir, linked=linked,
            pkg_entries_by_inst=pkg_entries_by_inst, pkg_insts=pkg_insts
        )

        seen_lb = set()
        for be in local_bonds:
            if be.key.instance in seen_lb:
                continue
            seen_lb.add(be.key.instance)
            _accum_bones(parse_bond_resource(pkg.read(be)), m_val)
        for gb in game_bonds:
            _accum_bones(_load_game_bond(gb), m_val)

        seen_ld = set()
        for de in local_dmaps:
            if de.key.instance in seen_ld:
                continue
            seen_ld.add(de.key.instance)
            parsed = decode_dmap_ts4morphmaker(pkg.read(de))
            if parsed and parsed.get('shape_normals', 0) == 0:
                dmaps_out.append({'dmap': parsed, 'strength': float(m_val)})
        for gd_id in game_dmaps:
            dm = _load_game_dmap(gd_id)
            if dm and dm.get('shape_normals', 0) == 0:
                dmaps_out.append({'dmap': dm, 'strength': float(m_val)})

        seen_bg = set()
        for bge in local_bgeos:
            if bge.key.instance in seen_bg:
                continue
            seen_bg.add(bge.key.instance)
            parsed_bg = parse_bgeo_resource(pkg.read(bge))
            if parsed_bg:
                bgeos_out.append({'bgeo': parsed_bg, 'strength': float(m_val)})
        for gbg_id in game_bgeos:
            parsed_bg = _load_game_bgeo(gbg_id)
            if parsed_bg:
                bgeos_out.append({'bgeo': parsed_bg, 'strength': float(m_val)})

    combined_bones = []
    for bname, s_vec in bone_scale_deltas.items():
        t_vec = bone_trans_deltas[bname]
        r_vec = bone_rot_deltas[bname]
        combined_bones.append({
            'boneName': bname,
            'boneHash': bone_hash_map.get(bname, ''),
            'scale': [round(s_vec[0], 5), round(s_vec[1], 5), round(s_vec[2], 5)],
            'translation': [round(t_vec[0], 5), round(t_vec[1], 5), round(t_vec[2], 5)],
            'rotation': [round(r_vec[0], 5), round(r_vec[1], 5), round(r_vec[2], 5), round(r_vec[3], 5)],
        })

    if region_id is None:
        region_id = _detect_region_from_name(fname_lower)

    is_ears = (region_id == 9) or (
        re.search(r'(?:^|[^a-z])ears?(?:$|[^a-z])', fname_lower)
        and 'earring' not in fname_lower
        and 'wearable' not in fname_lower
        and 'heart' not in fname_lower
        and 'bear' not in fname_lower
    )

    has_body_dmap = any(
        (d['dmap'].get('map_h', 0) > 0 and (d['dmap'].get('min_row', 0) + d['dmap'].get('height', 0)) / d['dmap']['map_h'] > 0.32)
        for d in dmaps_out
    )
    if has_body_dmap and not is_ears and (region_id is None or region_id < 20):
        region_id = 28

    has_hotspot_ref = any(
        e.key.type in (0x8B18CA4F, 0x8B18FF6E, enums.T_HOTSPOT)
        for l_inst in all_linked
        for e in pkg_entries_by_inst.get(l_inst, ())
    )
    is_slider = has_hotspot_ref or ('slider' in fname_lower) or (not sub_name and (0x8B18CA4F in pkg.type_counts() or 0x8B18FF6E in pkg.type_counts() or enums.T_HOTSPOT in pkg.type_counts()))
    is_preset = (preset_info is not None) or ('preset' in fname_lower and not is_slider) or (is_ears and not is_slider)

    if is_ears:
        region_id = 9
    elif region_id is None:
        if dmaps_out:
            region_id = 28 if has_body_dmap else 4
        elif bgeos_out:
            region_id = 4

    gender = 'unisex'
    if not is_slider:
        if preset_info and preset_info.get('gender'):
            gender = preset_info['gender']
        elif '(am)' in fname_lower or '_am_' in fname_lower or ' male' in fname_lower or '_male' in fname_lower or 'ymbody' in fname_lower:
            gender = 'male'
        elif '(af)' in fname_lower or '_af_' in fname_lower or 'female' in fname_lower or 'yfbody' in fname_lower:
            gender = 'female'

    is_face = is_ears or (not has_body_dmap and ((region_id in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9)) or (bool(bgeos_out) and not dmaps_out)))
    is_body = (not is_slider) and ((region_id in (28, 29, 30, 31, 32, 33, 34, 35, 36)) or (is_preset and not is_face and not is_ears) or (bool(dmaps_out) and not is_face))

    return {
        'success': True,
        'preWeighted': True,
        'isPreset': is_preset,
        'isSlider': is_slider,
        'isFace': is_face,
        'isEars': is_ears,
        'isBodyPreset': is_body,
        'region': region_id,
        'gender': gender,
        'presetInfo': preset_info,
        'hasDmap': bool(dmaps_out),
        'dmap': dmaps_out[0]['dmap'] if dmaps_out else None,
        'dmaps': dmaps_out,
        'hasBgeo': bool(bgeos_out),
        'bgeo': bgeos_out[0]['bgeo'] if bgeos_out else None,
        'bgeos': bgeos_out,
        'boneDeltas': combined_bones,
        'totalBoneCount': len(combined_bones),
    }


def extract_package_deformers(pkg_path: str, filter_instances=None, sub_name=None, target_inst=None, game_dir=None):
    """
    Scans package for CAS Preset and Slider deformers.
    DMAP vertex displacement is the primary deformation method for body presets,
    exactly as TS4MorphMaker does it (direct vertex position offset via UV1 lookup).
    Supports sub_name and filter_instances for packages inside merge-packs.
    """
    pkg = dbpf.open_package(pkg_path)
    if not pkg:
        return {'success': False, 'error': 'Could not open package'}

    fname = os.path.basename(pkg_path)
    fname_lower = (sub_name.lower() if sub_name else fname.lower())

    # Expand filter_instances to include all linked deformer instances (BGEO, DMAP, BOND)
    if filter_instances and len(filter_instances) <= 4:
        expanded_instances = set(filter_instances)
        for fi in list(filter_instances):
            linked = get_linked_instances_in_package(pkg, fi)
            if linked:
                expanded_instances.update(linked)
        filter_instances = expanded_instances

    target_preset_entry = None
    if filter_instances is not None:
        target_preset_entry = next((e for e in pkg.by_type(enums.T_CAS_PRESET) if e.key.instance in filter_instances), None)
    elif not sub_name and pkg.by_type(enums.T_CAS_PRESET):
        target_preset_entry = pkg.by_type(enums.T_CAS_PRESET)[0]

    preset_info = None
    if target_preset_entry:
        raw = pkg.read(target_preset_entry)
        preset_info = parse_cas_preset_resource(raw, fname)

    region_id = preset_info.get('region') if preset_info else None
    if region_id is None:
        region_id = _detect_region_from_name(fname_lower)

    is_ears = (region_id == 9) or (
        re.search(r'(?:^|[^a-z])ears?(?:$|[^a-z])', fname_lower)
        and 'earring' not in fname_lower and 'wearable' not in fname_lower and 'heart' not in fname_lower and 'bear' not in fname_lower
    )

    # 1. Collect bone deltas from BOND resources
    all_bone_deltas = []
    seen_bones = set()
    for entry in pkg.by_type(enums.T_BONE_DELTA):
        if filter_instances is not None and entry.key.instance not in filter_instances:
            continue
        raw = pkg.read(entry)
        b_list = parse_bond_resource(raw)
        for b in b_list:
            bname = b['boneName']
            if bname not in seen_bones:
                seen_bones.add(bname)
                all_bone_deltas.append(b)
            else:
                for existing in all_bone_deltas:
                    if existing['boneName'] == bname:
                        for idx in range(3):
                            existing['translation'][idx] += b['translation'][idx]
                            existing['scale'][idx] += b['scale'][idx]
                        break

    # 2. Decode DMAP shape resources — this is the PRIMARY body preset deformation
    dmap_obj = None
    all_dmaps = pkg.by_type(0xDB43E069)
    candidate_dmaps = [e for e in all_dmaps if filter_instances is None or e.key.instance in filter_instances]
    if target_inst and candidate_dmaps:
        exact_dmaps = [e for e in candidate_dmaps if e.key.instance == target_inst]
        if exact_dmaps:
            candidate_dmaps = exact_dmaps

    for d_entry in candidate_dmaps:
        raw_dmap = pkg.read(d_entry)
        parsed = decode_dmap_ts4morphmaker(raw_dmap)
        if parsed:
            if parsed.get('shape_normals') == 0:  # Shape deformer (not normals)
                dmap_obj = parsed
                break
            elif dmap_obj is None:
                dmap_obj = parsed

    # 3. Parse BGEO resources — PRIMARY deformation for facial presets
    bgeo_obj = None
    all_bgeos = pkg.by_type(0x067CAA11)
    candidate_bgeos = [e for e in all_bgeos if filter_instances is None or e.key.instance in filter_instances]

    if target_inst and candidate_bgeos:
        exact_match = [e for e in candidate_bgeos if e.key.instance == target_inst]
        if exact_match:
            candidate_bgeos = exact_match
        else:
            direct_ref = []
            target_entry = next((e for e in pkg.entries if e.key.instance == target_inst), None)
            if target_entry:
                try:
                    raw_target = pkg.read(target_entry)
                    for bg in candidate_bgeos:
                        if struct.pack('<Q', bg.key.instance) in raw_target:
                            direct_ref.append(bg)
                except Exception:
                    pass
            if direct_ref:
                candidate_bgeos = direct_ref

    for bg_entry in candidate_bgeos:
        raw_bgeo = pkg.read(bg_entry)
        parsed = parse_bgeo_resource(raw_bgeo)
        if parsed:
            bgeo_obj = parsed
            break

    is_slider = (0x8B18CA4F in pkg.type_counts() or 0x8B18FF6E in pkg.type_counts()
                 or enums.T_HOTSPOT in pkg.type_counts() or 'slider' in fname_lower)
    has_preset_resource = (preset_info is not None) if (filter_instances is not None or sub_name) else ((preset_info is not None) or (len(pkg.by_type(enums.T_CAS_PRESET)) > 0))
    is_preset = has_preset_resource or ('preset' in fname_lower and not is_slider) or (is_ears and not is_slider)

    is_dmap_body = bool(
        dmap_obj and dmap_obj.get('shape_normals', 0) == 0 and dmap_obj.get('map_h', 0) > 0
        and ((dmap_obj.get('min_row', 0) + dmap_obj.get('height', 0)) / dmap_obj['map_h'] > 0.32)
    )
    if is_dmap_body and not is_ears and (region_id is None or region_id < 20):
        region_id = 28

    if is_ears:
        region_id = 9
    elif region_id is None:
        if dmap_obj is not None:
            region_id = 28 if is_dmap_body else 4
        elif bgeo_obj is not None:
            region_id = 4

    # If filter_instances was too strict and yielded no deformers, also resolve IN_GAME refs or fall back if not merged
    if filter_instances is not None and dmap_obj is None and bgeo_obj is None and len(all_bone_deltas) == 0:
        if target_inst and game_dir:
            _lb, _ld, _lbg, g_bonds, g_dmaps, g_bgeos = _resolve_modifier_targets(pkg, target_inst, game_dir=game_dir)
            for gb in g_bonds:
                for b in _load_game_bond(gb):
                    bname = b['boneName']
                    if bname not in seen_bones:
                        seen_bones.add(bname)
                        all_bone_deltas.append(dict(b))
            for gd_id in g_dmaps:
                dm = _load_game_dmap(gd_id)
                if dm and dm.get('shape_normals', 0) == 0:
                    dmap_obj = dm
                    break
            for gbg_id in g_bgeos:
                bg = _load_game_bgeo(gbg_id)
                if bg:
                    bgeo_obj = bg
                    break
        if not sub_name and dmap_obj is None and bgeo_obj is None and len(all_bone_deltas) == 0:
            return extract_package_deformers(pkg_path, filter_instances=None, sub_name=sub_name, target_inst=target_inst, game_dir=game_dir)

    # If no BOND, no DMAP, no BGEO — only then use synthetic morphs
    if len(all_bone_deltas) == 0 and dmap_obj is None and bgeo_obj is None and not is_ears:
        if is_slider or 'slider' in fname_lower:
            all_bone_deltas = get_slider_synthetic_bones(fname_lower)

    gender = 'unisex'
    if not is_slider:
        if preset_info and preset_info.get('gender'):
            gender = preset_info['gender']
        elif '(am)' in fname_lower or '_am_' in fname_lower or ' male' in fname_lower or '_male' in fname_lower or 'ymbody' in fname_lower:
            gender = 'male'
        elif '(af)' in fname_lower or '_af_' in fname_lower or 'female' in fname_lower or 'yfbody' in fname_lower:
            gender = 'female'

    is_dmap_body = bool(
        dmap_obj and dmap_obj.get('shape_normals', 0) == 0 and dmap_obj.get('map_h', 0) > 0
        and ((dmap_obj.get('min_row', 0) + dmap_obj.get('height', 0)) / dmap_obj['map_h'] > 0.32)
    )
    if is_dmap_body and not is_ears and (region_id is None or region_id < 20):
        region_id = 28

    is_face = is_ears or (not is_dmap_body and ((region_id in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9)) or (bgeo_obj is not None and dmap_obj is None)))
    is_body = (not is_slider) and ((region_id in (28, 29, 30, 31, 32, 33, 34, 35, 36)) or (is_preset and not is_face and not is_ears) or (dmap_obj is not None and not is_face))

    return {
        'success': True,
        'isPreset': is_preset,
        'isSlider': is_slider,
        'isFace': is_face,
        'isEars': is_ears,
        'isBodyPreset': is_body,
        'region': region_id,
        'gender': gender,
        'presetInfo': preset_info,
        'hasDmap': dmap_obj is not None,
        'dmap': dmap_obj,
        'hasBgeo': bgeo_obj is not None,
        'bgeo': bgeo_obj,
        'boneDeltas': all_bone_deltas,
        'totalBoneCount': len(all_bone_deltas),
    }


_GAME_DEFORMER_INDEX = {}
_GAME_SIM_MODIFIERS = {}
_GAME_SCULPTS = {}
_GAME_DEFORMER_LOCK = threading.Lock()
_PARSED_GAME_BONDS = {}
_PARSED_GAME_BGEOS = {}
_MODIFIER_INFO_CACHE = {}


def _build_game_deformer_index(game_dir: str):
    """
    Indexes BOND (0x0355E0A6), BGEO (0x067CAA11), DMAP (0xDB43E069),
    SimModifier (0xC5F6763E), and Sculpt (0x9D1AB874) entries in official game packages.
    Caches the results to metadata cache for instant startup (<20ms).
    """
    global _GAME_DEFORMER_INDEX, _GAME_SIM_MODIFIERS, _GAME_SCULPTS
    if not game_dir or not os.path.isdir(game_dir):
        return

    from ts4.paths import CACHE_ROOT
    cache_file = os.path.join(CACHE_ROOT, 'game_deformer_index.json')
    if os.path.isfile(cache_file):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                c_data = json.load(f)
            if c_data.get('version', 1) >= 2 and 'sculpts' in c_data:
                idx = {}
                for k, p in c_data.get('bonds', {}).items():
                    idx[int(k)] = (p, 0x0355E0A6)
                for k, p in c_data.get('bgeos', {}).items():
                    idx[int(k)] = (p, 0x067CAA11)
                for k, p in c_data.get('dmaps', {}).items():
                    idx[int(k)] = (p, 0xDB43E069)
                s_mods = {}
                for k, info in c_data.get('sim_mods', {}).items():
                    s_mods[int(k)] = info
                s_sculpts = {}
                for k, info in c_data.get('sculpts', {}).items():
                    s_sculpts[int(k)] = info
                _GAME_DEFORMER_INDEX = idx
                _GAME_SIM_MODIFIERS = s_mods
                _GAME_SCULPTS = s_sculpts
                return
        except Exception:
            pass

    from ts4 import gameindex
    all_pkgs = gameindex.find_packages(game_dir)
    cand_files = [os.path.join(game_dir, p) for p in all_pkgs if any(k in os.path.basename(p).lower() for k in ['client', 'delta', 'simulation'])]
    cand_files.sort(key=lambda x: 0 if 'delta' in os.path.basename(x).lower() else 1)

    idx = {}
    b_entries = {}
    bg_entries = {}
    dmap_entries = {}
    sim_mods = {}
    sculpt_entries = {}

    def _scan_deformer_pkg(p):
        bonds = []
        bgeos = []
        dmaps = []
        sim_mods_local = []
        sculpts_local = []
        try:
            pkg = dbpf.open_package(p)
            if pkg:
                for e in pkg.entries:
                    t = e.key.type
                    inst = e.key.instance
                    if t == 0x0355E0A6:
                        bonds.append(inst)
                    elif t == 0x067CAA11:
                        bgeos.append(inst)
                    elif t == 0xDB43E069:
                        dmaps.append(inst)
                    elif t == 0xC5F6763E:
                        sim_mods_local.append((inst, e))
                    elif t == 0x9D1AB874:
                        sculpts_local.append((inst, e))
        except Exception:
            pass
        return (p, bonds, bgeos, dmaps, sim_mods_local, sculpts_local)

    with ThreadPoolExecutor(max_workers=6) as pool:
        scanned_list = list(pool.map(_scan_deformer_pkg, cand_files))

    for p, bonds, bgeos, dmaps, sim_mods_local, sculpts_local in scanned_list:
        for inst in bonds:
            if inst not in b_entries:
                b_entries[inst] = p
                idx[inst] = (p, 0x0355E0A6)
        for inst in bgeos:
            if inst not in bg_entries:
                bg_entries[inst] = p
                idx[inst] = (p, 0x067CAA11)
        for inst in dmaps:
            if inst not in dmap_entries:
                dmap_entries[inst] = p
                idx[inst] = (p, 0xDB43E069)
        for inst, e in sim_mods_local:
            if inst not in sim_mods:
                sim_mods[inst] = (p, e)
        for inst, e in sculpts_local:
            if inst not in sculpt_entries:
                sculpt_entries[inst] = (p, e)

    parsed_sim_mods = {}
    for m_inst, (p, e) in sim_mods.items():
        try:
            pkg = dbpf.open_package(p)
            raw = pkg.read(e)
            b_list = []
            bg_list = []
            d_list = []
            for i in range(0, len(raw) - 15, 4):
                t = struct.unpack_from('<I', raw, i + 8)[0]
                inst = struct.unpack_from('<Q', raw, i)[0]
                if inst != 0:
                    if t == 0x0355E0A6:
                        if inst not in b_list:
                            b_list.append(inst)
                    elif t == 0x067CAA11:
                        if inst not in bg_list:
                            bg_list.append(inst)
                    elif t == 0xDB43E069:
                        if inst not in d_list:
                            d_list.append(inst)
            parsed_sim_mods[m_inst] = {
                'bonds': b_list,
                'bgeos': bg_list,
                'dmaps': d_list,
                'pkg': p
            }
        except Exception:
            pass

    # Sculpt (0x9D1AB874) resources store packed ITG references at non-4-byte-aligned offsets.
    parsed_sculpts = {}
    for sc_inst, (p, e) in sculpt_entries.items():
        try:
            pkg = dbpf.open_package(p)
            raw = pkg.read(e)
            b_list = []
            bg_list = []
            d_list = []
            for i in range(8, len(raw) - 7):
                t = struct.unpack_from('<I', raw, i)[0]
                if t in (0x0355E0A6, 0x067CAA11, 0xDB43E069):
                    inst = struct.unpack_from('<Q', raw, i - 8)[0]
                    if inst != 0 and inst in idx and idx[inst][1] == t:
                        if t == 0x0355E0A6:
                            if inst not in b_list:
                                b_list.append(inst)
                        elif t == 0x067CAA11:
                            if inst not in bg_list:
                                bg_list.append(inst)
                        elif t == 0xDB43E069:
                            if inst not in d_list:
                                d_list.append(inst)
            parsed_sculpts[sc_inst] = {
                'bonds': b_list,
                'bgeos': bg_list,
                'dmaps': d_list,
                'pkg': p
            }
        except Exception:
            pass

    _GAME_DEFORMER_INDEX = idx
    _GAME_SIM_MODIFIERS = parsed_sim_mods
    _GAME_SCULPTS = parsed_sculpts

    try:
        cache_data = {
            'version': 2,
            'bonds': {str(k): v for k, v in b_entries.items()},
            'bgeos': {str(k): v for k, v in bg_entries.items()},
            'dmaps': {str(k): v for k, v in dmap_entries.items()},
            'sim_mods': {str(k): v for k, v in parsed_sim_mods.items()},
            'sculpts': {str(k): v for k, v in parsed_sculpts.items()},
        }
        with open(cache_file, 'w', encoding='utf-8') as f:
            json.dump(cache_data, f)
    except Exception:
        pass


def get_game_modifier_info(game_dir: str, inst: int) -> dict:
    """
    Returns categorization and human-readable metadata for a vanilla/DLC Sim modifier or preset.
    """
    with _GAME_DEFORMER_LOCK:
        if not _GAME_DEFORMER_INDEX:
            _build_game_deformer_index(game_dir)

    if inst in _MODIFIER_INFO_CACHE:
        return _MODIFIER_INFO_CACHE[inst]

    pkg_path = None
    target_bonds = []
    target_bgeos = []
    target_dmaps = []

    if inst in _GAME_SIM_MODIFIERS:
        sinfo = _GAME_SIM_MODIFIERS[inst]
        target_bonds = sinfo.get('bonds', [])
        target_bgeos = sinfo.get('bgeos', [])
        target_dmaps = sinfo.get('dmaps', [])
        pkg_path = sinfo.get('pkg')
    elif inst in _GAME_SCULPTS:
        sinfo = _GAME_SCULPTS[inst]
        target_bonds = sinfo.get('bonds', [])
        target_bgeos = sinfo.get('bgeos', [])
        target_dmaps = sinfo.get('dmaps', [])
        pkg_path = sinfo.get('pkg')
    elif inst in _GAME_DEFORMER_INDEX:
        p, t = _GAME_DEFORMER_INDEX[inst]
        pkg_path = p
        if t == 0x0355E0A6:
            target_bonds = [inst]
        elif t == 0x067CAA11:
            target_bgeos = [inst]
        elif t == 0xDB43E069:
            target_dmaps = [inst]
    else:
        return None

    # Determine Pack Code
    pack_code = None
    if pkg_path:
        norm_p = pkg_path.replace('\\', '/')
        for seg in norm_p.split('/'):
            seg_u = seg.upper()
            if seg_u.startswith(('EP', 'GP', 'SP', 'FP')) and len(seg_u) == 4 and seg_u[2:].isdigit():
                pack_code = seg_u
                break

    # Analyze bones
    all_b_names = []
    for b_inst in target_bonds:
        if b_inst in _PARSED_GAME_BONDS:
            all_b_names.extend([b['boneName'] for b in _PARSED_GAME_BONDS[b_inst]])
        elif b_inst in _GAME_DEFORMER_INDEX:
            p, _ = _GAME_DEFORMER_INDEX[b_inst]
            try:
                pkg = dbpf.open_package(p)
                e = next(e for e in pkg.entries if e.key.type == 0x0355E0A6 and e.key.instance == b_inst)
                b_data = parse_bond_resource(pkg.read(e))
                _PARSED_GAME_BONDS[b_inst] = b_data
                all_b_names.extend([b['boneName'] for b in b_data])
            except Exception:
                pass

    b_str = ' '.join(all_b_names).lower()
    slot_ru = 'Слайдер CAS'
    slot_en = 'CAS Slider'
    is_preset = True
    is_slider = False
    preset_type = 'Preset'

    if 'nose' in b_str:
        slot_ru, slot_en, preset_type = 'Пресет носа', 'Nose Preset', 'Nose Preset'
    elif 'mouth' in b_str or 'lip' in b_str:
        slot_ru, slot_en, preset_type = 'Пресет губ', 'Mouth Preset', 'Mouth Preset'
    elif 'eye' in b_str or 'pupil' in b_str or 'iris' in b_str:
        slot_ru, slot_en, preset_type = 'Пресет глаз', 'Eyes Preset', 'Eyes Preset'
    elif 'ear' in b_str:
        slot_ru, slot_en, preset_type = 'Пресет ушей', 'Ears Preset', 'Ears Preset'
    elif 'jaw' in b_str:
        slot_ru, slot_en, preset_type = 'Пресет челюсти', 'Jaw Preset', 'Jaw Preset'
    elif 'chin' in b_str:
        slot_ru, slot_en, preset_type = 'Пресет подбородка', 'Chin Preset', 'Chin Preset'
    elif 'cheek' in b_str:
        slot_ru, slot_en, preset_type = 'Пресет щек', 'Cheeks Preset', 'Cheeks Preset'
    elif 'brow' in b_str:
        slot_ru, slot_en, preset_type = 'Пресет бровей', 'Eyebrows Preset', 'Eyebrows Preset'
    elif 'head' in b_str:
        slot_ru, slot_en, preset_type = 'Пресет головы', 'Head Preset', 'Head Preset'
    elif any(k in b_str for k in ['belly', 'waist', 'pelvis', 'breast', 'thigh', 'body', 'clavicle', 'spine', 'shoulder', 'butt', 'calf', 'arm']):
        slot_ru, slot_en, preset_type = 'Пресет тела', 'Body Preset', 'Body Preset'
    elif target_bgeos:
        # Check BGEO indexBase
        bg_first = target_bgeos[0]
        idx_base = 0
        if bg_first in _GAME_DEFORMER_INDEX:
            p, _ = _GAME_DEFORMER_INDEX[bg_first]
            try:
                pkg = dbpf.open_package(p)
                e = next(e for e in pkg.entries if e.key.type == 0x067CAA11 and e.key.instance == bg_first)
                bg_data = parse_bgeo_resource(pkg.read(e))
                if bg_data:
                    idx_base = bg_data.get('indexBase', 0)
            except Exception:
                pass
        if idx_base >= 1500:
            slot_ru, slot_en, preset_type = 'Пресет ушей', 'Ears Preset', 'Ears Preset'
        else:
            slot_ru, slot_en, preset_type = 'Пресет лица', 'Face Preset', 'Face Preset'
    elif target_dmaps:
        slot_ru, slot_en, preset_type = 'Пресет тела', 'Body Preset', 'Body Preset'
    else:
        is_preset = False
        is_slider = True
        slot_ru = 'Слайдер CAS'
        slot_en = 'CAS Slider'
        preset_type = 'CAS Slider'

    res = {
        'slotNameRu': slot_ru,
        'slotNameEn': slot_en,
        'isPreset': is_preset,
        'isSlider': is_slider,
        'presetType': preset_type,
        'packCode': pack_code,
        'pkgPath': pkg_path,
    }
    _MODIFIER_INFO_CACHE[inst] = res
    return res


_HEAD_RIG_CACHE = {}
_PARSED_GAME_DMAP_SAMPLES = {}

_ANIMAL_RIGS = {'ac', 'cc', 'ad', 'cd', 'al', 'ax', 'ah', 'ch'}

_ANIMAL_PHYSIQUE_MODIFIERS = {
    'ad': {
        'fat': 0x344edd3ab9f5ae22, 'fat_dmap': 0x420812ac1b010f78,
        'fit': 0x344ee53ab9f5bb9a, 'fit_dmap': 0x1255aa1c79eaee00,
        'lean': [0x83e005c6f89d680f], 'lean_dmaps': [0xe82baf37d3aa43dd],
        'fat_dmap_mult': 1.25,
    },
    'cd': {
        'fat': 0x344edd3ab9f5ae22, 'fat_dmap': 0x420812ac1b010f78,
        'fit': 0x344ee53ab9f5bb9a, 'fit_dmap': 0x1255aa1c79eaee00,
        'lean': [0x83e005c6f89d680f], 'lean_dmaps': [0xe82baf37d3aa43dd],
        'fat_dmap_mult': 1.25,
    },
    'ac': {
        'fat': 0x26610f9f387f1b0b, 'fat_dmap': 0xab7dd8144c3eca23,
        'fit': 0x2661179f387f2963, 'fit_dmap': 0x5811be4daf8302bb,
        'lean': [0x3f8e7f4dc1be10ca, 0xe8a97f2e3e0c6c28], 'lean_dmaps': [0x293684dbf4bb9a32, 0x934da30434709aec],
        'fat_dmap_mult': 1.85,
    },
    'cc': {
        'fat': 0x26610f9f387f1b0b, 'fat_dmap': 0xab7dd8144c3eca23,
        'fit': 0x2661179f387f2963, 'fit_dmap': 0x5811be4daf8302bb,
        'lean': [0x3f8e7f4dc1be10ca, 0xe8a97f2e3e0c6c28], 'lean_dmaps': [0x293684dbf4bb9a32, 0x934da30434709aec],
        'fat_dmap_mult': 1.85,
    },
    'al': {
        'fat': 0xff07481f638d95fa, 'fat_dmap': 0xde3b2a14eb53fbe0,
        'fit': 0xff07401f638d8782, 'fit_dmap': 0xa364304eee7ac5d8,
        'lean': [0x74b2fa181dbba8e7], 'lean_dmaps': [0xa1b87e0e58289885],
        'fat_dmap_mult': 1.40,
    },
    'ax': {
        'fat': 0xe8023b5ee5e61356, 'fat_dmap': 0xd602360a446929c4,
        'fit': 0xe802435ee5e620ce, 'fit_dmap': 0xd1ca63ca3477592c,
        'lean': [0x61563b0ab4909e63], 'lean_dmaps': [0x48d617c237154469],
        'fat_dmap_mult': 1.25,
    },
    'ah': {
        'fat': 0x6b0d0878469f4c92, 'fat_dmap': 0xa32323ed2f4a1980,
        'fit': 0x0e66a95d38b42a78, 'fit_dmap': None,
        'lean': [0x75c2256a473808ed], 'lean_dmaps': [0xfe4b08b4cf8b3be3],
        'fat_dmap_mult': 1.15,
    },
    'ch': {
        'fat': 0x6b0d0878469f4c92, 'fat_dmap': 0xa32323ed2f4a1980,
        'fit': 0x0e66a95d38b42a78, 'fit_dmap': None,
        'lean': [0x637d23fb7589deff], 'lean_dmaps': [0x82222882c0a5dca9],
        'fat_dmap_mult': 1.15,
    },
}

_HUMAN_PHYSIQUE_MODIFIERS = {
    'yf': {
        'fat': 0xb7777fd7cef62ace, 'fat_dmap': 0xc9c3450344e84bfa,
        'fit': 0x5fcc97bb325fdaca, 'fit_dmap': 0x3bc463d93233d75e,
        'lean': [0x7f122816c9e5bbd9], 'lean_dmaps': [0xa6029a6660d61ec1],
        'bony': 0x49292716aad04c13, 'bony_dmap': 0xb8576cf916cf4c0b,
        'fat_dmap_mult': 1.0,
    },
    'ym': {
        'fat': 0x0d4feebaadafcba9, 'fat_dmap': 0xc67d6472eee16d61,
        'fit': 0xc1a7033c744c86b9, 'fit_dmap': 0x8c373912264c8ee1,
        'lean': [0x8d8935b9b9fb400c], 'lean_dmaps': [0xfd8ae619a49af468],
        'bony': 0x7b71e6b9af851762, 'bony_dmap': 0x382600a5a20ecc66,
        'fat_dmap_mult': 1.0,
    },
    'cu': {
        'fat_dmap': 0x676f9511cc40e1e3,
        'lean': [], 'lean_dmaps': [0x50390a74a02f280e],
        'fat_dmap_mult': 1.0,
    },
    'pu': {
        'fat_dmap': 0x4035b20c7f0208f6,
        'lean': [], 'lean_dmaps': [0xe83575736694710d],
        'fat_dmap_mult': 1.0,
    },
    'iu': {
        'fat_dmap': 0xa8ba56f2dd6dbea9,
        'lean': [], 'lean_dmaps': [0x29d6dfc54413a720],
        'fat_dmap_mult': 1.0,
    },
}


def _quat_mul(q1, q2):
    x1, y1, z1, w1 = q1
    x2, y2, z2, w2 = q2
    return [
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
    ]


def _quat_norm(q):
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n < 1e-8:
        return [0.0, 0.0, 0.0, 1.0]
    return [x / n, y / n, z / n, w / n]


def _quat_scale_angle(q, val):
    if not q or len(q) != 4 or abs(val) < 1e-6:
        return [0.0, 0.0, 0.0, 1.0]
    rx, ry, rz, rw = _quat_norm(q)
    if abs(rx) + abs(ry) + abs(rz) < 1e-6:
        return [0.0, 0.0, 0.0, 1.0]
    if rw < 0.0:
        rx, ry, rz, rw = -rx, -ry, -rz, -rw
    s = math.sqrt(rx * rx + ry * ry + rz * rz)
    if s < 1e-7:
        return [0.0, 0.0, 0.0, 1.0]
    angle = 2.0 * math.atan2(s, max(-1.0, min(1.0, rw)))
    half = 0.5 * angle * val
    sh = math.sin(half)
    ch = math.cos(half)
    return _quat_norm([rx / s * sh, ry / s * sh, rz / s * sh, ch])


def get_head_mesh_rig_data(gender: str = 'female'):
    key = 'male' if str(gender).lower() in ('male', 'ym') else 'female'
    if key in _HEAD_RIG_CACHE:
        return _HEAD_RIG_CACHE[key]

    rig_dir = _get_rig_dir()
    glb_name = 'Man.glb' if key == 'male' else 'Woman.glb'
    glb_path = os.path.join(rig_dir, glb_name)
    vids_name = 'Man_head_vids.json' if key == 'male' else 'Woman_head_vids.json'
    vids_path = os.path.join(rig_dir, vids_name)

    positions = None
    uvs = None
    vids = None

    if os.path.isfile(vids_path):
        try:
            with open(vids_path, 'r', encoding='utf-8') as f:
                vids = np.array(json.load(f), dtype=np.int32)
        except Exception:
            pass

    if os.path.isfile(glb_path):
        try:
            with open(glb_path, 'rb') as f:
                data = f.read()
            magic, ver, length = struct.unpack('<III', data[:12])
            chunk_len, chunk_type = struct.unpack('<II', data[12:20])
            json_data = json.loads(data[20:20+chunk_len].decode('utf-8'))
            bin_start = 20 + chunk_len
            bin_len, bin_type = struct.unpack('<II', data[bin_start:bin_start+8])
            bin_data = data[bin_start+8:bin_start+8+bin_len]

            accessors = json_data['accessors']
            buffer_views = json_data['bufferViews']

            for i, mesh in enumerate(json_data['meshes']):
                for j, prim in enumerate(mesh['primitives']):
                    pos_acc_idx = prim['attributes'].get('POSITION')
                    if pos_acc_idx is None:
                        continue
                    cnt = accessors[pos_acc_idx]['count']
                    if 1400 <= cnt <= 1700:
                        uv1_idx = prim['attributes'].get('TEXCOORD_1')
                        uv0_idx = prim['attributes'].get('TEXCOORD_0')
                        uv_idx = uv1_idx if uv1_idx is not None else uv0_idx
                        acc = accessors[uv_idx]
                        bv = buffer_views[acc['bufferView']]
                        byte_offset = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
                        uvs = np.frombuffer(bin_data[byte_offset:byte_offset + cnt * 8], dtype=np.float32).reshape(-1, 2)

                        pos_bv = buffer_views[accessors[pos_acc_idx]['bufferView']]
                        pos_offset = pos_bv.get('byteOffset', 0) + accessors[pos_acc_idx].get('byteOffset', 0)
                        positions = np.frombuffer(bin_data[pos_offset:pos_offset + cnt * 12], dtype=np.float32).reshape(-1, 3)
                        break
                if positions is not None:
                    break
        except Exception as err:
            print(f"[deformers] Error loading head rig data: {err}")

    _HEAD_RIG_CACHE[key] = (positions, uvs, vids)
    return positions, uvs, vids


def extract_game_modifiers(game_dir: str, modifiers: list, gender: str = 'female', rig_id: str = None, physique_info: dict = None, is_beast_werewolf: bool = False) -> dict:
    """
    Extracts and aggregates in-game (vanilla EA) BOND bone deltas and DMAP/BGEO vertex deltas
    for the given list of Sim modifiers from a household Tray Sim.
    """
    rig_key_norm = str(rig_id or '').lower().strip()
    is_animal = rig_key_norm in _ANIMAL_RIGS

    fat_val = 0.0
    fit_val = 0.0
    fat_pos = 0.0
    fat_neg = 0.0
    fit_pos = 0.0
    fit_neg = 0.0
    if isinstance(physique_info, dict):
        try:
            fat_val = float(physique_info.get('fat') or 0.0)
        except Exception:
            fat_val = 0.0
        try:
            fit_val = float(physique_info.get('fit') or 0.0)
        except Exception:
            fit_val = 0.0
        try:
            fat_pos = float(physique_info.get('fatPos')) if physique_info.get('fatPos') is not None else max(0.0, fat_val)
        except Exception:
            fat_pos = max(0.0, fat_val)
        try:
            fat_neg = float(physique_info.get('fatNeg')) if physique_info.get('fatNeg') is not None else max(0.0, -fat_val)
        except Exception:
            fat_neg = max(0.0, -fat_val)
        try:
            fit_pos = float(physique_info.get('fitPos')) if physique_info.get('fitPos') is not None else max(0.0, fit_val)
        except Exception:
            fit_pos = max(0.0, fit_val)
        try:
            fit_neg = float(physique_info.get('fitNeg')) if physique_info.get('fitNeg') is not None else max(0.0, -fit_val)
        except Exception:
            fit_neg = max(0.0, -fit_val)

    has_phys_weight = (
        abs(fat_val) > 0.005 or abs(fit_val) > 0.005 or
        fat_pos > 0.005 or fat_neg > 0.005 or fit_pos > 0.005 or fit_neg > 0.005
    )
    if not modifiers and not has_phys_weight and not is_beast_werewolf:
        return {'success': True, 'boneDeltas': [], 'hasBgeo': False, 'bgeo': None, 'hasDmaps': False, 'dmaps': []}

    with _GAME_DEFORMER_LOCK:
        if not _GAME_DEFORMER_INDEX:
            _build_game_deformer_index(game_dir)

    if is_animal:
        positions, uvs, vids = None, None, None
        rig_key = rig_key_norm
    else:
        positions, uvs, vids = get_head_mesh_rig_data(gender)
        rig_key = 'male' if str(gender).lower() in ('male', 'ym') else 'female'

    items = []
    seen_item_ids = set()
    for m in (modifiers or []):
        if isinstance(m, dict):
            if m.get('enabled') is False:
                continue
            raw_inst = m.get('instanceHex') or m.get('instance') or 0
            val = float(m.get('value', 1.0))
        else:
            raw_inst = m
            val = 1.0
        try:
            if isinstance(raw_inst, str):
                i_val = int(raw_inst.lower().replace('0x', ''), 16)
            else:
                i_val = int(raw_inst)
            items.append((i_val, val))
            seen_item_ids.add(i_val)
        except Exception:
            pass

    if is_beast_werewolf and not is_animal:
        # GP12 Beast Form body sculpt SimModifier (chest/back/shoulders/arms/legs werewolf proportions)
        wolf_body_sm = 0x1b64db515987462e if rig_key == 'male' else 0x86293b188e97bad1
        if wolf_body_sm not in seen_item_ids and wolf_body_sm in _GAME_SIM_MODIFIERS:
            items.append((wolf_body_sm, 1.0))
            seen_item_ids.add(wolf_body_sm)

    bone_scale_deltas = {}
    bone_trans_deltas = {}
    bone_rot_deltas = {}
    bone_hash_map = {}
    num_head_verts = len(positions) if positions is not None else 0
    total_head_deltas = np.zeros((num_head_verts, 3), dtype=np.float32) if num_head_verts > 0 else None
    has_bgeo = False
    beast_head_deltas = np.zeros((1650, 3), dtype=np.float32)
    has_beast_bgeo = False

    def apply_bond(b_inst, val):
        if b_inst not in _PARSED_GAME_BONDS and b_inst in _GAME_DEFORMER_INDEX:
            p_path, e_type = _GAME_DEFORMER_INDEX[b_inst]
            if e_type == 0x0355E0A6:
                try:
                    pkg = dbpf.open_package(p_path)
                    e = next(x for x in pkg.entries if x.key.type == 0x0355E0A6 and x.key.instance == b_inst)
                    _PARSED_GAME_BONDS[b_inst] = parse_bond_resource(pkg.read(e))
                except Exception:
                    pass
        if b_inst in _PARSED_GAME_BONDS:
            for b in _PARSED_GAME_BONDS[b_inst]:
                bn = b['boneName']
                if bn not in bone_scale_deltas:
                    bone_scale_deltas[bn] = [0.0, 0.0, 0.0]
                    bone_trans_deltas[bn] = [0.0, 0.0, 0.0]
                    bone_rot_deltas[bn] = [0.0, 0.0, 0.0, 1.0]
                    if b.get('boneHash'):
                        bone_hash_map[bn] = b['boneHash']
                bone_scale_deltas[bn][0] += b['scale'][0] * val
                bone_scale_deltas[bn][1] += b['scale'][1] * val
                bone_scale_deltas[bn][2] += b['scale'][2] * val
                bone_trans_deltas[bn][0] += b['translation'][0] * val
                bone_trans_deltas[bn][1] += b['translation'][1] * val
                bone_trans_deltas[bn][2] += b['translation'][2] * val
                r = b.get('rotation')
                if r and (abs(r[0]) + abs(r[1]) + abs(r[2]) > 1e-6):
                    q_scaled = _quat_scale_angle(r, val)
                    bone_rot_deltas[bn] = _quat_norm(_quat_mul(bone_rot_deltas[bn], q_scaled))

    def apply_bgeo(bg_inst, val):
        nonlocal has_bgeo, has_beast_bgeo
        if bg_inst not in _PARSED_GAME_BGEOS and bg_inst in _GAME_DEFORMER_INDEX:
            p_path, e_type = _GAME_DEFORMER_INDEX[bg_inst]
            if e_type == 0x067CAA11:
                try:
                    pkg = dbpf.open_package(p_path)
                    e = next(x for x in pkg.entries if x.key.type == 0x067CAA11 and x.key.instance == bg_inst)
                    bg = parse_bgeo_resource(pkg.read(e))
                    if bg:
                        d_raw = zlib.decompress(base64.b64decode(bg['deltas_b64']))
                        arr = np.frombuffer(d_raw, dtype=np.float32).reshape(-1, 3)
                        idx_base = bg.get('indexBase', 0)
                        path_parts = [p.lower() for p in p_path.replace('\\', '/').split('/')]
                        # GP12 Werewolf Beast head BGEOs (1650 verts) target a different head topology than Woman/Man (0..1492)
                        is_werewolf_head = ('gp12' in path_parts) or (idx_base == 0 and len(arr) == 1650)
                        _PARSED_GAME_BGEOS[bg_inst] = (arr, idx_base, is_werewolf_head)
                except Exception:
                    pass
        if bg_inst in _PARSED_GAME_BGEOS:
            cached_bg = _PARSED_GAME_BGEOS[bg_inst]
            if len(cached_bg) >= 3:
                arr, idx_base, is_werewolf_head = cached_bg[0], cached_bg[1], cached_bg[2]
            else:
                arr, idx_base = cached_bg[0], cached_bg[1]
                is_werewolf_head = (idx_base == 0 and len(arr) == 1650)
            if is_werewolf_head:
                end_idx = min(1650, idx_base + len(arr))
                if idx_base >= 0 and end_idx > idx_base:
                    beast_head_deltas[idx_base:end_idx] += arr[:end_idx - idx_base] * val
                    has_beast_bgeo = True
                return
            if total_head_deltas is None or vids is None:
                return
            arr_len = len(arr)
            for vi, vid in enumerate(vids):
                if idx_base <= vid < idx_base + arr_len:
                    total_head_deltas[vi] += arr[vid - idx_base] * val
                    has_bgeo = True

    game_dmaps = []

    def apply_dmap(d_inst, val):
        nonlocal has_bgeo
        if not is_animal and (total_head_deltas is None or uvs is None or positions is None):
            return
        cache_key = (d_inst, rig_key)
        if cache_key not in _PARSED_GAME_DMAP_SAMPLES:
            pkg_path, e_type = _GAME_DEFORMER_INDEX.get(d_inst, (None, None))
            if not pkg_path or e_type != 0xDB43E069:
                _PARSED_GAME_DMAP_SAMPLES[cache_key] = (None, None, None)
                return
            try:
                pkg = dbpf.open_package(pkg_path)
                e = next((x for x in pkg.entries if x.key.type == 0xDB43E069 and x.key.instance == d_inst), None)
                if not e:
                    _PARSED_GAME_DMAP_SAMPLES[cache_key] = (None, None, None)
                    return
                dm = decode_dmap_ts4morphmaker(pkg.read(e))
                # Only apply shape DMAPs (shape_normals == 0); shape_normals == 1 holds surface normal deltas.
                if not dm or dm.get('shape_normals', 0) != 0:
                    _PARSED_GAME_DMAP_SAMPLES[cache_key] = (None, None, None)
                    return
                if not is_animal and total_head_deltas is not None and uvs is not None and positions is not None:
                    d_raw = zlib.decompress(base64.b64decode(dm['grid_b64']))
                    grid = np.frombuffer(d_raw, dtype=np.float32).reshape(dm['height'], dm['width'], 3)
                    cols = np.floor(np.abs(dm['map_w'] * uvs[:, 0]) - dm['min_col'] - 0.5).astype(np.int32)
                    rows = np.floor(dm['map_h'] * uvs[:, 1] - dm['min_row'] - 0.5).astype(np.int32)
                    valid = (cols >= 0) & (cols < dm['width']) & (rows >= 0) & (rows < dm['height'])
                    if np.any(valid):
                        v_idx = np.where(valid)[0]
                        dxyz = grid[rows[v_idx], cols[v_idx]].copy()
                        neg_x = uvs[v_idx, 0] < 0
                        dxyz[neg_x, 0] = -dxyz[neg_x, 0]
                        _PARSED_GAME_DMAP_SAMPLES[cache_key] = (v_idx, dxyz, dm)
                    else:
                        _PARSED_GAME_DMAP_SAMPLES[cache_key] = (None, None, dm)
                else:
                    _PARSED_GAME_DMAP_SAMPLES[cache_key] = (None, None, dm)
            except Exception:
                _PARSED_GAME_DMAP_SAMPLES[cache_key] = (None, None, None)

        v_idx, dxyz, dm_obj = _PARSED_GAME_DMAP_SAMPLES[cache_key]
        if v_idx is not None and len(v_idx) > 0 and total_head_deltas is not None:
            total_head_deltas[v_idx] -= dxyz * val
            has_bgeo = True
        if dm_obj is not None:
            game_dmaps.append({
                'dmap': dm_obj,
                'strength': val
            })

    for inst, val in items:
        if inst in _GAME_SIM_MODIFIERS:
            sinfo = _GAME_SIM_MODIFIERS[inst]
            for b in sinfo.get('bonds', []):
                apply_bond(b, val)
            for bg in sinfo.get('bgeos', []):
                apply_bgeo(bg, val)
            for dm in sinfo.get('dmaps', []):
                apply_dmap(dm, val)
        elif inst in _GAME_SCULPTS:
            sinfo = _GAME_SCULPTS[inst]
            for b in sinfo.get('bonds', []):
                apply_bond(b, val)
            for bg in sinfo.get('bgeos', []):
                apply_bgeo(bg, val)
            for dm in sinfo.get('dmaps', []):
                apply_dmap(dm, val)
        elif inst in _GAME_DEFORMER_INDEX:
            _, e_type = _GAME_DEFORMER_INDEX[inst]
            if e_type == 0x0355E0A6:
                apply_bond(inst, val)
            elif e_type == 0x067CAA11:
                apply_bgeo(inst, val)
            elif e_type == 0xDB43E069:
                apply_dmap(inst, val)

    if has_phys_weight:
        if is_animal:
            phys_map = _ANIMAL_PHYSIQUE_MODIFIERS.get(rig_key_norm)
        else:
            phys_map = _HUMAN_PHYSIQUE_MODIFIERS.get(rig_key_norm) or _HUMAN_PHYSIQUE_MODIFIERS.get('ym' if rig_key == 'male' else 'yf')
        if phys_map:
            def _apply_physique_mod(sm_inst, val, fallback_dmap=None, dmap_mult=1.0):
                if sm_inst and sm_inst not in seen_item_ids and sm_inst in _GAME_SIM_MODIFIERS:
                    sinfo = _GAME_SIM_MODIFIERS[sm_inst]
                    for b in sinfo.get('bonds', []):
                        apply_bond(b, val)
                    for bg in sinfo.get('bgeos', []):
                        apply_bgeo(bg, val)
                    for dm in sinfo.get('dmaps', []):
                        apply_dmap(dm, val * dmap_mult)
                elif fallback_dmap and fallback_dmap not in seen_item_ids:
                    apply_dmap(fallback_dmap, val * dmap_mult)

            if fat_pos > 0.005 and (phys_map.get('fat') or phys_map.get('fat_dmap')):
                _apply_physique_mod(
                    phys_map.get('fat'),
                    min(1.0, fat_pos),
                    fallback_dmap=phys_map.get('fat_dmap'),
                    dmap_mult=phys_map.get('fat_dmap_mult', 1.0),
                )
            if fat_neg > 0.005:
                lean_sms = phys_map.get('lean', [])
                lean_dms = phys_map.get('lean_dmaps', [])
                count_lean = max(len(lean_sms), len(lean_dms))
                for idx_l in range(count_lean):
                    lean_id = lean_sms[idx_l] if idx_l < len(lean_sms) else None
                    fb = lean_dms[idx_l] if idx_l < len(lean_dms) else None
                    _apply_physique_mod(lean_id, min(1.0, fat_neg), fallback_dmap=fb, dmap_mult=1.0)
            if fit_pos > 0.005 and (phys_map.get('fit') or phys_map.get('fit_dmap')):
                _apply_physique_mod(
                    phys_map.get('fit'),
                    min(1.0, fit_pos),
                    fallback_dmap=phys_map.get('fit_dmap'),
                    dmap_mult=1.0,
                )
            if fit_neg > 0.005 and (phys_map.get('bony') or phys_map.get('bony_dmap')):
                _apply_physique_mod(
                    phys_map.get('bony'),
                    min(1.0, fit_neg),
                    fallback_dmap=phys_map.get('bony_dmap'),
                    dmap_mult=1.0,
                )

    combined_bones = []
    for bname, s_vec in bone_scale_deltas.items():
        t_vec = bone_trans_deltas[bname]
        r_vec = bone_rot_deltas[bname]
        combined_bones.append({
            'boneName': bname,
            'boneHash': bone_hash_map.get(bname, ''),
            'scale': [round(s_vec[0], 5), round(s_vec[1], 5), round(s_vec[2], 5)],
            'translation': [round(t_vec[0], 5), round(t_vec[1], 5), round(t_vec[2], 5)],
            'rotation': [round(r_vec[0], 5), round(r_vec[1], 5), round(r_vec[2], 5), round(r_vec[3], 5)],
        })

    bgeo_obj = None
    if has_bgeo and total_head_deltas is not None:
        comp = zlib.compress(total_head_deltas.tobytes(), level=6)
        bgeo_obj = {
            'numVertices': num_head_verts,
            'indexBase': 0,
            'isDirectVertexDeltas': True,
            'deltas_b64': base64.b64encode(comp).decode('ascii')
        }

    beast_bgeo_obj = None
    if has_beast_bgeo:
        comp_beast = zlib.compress(beast_head_deltas.tobytes(), level=6)
        beast_bgeo_obj = {
            'numVertices': 1650,
            'indexBase': 0,
            'isDirectVertexDeltas': False,
            'isBeastHead': True,
            'deltas_b64': base64.b64encode(comp_beast).decode('ascii')
        }

    return {
        'success': True,
        'boneDeltas': combined_bones,
        'hasBgeo': has_bgeo,
        'bgeo': bgeo_obj,
        'hasBeastBgeo': has_beast_bgeo,
        'beastBgeo': beast_bgeo_obj,
        'hasDmaps': bool(game_dmaps),
        'dmaps': game_dmaps
    }
