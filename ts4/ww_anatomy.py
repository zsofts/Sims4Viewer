"""WickedWhims default anatomy (genitalia meshes & rig bones) resolver."""

import os
import struct
import threading
import numpy as np

from .dbpf import Package
from . import casp

_CACHE_LOCK = threading.Lock()
_CACHE = {}  # (norm_mods_dir, full_path, mtime) -> result dict


def clear_cache():
    """Clears the in-memory WickedWhims anatomy resolution cache."""
    with _CACHE_LOCK:
        _CACHE.clear()

_CASP_TYPE = 0x034AEECB
_RIG_TYPE = 0x8EAF13DE

_CANON_MALE_SOFT = 0x80000000477708F8
_CANON_MALE_HARD = 0x80000000633EC319
_CANON_FEMALE_BOTTOM = 0x0000000000001990
_FALLBACK_MALE_SOFT = 0x00000000000019AE
_FALLBACK_FEMALE_BOTTOMS = (0x80000000AC27D6AB, 0x800000003921E651)

_WW_BONE_KEYWORDS = (
    'penis', 'testic', 'vagin', 'clit', 'anus', 'labia',
    'ball', 'scrot', 'shaft', '_butt_', 'tounge', 'tongue',
)


def _trs_to_mat4(t, q, s):
    x, y, z, w = [float(v) for v in (q or (0.0, 0.0, 0.0, 1.0))]
    sx, sy, sz = [float(v) for v in (s or (1.0, 1.0, 1.0))]
    tx, ty, tz = [float(v) for v in (t or (0.0, 0.0, 0.0))]
    m = np.array([
        [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w), 0.0],
        [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w), 0.0],
        [2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y), 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ], dtype=np.float64)
    m[:3, 0] *= sx
    m[:3, 1] *= sy
    m[:3, 2] *= sz
    m[:3, 3] = [tx, ty, tz]
    return m


def _parse_ts4_rig(data):
    """Parses Sims 4 _RIG v3/v4 binary into bone hierarchy dicts."""
    if not data or len(data) < 12:
        return []
    ver, _minor, nb = struct.unpack_from('<III', data, 0)
    if ver not in (3, 4) or nb <= 0 or nb > 2500:
        return []
    off = 12
    bones = []
    for i in range(nb):
        if off + 44 > len(data):
            return []
        px, py, pz = struct.unpack_from('<fff', data, off)
        off += 12
        qx, qy, qz, qw = struct.unpack_from('<ffff', data, off)
        off += 16
        sx, sy, sz = struct.unpack_from('<fff', data, off)
        off += 12
        nlen = struct.unpack_from('<I', data, off)[0]
        off += 4
        if nlen > 256 or off + nlen + 16 > len(data):
            return []
        name = data[off:off + nlen].decode('utf-8', errors='replace')
        off += nlen
        _opp, parent_idx, hash_val, _flags = struct.unpack_from('<iiII', data, off)
        off += 16
        bones.append({
            'idx': i,
            'name': name,
            'parent': parent_idx,
            'hash': int(hash_val),
            'pos': [float(px), float(py), float(pz)],
            'quat': [float(qx), float(qy), float(qz), float(qw)],
            'scale': [float(sx), float(sy), float(sz)],
        })
    return bones


def _find_tuning_packages(mods_dir):
    """Finds TURBODRIVER_WickedWhims_Tuning.package files under mods_dir (excluding TuningHQ)."""
    if not mods_dir or not os.path.isdir(mods_dir):
        return []
    matches = []
    for root, dirs, files in os.walk(mods_dir):
        dirs.sort()
        for fn in sorted(files):
            low = fn.lower()
            if low == 'turbodriver_wickedwhims_tuning.package' or (
                'turbodriver' in low and 'wickedwhims' in low and 'tuning' in low and 'hq' not in low and low.endswith('.package')
            ):
                full_p = os.path.join(root, fn)
                rel_p = os.path.relpath(full_p, mods_dir).replace('\\', '/')
                prio = 0 if low == 'turbodriver_wickedwhims_tuning.package' else 1
                matches.append((prio, full_p, rel_p))
    matches.sort(key=lambda x: (x[0], len(x[2]), x[2].lower()))
    return [(full_p, rel_p) for _, full_p, rel_p in matches]


def _make_part_spec(inst, cp, rel_path, pkg_name):
    return {
        'instanceHex': f'0x{int(inst):016x}',
        'instance': int(inst),
        'name': cp.name or f'0x{int(inst):016x}',
        'relPath': rel_path,
        'slotCode': 7,
        'bodyType': 7,
        'slotName': 'Bottom',
        'bodyTypeName': 'Bottom',
        'compositionMethod': int(getattr(cp, 'composition_method', 0) or 0),
        'modName': pkg_name,
    }


def _extract_from_package(full_path, rel_path):
    """Extracts WW default bottom CASPs and anatomy rig bones from a WW Tuning package."""
    pkg = Package(full_path)
    pkg_name = os.path.basename(full_path)

    casp_by_inst = {}
    best_rig_bones = []

    for e in pkg.entries:
        if e.key.type == _CASP_TYPE:
            try:
                raw = pkg.read_key(e.key)
                cp = casp.parse(raw)
                if cp:
                    casp_by_inst[int(e.key.instance)] = cp
            except Exception:
                pass
        elif e.key.type == _RIG_TYPE:
            try:
                raw = pkg.read_key(e.key)
                if not (b'Penis' in raw or b'Vagina' in raw or b'Anus' in raw):
                    continue
                bones = _parse_ts4_rig(raw)
                if not bones:
                    continue
                # Prefer pure adult human anatomy RIG (skip occult wing/tail extra rigs when counts match)
                has_pelvis = any(b['name'] == 'b__Pelvis__' for b in bones)
                if not has_pelvis:
                    continue
                anat = []
                for b in bones:
                    nl = b['name'].lower()
                    if any(k in nl for k in _WW_BONE_KEYWORDS):
                        p_name = bones[b['parent']]['name'] if 0 <= b['parent'] < len(bones) else 'b__Pelvis__'
                        anat.append({
                            'name': b['name'],
                            'parentName': p_name,
                            'hash': b['hash'],
                            'pos': b['pos'],
                            'quat': b['quat'],
                            'scale': b['scale'],
                        })
                # Score: maximize core anatomy bones (penis/testicles/butt/anus/vagina), break ties by fewer extra bones
                core_cnt = sum(1 for a in anat if any(w in a['name'].lower() for w in ('penis', 'anus', 'vagina', '_butt_')))
                best_core = sum(1 for a in best_rig_bones if any(w in a['name'].lower() for w in ('penis', 'anus', 'vagina', '_butt_')))
                if core_cnt > best_core or (core_cnt == best_core and (not best_rig_bones or len(anat) < len(best_rig_bones))):
                    best_rig_bones = anat
            except Exception:
                pass

    if not casp_by_inst:
        return None

    parts = {}

    def _pick_by_name(substrings):
        for inst, cp in casp_by_inst.items():
            nl = (cp.name or '').lower()
            if any(sub in nl for sub in substrings):
                return inst, cp
        return None, None

    # Male soft
    if _CANON_MALE_SOFT in casp_by_inst:
        parts['male_soft'] = _make_part_spec(_CANON_MALE_SOFT, casp_by_inst[_CANON_MALE_SOFT], rel_path, pkg_name)
    else:
        inst, cp = _pick_by_name(('turbodriver_penis_soft_male', 'penis_soft_male'))
        if cp is not None:
            parts['male_soft'] = _make_part_spec(inst, cp, rel_path, pkg_name)
        elif _FALLBACK_MALE_SOFT in casp_by_inst:
            parts['male_soft'] = _make_part_spec(_FALLBACK_MALE_SOFT, casp_by_inst[_FALLBACK_MALE_SOFT], rel_path, pkg_name)

    # Male hard (erect)
    if _CANON_MALE_HARD in casp_by_inst:
        parts['male_hard'] = _make_part_spec(_CANON_MALE_HARD, casp_by_inst[_CANON_MALE_HARD], rel_path, pkg_name)
    else:
        inst, cp = _pick_by_name(('turbodriver_penis_hard_male', 'penis_hard_male'))
        if cp is not None:
            parts['male_hard'] = _make_part_spec(inst, cp, rel_path, pkg_name)

    # Female bottom
    if _CANON_FEMALE_BOTTOM in casp_by_inst:
        parts['female_bottom'] = _make_part_spec(_CANON_FEMALE_BOTTOM, casp_by_inst[_CANON_FEMALE_BOTTOM], rel_path, pkg_name)
    else:
        found_f = False
        for fb_id in _FALLBACK_FEMALE_BOTTOMS:
            if fb_id in casp_by_inst:
                parts['female_bottom'] = _make_part_spec(fb_id, casp_by_inst[fb_id], rel_path, pkg_name)
                found_f = True
                break
        if not found_f:
            inst, cp = _pick_by_name(('yfbottom_nude', 'nudebottom_af', 'female_bottom_notesticles'))
            if cp is not None:
                parts['female_bottom'] = _make_part_spec(inst, cp, rel_path, pkg_name)

    if not parts:
        return None

    # Topological parent-before-child ordering of anatomy rig bones
    by_name = {b['name']: b for b in best_rig_bones}
    ordered = []
    visited = set()

    def _visit(bn):
        if bn in visited or bn not in by_name:
            return
        visited.add(bn)
        b = by_name[bn]
        if b['parentName'] in by_name:
            _visit(b['parentName'])
        ordered.append(b)

    for b in best_rig_bones:
        _visit(b['name'])

    return {
        'installed': True,
        'relPath': rel_path,
        'fullPath': full_path,
        'parts': parts,
        'rigBones': ordered,
    }


def find_ww_anatomy(mods_dir):
    """Returns WickedWhims default anatomy parts and rig bones if WW is installed in mods_dir."""
    candidates = _find_tuning_packages(mods_dir)
    if not candidates:
        return {'installed': False, 'relPath': None, 'fullPath': None, 'parts': {}, 'rigBones': []}

    norm_mods = os.path.normcase(os.path.abspath(mods_dir))
    for full_p, rel_p in candidates:
        try:
            mtime = os.path.getmtime(full_p)
        except OSError:
            continue
        ck = (norm_mods, os.path.normcase(os.path.abspath(full_p)), mtime)
        with _CACHE_LOCK:
            cached = _CACHE.get(ck)
        if cached is not None:
            if cached.get('installed'):
                return cached
            continue
        res = _extract_from_package(full_p, rel_p)
        if res is not None:
            with _CACHE_LOCK:
                _CACHE[ck] = res
            return res
    return {'installed': False, 'relPath': None, 'fullPath': None, 'parts': {}, 'rigBones': []}


def inject_ww_bones_into_glb_rig(bones, bind_worlds, ibms_row, ww_rig_bones):
    """Appends missing WW anatomy bones into GLB skeleton arrays and returns updated (bones, bind_worlds, ibms_row)."""
    if not bones or not ww_rig_bones:
        return bones, bind_worlds, ibms_row

    name_to_idx = {b['name']: i for i, b in enumerate(bones) if b.get('name')}
    new_ibms = []

    for wb in ww_rig_bones:
        bname = wb.get('name') or ''
        pname = wb.get('parentName') or ''
        if not bname or bname in name_to_idx:
            continue
        p_idx = name_to_idx.get(pname)
        if p_idx is None:
            continue
        loc = _trs_to_mat4(wb.get('pos'), wb.get('quat'), wb.get('scale'))
        world = bind_worlds[p_idx] @ loc
        inv = np.linalg.inv(world)

        raw_hash = wb.get('hash', '')
        hash_str = f"0x{int(raw_hash):08x}" if isinstance(raw_hash, int) else str(raw_hash or '')
        new_idx = len(bones)
        bones.append({
            'name': bname,
            'parent': int(p_idx),
            'pos': [float(x) for x in (wb.get('pos') or [0.0, 0.0, 0.0])],
            'quat': [float(x) for x in (wb.get('quat') or [0.0, 0.0, 0.0, 1.0])],
            'scale': [float(x) for x in (wb.get('scale') or [1.0, 1.0, 1.0])],
            'hash': hash_str,
        })
        bind_worlds.append(world)
        new_ibms.append(inv)
        name_to_idx[bname] = new_idx

    if new_ibms:
        ibms_row = np.concatenate([ibms_row, np.stack(new_ibms, axis=0)], axis=0)

    return bones, bind_worlds, ibms_row
