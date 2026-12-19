"""Utilities for safely moving deleted files to the Windows Recycle Bin."""

import ctypes
import os
import stat
from ctypes import wintypes

FO_DELETE = 3
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400

# Common Win32 / SHFileOperation access & sharing error codes
_PERMISSION_ERROR_CODES = {0x05, 0x20, 0x21, 0x75, 0x78, 0x79}


if os.name == 'nt':
    class _SHFILEOPSTRUCTW_Base(ctypes.Structure):
        _fields_ = [
            ('hwnd', wintypes.HWND),
            ('wFunc', wintypes.UINT),
            ('pFrom', wintypes.LPCWSTR),
            ('pTo', wintypes.LPCWSTR),
            ('fFlags', wintypes.WORD),
            ('fAnyOperationsAborted', wintypes.BOOL),
            ('hNameMappings', wintypes.LPVOID),
            ('lpszProgressTitle', wintypes.LPCWSTR),
        ]

    if ctypes.sizeof(ctypes.c_void_p) == 4:
        class SHFILEOPSTRUCTW(ctypes.Structure):
            _pack_ = 1
            _fields_ = _SHFILEOPSTRUCTW_Base._fields_
    else:
        SHFILEOPSTRUCTW = _SHFILEOPSTRUCTW_Base

    _shell32 = ctypes.windll.shell32
    _shell32.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
    _shell32.SHFileOperationW.restype = ctypes.c_int


def _normalize_win_path(path: str) -> str:
    abs_path = os.path.abspath(os.path.normpath(path))
    if os.name == 'nt':
        if abs_path.startswith('\\\\?\\UNC\\'):
            abs_path = '\\\\' + abs_path[8:]
        elif abs_path.startswith('\\\\?\\'):
            abs_path = abs_path[4:]
    return abs_path


def move_to_recycle_bin(path: str, fallback_unlink: bool = False) -> bool:
    """Move a file or directory to the Windows Recycle Bin (FOF_ALLOWUNDO).

    On non-Windows platforms removes the file directly. Raises FileNotFoundError
    if the target does not exist, or PermissionError / OSError if moving fails
    (unless fallback_unlink=True succeeds).
    """
    if not path or not str(path).strip():
        raise ValueError('Path is required')

    abs_path = _normalize_win_path(str(path))
    if not os.path.exists(abs_path):
        raise FileNotFoundError(abs_path)

    try:
        os.chmod(abs_path, stat.S_IWRITE)
    except Exception:
        pass

    if os.name != 'nt':
        os.remove(abs_path)
        return not os.path.exists(abs_path)

    p_from = ctypes.create_unicode_buffer(abs_path + '\0\0')
    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = ctypes.cast(p_from, wintypes.LPCWSTR)
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None

    res = _shell32.SHFileOperationW(ctypes.byref(op))
    if res == 0 and not op.fAnyOperationsAborted and not os.path.exists(abs_path):
        return True

    if fallback_unlink and os.path.isfile(abs_path):
        os.remove(abs_path)
        return not os.path.exists(abs_path)

    if res in _PERMISSION_ERROR_CODES:
        raise PermissionError(
            f'Access denied or file in use while moving to Windows Recycle Bin (code {res}): {abs_path}'
        )
    if op.fAnyOperationsAborted:
        raise OSError(f'Recycle Bin operation was aborted: {abs_path}')
    raise OSError(f'Failed to move file to Windows Recycle Bin (code {res}): {abs_path}')
