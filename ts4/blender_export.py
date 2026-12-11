"""
ts4.blender_export — Экспорт выбранного сима и наряда в форматы Blender (GLB, glTF, OBJ)
с применёнными деформаторами (BGEO, DMAP, кости), сшитыми швами и HQ PBR-текстурами.
"""

import base64
import colorsys
import io
import json
import math
import os
import re
import struct
import zlib
from collections import OrderedDict

import numpy as np
from PIL import Image

from . import dbpf, deformers, gameindex, modinfo, skintones, ww_anatomy
from .merge import MANIFEST_TYPE, parse_merge_manifest


# ============================ Matrix / Quaternion Helpers ============================

def _quat_to_mat4(q):
    """Converts [x, y, z, w] quaternion to a 4x4 float64 rotation matrix."""
    x, y, z, w = [float(v) for v in (q if q and len(q) == 4 else (0.0, 0.0, 0.0, 1.0))]
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n > 1e-12:
        x /= n; y /= n; z /= n; w /= n
    else:
        return np.eye(4, dtype=np.float64)
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return np.array([
        [1.0 - 2.0 * (yy + zz), 2.0 * (xy - wz),       2.0 * (xz + wy),       0.0],
        [2.0 * (xy + wz),       1.0 - 2.0 * (xx + zz), 2.0 * (yz - wx),       0.0],
        [2.0 * (xz - wy),       2.0 * (yz + wx),       1.0 - 2.0 * (xx + yy), 0.0],
        [0.0,                   0.0,                   0.0,                   1.0],
    ], dtype=np.float64)


def _mat3_to_quat(R):
    """Converts a 3x3 orthonormal proper rotation matrix to [x, y, z, w] quaternion."""
    m00, m01, m02 = float(R[0, 0]), float(R[0, 1]), float(R[0, 2])
    m10, m11, m12 = float(R[1, 0]), float(R[1, 1]), float(R[1, 2])
    m20, m21, m22 = float(R[2, 0]), float(R[2, 1]), float(R[2, 2])
    trace = m00 + m11 + m22
    if trace > 0.0:
        s = 0.5 / math.sqrt(trace + 1.0)
        w = 0.25 / s
        x = (m21 - m12) * s
        y = (m02 - m20) * s
        z = (m10 - m01) * s
    elif m00 > m11 and m00 > m22:
        s = 2.0 * math.sqrt(max(1e-12, 1.0 + m00 - m11 - m22))
        w = (m21 - m12) / s
        x = 0.25 * s
        y = (m01 + m10) / s
        z = (m02 + m20) / s
    elif m11 > m22:
        s = 2.0 * math.sqrt(max(1e-12, 1.0 + m11 - m00 - m22))
        w = (m02 - m20) / s
        x = (m01 + m10) / s
        y = 0.25 * s
        z = (m12 + m21) / s
    else:
        s = 2.0 * math.sqrt(max(1e-12, 1.0 + m22 - m00 - m11))
        w = (m10 - m01) / s
        x = (m02 + m20) / s
        y = (m12 + m21) / s
        z = 0.25 * s
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n > 1e-12:
        return [x / n, y / n, z / n, w / n]
    return [0.0, 0.0, 0.0, 1.0]


def _quat_mul(a, b):
    """Multiplies two quaternions [x, y, z, w]."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ]


def _quat_scale_angle(q, strength):
    """Scales quaternion rotation angle by strength (matching Three.js deformer logic)."""
    x, y, z, w = [float(v) for v in q]
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n <= 1e-12:
        return [0.0, 0.0, 0.0, 1.0]
    x /= n; y /= n; z /= n; w /= n
    if abs(strength - 1.0) <= 1e-4:
        return [x, y, z, w]
    if w < 0.0:
        x, y, z, w = -x, -y, -z, -w
    s = math.sqrt(x * x + y * y + z * z)
    if s <= 1e-6:
        return [0.0, 0.0, 0.0, 1.0]
    ang = 2.0 * math.atan2(s, max(-1.0, min(1.0, w))) * strength
    half = 0.5 * ang
    sh = math.sin(half) / s
    out = [x * sh, y * sh, z * sh, math.cos(half)]
    on = math.sqrt(sum(v * v for v in out))
    return [v / on for v in out] if on > 1e-12 else [0.0, 0.0, 0.0, 1.0]


def _trs_to_mat4(t, r, s):
    M = _quat_to_mat4(r)
    if s is not None:
        M[:, 0] *= float(s[0])
        M[:, 1] *= float(s[1])
        M[:, 2] *= float(s[2])
    if t is not None:
        M[0, 3] = float(t[0])
        M[1, 3] = float(t[1])
        M[2, 3] = float(t[2])
    return M


def _orthonormal_rot3(M3):
    """Projects a 3x3 matrix to the closest proper rotation matrix via SVD."""
    try:
        U, _, Vt = np.linalg.svd(M3)
        R = U @ Vt
        if np.linalg.det(R) < 0:
            U[:, -1] *= -1.0
            R = U @ Vt
        return R
    except Exception:
        return np.eye(3, dtype=np.float64)


# ============================ Classification Helpers ============================

_BASE_ANATOMY_RE = re.compile(r'^(?:y[mf]|c[fu]|p[fu]|i[fu])(?:head|teeth|eyeballs|eyes)(?:_|$)', re.I)


def _is_base_anatomical_item(item):
    if not item:
        return False
    if item.get('isHeadOverride') or item.get('isGeomOverride'):
        return False
    rel_p = str(item.get('relPath') or '')
    if rel_p and not rel_p.startswith('__game__/'):
        return False
    slot_code = int(item.get('slotCode') if item.get('slotCode') is not None else (item.get('bodyType') or -1))
    name = (item.get('modName') or item.get('name') or item.get('subModName') or '').lower()
    if slot_code == 3:
        return True
    if slot_code == 4 and any(k in name for k in ('teeth', 'зуб', 'head', 'голов', 'eyeball')):
        if 'preset' not in name and 'slider' not in name:
            return True
    return bool(_BASE_ANATOMY_RE.match(name))


def _get_clothing_category(item):
    if not item:
        return 'other'
    sc = item.get('slotCode') if item.get('slotCode') is not None else item.get('bodyType')
    sc = int(sc) if sc is not None else -1
    if sc == 2: return 'hair'
    if sc == 3: return 'head'
    if sc == 4: return 'face'
    if sc == 5: return 'fullbody'
    if sc == 6: return 'top'
    if sc == 7: return 'bottom'
    if sc == 8: return 'shoes'
    if sc == 28: return 'facial_hair'
    if sc == 37: return 'eyelashes'
    if sc in (10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 42, 43, 63, 73, 74, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111):
        return 'accessory'
    if sc == 1: return 'hat'
    if 78 <= sc <= 81: return 'body_hair'
    s = ((item.get('slotName') or '') + ' ' + (item.get('slotNameRu') or '') + ' ' + (item.get('bodyTypeName') or '') + ' ' + (item.get('name') or '')).lower()
    if 'wing' in s or 'крыл' in s: return 'wings'
    if 'fullbody' in s or 'платье' in s or 'костюм' in s or 'наряд' in s: return 'fullbody'
    if 'top' in s or 'верх' in s: return 'top'
    if 'bottom' in s or 'низ' in s: return 'bottom'
    if 'shoe' in s or 'обув' in s or 'feet' in s: return 'shoes'
    if 'eyelash' in s or 'mascara' in s or 'ресниц' in s: return 'eyelashes'
    if 'facialhair' in s or 'beard' in s or 'бород' in s: return 'facial_hair'
    if 'hair' in s or 'причес' in s or 'причёс' in s: return 'hair'
    if 'hat' in s or 'шляп' in s: return 'hat'
    return 'accessory'


def _is_eye_or_contacts_item(item, part_json=None):
    sc = int((item.get('slotCode') if item.get('slotCode') is not None else item.get('bodyType')) or (part_json.get('bodyType') if part_json else None) or -1)
    if sc in (35, 63):
        return True
    slot_name = (
        (item.get('slotName') or '') + ' ' +
        (item.get('bodyTypeName') or '') + ' ' +
        (item.get('slotNameRu') or '') + ' ' +
        ((part_json.get('bodyTypeName') or '') if part_json else '') + ' ' +
        ((part_json.get('bodyTypeLabel') or '') if part_json else '')
    ).lower()
    if any(k in slot_name for k in ('eyecolor', 'occulteyecolor', 'occult_eye_color', 'цвет глаз')):
        return True
    if sc == 3 or bool(item.get('isHeadOverride') or item.get('isGeomOverride')):
        return False
    name_str = (
        (item.get('modName') or '') + ' ' +
        (item.get('name') or '') + ' ' +
        (item.get('relPath') or '') + ' ' +
        (item.get('subModName') or '') + ' ' +
        (item.get('packageFile') or '') + ' ' +
        ((part_json.get('name') or '') if part_json else '')
    ).lower()
    if re.search(r'heterochromia|sclera|eyecolor|eye_color|eye-color|contactlens|eyeoverlay|eye_overlay|blendeyes|defaulteyes|глаз|линз', name_str, re.I):
        return True
    if re.search(r'(?:^|[^a-z])(?:contacts?|lenses)(?:[^a-z]|$)', name_str, re.I):
        return True
    if re.search(r'(?:eyes)(?![a-z])', name_str, re.I) and not re.search(
        r'(?:undereye|under_eye|under-eye|puffy.?eye|sunken.?eye|hooded.?eye|tired.?eye|eye.?bag|eye.?lid|eye.?crease|eye.?fold|eye.?wrinkle|eye.?corner)',
        name_str, re.I
    ):
        return True
    return False


def _should_blend_with_skin(item, part_json=None):
    sc = int((item.get('slotCode') if item.get('slotCode') is not None else item.get('bodyType')) or (part_json.get('bodyType') if part_json else None) or -1)
    if sc in (2, 13, 28, 34, 36, 37, 42, 75, 35, 63, 60) or (29 <= sc <= 33) or (78 <= sc <= 81):
        return False
    if _is_eye_or_contacts_item(item, part_json):
        return False
    comp_method = int(part_json.get('compositionMethod') if (part_json and part_json.get('compositionMethod') is not None) else (item.get('compositionMethod') if item.get('compositionMethod') is not None else -1))
    if comp_method in (1, 3) and sc in (3, 4, 5, 6, 7, 8):
        return True
    name_str = ((item.get('modName') or '') + ' ' + (item.get('name') or '') + ' ' + (item.get('relPath') or '') + ' ' + (item.get('subModName') or '') + ' ' + (item.get('slotName') or '') + ' ' + (item.get('bodyTypeName') or '')).lower()
    if sc in (3, 4, 5, 6, 7, 8) and re.search(r'_nude\b|nudetop|nudebottom|nudeshoes|nudebody|top_nude|bottom_nude|shoes_nude|body_nude|_naked\b|bodeii|alluredr|allureacc|default[\s_-]*(?:male|female|m|f)[\s_-]*(?:top|bottom|body|feet|shoes)', name_str):
        return True
    if sc in (5, 6, 7, 8):
        return False
    if re.search(r'(?:^|[^a-z])teeth(?:[^a-z]|$)|зуб', name_str, re.I):
        return False
    if re.search(r'\b(?:gloves?|garters?|harness|armband|legband|anklet|socks?|tights?|stockings?|legwarmers?)\b|garter|подвязк|портуп|перчат|носк|колгот|чулк', name_str):
        return False
    is_colored_cosmetic = bool(re.search(r'(?:blush|highlight|skintint|skin_tint|skin-tint|\btan\b)', name_str))
    is_skin_tattoo = (45 <= sc <= 54) and not is_colored_cosmetic and bool(re.search(r'(?:skinblend|skin_blend|skin[\s_-]*overlay|skin[\s_-]*detail|body[\s_-]*overlay|_skin_|^skin[\s_-])', name_str)) and not bool(re.search(r'eyecolor|eyes|contact|teeth|eyebrow|lipstick|blush|mascara|lash|глаз|линз|зуб', name_str))
    if not is_skin_tattoo and ((45 <= sc <= 54) or sc in (113, 73, 74) or is_colored_cosmetic or 'tattoo' in name_str or 'tatoo' in name_str or 'тату' in name_str):
        return False
    return True


def _overlay_priority(item, part_json=None):
    sc = int((item.get('slotCode') if item.get('slotCode') is not None else item.get('bodyType')) or ((part_json.get('bodyType') or -1) if part_json else -1))
    slot_name = ((item.get('slotName') or '') + ' ' + (item.get('bodyTypeName') or '') + ' ' + ((part_json.get('bodyTypeName') or '') if part_json else '')).lower()
    name_str = ((item.get('modName') or '') + ' ' + (item.get('name') or '') + ' ' + (item.get('relPath') or '') + ' ' + (item.get('subModName') or '')).lower()
    is_body_scar = ('bodyscar' in slot_name or (82 <= sc <= 87))
    is_skin_tat = not is_body_scar and (45 <= sc <= 54) and not bool(re.search(r'(?:blush|highlight|skintint|skin_tint|skin-tint|\btan\b)', name_str)) and bool(re.search(r'skinblend|skin_blend|skin[\s_-]*overlay|skin[\s_-]*detail|body[\s_-]*overlay', name_str))
    is_eye_ov = _is_eye_or_contacts_item(item, part_json)
    is_body_cosmetic = (
        not is_body_scar
        and not is_eye_ov
        and (sc in (32, 77) or (45 <= sc <= 54) or (38 <= sc <= 44) or (55 <= sc <= 58) or (64 <= sc <= 72) or (91 <= sc <= 100))
        and bool(re.search(r'(?:body[\s_-]*blush|body[\s_-]*highlight|skin[\s_-]*tint|cleavage|body[\s_-]*overlay|body[\s_-]*blend|skin[\s_-]*overlay|skin[\s_-]*blend|skin[\s_-]*detail|abs[\s_-]*overlay|torso[\s_-]*overlay|\btan\b)', name_str))
        and not bool(re.search(r'\b(?:teeth|eyebrow|eyeshadow|eyeliner|lipstick|mascara|lash)\b|зуб', name_str))
    )
    is_tattoo = not is_body_scar and not is_eye_ov and not is_skin_tat and not is_body_cosmetic and ((45 <= sc <= 54) or sc == 113 or 'tattoo' in slot_name or 'тату' in slot_name or 'tattoo' in name_str or 'tatoo' in name_str or 'тату' in name_str)
    is_nipple_blush = not is_body_scar and not is_tattoo and bool(re.search(r'nipple[\s_-]*blush|areola[\s_-]*blush', name_str))
    is_chest_detail = not is_body_scar and not is_tattoo and not is_nipple_blush and (sc == 96 or 'molechestupper' in slot_name or bool(re.search(r'nipple|areola|snipples|wgnipples', name_str)))
    is_body_ov = not is_body_scar and not is_tattoo and not is_eye_ov and not is_chest_detail and not is_nipple_blush and (is_skin_tat or is_body_cosmetic or sc in (58, 116, 3, 4, 5) or any(k in name_str for k in ('skinoverlay', 'bodyoverlay', 'skinblend', 'bodyblend', 'bodyblush', 'body_blush', 'body blush', 'body-blush', 'body_highlight', 'body highlight', 'body-highlight', 'skintint', 'skin_tint', 'skin-tint', 'cleavage')))
    is_named_skin = not is_body_scar and not is_tattoo and not is_eye_ov and not is_chest_detail and not is_nipple_blush and any(k in name_str for k in ('skintone', 'complexion', 'faceblend', 'skin_', '_skin', 'northernsiberia', 'obscurus', 'simandy', 'skinblend'))
    is_makeup = (29 <= sc <= 34) or sc == 37 or any(k in name_str for k in ('lipstick', 'eyeshadow', 'eyeliner', 'blush', 'eyebrow', 'contour'))
    base_p = 220
    if is_eye_ov: base_p = 650 if sc in (35, 63) else 660
    elif is_nipple_blush: base_p = 295
    elif is_chest_detail: base_p = 280
    elif sc in (3, 4, 5, 58, 116) or is_skin_tat: base_p = 50
    elif is_body_cosmetic: base_p = 65
    elif sc in (38, 39, 44, 55, 56, 57, 64, 65, 66, 67, 68, 69, 70, 71, 72, 77, 89): base_p = 120
    elif is_body_scar: base_p = 350
    elif is_tattoo: base_p = 450
    elif 78 <= sc <= 81: base_p = 580
    elif sc in (35, 63, 34, 60): base_p = 650
    elif sc in (36, 42) or 'sock' in slot_name or 'tight' in slot_name or 'носк' in slot_name or 'колгот' in slot_name: base_p = 700
    elif 29 <= sc <= 33: base_p = 750
    if not is_eye_ov and not is_chest_detail and not is_nipple_blush:
        if (is_body_ov or is_named_skin) and (is_body_cosmetic or not is_makeup) and base_p > 80:
            base_p = min(base_p, 80)
        if sc == 38 or 'skin_overlay' in name_str or '_overlay' in name_str:
            base_p = min(base_p, 75)
    return base_p


def _overlay_group(item, part_json=None):
    sc = int((item.get('slotCode') if item.get('slotCode') is not None else item.get('bodyType')) or (part_json.get('bodyType') if part_json else None) or -1)
    if 78 <= sc <= 81:
        return 'bodyHair'
    if (29 <= sc <= 34) or sc in (35, 63):
        return 'makeup'
    if (45 <= sc <= 54) or sc == 113 or (82 <= sc <= 87):
        return 'tattoos'
    return 'skin'


def _safe_name(s, fallback='Mesh'):
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '_', str(s or '')).strip(' ._-')
    cleaned = re.sub(r'\s+', '_', cleaned)
    return cleaned[:48] if cleaned else fallback


# ============================ Rig & Mesh Loaders ============================

def _read_glb_rig(glb_path, head_vids_path=None):
    """Loads base meshes and full joint skeleton from Man.glb / Woman.glb."""
    with open(glb_path, 'rb') as f:
        data = f.read()
    magic, ver, _ = struct.unpack_from('<III', data, 0)
    if magic != 0x46546C67:
        raise ValueError(f'Invalid GLB: {glb_path}')
    jlen, _ = struct.unpack_from('<II', data, 12)
    gltf = json.loads(data[20:20 + jlen].decode('utf-8'))
    boff = 20 + jlen
    blen, _ = struct.unpack_from('<II', data, boff)
    bin_data = data[boff + 8:boff + 8 + blen]

    def read_acc(idx):
        acc = gltf['accessors'][idx]
        bv = gltf['bufferViews'][acc['bufferView']]
        off = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
        ncomp = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}[acc['type']]
        ct = acc['componentType']
        dt = {5126: np.float32, 5123: np.uint16, 5121: np.uint8, 5125: np.uint32}[ct]
        sz = np.dtype(dt).itemsize
        stride = bv.get('byteStride', ncomp * sz)
        cnt = acc['count']
        if stride == ncomp * sz:
            return np.frombuffer(bin_data, dtype=dt, count=cnt * ncomp, offset=off).reshape(cnt, ncomp).copy()
        out = np.empty((cnt, ncomp), dtype=dt)
        fmt = '<%d%s' % (ncomp, {5126: 'f', 5123: 'H', 5121: 'B', 5125: 'I'}[ct])
        for i in range(cnt):
            out[i] = struct.unpack_from(fmt, bin_data, off + i * stride)
        return out

    head_vids = None
    if head_vids_path and os.path.isfile(head_vids_path):
        with open(head_vids_path, 'r', encoding='utf-8') as vf:
            head_vids = json.load(vf)

    nodes = gltf['nodes']
    skin = gltf['skins'][0]
    joint_node_indices = list(skin['joints'])
    node_to_joint = {ni: ji for ji, ni in enumerate(joint_node_indices)}
    parent_of_node = {}
    for pi, nd in enumerate(nodes):
        for ch in nd.get('children', []):
            parent_of_node[ch] = pi

    bones = []
    for ji, ni in enumerate(joint_node_indices):
        nd = nodes[ni]
        p_ni = parent_of_node.get(ni)
        p_ji = node_to_joint.get(p_ni, -1) if p_ni is not None else -1
        bones.append({
            'name': nd.get('name', f'bone_{ji}'),
            'parent': p_ji,
            'pos': [float(x) for x in (nd.get('translation') or [0.0, 0.0, 0.0])],
            'quat': [float(x) for x in (nd.get('rotation') or [0.0, 0.0, 0.0, 1.0])],
            'scale': [float(x) for x in (nd.get('scale') or [1.0, 1.0, 1.0])],
        })

    ibms_flat = read_acc(skin['inverseBindMatrices']).astype(np.float64)
    ibms_row = np.transpose(ibms_flat.reshape(-1, 4, 4), (0, 2, 1)).copy()

    # Compute bind world matrices from full GLB node graph (to preserve ancestor root transform)
    glb_world = {}
    def _get_glb_world(ni):
        if ni in glb_world:
            return glb_world[ni]
        nd = nodes[ni]
        loc = _trs_to_mat4(nd.get('translation'), nd.get('rotation'), nd.get('scale'))
        w = (_get_glb_world(parent_of_node[ni]) @ loc) if ni in parent_of_node else loc
        glb_world[ni] = w
        return w

    bind_worlds = [_get_glb_world(ni) for ni in joint_node_indices]
    # Ensure root joint carries world offset if parent in GLB was non-joint node
    for ji, ni in enumerate(joint_node_indices):
        if bones[ji]['parent'] == -1:
            W = bind_worlds[ji]
            bones[ji]['pos'] = [float(W[0, 3]), float(W[1, 3]), float(W[2, 3])]
            bones[ji]['scale'] = [float(np.linalg.norm(W[:3, c])) for c in range(3)]
            R = W[:3, :3].copy()
            for c in range(3):
                if bones[ji]['scale'][c] > 1e-8:
                    R[:, c] /= bones[ji]['scale'][c]
            bones[ji]['quat'] = _mat3_to_quat(R)

    node_for_mesh = {}
    for nd in nodes:
        if 'mesh' in nd:
            node_for_mesh[nd['mesh']] = nd.get('name', '')

    base_meshes = []
    for mi, m in enumerate(gltf['meshes']):
        prim = m['primitives'][0]
        attrs = prim['attributes']
        pos = read_acc(attrs['POSITION']).astype(np.float32)
        nrm = read_acc(attrs['NORMAL']).astype(np.float32) if 'NORMAL' in attrs else np.zeros_like(pos)
        uv0 = read_acc(attrs['TEXCOORD_0']).astype(np.float32) if 'TEXCOORD_0' in attrs else np.zeros((len(pos), 2), dtype=np.float32)
        uv2 = read_acc(attrs['TEXCOORD_1']).astype(np.float32) if 'TEXCOORD_1' in attrs else None
        idx = read_acc(prim['indices']).reshape(-1).astype(np.uint32)
        si = read_acc(attrs['JOINTS_0']).astype(np.uint16) if 'JOINTS_0' in attrs else None
        sw = read_acc(attrs['WEIGHTS_0']).astype(np.float32) if 'WEIGHTS_0' in attrs else None

        nname = node_for_mesh.get(mi, m.get('name', f'part_{mi}'))
        low_n = nname.lower()
        vc = len(pos)
        is_eye_or_teeth = ('teeth' in low_n or 'eye' in low_n or (low_n.startswith('head') and vc < 400))
        is_head = (not is_eye_or_teeth) and (low_n in ('head', 'head_2') or (1400 <= vc <= 1700))

        base_meshes.append({
            'name': nname,
            'baseName': nname,
            'isBase': True,
            'isHead': is_head,
            'isEyeOrTeeth': is_eye_or_teeth,
            'isOverlay': False,
            'positions': pos,
            'bindPositions': pos.copy(),
            'normals': nrm,
            'uvs': uv0,
            'uvIsGltf': True,
            'morphUv': uv2 if uv2 is not None else uv0.copy(),
            'hasRealUv2': uv2 is not None,
            'vertexIds': head_vids if is_head else None,
            'indices': idx,
            'skinIndices': si,
            'skinWeights': sw,
            'groups': [{'start': 0, 'count': len(idx), 'materialIndex': 0}],
            'materials': [{'shader': 'Phong' if is_eye_or_teeth else 'SimSkin', 'isSkin': not is_eye_or_teeth, 'isGlass': False, 'transparent': False}],
            'textures': {},
            'category': 'head' if is_head else ('face' if is_eye_or_teeth else low_n),
        })

    return {
        'rigId': 'ym' if 'Man.glb' in os.path.basename(glb_path) else 'yf',
        'bones': bones,
        'bindWorlds': bind_worlds,
        'ibmsRow': ibms_row,
        'meshes': base_meshes,
        'defaultSkinRel': 'skin/HumanSkinMale.webp' if 'Man.glb' in os.path.basename(glb_path) else 'skin/HumanSkinFemale.webp',
    }


def _read_rig_mesh(mp):
    """Reads either a ZSRM v1 binary rig mesh (.bin) or legacy JSON rig mesh."""
    if mp.lower().endswith('.bin'):
        with open(mp, 'rb') as f:
            data = f.read()
        if data[:4] != b'ZSRM':
            raise ValueError(f'Invalid ZSRM rig mesh header: {mp}')
        hdr_len = struct.unpack('<I', data[4:8])[0]
        hdr = json.loads(data[8:8 + hdr_len].decode('utf-8'))
        off = (8 + hdr_len + 3) & ~3
        vc = int(hdr.get('vc', 0))
        ic = int(hdr.get('ic', 0))
        out = {
            'vertexCount': vc,
            'faceCount': ic // 3,
        }
        if 'bones' in hdr:
            out['bones'] = hdr['bones']
        if 'boneNames' in hdr:
            out['boneNames'] = hdr['boneNames']
        if 'bounds' in hdr:
            out['bounds'] = hdr['bounds']

        out['positions'] = np.frombuffer(data, dtype='<f4', count=vc * 3, offset=off).copy()
        off += vc * 12
        if hdr.get('hasNormals'):
            out['normals'] = np.frombuffer(data, dtype='<f4', count=vc * 3, offset=off).copy()
            off += vc * 12
        else:
            out['normals'] = None
        if hdr.get('hasUvs'):
            out['uvs'] = np.frombuffer(data, dtype='<f4', count=vc * 2, offset=off).copy()
            off += vc * 8
        else:
            out['uvs'] = None
        if hdr.get('hasUv2s'):
            out['uv2s'] = np.frombuffer(data, dtype='<f4', count=vc * 2, offset=off).copy()
            off += vc * 8
        else:
            out['uv2s'] = None
        if ic > 0:
            id_type = hdr.get('idxType', 'u16')
            id_dt = '<u2' if id_type == 'u16' else '<u4'
            id_sz = 2 if id_type == 'u16' else 4
            out['indices'] = np.frombuffer(data, dtype=id_dt, count=ic, offset=off).copy()
            off += ic * id_sz
            off = (off + 3) & ~3
        else:
            out['indices'] = np.zeros(0, dtype=np.uint32)
        if hdr.get('hasSkin'):
            out['skinWeights'] = np.frombuffer(data, dtype='<f4', count=vc * 4, offset=off).copy()
            off += vc * 16
            si_type = hdr.get('skinIdxType', 'u8')
            si_dt = '<u1' if si_type == 'u8' else '<u2'
            out['skinIndices'] = np.frombuffer(data, dtype=si_dt, count=vc * 4, offset=off).copy()
        else:
            out['skinWeights'] = None
            out['skinIndices'] = None
        return out
    with open(mp, 'r', encoding='utf-8') as f:
        return json.load(f)


def _read_json_rig(rig_root, rig_id):
    """Loads JSON rig (children/toddlers/infants/pets) from public/rig/manifest.json."""
    mf_path = os.path.join(rig_root, 'manifest.json')
    manifest = json.load(open(mf_path, 'r', encoding='utf-8'))
    entry = next((r for r in manifest.get('rigs', []) if r.get('id') == rig_id), None)
    if not entry:
        raise ValueError(f'Rig {rig_id} not found in manifest.json')

    bones = []
    bind_worlds = []
    ibms_row = np.zeros((0, 4, 4), dtype=np.float64)
    skel_rel = entry.get('skeleton')
    if skel_rel:
        skel_p = os.path.join(rig_root, skel_rel.lstrip('/').replace('rig/', '', 1).replace('/', os.sep))
        if not os.path.isfile(skel_p):
            skel_p = os.path.join(os.path.dirname(rig_root), skel_rel.lstrip('/').replace('/', os.sep))
        skel_data = json.load(open(skel_p, 'r', encoding='utf-8'))
        for b in skel_data.get('bones', []):
            bones.append({
                'name': b.get('name', ''),
                'hash': (b.get('hash') or '').lower(),
                'parent': int(b.get('parent', -1)),
                'pos': [float(x) for x in (b.get('pos') or [0.0, 0.0, 0.0])],
                'quat': [float(x) for x in (b.get('quat') or [0.0, 0.0, 0.0, 1.0])],
                'scale': [float(x) for x in (b.get('scale') or [1.0, 1.0, 1.0])],
            })
        bind_worlds = [None] * len(bones)
        def _w_json(bi):
            if bind_worlds[bi] is not None:
                return bind_worlds[bi]
            b = bones[bi]
            loc = _trs_to_mat4(b['pos'], b['quat'], b['scale'])
            pi = b['parent']
            w = (_w_json(pi) @ loc) if (0 <= pi < len(bones) and pi != bi) else loc
            bind_worlds[bi] = w
            return w
        for bi in range(len(bones)):
            _w_json(bi)
        ibms_row = np.array([np.linalg.inv(w) for w in bind_worlds], dtype=np.float64)

    bone_by_hash = {b['hash']: i for i, b in enumerate(bones) if b.get('hash')}
    bone_by_name = {}
    for i, b in enumerate(bones):
        bone_by_name[b['name']] = i
        bone_by_name[b['name'].lower()] = i
    fallback_idx = bone_by_name.get('b__pelvis__', bone_by_name.get('b__root_bind__', 0))

    base_meshes = []
    for pname, rel_url in (entry.get('parts') or {}).items():
        mp = os.path.join(os.path.dirname(rig_root), rel_url.lstrip('/').replace('/', os.sep))
        if not os.path.isfile(mp):
            continue
        m = _read_rig_mesh(mp)
        raw_pos = m.get('positions')
        pos = np.asarray(raw_pos if raw_pos is not None else [], dtype=np.float32).reshape(-1, 3)
        if len(pos) == 0:
            continue
        raw_nrm = m.get('normals')
        nrm = np.asarray(raw_nrm, dtype=np.float32).reshape(-1, 3) if (raw_nrm is not None and len(raw_nrm) > 0) else np.zeros_like(pos)
        raw_uv0 = m.get('uvs')
        uv0 = np.asarray(raw_uv0, dtype=np.float32).reshape(-1, 2) if (raw_uv0 is not None and len(raw_uv0) > 0) else np.zeros((len(pos), 2), dtype=np.float32)
        raw_uv2 = m.get('uv2s')
        uv2 = np.asarray(raw_uv2, dtype=np.float32).reshape(-1, 2) if (raw_uv2 is not None and len(raw_uv2) > 0) else None
        raw_idx = m.get('indices')
        idx = np.asarray(raw_idx if raw_idx is not None else [], dtype=np.uint32).reshape(-1)
        si = None; sw = None
        raw_si = m.get('skinIndices')
        raw_sw = m.get('skinWeights')
        if bones and raw_si is not None and len(raw_si) > 0 and raw_sw is not None and len(raw_sw) > 0:
            l_hashes = [str(x).lower() for x in (m.get('bones') or [])]
            l_names = [str(x) for x in (m.get('boneNames') or [])]
            mlen = max(len(l_hashes), len(l_names))
            l2s = []
            for bi in range(mlen):
                hk = l_hashes[bi] if bi < len(l_hashes) else ''
                nk = l_names[bi].lower() if bi < len(l_names) else ''
                if hk and hk in bone_by_hash:
                    l2s.append(bone_by_hash[hk])
                elif nk and nk in bone_by_name:
                    l2s.append(bone_by_name[nk])
                else:
                    l2s.append(fallback_idx)
            raw_si = np.asarray(raw_si, dtype=np.uint16).reshape(-1, 4)
            si = np.zeros_like(raw_si)
            for k in range(4):
                si[:, k] = [l2s[v] if v < len(l2s) else fallback_idx for v in raw_si[:, k]]
            sw = np.asarray(raw_sw, dtype=np.float32).reshape(-1, 4)

        low_n = pname.lower()
        is_eye_or_teeth = ('teeth' in low_n or 'eye' in low_n or (low_n.startswith('head') and len(pos) < 400))
        is_head = (not is_eye_or_teeth) and ('head' in low_n or (1400 <= len(pos) <= 1700))
        base_meshes.append({
            'name': pname,
            'baseName': pname,
            'isBase': True,
            'isHead': is_head,
            'isEyeOrTeeth': is_eye_or_teeth,
            'isOverlay': False,
            'positions': pos.copy(),
            'bindPositions': pos.copy(),
            'normals': nrm,
            'uvs': uv0,
            'uvIsGltf': False,
            'morphUv': uv2 if uv2 is not None else uv0.copy(),
            'hasRealUv2': uv2 is not None,
            'vertexIds': None,
            'indices': idx,
            'skinIndices': si,
            'skinWeights': sw,
            'groups': [{'start': 0, 'count': len(idx), 'materialIndex': 0}],
            'materials': [{'shader': 'Phong' if is_eye_or_teeth else 'SimSkin', 'isSkin': not is_eye_or_teeth, 'isGlass': False, 'transparent': False}],
            'textures': {},
            'category': 'head' if is_head else ('face' if is_eye_or_teeth else low_n),
        })

    return {
        'rigId': rig_id,
        'bones': bones,
        'bindWorlds': bind_worlds,
        'ibmsRow': ibms_row,
        'meshes': base_meshes,
        'defaultSkinRel': (entry.get('skin') or 'rig/skin/HumanSkinFemale.webp').lstrip('/').replace('rig/', '', 1),
    }


def _read_zsm1(zsm_path):
    """Parses a cached LOD0 ZSM1 binary file into NumPy arrays + header metadata."""
    with open(zsm_path, 'rb') as f:
        if f.read(4) != b'ZSM1':
            raise ValueError(f'Not a ZSM1 file: {zsm_path}')
        jlen = struct.unpack('<I', f.read(4))[0]
        hdr = json.loads(f.read(jlen).decode('utf-8'))
        vc = int(hdr['vertexCount'])
        ic = int(hdr['faceCount']) * 3
        pos = np.frombuffer(f.read(vc * 12), dtype=np.float32).reshape(vc, 3).copy()
        nrm = np.frombuffer(f.read(vc * 12), dtype=np.float32).reshape(vc, 3).copy()
        uvs = np.frombuffer(f.read(vc * 8), dtype=np.float32).reshape(vc, 2).copy()
        uv2 = np.frombuffer(f.read(vc * 8), dtype=np.float32).reshape(vc, 2).copy() if hdr.get('hasUv2') else None
        idx = np.frombuffer(f.read(ic * 4), dtype=np.uint32).copy()
        si = None; sw = None
        if hdr.get('hasSkinning'):
            si = np.frombuffer(f.read(vc * 8), dtype=np.uint16).reshape(vc, 4).copy()
            sw = np.frombuffer(f.read(vc * 16), dtype=np.float32).reshape(vc, 4).copy()
    return hdr, pos, nrm, uvs, uv2, idx, si, sw


def _remap_bone_indices(geom_bone_names, rig_bones):
    """Maps local GEOM boneNames to global skeleton joint indices using name + FNV32 hash."""
    by_name = {}
    by_hash = {}
    for ji, b in enumerate(rig_bones):
        bn = (b.get('name') or '').strip()
        if bn:
            by_name[bn] = ji
            by_name[bn.lower()] = ji
            clean = bn.lower().replace('b__', '').replace('__', '')
            by_name.setdefault(clean, ji)
            by_hash['0x%08x' % deformers.fnv32(bn)] = ji
        bh = (b.get('hash') or '').lower()
        if bh:
            by_hash[bh] = ji
    fallback = by_name.get('b__pelvis__', by_name.get('b__root_bind__', by_name.get('b__root__', 0)))
    mapping = []
    for gname in (geom_bone_names or []):
        gs = (gname or '').strip()
        gl = gs.lower()
        if gs in by_name:
            mapping.append(by_name[gs])
        elif gl in by_name:
            mapping.append(by_name[gl])
        elif gl.startswith('0x') and gl in by_hash:
            mapping.append(by_hash[gl])
        elif gs:
            hk = '0x%08x' % deformers.fnv32(gs)
            mapping.append(by_hash.get(hk, fallback))
        else:
            mapping.append(fallback)
    return mapping, fallback


# ============================ Deformers & Seam Welding ============================

def _decode_dmap_grid(dmap):
    b64 = dmap.get('grid_b64')
    if not b64:
        return None
    raw = zlib.decompress(base64.b64decode(b64))
    return np.frombuffer(raw, dtype=np.float32)


def _decode_bgeo_deltas(bgeo):
    b64 = bgeo.get('deltas_b64')
    if not b64:
        return None
    raw = zlib.decompress(base64.b64decode(b64))
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, 3)


def _apply_dmap_to_mesh(mesh, dmap, grid, strength):
    pos = mesh['positions']
    bind = mesh['bindPositions']
    morph_uv = mesh['morphUv']
    if morph_uv is None or abs(strength) <= 1e-6:
        return
    has_real_uv2 = bool(mesh['hasRealUv2'])
    u1 = morph_uv[:, 0]
    v1 = morph_uv[:, 1]
    mw = float(dmap.get('map_w', 0))
    mh = float(dmap.get('map_h', 0))
    min_c = int(dmap.get('min_col', 0))
    min_r = int(dmap.get('min_row', 0))
    w = int(dmap.get('width', 0))
    h = int(dmap.get('height', 0))
    if w <= 0 or h <= 0 or mw <= 0 or mh <= 0:
        return

    raw_col = np.floor(np.abs(mw * u1) - min_c - 0.5).astype(np.int32)
    raw_row = np.floor(mh * v1 - min_r - 0.5).astype(np.int32)
    col = np.where((raw_col == -1) & (np.abs(u1) < 0.005), 0, raw_col)
    row = raw_row

    valid = (col >= 0) & (col < w) & (row >= 0) & (row < h)
    if not valid.any():
        return
    vi = np.nonzero(valid)[0]
    gi = (row[vi] * w + col[vi]) * 3
    max_gi = len(grid) - 3
    ok_g = gi <= max_gi
    if not ok_g.any():
        return
    vi = vi[ok_g]
    gi = gi[ok_g]

    dx = grid[gi].copy()
    dy = grid[gi + 1]
    dz = grid[gi + 2]
    mirror = (u1[vi] < 0) if has_real_uv2 else (bind[vi, 0] < 0)
    dx = np.where(mirror, -dx, dx)

    pos[vi, 0] -= dx * strength
    pos[vi, 1] -= dy * strength
    pos[vi, 2] -= dz * strength


def _apply_bgeo_to_head(mesh, bgeo, deltas, strength=1.0, base_head=None):
    if deltas is None or abs(strength) <= 1e-6:
        return
    pos = mesh['positions']
    vc = len(pos)
    nv = int(bgeo.get('numVertices', len(deltas)))
    base_idx = int(bgeo.get('indexBase', 0))
    is_direct = bool(bgeo.get('isDirectVertexDeltas'))
    if is_direct:
        if nv == vc:
            n = min(vc, len(deltas))
            pos[:n] += deltas[:n] * strength
            return
        t_vids = mesh.get('vertexIds')
        b_vids = base_head.get('vertexIds') if base_head else None
        if not t_vids or not b_vids or len(b_vids) != nv:
            return
        b_uv = base_head.get('morphUv')
        t_uv = mesh.get('morphUv')
        vid_to_idx = {}
        vid_sign_to_idx = {}
        has_buv = b_uv is not None and len(b_uv) >= len(b_vids)
        for j, bv in enumerate(b_vids):
            if bv not in vid_to_idx:
                vid_to_idx[bv] = j
            if has_buv:
                sbit = 1 if float(b_uv[j, 0]) < 0.0 else 0
                vid_sign_to_idx.setdefault((bv, sbit), j)
        has_tuv = has_buv and (t_uv is not None) and (len(t_uv) >= vc)
        n_lim = min(vc, len(t_vids))
        for i in range(n_lim):
            tv = t_vids[i]
            bi = vid_sign_to_idx.get((tv, 1 if float(t_uv[i, 0]) < 0.0 else 0)) if has_tuv else None
            if bi is None:
                bi = vid_to_idx.get(tv)
            if bi is not None and bi < len(deltas):
                pos[i] += deltas[bi] * strength
        return
    if base_idx == 0 and nv == 1650:
        return
    vids = mesh.get('vertexIds')
    if vids:
        v_arr = np.asarray(vids[:vc], dtype=np.int64)
        bi = v_arr - base_idx
        ok = (bi >= 0) & (bi < nv) & (bi < len(deltas))
        if ok.any():
            pos[ok] += deltas[bi[ok]] * strength
    else:
        n = min(vc, nv, len(deltas))
        pos[:n] += deltas[:n] * strength


def _apply_deformers_to_meshes(meshes, game_def, cc_deformers, bones, bind_worlds, ibms_row, apply_deformers=True, rig_id='yf', base_head=None):
    """Applies BGEO, DMAP, and accumulates bone scale/translation/rotation deltas."""
    if not apply_deformers:
        return [w.copy() for w in bind_worlds]

    is_animal_rig = str(rig_id or '').lower() in ('ac', 'cc', 'ad', 'cd', 'al', 'ax', 'ah', 'ch')

    # 1. Head BGEOs (Game + CC)
    head_meshes = [m for m in meshes if (m.get('isHead') or m.get('category') == 'head' or (1400 <= len(m['positions']) <= 1700)) and m.get('category') not in ('hair', 'hat', 'accessory', 'wings', 'eyelashes', 'facial_hair')]
    if game_def and game_def.get('hasBgeo') and game_def.get('bgeo'):
        bg = game_def['bgeo']
        dl = _decode_bgeo_deltas(bg)
        if dl is not None:
            for hm in head_meshes:
                _apply_bgeo_to_head(hm, bg, dl, 1.0, base_head=base_head)

    for dd, strength in cc_deformers:
        bgeos = []
        if dd.get('bgeos'):
            mult = 1.0 if dd.get('preWeighted') else strength
            for e in dd['bgeos']:
                bgeos.append((e['bgeo'], mult * float(e.get('strength', 1.0))))
        elif dd.get('hasBgeo') and dd.get('bgeo'):
            bgeos.append((dd['bgeo'], strength))
        for bg, b_str in bgeos:
            dl = _decode_bgeo_deltas(bg)
            if dl is None:
                continue
            for hm in head_meshes:
                _apply_bgeo_to_head(hm, bg, dl, b_str, base_head=base_head)

    # 2. Body DMAPs (Game)
    if game_def and game_def.get('hasDmaps') and game_def.get('dmaps'):
        for entry in game_def['dmaps']:
            dmap = entry.get('dmap')
            str_v = float(entry.get('strength', 1.0))
            if not dmap or dmap.get('shape_normals', 0) != 0:
                continue
            grid = _decode_dmap_grid(dmap)
            if grid is None:
                continue
            for m in meshes:
                cat = m.get('category', '')
                is_fitted_acc = bool(m.get('isBodyFittedAccessory'))
                vc = len(m['positions'])
                is_hm = bool(m.get('isHead') or m.get('category') == 'head' or (1400 <= vc <= 1700))
                if cat in ('hat', 'wings', 'eyelashes', 'hair', 'facial_hair') or (cat == 'accessory' and not is_fitted_acc):
                    continue
                min_v = 15 if (is_fitted_acc and m.get('hasRealUv2')) else 100
                if not is_animal_rig and (is_hm or vc < min_v):
                    continue
                _apply_dmap_to_mesh(m, dmap, grid, str_v)

    # 3. CC DMAPs
    for dd, strength in cc_deformers:
        dmaps = []
        if dd.get('dmaps'):
            mult = 1.0 if dd.get('preWeighted') else strength
            for e in dd['dmaps']:
                dmaps.append((e['dmap'], mult * float(e.get('strength', 1.0))))
        elif dd.get('hasDmap') and dd.get('dmap'):
            dmaps.append((dd['dmap'], strength))
        for dmap, d_str in dmaps:
            if not dmap or dmap.get('shape_normals', 0) != 0:
                continue
            grid = _decode_dmap_grid(dmap)
            if grid is None:
                continue
            mh = float(dmap.get('map_h', 0))
            max_v = ((int(dmap.get('min_row', 0)) + int(dmap.get('height', 0))) / mh) if mh > 0 else 1.0
            is_face = bool(dd.get('isEars') or max_v <= 0.32)
            for m in meshes:
                cat = m.get('category', '')
                is_fitted_acc = bool(m.get('isBodyFittedAccessory'))
                vc = len(m['positions'])
                min_v = 15 if (is_fitted_acc and m.get('hasRealUv2')) else 100
                if cat in ('hat', 'wings', 'eyelashes', 'hair', 'facial_hair') or (cat == 'accessory' and not is_fitted_acc) or vc < min_v:
                    continue
                is_hm = bool(m.get('isHead') or m.get('category') == 'head' or (1400 <= vc <= 1700))
                if is_face and not is_hm:
                    continue
                if not is_face and is_hm:
                    continue
                _apply_dmap_to_mesh(m, dmap, grid, d_str)

    # 4. Accumulate Bone Deltas
    bone_map = {}
    for bi, b in enumerate(bones):
        bn = (b.get('name') or '').strip()
        if bn:
            bone_map[bn.lower()] = bi
            clean = bn.lower().replace('b__', '').replace('__', '')
            bone_map.setdefault(clean, bi)
        bh = (b.get('hash') or '').lower()
        if bh:
            bone_map[bh] = bi

    s_deltas = {}
    t_deltas = {}
    r_deltas = {}

    def _add_bd(bname, sc, tr, strength=1.0, bhash=None, rot=None):
        bi = None
        if bhash:
            bi = bone_map.get(str(bhash).lower())
        if bi is None and bname:
            bn_l = bname.lower()
            bi = bone_map.get(bn_l) or bone_map.get('b__' + bn_l) or bone_map.get('b__' + bn_l + '__')
        if bi is None:
            return
        if bi not in s_deltas:
            s_deltas[bi] = [0.0, 0.0, 0.0]
            t_deltas[bi] = [0.0, 0.0, 0.0]
        if sc:
            s_deltas[bi][0] += float(sc[0] or 0) * strength
            s_deltas[bi][1] += float(sc[1] or 0) * strength
            s_deltas[bi][2] += float(sc[2] or 0) * strength
        if tr:
            t_deltas[bi][0] += float(tr[0] or 0) * strength
            t_deltas[bi][1] += float(tr[1] or 0) * strength
            t_deltas[bi][2] += float(tr[2] or 0) * strength
        if rot and len(rot) == 4 and (abs(rot[0]) + abs(rot[1]) + abs(rot[2]) > 1e-5):
            q = _quat_scale_angle(rot, strength)
            if bi not in r_deltas:
                r_deltas[bi] = [0.0, 0.0, 0.0, 1.0]
            r_deltas[bi] = _quat_mul(r_deltas[bi], q)

    if game_def and game_def.get('boneDeltas'):
        for bd in game_def['boneDeltas']:
            _add_bd(bd.get('boneName'), bd.get('scale'), bd.get('translation'), 1.0, bd.get('boneHash'), bd.get('rotation'))
    for dd, strength in cc_deformers:
        for bd in (dd.get('boneDeltas') or []):
            _add_bd(bd.get('boneName'), bd.get('scale'), bd.get('translation'), strength, bd.get('boneHash'), bd.get('rotation'))

    def_locals = []
    max_delta = 0.85
    for bi, b in enumerate(bones):
        bp = list(b['pos'])
        bq = list(b['quat'])
        bs = list(b['scale'])
        if bi in s_deltas:
            sd = s_deltas[bi]
            td = t_deltas[bi]
            bs = [
                max(0.01, bs[0] * (1.0 + max(-max_delta, min(max_delta, sd[0])))),
                max(0.01, bs[1] * (1.0 + max(-max_delta, min(max_delta, sd[1])))),
                max(0.01, bs[2] * (1.0 + max(-max_delta, min(max_delta, sd[2])))),
            ]
            bp = [bp[0] + td[0], bp[1] + td[1], bp[2] + td[2]]
            if bi in r_deltas:
                bq = _quat_mul(bq, r_deltas[bi])
        def_locals.append(_trs_to_mat4(bp, bq, bs))

    def_worlds = [None] * len(bones)
    def _w_def(bi):
        if def_worlds[bi] is not None:
            return def_worlds[bi]
        pi = bones[bi]['parent']
        w = (_w_def(pi) @ def_locals[bi]) if (0 <= pi < len(bones) and pi != bi) else def_locals[bi]
        def_worlds[bi] = w
        return w
    for bi in range(len(bones)):
        _w_def(bi)
    return def_worlds


# ============================ Seam Welding & Normals ============================

def _weld_intra_mesh_seams(mesh, bind_tol=0.0005):
    pos = mesh['positions']
    bind = mesh['bindPositions']
    vc = len(pos)
    if vc < 2:
        return
    inv_cell = 1.0 / max(bind_tol, 1e-4)
    tol_sq = bind_tol * bind_tol
    grid = {}
    parent = list(range(vc))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    cells = np.floor(bind * inv_cell).astype(np.int32)
    for i in range(vc):
        bx, by, bz = float(bind[i, 0]), float(bind[i, 1]), float(bind[i, 2])
        cx, cy, cz = int(cells[i, 0]), int(cells[i, 1]), int(cells[i, 2])
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    lst = grid.get((cx + dx, cy + dy, cz + dz))
                    if not lst:
                        continue
                    for j in lst:
                        ddx = bx - float(bind[j, 0])
                        ddy = by - float(bind[j, 1])
                        ddz = bz - float(bind[j, 2])
                        if ddx * ddx + ddy * ddy + ddz * ddz <= tol_sq:
                            ra, rb = find(i), find(j)
                            if ra != rb:
                                parent[rb] = ra
        grid.setdefault((cx, cy, cz), []).append(i)

    comps = {}
    for i in range(vc):
        comps.setdefault(find(i), []).append(i)
    for idxs in comps.values():
        if len(idxs) > 1:
            pos[idxs] = pos[idxs].mean(axis=0)


def _weld_cross_mesh_seams(meshes, ref_mesh=None, bind_tol=0.002, max_weld_dist=0.06):
    if len(meshes) < 2:
        return
    aabbs = []
    for m in meshes:
        b = m['bindPositions']
        aabbs.append((b.min(axis=0) - bind_tol, b.max(axis=0) + bind_tol))

    inv_cell = 1.0 / max(bind_tol, 1e-4)
    tol_sq = bind_tol * bind_tol
    max_dist_sq = max_weld_dist * max_weld_dist
    candidates = []
    grid = {}
    parent = []

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for mi, m in enumerate(meshes):
        b = m['bindPositions']
        # Fast vectorized AABB check against all other meshes
        near = np.zeros(len(b), dtype=bool)
        for oi, (bmin, bmax) in enumerate(aabbs):
            if oi == mi:
                continue
            hit = np.all((b >= bmin) & (b <= bmax), axis=1)
            near |= hit
        cand_idxs = np.nonzero(near)[0]
        if len(cand_idxs) == 0:
            continue
        cells = np.floor(b[cand_idxs] * inv_cell).astype(np.int32)
        for pos_in_sub, vi in enumerate(cand_idxs):
            bx, by, bz = float(b[vi, 0]), float(b[vi, 1]), float(b[vi, 2])
            cx, cy, cz = int(cells[pos_in_sub, 0]), int(cells[pos_in_sub, 1]), int(cells[pos_in_sub, 2])
            cid = len(candidates)
            candidates.append((mi, m, int(vi), bx, by, bz))
            parent.append(cid)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        lst = grid.get((cx + dx, cy + dy, cz + dz))
                        if not lst:
                            continue
                        for jid in lst:
                            oc = candidates[jid]
                            ddx = bx - oc[3]
                            ddy = by - oc[4]
                            ddz = bz - oc[5]
                            if ddx * ddx + ddy * ddy + ddz * ddz <= tol_sq:
                                ra, rb = find(cid), find(jid)
                                if ra != rb:
                                    parent[rb] = ra
            grid.setdefault((cx, cy, cz), []).append(cid)

    if len(candidates) < 2:
        return

    clusters = {}
    for cid in range(len(candidates)):
        clusters.setdefault(find(cid), []).append(candidates[cid])

    for entries in clusters.values():
        if len(entries) < 2:
            continue
        rep_by_mesh = {}
        canon = None
        for mi, m, vi, *_ in entries:
            if mi not in rep_by_mesh:
                rep_by_mesh[mi] = m['positions'][vi].copy()
            if m.get('skinIndices') is not None and m.get('skinWeights') is not None:
                if ref_mesh is not None and m is ref_mesh:
                    canon = (m, vi)
                elif canon is None:
                    canon = (m, vi)
        if len(rep_by_mesh) < 2:
            continue

        reps = np.array(list(rep_by_mesh.values()), dtype=np.float64)
        diffs = reps[:, None, :] - reps[None, :, :]
        max_d_sq = float(np.max(np.sum(diffs * diffs, axis=-1)))
        if max_d_sq > max_dist_sq:
            continue

        if max_d_sq > 1e-12:
            avg_pos = reps.mean(axis=0).astype(np.float32)
            for _, m, vi, *_ in entries:
                m['positions'][vi] = avg_pos

        if canon is not None:
            cm, cvi = canon
            csi = cm['skinIndices'][cvi].copy()
            csw = cm['skinWeights'][cvi].copy()
            for _, m, vi, *_ in entries:
                if m is cm or m.get('skinIndices') is None or m.get('skinWeights') is None:
                    continue
                m['skinIndices'][vi] = csi
                m['skinWeights'][vi] = csw


def _recompute_and_weld_normals(meshes, precision=4):
    """Computes smooth area-weighted vertex normals per mesh and welds across shared positions."""
    scale = float(10 ** precision)
    global_map = {}
    for m in meshes:
        pos = m['positions'].astype(np.float64)
        idx = m['indices'].reshape(-1, 3)
        nrm = np.zeros_like(pos)
        v0 = pos[idx[:, 0]]
        v1 = pos[idx[:, 1]]
        v2 = pos[idx[:, 2]]
        fn = np.cross(v1 - v0, v2 - v0)
        np.add.at(nrm, idx[:, 0], fn)
        np.add.at(nrm, idx[:, 1], fn)
        np.add.at(nrm, idx[:, 2], fn)
        # Intra-mesh smooth weld by quantized position
        keys = np.round(pos * scale).astype(np.int64)
        local_sum = {}
        for i in range(len(pos)):
            k = (int(keys[i, 0]), int(keys[i, 1]), int(keys[i, 2]))
            local_sum[k] = local_sum.get(k, 0.0) + nrm[i]
            global_map.setdefault(k, []).append((m, i, nrm[i]))
        for i in range(len(pos)):
            k = (int(keys[i, 0]), int(keys[i, 1]), int(keys[i, 2]))
            v = local_sum[k]
            ln = np.linalg.norm(v)
            m['normals'][i] = (v / ln).astype(np.float32) if ln > 1e-8 else np.array([0.0, 1.0, 0.0], dtype=np.float32)

    # Cross-mesh normal weld on body meshes
    for entries in global_map.values():
        if len(entries) < 2:
            continue
        mesh_ids = {id(e[0]) for e in entries}
        if len(mesh_ids) < 2:
            continue
        s = np.sum([e[2] for e in entries], axis=0)
        ln = np.linalg.norm(s)
        if ln > 1e-8:
            unit = (s / ln).astype(np.float32)
            for m, i, _ in entries:
                m['normals'][i] = unit


def _bake_bones_to_mesh(mesh, skin_mats):
    """Applies 4-bone Linear Blend Skinning skin_mats[j] = M_def[j] @ IBM_bind[j] into mesh geometry."""
    si = mesh.get('skinIndices')
    sw = mesh.get('skinWeights')
    if si is None or sw is None or len(skin_mats) == 0:
        return
    vc = len(mesh['positions'])
    sw64 = sw.astype(np.float64)
    w_sum = sw64.sum(axis=1, keepdims=True)
    # Normalize weights cleanly
    zero_mask = w_sum[:, 0] <= 1e-6
    sw_norm = np.where(w_sum > 1e-6, sw64 / np.maximum(w_sum, 1e-6), 0.0)
    if zero_mask.any():
        sw_norm[zero_mask, 0] = 1.0
        si[zero_mask, 0] = 0

    clamped_si = np.clip(si, 0, len(skin_mats) - 1)
    M = np.zeros((vc, 4, 4), dtype=np.float64)
    for k in range(4):
        M += sw_norm[:, k, None, None] * skin_mats[clamped_si[:, k]]

    pos64 = mesh['positions'].astype(np.float64)
    new_pos = np.einsum('nij,nj->ni', M[:, :3, :3], pos64) + M[:, :3, 3]
    mesh['positions'] = new_pos.astype(np.float32)

    nrm64 = mesh['normals'].astype(np.float64)
    try:
        inv_m3 = np.linalg.inv(M[:, :3, :3])
        nrm_mat = np.transpose(inv_m3, (0, 2, 1))
    except Exception:
        nrm_mat = M[:, :3, :3]
    new_nrm = np.einsum('nij,nj->ni', nrm_mat, nrm64)
    norms = np.linalg.norm(new_nrm, axis=1, keepdims=True)
    new_nrm = np.where(norms > 1e-8, new_nrm / np.maximum(norms, 1e-8), np.array([0.0, 1.0, 0.0]))
    mesh['normals'] = new_nrm.astype(np.float32)


def _compute_baked_rest_skeleton(bones, def_worlds):
    """Builds clean unit-scale rest pose from deformed world transforms for Blender Edit Bones."""
    rest_worlds = []
    for W in def_worlds:
        R = _orthonormal_rot3(W[:3, :3])
        M = np.eye(4, dtype=np.float64)
        M[:3, :3] = R
        M[:3, 3] = W[:3, 3]
        rest_worlds.append(M)

    rest_locals = []
    for bi, b in enumerate(bones):
        pi = b['parent']
        if 0 <= pi < len(bones) and pi != bi:
            loc = np.linalg.inv(rest_worlds[pi]) @ rest_worlds[bi]
        else:
            loc = rest_worlds[bi]
        t = [float(loc[0, 3]), float(loc[1, 3]), float(loc[2, 3])]
        r = _mat3_to_quat(loc[:3, :3])
        rest_locals.append((t, r, [1.0, 1.0, 1.0]))

    ibms_new = np.array([np.linalg.inv(w) for w in rest_worlds], dtype=np.float64)
    return rest_locals, ibms_new, rest_worlds


def _consolidate_mesh_skin_weights(mesh, old_to_new, num_new_bones):
    """Remaps joint indices, sums duplicate weights per vertex, keeps top 4 normalized."""
    si = mesh.get('skinIndices')
    sw = mesh.get('skinWeights')
    if si is None or sw is None or num_new_bones <= 0:
        return
    vc = len(si)
    mapped_si = np.zeros_like(si, dtype=np.uint16)
    for k in range(si.shape[1]):
        col = si[:, k]
        for vi in range(vc):
            oi = int(col[vi])
            mapped_si[vi, k] = old_to_new[oi] if 0 <= oi < len(old_to_new) else 0

    new_si = np.zeros((vc, 4), dtype=np.uint16)
    new_sw = np.zeros((vc, 4), dtype=np.float32)
    for vi in range(vc):
        acc = {}
        for k in range(si.shape[1]):
            w = float(sw[vi, k])
            if w <= 1e-6:
                continue
            ni = int(mapped_si[vi, k])
            acc[ni] = acc.get(ni, 0.0) + w
        if not acc:
            new_sw[vi, 0] = 1.0
            continue
        top = sorted(acc.items(), key=lambda x: -x[1])[:4]
        s = sum(w for _, w in top)
        if s <= 1e-6:
            new_sw[vi, 0] = 1.0
            continue
        inv_s = 1.0 / s
        for slot, (ni, w) in enumerate(top):
            new_si[vi, slot] = ni
            new_sw[vi, slot] = float(w * inv_s)
    mesh['skinIndices'] = new_si
    mesh['skinWeights'] = new_sw


def _simplify_skeleton(bones, bone_nodes_trs, export_ibms, active_meshes, rig_mode='simple', rest_worlds=None):
    """Reduces Sims 4 skeleton to pose-friendly anatomical bones ('simple' / 'body_only') or prunes 0-weight slots ('full')."""
    if not bones:
        return bones, bone_nodes_trs, export_ibms
    mode = (rig_mode or 'simple').lower()
    if mode not in ('simple', 'body_only', 'full'):
        mode = 'simple'

    name_to_old = {(b.get('name') or '').strip().lower(): i for i, b in enumerate(bones)}

    use_simplified = False
    spec = []
    if mode in ('simple', 'body_only'):
        spec = [
            ('b__root__', 'Root', None),
            ('b__root_bind__', 'Hips', 'Root'),
            ('b__spine0__', 'Spine', 'Hips'),
            ('b__spine1__', 'Spine1', 'Spine'),
            ('b__spine2__', 'Chest', 'Spine1'),
            ('b__neck__', 'Neck', 'Chest'),
            ('b__head__', 'Head', 'Neck'),
        ]
        for s_in, s_out in (('l', 'L'), ('r', 'R')):
            spec.extend([
                (f'b__{s_in}_clavicle__', f'Shoulder.{s_out}', 'Chest'),
                (f'b__{s_in}_upperarm__', f'UpperArm.{s_out}', f'Shoulder.{s_out}'),
                (f'b__{s_in}_forearm__', f'Forearm.{s_out}', f'UpperArm.{s_out}'),
                (f'b__{s_in}_hand__', f'Hand.{s_out}', f'Forearm.{s_out}'),
                (f'b__{s_in}_thigh__', f'Thigh.{s_out}', 'Hips'),
                (f'b__{s_in}_calf__', f'Calf.{s_out}', f'Thigh.{s_out}'),
                (f'b__{s_in}_foot__', f'Foot.{s_out}', f'Calf.{s_out}'),
                (f'b__{s_in}_toe__', f'Toe.{s_out}', f'Foot.{s_out}'),
            ])
        if mode == 'simple':
            for s_in, s_out in (('l', 'L'), ('r', 'R')):
                for f_in, f_out in (('thumb', 'Thumb'), ('index', 'Index'), ('mid', 'Mid'), ('ring', 'Ring'), ('pinky', 'Pinky')):
                    spec.append((f'b__{s_in}_{f_in}0__', f'{f_out}0.{s_out}', f'Hand.{s_out}'))
                    spec.append((f'b__{s_in}_{f_in}1__', f'{f_out}1.{s_out}', f'{f_out}0.{s_out}'))
                    spec.append((f'b__{s_in}_{f_in}2__', f'{f_out}2.{s_out}', f'{f_out}1.{s_out}'))
            spec.extend([
                ('b__jaw__', 'Jaw', 'Head'),
                ('b__l_eye__', 'Eye.L', 'Head'),
                ('b__r_eye__', 'Eye.R', 'Head'),
            ])
        matches = sum(1 for orig, _, _ in spec if orig in name_to_old)
        use_simplified = (matches >= 10)

    if use_simplified:
        # Retain weighted WickedWhims / custom anatomy bones present on active meshes
        weighted_names = set()
        for m in active_meshes or ():
            si = m.get('skinIndices')
            sw = m.get('skinWeights')
            if si is None or sw is None or len(si) == 0:
                continue
            si_arr = np.asarray(si)
            sw_arr = np.asarray(sw, dtype=np.float32)
            used_bi = np.unique(si_arr[sw_arr > 1e-4])
            for bi in used_bi:
                bi_i = int(bi)
                if 0 <= bi_i < len(bones):
                    weighted_names.add((bones[bi_i].get('name') or '').strip().lower())

        penis_chain = [
            ('b__penis_base', 'Penis.Base', 'Hips'),
            ('b__penis_base01', 'Penis.01', 'Penis.Base'),
            ('b__penis_mid', 'Penis.Mid', 'Penis.01'),
            ('b__penis_mid01', 'Penis.02', 'Penis.Mid'),
            ('b__penis_tip', 'Penis.Tip', 'Penis.02'),
        ]
        if any(orig in weighted_names for orig, _, _ in penis_chain):
            for entry in penis_chain:
                if entry[0] in name_to_old:
                    spec.append(entry)

        testicle_bones = [
            ('b__penis_testicles', 'Testicles', 'Hips'),
            ('b__penis_l_testicle', 'Testicle.L', 'Testicles'),
            ('b__penis_r_testicle', 'Testicle.R', 'Testicles'),
        ]
        if any(orig in weighted_names for orig, _, _ in testicle_bones):
            for entry in testicle_bones:
                if entry[0] in name_to_old:
                    spec.append(entry)

        for orig, new_n, par_n in (
            ('b__l_butt__', 'Butt.L', 'Hips'),
            ('b__r_butt__', 'Butt.R', 'Hips'),
        ):
            if orig in weighted_names and orig in name_to_old:
                spec.append((orig, new_n, par_n))

        anus_aliases = ('b__anus', 'b__r_anus__', 'b__l_anus__', 'b__up_anus', 'b__low_anus')
        if any(orig in weighted_names for orig in anus_aliases) and 'b__anus' in name_to_old:
            spec.append(('b__anus', 'Anus', 'Hips'))

        for orig, new_n, par_n in (
            ('b__up_vagina__', 'Vagina.Up', 'Hips'),
            ('b__low_vagina__', 'Vagina.Low', 'Hips'),
        ):
            if orig in weighted_names and orig in name_to_old:
                spec.append((orig, new_n, par_n))

        kept = [(name_to_old[orig], new_n, new_p) for orig, new_n, new_p in spec if orig in name_to_old]
        new_name_to_idx = {new_n: ni for ni, (_, new_n, _) in enumerate(kept)}
        old_to_new = {oi: ni for ni, (oi, _, _) in enumerate(kept)}

        anus_target = 'Anus' if 'Anus' in new_name_to_idx else 'Hips'
        explicit_target = {
            'b__pelvis__': 'Hips',
            'b__r_anus__': anus_target,
            'b__l_anus__': anus_target,
            'b__up_anus': anus_target,
            'b__low_anus': anus_target,
            'b__cas_l_breast__': 'Chest',
            'b__cas_r_breast__': 'Chest',
            'b__l_skirt__': 'Thigh.L',
            'b__r_skirt__': 'Thigh.R',
            'b__l_shouldertwist__': 'UpperArm.L',
            'b__r_shouldertwist__': 'UpperArm.R',
            'b__l_elbow__': 'Forearm.L',
            'b__r_elbow__': 'Forearm.R',
            'b__l_forearmtwist__': 'Forearm.L',
            'b__r_forearmtwist__': 'Forearm.R',
            'b__l_thightwist__': 'Thigh.L',
            'b__r_thightwist__': 'Thigh.R',
            'b__cas_l_eyescale__': 'Head',
            'b__cas_r_eyescale__': 'Head',
            'b__cas_l_eyearea__': 'Head',
            'b__cas_r_eyearea__': 'Head',
            'b__l_uplid__': 'Head',
            'b__r_uplid__': 'Head',
            'b__l_lolid__': 'Head',
            'b__r_lolid__': 'Head',
            'b__cas_lower_mouth_area__': 'Jaw' if 'Jaw' in new_name_to_idx else 'Head',
            'b__cas_lowermoutharea__': 'Jaw' if 'Jaw' in new_name_to_idx else 'Head',
            'b__lolip__': 'Jaw' if 'Jaw' in new_name_to_idx else 'Head',
            'b__l_lolip__': 'Jaw' if 'Jaw' in new_name_to_idx else 'Head',
            'b__r_lolip__': 'Jaw' if 'Jaw' in new_name_to_idx else 'Head',
            'b__cas_chin__': 'Jaw' if 'Jaw' in new_name_to_idx else 'Head',
            'b__cas_jawcomp__': 'Jaw' if 'Jaw' in new_name_to_idx else 'Head',
        }
        hips_idx = new_name_to_idx.get('Hips', 0)
        full_old_to_new = [hips_idx] * len(bones)
        for oi, b in enumerate(bones):
            if oi in old_to_new:
                full_old_to_new[oi] = old_to_new[oi]
                continue
            bn_low = (b.get('name') or '').strip().lower()
            exp = explicit_target.get(bn_low)
            if exp and exp in new_name_to_idx:
                full_old_to_new[oi] = new_name_to_idx[exp]
                continue
            cur = b.get('parent', -1)
            seen = {oi}
            mapped = None
            while 0 <= cur < len(bones) and cur not in seen:
                seen.add(cur)
                if cur in old_to_new:
                    mapped = old_to_new[cur]
                    break
                cur_exp = explicit_target.get((bones[cur].get('name') or '').strip().lower())
                if cur_exp and cur_exp in new_name_to_idx:
                    mapped = new_name_to_idx[cur_exp]
                    break
                cur = bones[cur].get('parent', -1)
            full_old_to_new[oi] = mapped if mapped is not None else hips_idx

        new_bones = []
        kept_old_indices = []
        for ni, (oi, new_n, new_p) in enumerate(kept):
            p_new = new_name_to_idx.get(new_p, -1) if new_p else -1
            if p_new == -1 and new_p:
                # Walk up spec parents if intermediate bone was missing
                cur_p = new_p
                spec_parent = {n: p for _, n, p in spec}
                while cur_p and cur_p not in new_name_to_idx:
                    cur_p = spec_parent.get(cur_p)
                p_new = new_name_to_idx.get(cur_p, -1) if cur_p else -1
            kept_old_indices.append(oi)
            new_bones.append({
                'name': new_n,
                'hash': bones[oi].get('hash', ''),
                'parent': p_new,
                'pos': [0.0, 0.0, 0.0],
                'quat': [0.0, 0.0, 0.0, 1.0],
                'scale': [1.0, 1.0, 1.0],
            })
    else:
        # 'full' mode (or non-human rig): prune 0-weight slots while preserving weighted bones + their ancestors
        used = set()
        for m in active_meshes:
            si = m.get('skinIndices')
            sw = m.get('skinWeights')
            if si is None or sw is None:
                continue
            nz = sw > 1e-4
            if nz.any():
                for bi in np.unique(si[nz]):
                    used.add(int(bi))
        keep_old = set(used)
        for bi in list(used):
            cur = bones[bi].get('parent', -1)
            seen = {bi}
            while 0 <= cur < len(bones) and cur not in seen:
                seen.add(cur)
                keep_old.add(cur)
                cur = bones[cur].get('parent', -1)
        if not keep_old:
            keep_old = set(range(len(bones)))

        kept_old_indices = sorted(keep_old)
        old_to_new = {oi: ni for ni, oi in enumerate(kept_old_indices)}
        full_old_to_new = [0] * len(bones)
        for oi in range(len(bones)):
            cur = oi
            seen = set()
            mapped = 0
            while 0 <= cur < len(bones) and cur not in seen:
                seen.add(cur)
                if cur in old_to_new:
                    mapped = old_to_new[cur]
                    break
                cur = bones[cur].get('parent', -1)
            full_old_to_new[oi] = mapped

        new_bones = []
        for oi in kept_old_indices:
            p_old = bones[oi].get('parent', -1)
            p_new = old_to_new.get(p_old, -1) if 0 <= p_old < len(bones) else -1
            nb = dict(bones[oi])
            nb['parent'] = p_new
            new_bones.append(nb)

    if rest_worlds is not None:
        new_trs = []
        new_ibms = np.zeros((len(kept_old_indices), 4, 4), dtype=np.float64)
        for ni, oi in enumerate(kept_old_indices):
            W = rest_worlds[oi]
            p_new = new_bones[ni]['parent']
            if 0 <= p_new < len(kept_old_indices) and p_new != ni:
                W_p = rest_worlds[kept_old_indices[p_new]]
                loc = np.linalg.inv(W_p) @ W
            else:
                loc = W
            t = [float(loc[0, 3]), float(loc[1, 3]), float(loc[2, 3])]
            r = _mat3_to_quat(loc[:3, :3])
            new_trs.append((t, r, [1.0, 1.0, 1.0]))
            new_ibms[ni] = np.linalg.inv(W)
    else:
        new_trs = [bone_nodes_trs[oi] for oi in kept_old_indices]
        new_ibms = export_ibms[kept_old_indices].copy()

    for m in active_meshes:
        _consolidate_mesh_skin_weights(m, full_old_to_new, len(new_bones))

    return new_bones, new_trs, new_ibms


# ============================ HQ Skin & PBR Textures ============================

def _is_image_grayscale(pil_img):
    arr = np.asarray(pil_img.convert('RGBA'))
    a = arr[:, :, 3]
    mask = a >= 8
    if not mask.any():
        return False
    rgb = arr[:, :, :3][mask].astype(np.int32)
    # Sample up to 16000 pixels
    if len(rgb) > 16000:
        step = max(1, len(rgb) // 16000)
        rgb = rgb[::step]
    mx = np.max(rgb, axis=1)
    mn = np.min(rgb, axis=1)
    diff = mx - mn
    is_gray = (diff <= 22) | ((mx > 0) & (diff <= mx * 0.14))
    return float(np.mean(is_gray)) >= 0.88


def _u8_median(vals_u8):
    hist = np.bincount(vals_u8.ravel(), minlength=256)
    total = int(hist.sum())
    if total <= 0:
        return 170
    return int(np.searchsorted(np.cumsum(hist), (total + 1) // 2))


def _blend_img_with_skin(pil_img, skin_hex, strength_pct=100, is_base_skin=False, tone_img=None, tone_cache=None):
    """Vectorized NumPy implementation of Sims 4 Pegtop Soft Light + HSL LUT skin blending."""
    rgba = np.asarray(pil_img.convert('RGBA'), dtype=np.uint8).copy()
    h, w = rgba.shape[:2]
    a = rgba[:, :, 3]
    active = a > 0
    if not active.any():
        return Image.fromarray(rgba, 'RGBA')

    r = rgba[:, :, 0].astype(np.int32)
    g = rgba[:, :, 1].astype(np.int32)
    b = rgba[:, :, 2].astype(np.int32)
    lum = (r * 77 + g * 150 + b * 29) >> 8

    # Protected Eye / Mouth UV tiles
    eye_mask = np.zeros((h, w), dtype=bool)
    eye_mask[int(h * 0.246):min(h, int(math.ceil(h * 0.328)) + 1), :min(w, int(math.ceil(w * 0.112)) + 1)] = True
    eye_mask[int(h * 0.246):min(h, int(math.ceil(h * 0.342)) + 1), int(w * 0.885):] = True

    if not is_base_skin and eye_mask.any():
        rgba[:, :, 3][eye_mask] = 0
        active = rgba[:, :, 3] > 0

    ref_mask = (a >= 32) & (~eye_mask)
    coverage = float(ref_mask.sum()) / float(max(1, h * w))
    is_localized_detail = (not is_base_skin) and bool(ref_mask.any()) and (coverage < 0.22)
    if is_localized_detail:
        l_ref = 215
    elif ref_mask.any():
        l_ref = _u8_median(lum[ref_mask].astype(np.uint8))
    else:
        l_ref = 170
    l_ref = max(100, min(225, l_ref)) if is_base_skin else max(48, min(242, l_ref))

    hx = (skin_hex or '#d49a7a').lstrip('#')
    try:
        tr_raw = int(hx[0:2], 16) / 255.0
        tg_raw = int(hx[2:4], 16) / 255.0
        tb_raw = int(hx[4:6], 16) / 255.0
    except Exception:
        tr_raw, tg_raw, tb_raw = 212 / 255.0, 154 / 255.0, 122 / 255.0

    blend_norm = max(0, min(200, int(strength_pct))) / 100.0
    h_val, l_val, s_val = colorsys.rgb_to_hls(tr_raw, tg_raw, tb_raw)
    if s_val > 0.08 and 0.25 <= l_val <= 0.85:
        s_val = min(1.0, s_val * 1.06)
    if blend_norm > 1.0:
        t = min(1.0, blend_norm - 1.0)
        l_val = l_val * (1.0 - t * 0.42)
        if s_val > 0.05:
            s_val = min(1.0, s_val * (1.0 + t * 0.45))
    elif s_val > 0.05:
        t = max(0.0, blend_norm)
        s_val = s_val * (0.85 + 0.15 * t)
    tr_f, tg_f, tb_f = colorsys.hls_to_rgb(h_val, max(0.02, min(0.98, l_val)), s_val)
    tr, tg, tb = tr_f * 255.0, tg_f * 255.0, tb_f * 255.0
    _, _, t_sat = colorsys.rgb_to_hls(tr_f, tg_f, tb_f)
    is_chromatic = t_sat > 0.08
    skin_lum = (int(tr) * 77 + int(tg) * 150 + int(tb) * 29) >> 8

    if tone_img is not None:
        ck = (id(tone_img), w, h, round(blend_norm, 4))
        cached = tone_cache.get(ck) if tone_cache is not None else None
        if cached is not None:
            ar, ag, ab = cached
        else:
            t_u8 = np.asarray(tone_img.convert('RGBA').resize((w, h), Image.Resampling.BILINEAR), dtype=np.uint8)
            t_a = t_u8[:, :, 3] >= 32
            med_mask = t_a & (~eye_mask)
            if med_mask.any():
                fb = np.array([
                    _u8_median(t_u8[:, :, 0][med_mask]) / 255.0,
                    _u8_median(t_u8[:, :, 1][med_mask]) / 255.0,
                    _u8_median(t_u8[:, :, 2][med_mask]) / 255.0,
                ], dtype=np.float32)
            else:
                fb = np.array([tr_f, tg_f, tb_f], dtype=np.float32)
            ar = np.where(t_a, t_u8[:, :, 0].astype(np.float32) / 255.0, fb[0])
            ag = np.where(t_a, t_u8[:, :, 1].astype(np.float32) / 255.0, fb[1])
            ab = np.where(t_a, t_u8[:, :, 2].astype(np.float32) / 255.0, fb[2])
            if blend_norm > 1.0:
                p = 1.0 + min(1.0, blend_norm - 1.0) * 0.45
                ar = np.power(ar, p); ag = np.power(ag, p); ab = np.power(ab, p)
            if tone_cache is not None:
                tone_cache[ck] = (ar, ag, ab)
        if is_base_skin:
            shade = np.clip((lum.astype(np.float32) / max(1, l_ref)) * 0.745, 0.0, 1.0)
        elif is_localized_detail:
            shade = np.clip((lum.astype(np.float32) / 215.0) * 0.745, 0.0, 1.0)
        else:
            shade = lum.astype(np.float32) / 255.0
        nr = np.clip(((1.0 - 2.0 * shade) * ar * ar + 2.0 * shade * ar) * 255.0, 0.0, 255.0)
        ng = np.clip(((1.0 - 2.0 * shade) * ag * ag + 2.0 * shade * ag) * 255.0, 0.0, 255.0)
        nb = np.clip(((1.0 - 2.0 * shade) * ab * ab + 2.0 * shade * ab) * 255.0, 0.0, 255.0)
    else:
        lift = 0.50 if skin_lum < 90 else (0.62 if skin_lum < 170 else 0.78)
        hr = tr + (255.0 - tr) * lift
        hg = tg + (255.0 - tg) * (lift * 0.96 if is_chromatic else lift)
        hb = tb + (255.0 - tb) * (lift * 0.91 if is_chromatic else lift)
        lum_f = lum.astype(np.float32)
        u = lum_f / max(1, l_ref)
        sg = np.power(np.clip(u, 0.0, 1.0), 1.05 if is_base_skin else 1.12)
        t_hi = np.clip((lum_f - l_ref) / max(1, 255 - l_ref), 0.0, 1.0)
        hl_amt = np.power(t_hi, 0.90) * (0.55 if is_base_skin else 0.72)

        if is_chromatic:
            ws = 0.06 * (1.0 - np.clip(u, 0.0, 1.0)) * np.clip(u, 0.0, 1.0)
            low_r = tr * np.minimum(1.0, sg + ws)
            low_g = tg * sg
            low_b = tb * np.maximum(0.0, sg - ws * 0.75)
        else:
            low_r, low_g, low_b = tr * sg, tg * sg, tb * sg

        is_low = lum <= l_ref
        nr = np.where(is_low, low_r, tr + (hr - tr) * hl_amt)
        ng = np.where(is_low, low_g, tg + (hg - tg) * hl_amt)
        nb = np.where(is_low, low_b, tb + (hb - tb) * hl_amt)

        if is_base_skin:
            dr = (r - lum).astype(np.float32)
            if is_chromatic:
                flush_scale = min(0.42, max(0.10, 0.42 * (skin_lum / 170.0)))
                nr = np.where(dr > 4.0, np.minimum(255.0, nr + dr * flush_scale), nr)
        else:
            cw = 0.35 if is_chromatic else 0.15
            nr = np.clip(nr + (r - lum) * cw, 0.0, 255.0)
            ng = np.clip(ng + (g - lum) * cw, 0.0, 255.0)
            nb = np.clip(nb + (b - lum) * cw, 0.0, 255.0)

    if not is_base_skin:
        sat_delta = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)
        kf = np.clip((sat_delta.astype(np.float32) - 28.0) / 30.0, 0.0, 1.0)
        nr = nr * (1.0 - kf) + r * kf
        ng = ng * (1.0 - kf) + g * kf
        nb = nb * (1.0 - kf) + b * kf

    if blend_norm < 1.0:
        nr = r * (1.0 - blend_norm) + nr * blend_norm
        ng = g * (1.0 - blend_norm) + ng * blend_norm
        nb = b * (1.0 - blend_norm) + nb * blend_norm

    apply_mask = active & (~eye_mask if is_base_skin else True)
    rgba[:, :, 0] = np.where(apply_mask, np.clip(np.round(nr), 0, 255).astype(np.uint8), rgba[:, :, 0])
    rgba[:, :, 1] = np.where(apply_mask, np.clip(np.round(ng), 0, 255).astype(np.uint8), rgba[:, :, 1])
    rgba[:, :, 2] = np.where(apply_mask, np.clip(np.round(nb), 0, 255).astype(np.uint8), rgba[:, :, 2])
    return Image.fromarray(rgba, 'RGBA')


def _decode_part_map(pkg, key, role, max_dim=None):
    """Decodes a full-quality PIL RGBA texture directly from package without WebP loss."""
    if not pkg or not key or getattr(key, 'instance', 0) == 0:
        return None
    res = modinfo.read_resource(pkg, key)
    raw = res[0] if res else None
    if not raw:
        return None
    img = modinfo._decode_for_role(raw, role)
    if img is None:
        return None
    if img.mode != 'RGBA':
        img = img.convert('RGBA')
    if role == 'EmissionMap':
        img = modinfo._normalize_emission_alpha(img)
    if max_dim and max(img.width, img.height) > max_dim:
        img = img.copy()
        img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    if modinfo._is_blank(img, role):
        return None
    if role in ('DiffuseMap', 'ShadowMap'):
        img = modinfo._clear_transparent_color(img)
    return img


def _make_pbr_roughness_img(rough_gray_img, category, is_glass, convert_pbr=True):
    """Builds Blender-friendly glTF MetallicRoughness texture (G=Roughness, B=Metallic)."""
    if rough_gray_img is not None:
        arr = np.asarray(rough_gray_img.convert('RGBA'), dtype=np.float32)
        g = arr[:, :, 0] / 255.0
        if convert_pbr:
            if is_glass:
                g = np.clip(g * 0.25 + 0.04, 0.04, 0.30)
            elif category in ('head', 'body', 'skin', 'face'):
                # Remap TS4 specular to realistic semi-matte skin [0.45..0.82] (eliminates Vaseline look)
                g = 0.45 + g * 0.37
            elif category in ('hair', 'facial_hair', 'eyelashes'):
                g = 0.65 + g * 0.25
            else:
                g = 0.32 + g * 0.58
        rough_u8 = np.clip(np.round(g * 255.0), 0, 255).astype(np.uint8)
        h, w = rough_u8.shape
        out = np.zeros((h, w, 4), dtype=np.uint8)
        out[:, :, 0] = 255
        out[:, :, 1] = rough_u8
        out[:, :, 2] = 0
        out[:, :, 3] = 255
        return Image.fromarray(out, 'RGBA')
    return None


def _default_pbr_factors(category, is_glass):
    if is_glass:
        return (0.08, 0.0)
    if category in ('hair', 'facial_hair', 'eyelashes'):
        return (0.85, 0.0)
    if category in ('head', 'body', 'skin'):
        return (0.62, 0.0)
    if category == 'face':
        return (0.28, 0.0)
    if category == 'accessory':
        return (0.45, 0.15)
    return (0.76, 0.02)


# ============================ glTF 2.0 / GLB Writer ============================

def _pad4(buf, pad_byte=b'\x00'):
    rem = len(buf) % 4
    if rem:
        buf.extend(pad_byte * (4 - rem))


def _write_gltf(out_dir, base_name, is_glb, meshes, materials, bones, ibms_row, bone_nodes_trs, include_rig, bind_worlds=None):
    """Writes a strictly spec-compliant glTF 2.0 (.glb or .gltf + .bin + textures/*.png)."""
    bin_buf = bytearray()
    buffer_views = []
    accessors = []
    gltf_images = []
    gltf_textures = []
    gltf_materials = []
    gltf_meshes = []
    nodes = []
    written_files = []

    tex_dir = os.path.join(out_dir, 'textures')
    if not is_glb:
        os.makedirs(tex_dir, exist_ok=True)

    def add_bv(raw_bytes, target=None):
        _pad4(bin_buf, b'\x00')
        off = len(bin_buf)
        bin_buf.extend(raw_bytes)
        bv = {'buffer': 0, 'byteOffset': off, 'byteLength': len(raw_bytes)}
        if target is not None:
            bv['target'] = target
        idx = len(buffer_views)
        buffer_views.append(bv)
        return idx

    def add_acc(bv_idx, comp_type, count, acc_type, min_v=None, max_v=None):
        acc = {
            'bufferView': bv_idx,
            'componentType': comp_type,
            'count': int(count),
            'type': acc_type,
        }
        if min_v is not None:
            acc['min'] = [float(x) for x in min_v]
        if max_v is not None:
            acc['max'] = [float(x) for x in max_v]
        idx = len(accessors)
        accessors.append(acc)
        return idx

    tex_cache = {}
    def add_image_tex(pil_img, filename, is_srgb=True):
        if pil_img is None:
            return None
        key = (filename,)
        if key in tex_cache:
            return tex_cache[key]
        bio = io.BytesIO()
        pil_img.save(bio, format='PNG', compress_level=3)
        png_bytes = bio.getvalue()
        if is_glb:
            bv_idx = add_bv(png_bytes)
            img_idx = len(gltf_images)
            gltf_images.append({'bufferView': bv_idx, 'mimeType': 'image/png', 'name': os.path.splitext(filename)[0]})
        else:
            tp = os.path.join(tex_dir, filename)
            with open(tp, 'wb') as f:
                f.write(png_bytes)
            written_files.append(tp)
            img_idx = len(gltf_images)
            gltf_images.append({'uri': f'textures/{filename}', 'name': os.path.splitext(filename)[0]})
        tex_idx = len(gltf_textures)
        gltf_textures.append({'sampler': 0, 'source': img_idx})
        tex_cache[key] = tex_idx
        return tex_idx

    for mat in materials:
        rf, mf = mat['roughnessFactor'], mat['metallicFactor']
        pbr = {'roughnessFactor': float(rf), 'metallicFactor': float(mf)}
        if mat.get('baseColorImg') is not None:
            ti = add_image_tex(mat['baseColorImg'], mat['baseColorFile'], is_srgb=True)
            if ti is not None:
                pbr['baseColorTexture'] = {'index': ti}
                pbr['baseColorFactor'] = [1.0, 1.0, 1.0, 1.0]
        else:
            pbr['baseColorFactor'] = mat.get('baseColorFactor', [0.85, 0.85, 0.85, 1.0])

        if mat.get('roughnessImg') is not None:
            ti = add_image_tex(mat['roughnessImg'], mat['roughnessFile'], is_srgb=False)
            if ti is not None:
                pbr['metallicRoughnessTexture'] = {'index': ti}
                pbr['roughnessFactor'] = 1.0

        gm = {
            'name': mat['name'],
            'pbrMetallicRoughness': pbr,
            'doubleSided': bool(mat.get('doubleSided', True)),
        }
        if mat.get('normalImg') is not None:
            ti = add_image_tex(mat['normalImg'], mat['normalFile'], is_srgb=False)
            if ti is not None:
                gm['normalTexture'] = {'index': ti, 'scale': 0.75}
        if mat.get('emissionImg') is not None:
            ti = add_image_tex(mat['emissionImg'], mat['emissionFile'], is_srgb=True)
            if ti is not None:
                gm['emissiveTexture'] = {'index': ti}
                gm['emissiveFactor'] = [1.0, 1.0, 1.0]
        alpha_mode = mat.get('alphaMode', 'OPAQUE')
        if alpha_mode != 'OPAQUE':
            gm['alphaMode'] = alpha_mode
            if alpha_mode == 'MASK':
                gm['alphaCutoff'] = float(mat.get('alphaCutoff', 0.05))
        gltf_materials.append(gm)

    # Build skeleton nodes if rigged
    skins = []
    armature_node_idx = None
    joint_node_indices = []
    root_children = []
    if include_rig and bones:
        armature_node_idx = len(nodes)
        nodes.append({'name': 'Armature', 'children': []})
        root_children.append(armature_node_idx)
        base_j = len(nodes)
        for bi, b in enumerate(bones):
            t, r, s = bone_nodes_trs[bi]
            nodes.append({
                'name': b['name'] or f'bone_{bi}',
                'translation': [float(x) for x in t],
                'rotation': [float(x) for x in r],
                'scale': [float(x) for x in s],
            })
            joint_node_indices.append(base_j + bi)
        for bi, b in enumerate(bones):
            pi = b['parent']
            ni = joint_node_indices[bi]
            if 0 <= pi < len(bones) and pi != bi:
                p_ni = joint_node_indices[pi]
                nodes[p_ni].setdefault('children', []).append(ni)
            else:
                nodes[armature_node_idx]['children'].append(ni)
        # Write inverseBindMatrices (column-major!)
        ibm_col = np.transpose(ibms_row, (0, 2, 1)).astype('<f4').tobytes()
        ibm_bv = add_bv(ibm_col)
        ibm_acc = add_acc(ibm_bv, 5126, len(bones), 'MAT4')
        skins.append({
            'name': 'Armature',
            'inverseBindMatrices': ibm_acc,
            'joints': joint_node_indices,
            'skeleton': armature_node_idx,
        })

    # Write meshes (note: each mesh entry can contain 1 or more primitives if merged!)
    for m in meshes:
        prims = []
        sub_list = m.get('primitives') or [m]
        for pm in sub_list:
            pos = pm['positions'].astype('<f4')
            nrm = pm['normals'].astype('<f4')
            uv0 = pm['uvs'].astype('<f4').copy()
            if not pm.get('uvIsGltf', False):
                uv0[:, 1] = 1.0 - uv0[:, 1]

            pos_min = pos.min(axis=0).tolist()
            pos_max = pos.max(axis=0).tolist()
            pos_bv = add_bv(pos.tobytes(), 34962)
            nrm_bv = add_bv(nrm.tobytes(), 34962)
            uv_bv = add_bv(uv0.tobytes(), 34962)

            attrs = {
                'POSITION': add_acc(pos_bv, 5126, len(pos), 'VEC3', pos_min, pos_max),
                'NORMAL': add_acc(nrm_bv, 5126, len(nrm), 'VEC3'),
                'TEXCOORD_0': add_acc(uv_bv, 5126, len(uv0), 'VEC2'),
            }

            if include_rig and bones:
                si = pm.get('skinIndices')
                sw = pm.get('skinWeights')
                if si is None or sw is None:
                    si = np.zeros((len(pos), 4), dtype='<u2')
                    sw = np.zeros((len(pos), 4), dtype='<f4')
                    sw[:, 0] = 1.0
                else:
                    si = np.clip(si, 0, len(bones) - 1).astype('<u2')
                    sw = sw.astype('<f4').copy()
                    ws = sw.sum(axis=1, keepdims=True)
                    z = ws[:, 0] <= 1e-6
                    sw = np.where(ws > 1e-6, sw / np.maximum(ws, 1e-6), 0.0).astype('<f4')
                    if z.any():
                        sw[z, 0] = 1.0
                        si[z, 0] = 0
                si_bv = add_bv(si.tobytes(), 34962)
                sw_bv = add_bv(sw.tobytes(), 34962)
                attrs['JOINTS_0'] = add_acc(si_bv, 5123, len(si), 'VEC4')
                attrs['WEIGHTS_0'] = add_acc(sw_bv, 5126, len(sw), 'VEC4')

            groups = pm.get('groups') or [{'start': 0, 'count': len(pm['indices']), 'materialIndex': pm.get('materialIndex', 0)}]
            full_idx = pm['indices'].astype('<u4')
            mat_indices_map = pm.get('groupMaterials')
            for gi, grp in enumerate(groups):
                st = int(grp.get('start', 0))
                cnt = int(grp.get('count', len(full_idx)))
                if cnt <= 0:
                    continue
                sub_idx = full_idx[st:st + cnt]
                idx_bv = add_bv(sub_idx.tobytes(), 34963)
                idx_acc = add_acc(idx_bv, 5125, len(sub_idx), 'SCALAR', [int(sub_idx.min())], [int(sub_idx.max())])
                mat_i = mat_indices_map[gi] if mat_indices_map and gi < len(mat_indices_map) else pm.get('materialIndex', 0)
                prims.append({
                    'attributes': attrs,
                    'indices': idx_acc,
                    'material': int(mat_i),
                    'mode': 4,
                })

        if not prims:
            continue
        gm_idx = len(gltf_meshes)
        gltf_meshes.append({'name': m['name'], 'primitives': prims})
        nd = {'name': m['name'], 'mesh': gm_idx}
        if include_rig and skins:
            nd['skin'] = 0
        m_ni = len(nodes)
        nodes.append(nd)
        root_children.append(m_ni)

    doc = {
        'asset': {'version': '2.0', 'generator': 'ZS Sims 4 Viewer Blender Exporter'},
        'scene': 0,
        'scenes': [{'name': 'Sim', 'nodes': root_children}],
        'nodes': nodes,
        'meshes': gltf_meshes,
        'materials': gltf_materials,
        'buffers': [{'byteLength': len(bin_buf)}],
        'bufferViews': buffer_views,
        'accessors': accessors,
    }
    if gltf_textures:
        doc['samplers'] = [{'magFilter': 9729, 'minFilter': 9987, 'wrapS': 10497, 'wrapT': 10497}]
        doc['textures'] = gltf_textures
        doc['images'] = gltf_images
    if skins:
        doc['skins'] = skins

    if is_glb:
        _pad4(bin_buf, b'\x00')
        doc['buffers'][0]['byteLength'] = len(bin_buf)
        jbytes = bytearray(json.dumps(doc, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
        _pad4(jbytes, b' ')
        total_len = 12 + 8 + len(jbytes) + 8 + len(bin_buf)
        out_path = os.path.join(out_dir, f'{base_name}.glb')
        with open(out_path, 'wb') as f:
            f.write(struct.pack('<III', 0x46546C67, 2, total_len))
            f.write(struct.pack('<II', len(jbytes), 0x4E4F534A))
            f.write(jbytes)
            f.write(struct.pack('<II', len(bin_buf), 0x004E4942))
            f.write(bin_buf)
        written_files.append(out_path)
        return out_path, written_files
    else:
        bin_name = f'{base_name}.bin'
        bin_path = os.path.join(out_dir, bin_name)
        doc['buffers'][0]['uri'] = bin_name
        with open(bin_path, 'wb') as f:
            f.write(bin_buf)
        written_files.append(bin_path)
        out_path = os.path.join(out_dir, f'{base_name}.gltf')
        with open(out_path, 'w', encoding='utf-8') as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
        written_files.append(out_path)
        return out_path, written_files


# ============================ OBJ + MTL Writer ============================

def _write_obj(out_dir, base_name, meshes, materials):
    tex_dir = os.path.join(out_dir, 'textures')
    os.makedirs(tex_dir, exist_ok=True)
    written_files = []

    mtl_name = f'{base_name}.mtl'
    mtl_path = os.path.join(out_dir, mtl_name)
    obj_path = os.path.join(out_dir, f'{base_name}.obj')

    saved_tex = set()
    def save_png(img, fn):
        if img is None:
            return None
        p = os.path.join(tex_dir, fn)
        if fn not in saved_tex:
            img.save(p, format='PNG', compress_level=3)
            saved_tex.add(fn)
            written_files.append(p)
        return f'textures/{fn}'

    with open(mtl_path, 'w', encoding='utf-8') as mf:
        mf.write('# ZS Sims 4 Viewer MTL Export\n\n')
        for mat in materials:
            mf.write(f"newmtl {mat['name']}\n")
            mf.write('Ka 0.0000 0.0000 0.0000\n')
            mf.write('Kd 1.0000 1.0000 1.0000\n')
            mf.write('Ks 0.1500 0.1500 0.1500\n')
            mf.write(f"Pr {mat['roughnessFactor']:.4f}\n")
            mf.write('d 1.0000\nillum 2\n')
            kd_rel = save_png(mat.get('baseColorImg'), mat.get('baseColorFile', ''))
            if kd_rel:
                mf.write(f'map_Kd {kd_rel}\n')
                if mat.get('alphaMode', 'OPAQUE') != 'OPAQUE':
                    mf.write(f'map_d {kd_rel}\n')
            nrm_rel = save_png(mat.get('normalImg'), mat.get('normalFile', ''))
            if nrm_rel:
                mf.write(f'map_Bump -bm 0.75 {nrm_rel}\n')
            rgh_rel = save_png(mat.get('roughnessImg'), mat.get('roughnessFile', ''))
            if rgh_rel:
                mf.write(f'map_Pr {rgh_rel}\n')
            emi_rel = save_png(mat.get('emissionImg'), mat.get('emissionFile', ''))
            if emi_rel:
                mf.write(f'map_Ke {emi_rel}\n')
            mf.write('\n')
    written_files.append(mtl_path)

    v_off = 1
    vt_off = 1
    vn_off = 1
    with open(obj_path, 'w', encoding='utf-8') as of:
        of.write('# ZS Sims 4 Viewer OBJ Export\n')
        of.write(f'mtllib {mtl_name}\n\n')
        for m in meshes:
            of.write(f"o {m['name']}\n")
            sub_list = m.get('primitives') or [m]
            for pm in sub_list:
                pos = pm['positions']
                nrm = pm['normals']
                uv = pm['uvs'].copy()
                if pm.get('uvIsGltf', False):
                    uv[:, 1] = 1.0 - uv[:, 1]
                for x, y, z in pos:
                    of.write(f'v {x:.6f} {y:.6f} {z:.6f}\n')
                for u, v in uv:
                    of.write(f'vt {u:.6f} {v:.6f}\n')
                for nx, ny, nz in nrm:
                    of.write(f'vn {nx:.6f} {ny:.6f} {nz:.6f}\n')

                groups = pm.get('groups') or [{'start': 0, 'count': len(pm['indices']), 'materialIndex': pm.get('materialIndex', 0)}]
                full_idx = pm['indices']
                mat_map = pm.get('groupMaterials')
                for gi, grp in enumerate(groups):
                    st = int(grp.get('start', 0))
                    cnt = int(grp.get('count', len(full_idx)))
                    if cnt <= 0:
                        continue
                    mi = mat_map[gi] if mat_map and gi < len(mat_map) else pm.get('materialIndex', 0)
                    of.write(f"g {m['name']}_{gi}\n")
                    of.write(f"usemtl {materials[int(mi)]['name']}\n")
                    tris = full_idx[st:st + cnt].reshape(-1, 3)
                    for a, b, c in tris:
                        ia = int(a) + v_off; ib = int(b) + v_off; ic = int(c) + v_off
                        ta = int(a) + vt_off; tb = int(b) + vt_off; tc = int(c) + vt_off
                        na = int(a) + vn_off; nb = int(b) + vn_off; nc = int(c) + vn_off
                        of.write(f'f {ia}/{ta}/{na} {ib}/{tb}/{nb} {ic}/{tc}/{nc}\n')
                vc = len(pos)
                v_off += vc; vt_off += vc; vn_off += vc
            of.write('\n')
    written_files.append(obj_path)
    return obj_path, written_files


# ============================ setup_blender.py Generator ============================

def _write_setup_blender_script(out_dir, main_filename, fmt, rig_mode='simple'):
    script_path = os.path.join(out_dir, 'setup_blender.py')
    abs_out_dir = os.path.abspath(out_dir)
    code = f'''# Auto-generated by ZS Sims 4 Viewer
# Run in Blender: Scripting -> Open -> setup_blender.py -> Run Script (Alt+P)
# Or via CLI: blender --python setup_blender.py
import os
import bpy
from mathutils import Vector

MODEL_NAME = {main_filename!r}
EXPORT_DIR = {abs_out_dir!r}
FMT = {fmt!r}
RIG_MODE = {rig_mode!r}


def _resolve_model_path():
    candidates = []

    # 1. Standard __file__ when launched from CLI (--python) or some Blender builds
    try:
        if '__file__' in globals() and __file__ and os.path.isfile(__file__):
            candidates.append(os.path.dirname(os.path.abspath(__file__)))
    except Exception:
        pass

    # 2. Active Text Editor datablock in Blender Scripting workspace
    try:
        sd = getattr(bpy.context, 'space_data', None)
        txt = getattr(sd, 'text', None)
        if txt and getattr(txt, 'filepath', ''):
            fp = bpy.path.abspath(txt.filepath)
            if fp:
                candidates.append(os.path.dirname(os.path.abspath(fp)))
    except Exception:
        pass

    # 3. Any open Text datablock in bpy.data.texts matching setup_blender.py or containing the model
    try:
        for txt in getattr(bpy.data, 'texts', []):
            tfp = getattr(txt, 'filepath', '')
            if tfp:
                fp = bpy.path.abspath(tfp)
                if fp:
                    candidates.append(os.path.dirname(os.path.abspath(fp)))
    except Exception:
        pass

    # 4. Exact export directory where ZS Sims 4 Viewer saved this model
    if EXPORT_DIR:
        candidates.append(EXPORT_DIR)

    # 5. Directory of the current .blend file (if saved)
    try:
        blend_dir = bpy.path.abspath('//')
        if blend_dir:
            candidates.append(os.path.abspath(blend_dir))
    except Exception:
        pass

    checked = []
    seen = set()
    for d in candidates:
        if not d:
            continue
        norm_d = os.path.normpath(d)
        if norm_d in seen:
            continue
        seen.add(norm_d)
        p = os.path.join(norm_d, MODEL_NAME)
        checked.append(p)
        if os.path.isfile(p):
            return p

    raise FileNotFoundError(f"Model file '{{MODEL_NAME}}' not found. Checked: {{checked}}")


MODEL_PATH = _resolve_model_path()
before_objs = set(bpy.data.objects)
before_mats = set(bpy.data.materials)

if FMT in ('glb', 'gltf'):
    bpy.ops.import_scene.gltf(filepath=MODEL_PATH)
elif FMT == 'obj':
    if hasattr(bpy.ops.wm, 'obj_import'):
        bpy.ops.wm.obj_import(filepath=MODEL_PATH)
    else:
        bpy.ops.import_scene.obj(filepath=MODEL_PATH)

new_objs = [o for o in bpy.data.objects if o not in before_objs]
new_mats = [m for m in bpy.data.materials if m not in before_mats]

# Configure newly imported materials for Cycles/Eevee (Alpha Hashed for hair/lashes/glass + gentle Skin SSS)
for mat in new_mats:
    if not mat.use_nodes or not mat.node_tree:
        continue
    name_l = mat.name.lower()
    is_alpha_layer = (not name_l.startswith('head')) and ('nolash' not in name_l) and ('no_lash' not in name_l) and any(k in name_l for k in ('hair', 'lash', 'eyelash', 'wing', 'glass', 'facial_hair'))
    if is_alpha_layer:
        if hasattr(mat, 'blend_method'):
            mat.blend_method = 'HASHED'
        if hasattr(mat, 'surface_render_method'):
            mat.surface_render_method = 'DITHERED'
        if hasattr(mat, 'shadow_method'):
            mat.shadow_method = 'HASHED'
    is_skin_mat = any(k in name_l for k in ('sim_skin', 'head', 'skin', 'body', 'nude'))
    if is_skin_mat and not is_alpha_layer:
        for node in mat.node_tree.nodes:
            if node.type == 'BSDF_PRINCIPLED':
                for s_name in ('Subsurface Weight', 'Subsurface'):
                    if s_name in node.inputs:
                        node.inputs[s_name].default_value = 0.06
                        break

# Configure Armature viewport display, remove default glTF Icosphere bone shapes,
# and set up clean anatomical chains + Auto IK + Bone Collections for simplified rigs
def _orient_simplified_armature(arm_obj):
    if RIG_MODE not in ('simple', 'body_only') or not arm_obj.data:
        return
    try:
        bpy.ops.object.select_all(action='DESELECT')
    except Exception:
        pass
    try:
        arm_obj.select_set(True)
        bpy.context.view_layer.objects.active = arm_obj
    except Exception:
        return

    try:
        bpy.ops.object.mode_set(mode='EDIT')
        eb = arm_obj.data.edit_bones
        chain_links = [
            ('Hips', 'Spine', False),
            ('Spine', 'Spine1', True),
            ('Spine1', 'Chest', True),
            ('Chest', 'Neck', True),
            ('Neck', 'Head', True),
        ]
        for s in ('L', 'R'):
            chain_links.extend([
                (f'Shoulder.{{s}}', f'UpperArm.{{s}}', False),
                (f'UpperArm.{{s}}', f'Forearm.{{s}}', True),
                (f'Forearm.{{s}}', f'Hand.{{s}}', True),
                (f'Thigh.{{s}}', f'Calf.{{s}}', True),
                (f'Calf.{{s}}', f'Foot.{{s}}', True),
                (f'Foot.{{s}}', f'Toe.{{s}}', True),
            ])
            for fn in ('Thumb', 'Index', 'Mid', 'Ring', 'Pinky'):
                chain_links.append((f'{{fn}}0.{{s}}', f'{{fn}}1.{{s}}', True))
                chain_links.append((f'{{fn}}1.{{s}}', f'{{fn}}2.{{s}}', True))
        chain_links.extend([
            ('Penis.Base', 'Penis.01', False),
            ('Penis.01', 'Penis.Mid', True),
            ('Penis.Mid', 'Penis.02', True),
            ('Penis.02', 'Penis.Tip', True),
        ])

        for p_name, c_name, conn in chain_links:
            pb = eb.get(p_name)
            cb = eb.get(c_name)
            if pb and cb and (cb.head - pb.head).length > 1e-4:
                pb.tail = cb.head.copy()
                cb.use_connect = conn

        # Clean leaf tails (Blender Z-up, -Y forward)
        if 'Root' in eb:
            eb['Root'].tail = eb['Root'].head + Vector((0.0, -0.22, 0.0))
        if 'Head' in eb:
            eb['Head'].tail = eb['Head'].head + Vector((0.0, 0.0, 0.16))
        if 'Jaw' in eb:
            eb['Jaw'].tail = eb['Jaw'].head + Vector((0.0, -0.06, -0.03))
        if 'Penis.Tip' in eb:
            p2 = eb.get('Penis.02') or eb.get('Penis.Mid') or eb.get('Penis.Base')
            ptip = eb['Penis.Tip']
            pdir = (ptip.head - p2.head) if p2 else Vector((0.0, -0.04, 0.0))
            ptip.tail = ptip.head + (pdir.normalized() * 0.035 if pdir.length > 1e-4 else Vector((0.0, -0.035, 0.0)))
        if 'Testicles' in eb:
            eb['Testicles'].tail = eb['Testicles'].head + Vector((0.0, 0.0, -0.035))
        for tb_name in ('Testicle.L', 'Testicle.R'):
            if tb_name in eb:
                eb[tb_name].tail = eb[tb_name].head + Vector((0.0, -0.025, 0.0))
        for bb_name in ('Butt.L', 'Butt.R'):
            if bb_name in eb:
                eb[bb_name].tail = eb[bb_name].head + Vector((0.0, 0.06, 0.0))
        if 'Anus' in eb:
            eb['Anus'].tail = eb['Anus'].head + Vector((0.0, 0.04, 0.0))
        for vb_name in ('Vagina.Up', 'Vagina.Low'):
            if vb_name in eb:
                eb[vb_name].tail = eb[vb_name].head + Vector((0.0, -0.03, 0.0))
        for s in ('L', 'R'):
            if f'Eye.{{s}}' in eb:
                eb[f'Eye.{{s}}'].tail = eb[f'Eye.{{s}}'].head + Vector((0.0, -0.04, 0.0))
            if f'Toe.{{s}}' in eb:
                eb[f'Toe.{{s}}'].tail = eb[f'Toe.{{s}}'].head + Vector((0.0, -0.07, 0.0))
            hand_b = eb.get(f'Hand.{{s}}')
            if hand_b:
                mid0 = eb.get(f'Mid0.{{s}}')
                if mid0 and (mid0.head - hand_b.head).length > 1e-4:
                    hand_b.tail = mid0.head.copy()
                else:
                    fa = eb.get(f'Forearm.{{s}}')
                    d = (hand_b.head - fa.head) if fa else Vector((0.0, 0.0, -1.0))
                    if d.length > 1e-4:
                        hand_b.tail = hand_b.head + d.normalized() * 0.09
            for fn in ('Thumb', 'Index', 'Mid', 'Ring', 'Pinky'):
                b1 = eb.get(f'{{fn}}1.{{s}}')
                b2 = eb.get(f'{{fn}}2.{{s}}')
                if b1 and b2:
                    d = b2.head - b1.head
                    if d.length > 1e-4:
                        b2.tail = b2.head + d * 0.75
    finally:
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:
            pass

    arm_obj.show_in_front = True
    arm_obj.data.display_type = 'OCTAHEDRAL'
    if arm_obj.pose and hasattr(arm_obj.pose, 'use_auto_ik'):
        arm_obj.pose.use_auto_ik = True

    if hasattr(arm_obj.data, 'collections'):
        for existing in list(arm_obj.data.collections):
            try:
                arm_obj.data.collections.remove(existing)
            except Exception:
                pass
        c_body = arm_obj.data.collections.new('Body')
        c_hands = arm_obj.data.collections.new('Hands') if RIG_MODE == 'simple' else None
        c_face = arm_obj.data.collections.new('Face') if RIG_MODE == 'simple' else None
        anat_prefixes = ('Penis.', 'Testicle', 'Butt.', 'Vagina.')
        has_anat = any(b.name.startswith(anat_prefixes) or b.name == 'Anus' for b in arm_obj.data.bones)
        c_anat = arm_obj.data.collections.new('Anatomy') if has_anat else None
        finger_prefixes = ('Thumb', 'Index', 'Mid', 'Ring', 'Pinky')
        for b in arm_obj.data.bones:
            if c_anat and (b.name.startswith(anat_prefixes) or b.name == 'Anus'):
                c_anat.assign(b)
            elif c_face and (b.name == 'Jaw' or b.name.startswith('Eye.')):
                c_face.assign(b)
            elif c_hands and b.name.startswith(finger_prefixes):
                c_hands.assign(b)
            else:
                c_body.assign(b)


for obj in new_objs:
    if obj.type == 'ARMATURE':
        if obj.pose:
            for pb in obj.pose.bones:
                pb.custom_shape = None
        if RIG_MODE in ('simple', 'body_only'):
            _orient_simplified_armature(obj)
        else:
            obj.show_in_front = False
            if obj.data:
                obj.data.display_type = 'STICK'

for col in list(bpy.data.collections):
    if col.name.startswith('glTF_not_exported'):
        for co in list(col.objects):
            if co not in before_objs:
                mesh_data = co.data if co.type == 'MESH' else None
                bpy.data.objects.remove(co, do_unlink=True)
                if mesh_data and mesh_data.users == 0:
                    bpy.data.meshes.remove(mesh_data)
        if len(col.objects) == 0:
            bpy.data.collections.remove(col)

print('ZS Sims 4 Viewer: Sim imported & configured cleanly:', MODEL_PATH)
'''
    with open(script_path, 'w', encoding='utf-8') as f:
        f.write(code)
    return script_path


# ============================ Main Entrypoint ============================

def _extract_cc_deformer_like_api(full_p, cd, game_dir):
    """Mirrors /api/package/deformers filtering for merged packages and modifierInstances."""
    sub_name_arg = (cd.get('subModName') or '').strip() or None
    mod_insts = cd.get('modifierInstances') or []
    if isinstance(mod_insts, list) and mod_insts:
        modifier_specs = []
        for x in mod_insts:
            if not x or not x.get('instanceHex'):
                continue
            try:
                i_val = int(str(x['instanceHex']).lower().replace('0x', ''), 16)
                w_val = float(x.get('value', 1.0) if x.get('value') is not None else 1.0)
                if i_val:
                    modifier_specs.append((i_val, w_val))
            except Exception:
                pass
        if modifier_specs:
            return deformers.extract_package_weighted_modifiers(
                full_p, modifier_specs, sub_name=sub_name_arg, game_dir=game_dir
            )

    target_inst = None
    inst_h = cd.get('instanceHex') or ''
    if inst_h:
        try:
            target_inst = int(str(inst_h).lower().replace('0x', ''), 16)
        except Exception:
            target_inst = None

    filter_instances = None
    matched_sub_name = sub_name_arg
    try:
        pkg = dbpf.open_package(full_p)
        if pkg:
            m_entries = pkg.by_type(MANIFEST_TYPE)
            if m_entries:
                sub_packages = parse_merge_manifest(pkg.read(m_entries[0]))
                matched_sub = None
                if sub_name_arg:
                    s_clean = sub_name_arg.lower().replace('.package', '').strip()
                    for sub in sub_packages:
                        sub_n = (sub.get('name') or '').lower().replace('.package', '').strip()
                        if s_clean == sub_n or s_clean in sub_n or sub_n in s_clean:
                            matched_sub = sub
                            break

                def _get_key_inst(k):
                    if isinstance(k, str) and '-' in k:
                        try:
                            return int(k.split('-')[2], 16)
                        except Exception:
                            return None
                    elif isinstance(k, (list, tuple)) and len(k) >= 3:
                        try:
                            return int(k[2])
                        except Exception:
                            return None
                    return None

                if not matched_sub and target_inst:
                    for sub in sub_packages:
                        if any(_get_key_inst(k) == target_inst for k in sub.get('keys', [])):
                            matched_sub = sub
                            break
                if matched_sub:
                    filter_instances = {i for i in (_get_key_inst(k) for k in matched_sub.get('keys', [])) if i is not None}
                    matched_sub_name = matched_sub.get('name') or matched_sub_name

            if target_inst:
                if not filter_instances:
                    filter_instances = {target_inst}
                    linked = deformers.get_linked_instances_in_package(pkg, target_inst)
                    if linked:
                        filter_instances.update(linked)
                else:
                    filter_instances.add(target_inst)
    except Exception:
        pass

    return deformers.extract_package_deformers(
        full_p,
        filter_instances=filter_instances,
        sub_name=matched_sub_name,
        target_inst=target_inst,
        game_dir=game_dir,
    )


def export_sim_to_blender(payload, mods_dir, game_dir, rig_root, progress_cb=None):
    """Exports the current Sim + selected outfit to GLB / glTF / OBJ with HQ textures."""
    def _prog(pct, stage_key, msg=''):
        if callable(progress_cb):
            progress_cb(pct, stage_key, msg)

    opts = payload.get('options') or {}
    fmt = (opts.get('format') or 'glb').lower()
    if fmt not in ('glb', 'gltf', 'obj'):
        fmt = 'glb'
    mesh_mode = (opts.get('meshMode') or 'separate').lower()
    separate_glass = bool(opts.get('separateGlass', True))
    include_hidden_body = bool(opts.get('includeHiddenBody', False))
    weld_seams = bool(opts.get('weldSeams', True))
    include_rig = bool(opts.get('includeRig', True)) and (fmt != 'obj')
    rig_mode = (opts.get('rigMode') or 'simple').lower()
    if rig_mode not in ('simple', 'body_only', 'full'):
        rig_mode = 'simple'
    apply_deformers = bool(opts.get('applyDeformers', True))
    bake_rest_pose = bool(opts.get('bakeBoneRestPose', True)) or (fmt == 'obj') or (not include_rig) or (rig_mode in ('simple', 'body_only'))
    tex_res = (opts.get('textureResolution') or 'hq').lower()  # 'hq' | 'standard' | 'original'
    maps_opts = opts.get('maps') or {}
    use_normal = bool(maps_opts.get('normal', True))
    use_rough = bool(maps_opts.get('roughness', True))
    use_emission = bool(maps_opts.get('emission', True))
    convert_pbr = bool(opts.get('convertPbr', True))
    save_raw_layers = bool(opts.get('saveRawLayers', False))
    ov_opts = opts.get('overlays') or {}
    allow_skin_ov = bool(ov_opts.get('skin', True))
    allow_makeup_ov = bool(ov_opts.get('makeup', True))
    allow_tattoos_ov = bool(ov_opts.get('tattoos', True))
    allow_body_hair_ov = bool(ov_opts.get('bodyHair', True))
    gen_script = bool(opts.get('generateBlenderScript', True))

    out_dir = payload['outputDir']
    export_name = _safe_name(payload.get('exportName') or 'Sim_Export', 'Sim_Export')
    os.makedirs(out_dir, exist_ok=True)
    raw_dir = os.path.join(out_dir, 'raw_layers') if save_raw_layers else None
    if raw_dir:
        os.makedirs(raw_dir, exist_ok=True)

    sim_info = payload.get('sim') or {}
    preview_state = payload.get('previewState') or {}
    rig_id = (preview_state.get('rigId') or sim_info.get('rigId') or ('ym' if str(sim_info.get('gender', '')).lower() == 'male' else 'yf')).lower()

    _prog(5, 'loading_rig', 'Loading base rig...')
    if rig_id in ('ym', 'yf'):
        glb_file = 'Man.glb' if rig_id == 'ym' else 'Woman.glb'
        vids_file = 'Man_head_vids.json' if rig_id == 'ym' else 'Woman_head_vids.json'
        rig = _read_glb_rig(os.path.join(rig_root, glb_file), os.path.join(rig_root, vids_file))
    else:
        rig = _read_json_rig(rig_root, rig_id)

    bones = rig['bones']
    bind_worlds = rig['bindWorlds']
    ibms_row = rig['ibmsRow']
    all_meshes = list(rig['meshes'])

    ww_info = None
    if rig_id in ('ym', 'yf') and preview_state.get('useWwAnatomy', True) and mods_dir:
        try:
            ww_info = ww_anatomy.find_ww_anatomy(mods_dir)
            if ww_info and ww_info.get('installed') and ww_info.get('rigBones'):
                bones, bind_worlds, ibms_row = ww_anatomy.inject_ww_bones_into_glb_rig(
                    bones, bind_worlds, ibms_row, ww_info['rigBones']
                )
        except Exception:
            ww_info = None

    # Target HQ texture sizes
    if tex_res == 'standard':
        skin_w, skin_h = 1024, 2048
        part_max_dim = 2048
    elif tex_res == 'original':
        skin_w, skin_h = 2048, 4096
        part_max_dim = 4096
    else:  # 'hq'
        skin_w, skin_h = 2048, 4096
        part_max_dim = 4096

    _prog(15, 'extracting_cc', 'Extracting outfit meshes and overlays...')
    items = payload.get('items') or []
    equipped_cc_meshes = []
    overlay_records = []
    hair_scalp_overlays = []

    def _resolve_pkg_path(rel_p):
        if not rel_p:
            return None
        if rel_p.startswith('__game__/'):
            return os.path.join(game_dir, rel_p[len('__game__/'):].replace('/', os.sep)) if game_dir else None
        return os.path.join(mods_dir, rel_p.replace('/', os.sep)) if mods_dir else None

    def _process_export_item(item):
        if _is_base_anatomical_item(item):
            return
        rel_p = item.get('relPath') or ''
        inst_hex = item.get('instanceHex') or ''
        geom_inst_hex = (item.get('geomInstanceHex') or '').strip()
        full_p = _resolve_pkg_path(rel_p)
        if not full_p or not os.path.isfile(full_p) or (not inst_hex and not geom_inst_hex):
            return

        info = None
        part = None
        if geom_inst_hex:
            pj = {'name': item.get('name') or 'HeadOverride', 'bodyType': int(item.get('slotCode') or 3), 'compositionMethod': 0}
            cat = _get_clothing_category(item)
            try:
                g_int = int(geom_inst_hex.lower().replace('0x', ''), 16)
                mesh_res = modinfo.geom_mesh_zsm(full_p, g_int, lod=0)
            except Exception:
                mesh_res = None
        else:
            try:
                inst_int = int(str(inst_hex).replace('0x', ''), 16)
                info = modinfo.load_targeted(full_p, rel_p, inst_int)
                part = next((pt for pt in (info.parts or []) if pt.key.instance == inst_int), None)
                if not part:
                    return
                part.resolve_textures(info.pkg)
                pj = part.to_json(info.pkg)
            except Exception:
                return

            cat = _get_clothing_category(item)
            mesh_res = None
            try:
                mesh_res = info.mesh_json(part.index, 0)
            except Exception:
                mesh_res = None

        part_textures = (part.textures or {}) if part is not None else {}

        hdr = None
        if isinstance(mesh_res, str) and os.path.isfile(mesh_res):
            try:
                hdr, pos, nrm, uvs, uv2, tri_idx, si_raw, sw_raw = _read_zsm1(mesh_res)
            except Exception:
                hdr = None

        is_dummy_mesh = (hdr is None) or (int(hdr.get('vertexCount', 0)) < 15)
        if is_dummy_mesh:
            # 2D Skin Overlay / Makeup / Tattoo / BodyHair
            dk = part_textures.get('DiffuseMap')
            if dk and info is not None:
                ov_img = _decode_part_map(info.pkg, dk, 'DiffuseMap', max_dim=part_max_dim)
                if ov_img is not None:
                    ov_grp = _overlay_group(item, pj)
                    if (ov_grp == 'skin' and allow_skin_ov) or (ov_grp == 'makeup' and allow_makeup_ov) or (ov_grp == 'tattoos' and allow_tattoos_ov) or (ov_grp == 'bodyHair' and allow_body_hair_ov):
                        overlay_records.append({
                            'img': ov_img,
                            'priority': _overlay_priority(item, pj),
                            'inst': inst_hex,
                            'shouldBlend': _should_blend_with_skin(item, pj) and (ov_grp != 'bodyHair'),
                            'name': _safe_name(item.get('subModName') or item.get('name') or item.get('modName') or inst_hex),
                        })
            return

        # 3D Mesh Item
        si_remapped = None
        sw_remapped = None
        if bones and si_raw is not None and sw_raw is not None:
            l2s, fb = _remap_bone_indices(hdr.get('boneNames'), bones)
            si_remapped = np.zeros_like(si_raw)
            l2s_arr = np.asarray(l2s, dtype=np.uint16)
            for k in range(4):
                col = si_raw[:, k]
                si_remapped[:, k] = np.where(col < len(l2s_arr), l2s_arr[np.minimum(col, max(0, len(l2s_arr) - 1))], fb)
            sw_remapped = sw_raw

        part_name_low = (pj.get('name') or '').lower()
        tag_list = pj.get('tagList') or []
        has_nude_tag = any(str(t).lower().startswith('nudepart:') for t in tag_list)
        slot_txt = f"{item.get('slotName','')} {item.get('bodyTypeName','')} {item.get('name','')} {item.get('subModName','')} {item.get('modName','')} {part_name_low}".lower()
        item_sc = int((item.get('slotCode') if item.get('slotCode') is not None else item.get('bodyType')) or (pj.get('bodyType') if pj else None) or -1)
        is_head_override = (cat == 'head') or (item_sc == 3) or bool(item.get('isHeadOverride') or item.get('isGeomOverride'))
        is_wings = (cat == 'wings') or (hdr.get('shader') == 'SimWings') or ('wing' in slot_txt or 'крыл' in slot_txt)
        is_eyelash = (not is_wings) and (not is_head_override) and (cat == 'eyelashes' or item_sc == 37 or bool(re.search(r'\b(?:eyelash|eyelashes|mascara|lashes|lash)\b|ресниц|тушь', slot_txt)))
        is_hair = (not is_eyelash) and (cat in ('hair', 'facial_hair'))
        is_clothing = (not is_eyelash and not is_wings) and (cat in ('top', 'bottom', 'fullbody', 'shoes'))
        part_comp_method = int(pj.get('compositionMethod') if pj and pj.get('compositionMethod') is not None else -1)
        is_skin_comp_body = (part_comp_method in (1, 3)) and (item_sc in (3, 4, 5, 6, 7, 8))
        is_socks_or_tights = (not is_eyelash and not is_wings) and (item_sc in (36, 42) or bool(re.search(r'\b(?:socks?|tights?|stockings?|legwarmers?)\b|носк|колгот|чулк|гетр', slot_txt)))
        is_head_acc = (item_sc in (1, 10, 11)) or bool(re.search(r'\b(?:earrings?|glasses|eyewear|piercings?|nosering|lipring|browring|hat|headdeco)\b|серьг|очки|пирсинг|шляп', slot_txt))
        has_body_morph_uv2 = False
        if cat == 'accessory' and not is_eyelash and not is_wings and not is_head_acc and uv2 is not None and len(uv2) > 0:
            uv2_arr = np.asarray(uv2, dtype=np.float32)
            nz_uv2 = (np.abs(uv2_arr[:, 0]) > 1e-4) | (np.abs(uv2_arr[:, 1]) > 1e-4)
            has_body_morph_uv2 = bool((nz_uv2 & (uv2_arr[:, 1] >= 0.30) & (uv2_arr[:, 1] <= 1.05)).any())
        is_body_fitted_acc = (not is_eyelash and not is_wings and not is_hair) and (is_socks_or_tights or item_sc == 13 or has_body_morph_uv2 or bool(re.search(r'\b(?:gloves?|garters?|harness|armband|legband|anklet)\b|garter|подвязк|портуп|перчат', slot_txt)))
        _canon_nude_insts = {
            '0x000000000000198c', '0x000000000000199b', '0x00000000000019a2',
            '0x00000000000019a0', '0x00000000000019ae', '0x000000000000199d',
            '0x0000000000001990', '0x00000000000019a3', '0x000000000000198f',
            '0x0000000000046bd7', '0x0000000000046bd9', '0x0000000000030460',
            '0x00000000000169ca',
        }
        is_explicit_nude = is_head_override or has_nude_tag or is_skin_comp_body or (inst_hex.lower() in _canon_nude_insts) or bool(item.get('isWwFallback')) or bool(re.search(r'_nude\b|nudetop|nudebottom|nudeshoes|nudebody|top_nude|bottom_nude|shoes_nude|body_nude|_naked\b|bodeii|alluredr|allureacc|default[\s_-]*(?:male|female|m|f)[\s_-]*(?:top|bottom|body|feet|shoes)', slot_txt))
        is_nude = (not is_hair and not is_eyelash and not is_wings) and (is_explicit_nude or (not is_clothing and hdr.get('shader') == 'SimSkin' and 'diffusemap' not in {k.lower() for k in part_textures}))

        # Hair scalp underlayer for base skin
        if is_hair and allow_skin_ov and info is not None and part_textures.get('DiffuseMap'):
            h_img = _decode_part_map(info.pkg, part_textures.get('DiffuseMap'), 'DiffuseMap', max_dim=part_max_dim)
            if h_img is not None:
                hair_scalp_overlays.append({
                    'img': h_img,
                    'priority': _overlay_priority(item, pj) or 1800,
                    'inst': inst_hex,
                    'isHairScalp': True,
                    'shouldBlend': False,
                    'name': f'HairScalp_{_safe_name(item.get("subModName") or item.get("name") or inst_hex)}',
                })

        # 3D Socks / Tights fitted leg & foot underlayer for base skin
        if is_socks_or_tights and allow_skin_ov and info is not None and part_textures.get('DiffuseMap'):
            s_img = _decode_part_map(info.pkg, part_textures.get('DiffuseMap'), 'DiffuseMap', max_dim=part_max_dim)
            if s_img is not None:
                hair_scalp_overlays.append({
                    'img': s_img,
                    'priority': _overlay_priority(item, pj) or 700,
                    'inst': inst_hex,
                    'isSocksUnderlayer': True,
                    'shouldBlend': False,
                    'name': f'SocksUnder_{_safe_name(item.get("subModName") or item.get("name") or inst_hex)}',
                })

        # Decode textures per material / submesh
        mat_defs = hdr.get('materials') or ([{}] * max(1, len(hdr.get('groups') or [])))
        sub_tex_list = (getattr(part, 'submesh_textures', None) or []) if part is not None else []
        mat_tex_entries = []
        for mi, mdef in enumerate(mat_defs):
            stex = sub_tex_list[mi] if mi < len(sub_tex_list) and sub_tex_list[mi] else part_textures
            dk = stex.get('DiffuseMap') or part_textures.get('DiffuseMap')
            nk = stex.get('NormalMap') or part_textures.get('NormalMap')
            sk = stex.get('SpecularMap') or part_textures.get('SpecularMap')
            smk = stex.get('SpecularMask') or part_textures.get('SpecularMask') or sk
            ek = stex.get('EmissionMap') or part_textures.get('EmissionMap')

            diff_img = _decode_part_map(info.pkg, dk, 'DiffuseMap', max_dim=part_max_dim) if (info is not None and dk) else None
            nrm_img = _decode_part_map(info.pkg, nk, 'NormalMap', max_dim=part_max_dim) if (info is not None and use_normal and nk) else None
            rgh_img = None
            if info is not None and use_rough and (sk or smk):
                mask_i = _decode_part_map(info.pkg, smk, 'SpecularMask', max_dim=part_max_dim) if smk else None
                spec_i = _decode_part_map(info.pkg, sk, 'SpecularMap', max_dim=part_max_dim) if sk else None
                if mask_i is not None or spec_i is not None:
                    rgh_img = modinfo._specular_to_roughness(mask_i, spec_i)
            emi_img = _decode_part_map(info.pkg, ek, 'EmissionMap', max_dim=part_max_dim) if (info is not None and use_emission and ek) else None

            if raw_dir:
                prefix = _safe_name(item.get('subModName') or item.get('name') or item.get('modName') or inst_hex)
                if diff_img is not None: diff_img.save(os.path.join(raw_dir, f'{prefix}_m{mi}_diffuse.png'))
                if nrm_img is not None: nrm_img.save(os.path.join(raw_dir, f'{prefix}_m{mi}_normal.png'))
                if rgh_img is not None: rgh_img.save(os.path.join(raw_dir, f'{prefix}_m{mi}_roughness.png'))
                if emi_img is not None: emi_img.save(os.path.join(raw_dir, f'{prefix}_m{mi}_emission.png'))

            mat_tex_entries.append({
                'shader': mdef.get('shader') or hdr.get('shader') or '',
                'isSkinShader': bool(is_head_override or mdef.get('isSkin') or (mdef.get('shader') == 'SimSkin')),
                'isGlass': bool(mdef.get('isGlass') or mdef.get('shader') == 'SimGlass'),
                'transparent': bool(mdef.get('transparent')),
                'diffuseImg': diff_img,
                'normalImg': nrm_img,
                'roughnessImg': rgh_img,
                'emissionImg': emi_img,
                'shouldBlendGray': (_should_blend_with_skin(item, pj) or is_nude) and (not is_clothing or is_nude or is_skin_comp_body) and not is_hair and not is_eyelash and not is_wings and not is_body_fitted_acc,
            })

        pretty_label = _safe_name(f"{cat}_{item.get('subModName') or item.get('name') or item.get('modName') or inst_hex}")
        equipped_cc_meshes.append({
            'name': pretty_label,
            'baseName': pretty_label,
            'isBase': False,
            'isHead': bool(is_head_override),
            'isEyeOrTeeth': (cat == 'face'),
            'isOverlay': False,
            'isClothing': is_clothing,
            'isHair': is_hair,
            'isEyelash': is_eyelash,
            'isWings': is_wings,
            'isBodyFittedAccessory': is_body_fitted_acc,
            'isSocksOrTights': is_socks_or_tights,
            'isNude': is_nude,
            'isSkinMesh': is_nude or (not is_clothing and not is_hair and not is_eyelash and not is_wings and any(mt['isSkinShader'] for mt in mat_tex_entries)),
            'category': 'head' if is_head_override else cat,
            'positions': pos,
            'bindPositions': pos.copy(),
            'normals': nrm,
            'uvs': uvs,
            'uvIsGltf': False,
            'morphUv': uv2 if uv2 is not None else uvs.copy(),
            'hasRealUv2': uv2 is not None,
            'vertexIds': hdr.get('vertexIds'),
            'indices': tri_idx,
            'skinIndices': si_remapped,
            'skinWeights': sw_remapped,
            'groups': hdr.get('groups') or [{'start': 0, 'count': len(tri_idx), 'materialIndex': 0}],
            'materials': mat_tex_entries,
            'rawPartJson': pj,
        })

    for item in items:
        _process_export_item(item)

    # Determine which base meshes remain visible
    has_top = any(m['category'] == 'top' for m in equipped_cc_meshes)
    has_bottom = any(m['category'] == 'bottom' for m in equipped_cc_meshes)
    has_full = any(m['category'] == 'fullbody' for m in equipped_cc_meshes)
    has_shoes = any(m['category'] == 'shoes' for m in equipped_cc_meshes)

    if (not has_bottom) and (not has_full) and rig_id in ('ym', 'yf') and ww_info and ww_info.get('installed') and preview_state.get('useWwAnatomy', True):
        ww_parts = ww_info.get('parts') or {}
        ww_key = ('male_hard' if preview_state.get('wwErectMode') else 'male_soft') if rig_id == 'ym' else 'female_bottom'
        ww_part = ww_parts.get(ww_key) or (ww_parts.get('male_soft') if rig_id == 'ym' else None)
        if ww_part and ww_part.get('instanceHex') and ww_info.get('relPath'):
            _process_export_item({
                'relPath': ww_info['relPath'],
                'instanceHex': ww_part['instanceHex'],
                'slotCode': ww_part.get('slotCode', 7),
                'slotName': 'Bottom',
                'bodyType': ww_part.get('slotCode', 7),
                'bodyTypeName': 'Bottom',
                'name': ww_part.get('name') or 'WickedWhims Default',
                'modName': 'TURBODRIVER_WickedWhims',
                'subModName': ww_part.get('name') or 'WickedWhims Default',
                'isWwFallback': True,
            })
            has_bottom = any(m['category'] == 'bottom' for m in equipped_cc_meshes)

    has_head = any(m['category'] == 'head' or m.get('isHead') for m in equipped_cc_meshes)
    visible_base = []
    hidden_base = []
    base_rig_head = next((bm for bm in all_meshes if bm.get('isHead')), None)
    head_mesh = next((m for m in equipped_cc_meshes if m.get('isHead') or m['category'] == 'head'), None)
    for bm in all_meshes:
        if bm['isHead'] and head_mesh is None:
            head_mesh = bm
        bn = bm['baseName'].lower()
        covered = (
            (bm['isHead'] and has_head) or
            ((bn == 'top' or bn.startswith('top_') or bn in ('body', 'pu_top', 'iu_top')) and (has_top or has_full)) or
            (('bottom' in bn) and (has_bottom or has_full)) or
            (('feet' in bn or 'shoe' in bn) and has_shoes) or
            ((bn == 'body' or bn.startswith('body_')) and (has_full or (has_top and has_bottom)))
        )
        if covered:
            bm['name'] = f'UnderBody_{bm["baseName"]}'
            hidden_base.append(bm)
        else:
            bm['name'] = 'Head' if bm['isHead'] else ('Eyes' if 'eye' in bn or 'head' in bn else ('Teeth' if 'teeth' in bn else _safe_name(f'Body_{bm["baseName"]}')))
            visible_base.append(bm)

    active_meshes = list(visible_base) + ([m for m in hidden_base] if include_hidden_body else []) + list(equipped_cc_meshes)

    # Step 2: Deformers
    _prog(38, 'applying_deformers', 'Applying BGEO, DMAP, and bone deformers...')
    game_def = None
    cc_def_list = []
    def _norm_h(h):
        s = str(h or '').strip().lower()
        if s.startswith('0x'):
            s = s[2:]
        return s.lstrip('0') or '0'

    if apply_deformers:
        disabled_mods = {_norm_h(x) for x in (preview_state.get('disabledGameModifiers') or []) if x}
        raw_mods = sim_info.get('modifiers') or []
        act_mods = [m for m in raw_mods if _norm_h(m.get('instanceHex')) not in disabled_mods]
        if game_dir and (act_mods or sim_info.get('physiqueInfo')):
            game_def = deformers.extract_game_modifiers(game_dir, act_mods, gender=sim_info.get('gender') or 'female', rig_id=rig_id, physique_info=sim_info.get('physiqueInfo'))
        for cd in (payload.get('deformers') or []):
            full_p = _resolve_pkg_path(cd.get('relPath') or '')
            inst_h = cd.get('instanceHex') or ''
            if not full_p or not os.path.isfile(full_p) or not inst_h:
                continue
            try:
                dd = _extract_cc_deformer_like_api(full_p, cd, game_dir)
                if dd:
                    cc_def_list.append((dd, float(cd.get('strength', 1.0))))
            except Exception:
                pass

    # Always run deformation & bone world evaluation across ALL meshes (including hidden_base if baked)
    def_worlds = _apply_deformers_to_meshes(active_meshes, game_def, cc_def_list, bones, bind_worlds, ibms_row, apply_deformers=apply_deformers, rig_id=rig_id, base_head=base_rig_head)

    # Step 3: Seam welding + skin weight sync + bone rest pose baking
    _prog(50, 'welding_seams', 'Welding body seams and normals...')
    if weld_seams:
        for m in active_meshes:
            _weld_intra_mesh_seams(m, bind_tol=0.0005)
        body_seam_meshes = [m for m in active_meshes if not m['isEyeOrTeeth'] and (m['isBase'] or m['category'] in ('head', 'top', 'bottom', 'fullbody', 'shoes', 'body'))]
        if len(body_seam_meshes) >= 2:
            _weld_cross_mesh_seams(body_seam_meshes, ref_mesh=head_mesh, bind_tol=0.002, max_weld_dist=0.06)

    if bones and len(def_worlds) == len(bones):
        skin_mats = np.array([def_worlds[bi] @ ibms_row[bi] for bi in range(len(bones))], dtype=np.float64)
        rest_worlds = None
        if bake_rest_pose:
            for m in active_meshes:
                _bake_bones_to_mesh(m, skin_mats)
            bone_nodes_trs, export_ibms, rest_worlds = _compute_baked_rest_skeleton(bones, def_worlds)
        else:
            bone_nodes_trs = []
            for bi in range(len(bones)):
                pi = bones[bi]['parent']
                loc = (np.linalg.inv(def_worlds[pi]) @ def_worlds[bi]) if (0 <= pi < len(bones) and pi != bi) else def_worlds[bi]
                sc = [float(np.linalg.norm(loc[:3, c])) for c in range(3)]
                R = loc[:3, :3].copy()
                for c in range(3):
                    if sc[c] > 1e-8:
                        R[:, c] /= sc[c]
                bone_nodes_trs.append(([float(loc[0, 3]), float(loc[1, 3]), float(loc[2, 3])], _mat3_to_quat(R), sc))
            export_ibms = ibms_row
        if include_rig:
            bones, bone_nodes_trs, export_ibms = _simplify_skeleton(
                bones, bone_nodes_trs, export_ibms, active_meshes,
                rig_mode=rig_mode, rest_worlds=rest_worlds,
            )
    else:
        bone_nodes_trs = []
        export_ibms = np.zeros((0, 4, 4), dtype=np.float64)

    if weld_seams:
        shade_meshes = [m for m in active_meshes if not m['isEyeOrTeeth']]
        if shade_meshes:
            _recompute_and_weld_normals(shade_meshes)
        for m in active_meshes:
            if m['isEyeOrTeeth']:
                _recompute_and_weld_normals([m])

    # Step 4: HQ Skin + Overlays Compositing
    _prog(62, 'compositing_textures', 'Compositing HQ skin, overlays, and PBR maps...')
    skin_path = os.path.join(rig_root, rig['defaultSkinRel'].replace('/', os.sep))
    base_skin_img = Image.open(skin_path).convert('RGBA').resize((skin_w, skin_h), Image.Resampling.LANCZOS)

    skin_color_hex = ((sim_info.get('skinToneInfo') or {}).get('hex')) or '#d49a7a'
    blend_skin_tone = bool(preview_state.get('blendSkinTone', True))
    blend_strength = int(preview_state.get('skinToneBlendStrength', 100))

    tone_img = None
    if blend_skin_tone and allow_skin_ov and rig_id in ('ym', 'yf', 'cu', 'pu', 'iu') and sim_info.get('skinTone'):
        try:
            t_png = skintones.get_skintone_texture_png(
                int(sim_info['skinTone']),
                float(sim_info.get('skinToneValShift') or 0.0),
                rig_id,
                game_dir=game_dir,
                mods_dir=mods_dir,
            )
            if t_png:
                tone_img = Image.open(io.BytesIO(t_png)).convert('RGBA')
        except Exception:
            tone_img = None

    tone_cache = {}
    if blend_skin_tone and allow_skin_ov:
        skin_canvas_img = _blend_img_with_skin(base_skin_img, skin_color_hex, blend_strength, is_base_skin=True, tone_img=tone_img, tone_cache=tone_cache)
    else:
        skin_canvas_img = base_skin_img

    all_overlays = sorted(overlay_records + hair_scalp_overlays, key=lambda o: (o['priority'], str(o['inst'])))
    if raw_dir:
        skin_canvas_img.save(os.path.join(raw_dir, 'base_skin_tinted.png'))

    for oi, ov in enumerate(all_overlays):
        oimg = ov['img']
        if blend_skin_tone and ov.get('shouldBlend') and _is_image_grayscale(oimg):
            oimg = _blend_img_with_skin(oimg, skin_color_hex, blend_strength, is_base_skin=False, tone_img=tone_img, tone_cache=tone_cache)
        if raw_dir:
            oimg.save(os.path.join(raw_dir, f'overlay_{oi:02d}_{ov["name"]}.png'))
        if ov.get('isHairScalp'):
            ow, oh = oimg.size
            crop_h = max(1, int(oh * 0.50))
            dst_h = max(1, int(skin_h * 0.50))
            top_part = oimg.crop((0, 0, ow, crop_h)).resize((skin_w, dst_h), Image.Resampling.LANCZOS)
            layer = Image.new('RGBA', (skin_w, skin_h), (0, 0, 0, 0))
            layer.paste(top_part, (0, 0))
            skin_canvas_img = Image.alpha_composite(skin_canvas_img, layer)
        elif ov.get('isSocksUnderlayer'):
            ow, oh = oimg.size
            crop_w = max(1, int(ow * 0.51))
            crop_y = int(oh * 0.66)
            dst_w = max(1, int(skin_w * 0.51))
            dst_y = int(skin_h * 0.66)
            dst_h = max(1, skin_h - dst_y)
            leg_part = oimg.crop((0, crop_y, crop_w, oh)).resize((dst_w, dst_h), Image.Resampling.LANCZOS)
            layer = Image.new('RGBA', (skin_w, skin_h), (0, 0, 0, 0))
            layer.paste(leg_part, (0, dst_y))
            skin_canvas_img = Image.alpha_composite(skin_canvas_img, layer)
        else:
            o_rs = oimg.resize((skin_w, skin_h), Image.Resampling.LANCZOS) if oimg.size != (skin_w, skin_h) else oimg
            skin_canvas_img = Image.alpha_composite(skin_canvas_img, o_rs)

    # Extract Base Eyes / Teeth textures from Man.glb / Woman.glb if present, else blank clean material
    # Build final export materials & mesh list
    _prog(78, 'building_materials', 'Preparing PBR materials...')
    export_materials = []
    shared_skin_mat_idx = None

    def _get_shared_skin_mat():
        nonlocal shared_skin_mat_idx
        if shared_skin_mat_idx is not None:
            return shared_skin_mat_idx
        rf, mf = _default_pbr_factors('skin', False)
        shared_skin_mat_idx = len(export_materials)
        export_materials.append({
            'name': 'Sim_Skin',
            'baseColorImg': skin_canvas_img,
            'baseColorFile': 'Sim_Skin_Diffuse.png',
            'normalImg': None,
            'roughnessImg': None,
            'emissionImg': None,
            'roughnessFactor': rf,
            'metallicFactor': mf,
            'doubleSided': False,
            'alphaMode': 'OPAQUE',
        })
        return shared_skin_mat_idx

    solid_prims = []
    glass_prims = []
    final_meshes = []

    used_mat_names = {}
    def _uniq_mat_name(raw_nm):
        n = _safe_name(raw_nm, 'Mat')
        c = used_mat_names.get(n, 0) + 1
        used_mat_names[n] = c
        return n if c == 1 else f'{n}_{c}'

    for m in active_meshes:
        if m['isBase']:
            if m['isEyeOrTeeth']:
                # Base eyes/teeth share the composited head texture (canonical Sims 4 UV eye/teeth corner tiles!)
                mi = len(export_materials)
                rf, mf = _default_pbr_factors('face', False)
                export_materials.append({
                    'name': _uniq_mat_name(m['name']),
                    'baseColorImg': skin_canvas_img,
                    'baseColorFile': 'Sim_Skin_Diffuse.png',
                    'normalImg': None,
                    'roughnessImg': None,
                    'emissionImg': None,
                    'roughnessFactor': rf,
                    'metallicFactor': mf,
                    'doubleSided': False,
                    'alphaMode': 'OPAQUE',
                })
            else:
                mi = _get_shared_skin_mat()
            m['materialIndex'] = mi
            m['groupMaterials'] = [mi] * len(m['groups'])
            if mesh_mode == 'merged':
                solid_prims.append(m)
            else:
                final_meshes.append(m)
            continue

        # CC Mesh: prepare per-group material
        grp_mats = []
        grp_is_alpha = []
        mat_defs = m['materials']
        for gi, grp in enumerate(m['groups']):
            mat_slot = int(grp.get('materialIndex', 0))
            mdef = mat_defs[mat_slot] if mat_slot < len(mat_defs) else mat_defs[0]
            diff_img = mdef.get('diffuseImg')
            is_glass = bool(mdef.get('isGlass') or (mdef.get('transparent') and not m['isClothing'] and not m['isHair'] and not m['isEyelash'] and not mdef.get('isSkinShader')))
            is_alpha = bool(is_glass or m['isHair'] or m['isEyelash'] or m['isWings'] or mdef.get('transparent'))

            # Composite skin underneath clothing / nude / SimSkin submeshes
            needs_skin_comp = (m['isClothing'] or m['isNude'] or m['isSkinMesh'] or mdef.get('isSkinShader')) and not m['isHair'] and not m['isEyelash'] and not m['isWings']
            if needs_skin_comp:
                if diff_img is None:
                    final_diff = skin_canvas_img
                    diff_fn = 'Sim_Skin_Diffuse.png'
                else:
                    if blend_skin_tone and mdef.get('shouldBlendGray') and _is_image_grayscale(diff_img):
                        diff_img = _blend_img_with_skin(diff_img, skin_color_hex, blend_strength, is_base_skin=False, tone_img=tone_img, tone_cache=tone_cache)
                    cw, ch = diff_img.size
                    if cw <= 4 and ch <= 4:
                        final_diff = skin_canvas_img
                        diff_fn = 'Sim_Skin_Diffuse.png'
                    else:
                        bg = skin_canvas_img.resize((cw, ch), Image.Resampling.LANCZOS) if (cw, ch) != (skin_w, skin_h) else skin_canvas_img
                        final_diff = Image.alpha_composite(bg, diff_img)
                        diff_fn = f"{_uniq_mat_name(m['name'])}_Diffuse.png"
            else:
                final_diff = diff_img
                diff_fn = f"{_uniq_mat_name(m['name'])}_Diffuse.png" if diff_img is not None else ''

            rgh_img = _make_pbr_roughness_img(mdef.get('roughnessImg'), m['category'], is_glass, convert_pbr=convert_pbr)
            rf, mf = _default_pbr_factors(m['category'], is_glass)
            alpha_mode = 'BLEND' if (is_glass or m['isEyelash'] or m['isWings']) else ('MASK' if m['isHair'] else 'OPAQUE')

            mat_name = _uniq_mat_name(f"{m['name']}{'_Glass' if is_glass else ''}")
            mi = len(export_materials)
            export_materials.append({
                'name': mat_name,
                'baseColorImg': final_diff,
                'baseColorFile': diff_fn,
                'normalImg': mdef.get('normalImg'),
                'normalFile': f'{mat_name}_Normal.png' if mdef.get('normalImg') is not None else '',
                'roughnessImg': rgh_img,
                'roughnessFile': f'{mat_name}_Roughness.png' if rgh_img is not None else '',
                'emissionImg': mdef.get('emissionImg'),
                'emissionFile': f'{mat_name}_Emission.png' if mdef.get('emissionImg') is not None else '',
                'roughnessFactor': rf,
                'metallicFactor': mf,
                'doubleSided': bool(m['isClothing'] or m['isHair'] or m['isEyelash'] or m['isWings'] or is_glass or m['isNude']),
                'alphaMode': alpha_mode,
                'alphaCutoff': 0.05,
            })
            grp_mats.append(mi)
            grp_is_alpha.append(is_alpha)

        m['materialIndex'] = grp_mats[0] if grp_mats else 0
        m['groupMaterials'] = grp_mats

        if mesh_mode == 'merged':
            if separate_glass and any(grp_is_alpha):
                # Split alpha/glass groups into separate prims vs solid groups
                s_grps = [g for g, isa in zip(m['groups'], grp_is_alpha) if not isa]
                s_mats = [mi for mi, isa in zip(grp_mats, grp_is_alpha) if not isa]
                a_grps = [g for g, isa in zip(m['groups'], grp_is_alpha) if isa]
                a_mats = [mi for mi, isa in zip(grp_mats, grp_is_alpha) if isa]
                if s_grps:
                    sm = dict(m); sm['groups'] = s_grps; sm['groupMaterials'] = s_mats
                    solid_prims.append(sm)
                if a_grps:
                    am = dict(m); am['groups'] = a_grps; am['groupMaterials'] = a_mats
                    glass_prims.append(am)
            else:
                solid_prims.append(m)
        else:
            if separate_glass and any(grp_is_alpha) and not all(grp_is_alpha):
                s_grps = [g for g, isa in zip(m['groups'], grp_is_alpha) if not isa]
                s_mats = [mi for mi, isa in zip(grp_mats, grp_is_alpha) if not isa]
                a_grps = [g for g, isa in zip(m['groups'], grp_is_alpha) if isa]
                a_mats = [mi for mi, isa in zip(grp_mats, grp_is_alpha) if isa]
                if s_grps:
                    sm = dict(m); sm['groups'] = s_grps; sm['groupMaterials'] = s_mats
                    final_meshes.append(sm)
                if a_grps:
                    am = dict(m); am['name'] = m['name'] + '_Glass'; am['groups'] = a_grps; am['groupMaterials'] = a_mats
                    final_meshes.append(am)
            else:
                final_meshes.append(m)

    if mesh_mode == 'merged':
        if solid_prims:
            final_meshes.append({'name': 'Sim_Solid', 'primitives': solid_prims})
        if glass_prims:
            final_meshes.append({'name': 'Sim_Glass', 'primitives': glass_prims})

    _prog(88, 'writing_files', f'Writing {fmt.upper()} files...')
    if fmt in ('glb', 'gltf'):
        main_file, written_files = _write_gltf(
            out_dir, export_name, fmt == 'glb',
            final_meshes, export_materials, bones, export_ibms, bone_nodes_trs,
            include_rig=include_rig, bind_worlds=bind_worlds,
        )
    else:
        main_file, written_files = _write_obj(out_dir, export_name, final_meshes, export_materials)

    if gen_script:
        sp = _write_setup_blender_script(out_dir, os.path.basename(main_file), fmt, rig_mode=rig_mode)
        written_files.append(sp)

    total_verts = sum(sum(len(pm['positions']) for pm in (m.get('primitives') or [m])) for m in final_meshes)
    total_faces = sum(sum(sum(int(g.get('count', 0)) for g in (pm.get('groups') or [])) // 3 for pm in (m.get('primitives') or [m])) for m in final_meshes)
    total_bytes = sum(os.path.getsize(p) for p in written_files if os.path.isfile(p))

    _prog(100, 'done', 'Export complete!')
    return {
        'success': True,
        'format': fmt,
        'outputDir': out_dir,
        'mainFile': main_file,
        'files': written_files,
        'stats': {
            'meshCount': len(final_meshes),
            'materialCount': len(export_materials),
            'vertexCount': int(total_verts),
            'faceCount': int(total_faces),
            'boneCount': len(bones) if include_rig else 0,
            'overlayCount': len(all_overlays),
            'totalBytes': int(total_bytes),
        },
    }
