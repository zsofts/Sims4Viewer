# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for server.py (ZS SIMS4 Viewer backend)

import os
import sys

block_cipher = None

# Safety check: Python >= 3.14 warning
if sys.version_info >= (3, 14):
    print("=" * 72)
    print(" [WARNING] Building with Python >= 3.14!")
    print(" NumPy and C-extensions on Python 3.14 may crash on older client CPUs")
    print(" due to missing AVX instruction fallbacks or MSVC runtime mismatch.")
    print(" Strongly recommended: Build using Anaconda Python 3.10 with Intel MKL.")
    print("=" * 72)

# Auto-collect essential Intel MKL, OpenMP, Pillow/imaging, SQLite, compression, and C runtime DLLs
# for Anaconda/Miniconda environments.
# In Conda environments, Pillow (and extension modules) dynamically link to shared DLLs in Library\bin
# (such as tiff.dll, libjpeg.dll, openjp2.dll, zlib.dll, etc.) rather than inside site-packages.
# We explicitly bundle these essential libraries while strictly excluding heavy server/cluster bloat
# (AVX-512, PGI compiler, Intel TBB, ScaLAPACK, BLACS, CDFT, and redundant vector math).
extra_binaries = []
conda_lib_bin = os.path.join(sys.prefix, 'Library', 'bin')
if os.path.isdir(conda_lib_bin):
    mkl_bloat_excludes = (
        'avx512',      # AVX-512 server/Xeon kernels (~70 MB)
        'pgi',         # PGI compiler threading runtime (~51 MB)
        'tbb',         # Intel TBB threading (~30 MB)
        'sequential',  # Sequential threading (~24 MB; OpenMP is used)
        'scalapack',   # ScaLAPACK distributed cluster libraries (~15 MB)
        'blacs',       # MPI distributed communications
        'cdft',        # Cluster DFT
        'vml',         # Intel Vector Math Library (~10 MB; unused by NumPy dot/images)
        'mkl_avx.',    # Old AVX1 kernel (mkl_def handles baseline fallback seamlessly)
        'mkl_mc3.',    # Redundant SSE4.2 kernel (mkl_def handles baseline fallback)
        'mkl_mc.',     # Redundant SSE3 kernel (mkl_def handles baseline fallback)
    )
    # Essential patterns required by Pillow, imagecodecs, SQLite, Python C-extensions, and runtimes
    essential_conda_patterns = (
        'libiomp5', 'vcomp', 'msvcp140', 'vcruntime140',
        'tiff', 'jpeg', 'openjp2', 'webp', 'sharpyuv', 'lcms2', 'lerc', 'deflate',
        'freetype', 'png16', 'zlib', 'zstd', 'lzma', 'lz4',
        'bz2', 'sqlite3', 'tcl86', 'tk86', 'gif', 'ffi'
    )
    for fname in os.listdir(conda_lib_bin):
        f_lower = fname.lower()
        if not f_lower.endswith('.dll'):
            continue
        is_mkl = f_lower.startswith('mkl_')
        is_essential = any(pat in f_lower for pat in essential_conda_patterns)
        if is_essential or (is_mkl and not any(ex in f_lower for ex in mkl_bloat_excludes)):
            extra_binaries.append((os.path.join(conda_lib_bin, fname), '.'))

    # Transitive check via pefile if available to ensure NO Pillow/extension dependencies are missed
    try:
        import pefile
        import PIL
        pyd_dirs = [os.path.dirname(PIL.__file__), os.path.join(sys.prefix, 'DLLs')]
        try:
            import llvmlite.binding
            pyd_dirs.append(os.path.dirname(llvmlite.binding.__file__))
        except Exception:
            pass

        collected_names = {os.path.basename(p[0]).lower() for p in extra_binaries}
        needed_dlls = set()
        for pyd_dir in pyd_dirs:
            if not os.path.isdir(pyd_dir):
                continue
            for f in os.listdir(pyd_dir):
                if f.lower().endswith('.pyd') or f.lower().endswith('.dll'):
                    try:
                        pe = pefile.PE(os.path.join(pyd_dir, f))
                        for entry in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', []):
                            dll = entry.dll.decode()
                            if os.path.exists(os.path.join(conda_lib_bin, dll)):
                                needed_dlls.add(dll)
                    except Exception:
                        pass

        visited = set(needed_dlls)
        queue = list(needed_dlls)
        while queue:
            curr = queue.pop(0)
            curr_path = os.path.join(conda_lib_bin, curr)
            if os.path.exists(curr_path):
                try:
                    pe = pefile.PE(curr_path)
                    for entry in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', []):
                        dll = entry.dll.decode()
                        if os.path.exists(os.path.join(conda_lib_bin, dll)) and dll not in visited:
                            visited.add(dll)
                            queue.append(dll)
                except Exception:
                    pass

        for dll in visited:
            if dll.lower() not in collected_names:
                extra_binaries.append((os.path.join(conda_lib_bin, dll), '.'))
                collected_names.add(dll.lower())
    except Exception:
        pass

# Auto-collect imagecodecs submodules and native C-extension pyd binaries
imagecodecs_hidden = [
    'imagecodecs', 'imagecodecs._bcn', 'imagecodecs._shared', 'imagecodecs._dds'
]

try:
    import imagecodecs
    ic_dir = os.path.dirname(imagecodecs.__file__)
    # Only bundle essential imagecodecs extensions needed for TS4 textures (BCN / DDS / shared)
    needed_ic_pyds = ('_bcn', '_shared', '_dds')
    for f in os.listdir(ic_dir):
        if f.lower().endswith('.pyd') and any(n in f.lower() for n in needed_ic_pyds):
            extra_binaries.append((os.path.join(ic_dir, f), 'imagecodecs'))
except Exception:
    pass

# Auto-collect llvmlite and numba for high-speed JIT texture decoding
llvmlite_hidden = []
try:
    from PyInstaller.utils.hooks import collect_submodules, collect_dynamic_libs
    llvmlite_hidden = collect_submodules('llvmlite')
    for dyn in collect_dynamic_libs('llvmlite'):
        extra_binaries.append(dyn)
except Exception:
    llvmlite_hidden = ['llvmlite', 'llvmlite.binding']

numba_hidden = []
try:
    from PyInstaller.utils.hooks import collect_submodules, collect_dynamic_libs
    numba_hidden = collect_submodules('numba')
    for dyn in collect_dynamic_libs('numba'):
        extra_binaries.append(dyn)
except Exception:
    numba_hidden = [
        'numba', 'numba.core', 'numba.core.types', 'numba.core.typing',
        'numba.core.dispatcher', 'numba.cpython', 'numba.np.ufunc',
        'numba.np.ufunc.omppool', 'numba.np.ufunc.workqueue'
    ]

# Auto-collect NumPy standalone runtime binaries (numpy.libs / scipy.libs) if present
try:
    import numpy
    np_base = os.path.dirname(numpy.__file__)
    sp_dir = os.path.dirname(np_base)
    for lib_folder in ('numpy.libs', 'scipy.libs', '.libs'):
        lib_dir = os.path.join(sp_dir, lib_folder)
        if os.path.isdir(lib_dir):
            for fname in os.listdir(lib_dir):
                if fname.lower().endswith('.dll'):
                    extra_binaries.append((os.path.join(lib_dir, fname), '.'))
except Exception as e:
    pass

# Dynamic hiddenimports for NumPy (supporting NumPy 1.x and NumPy 2.x)
numpy_hidden = ['numpy']
try:
    import numpy
    if hasattr(numpy, '_core'):
        numpy_hidden.extend([
            'numpy._core',
            'numpy._core._multiarray_umath',
            'numpy._core._multiarray_tests',
            'numpy._core.multiarray',
            'numpy._core.umath',
        ])
    if hasattr(numpy, 'core'):
        numpy_hidden.extend([
            'numpy.core',
            'numpy.core._multiarray_umath',
            'numpy.core._multiarray_tests',
            'numpy.core.multiarray',
            'numpy.core.umath',
        ])
except Exception:
    numpy_hidden.extend([
        'numpy.core._multiarray_umath',
        'numpy._core._multiarray_umath',
    ])

a = Analysis(
    ['server.py'],
    pathex=['.'],
    binaries=extra_binaries,
    datas=[
        ('ts4', 'ts4'),
    ],
    hiddenimports=[
        'flask',
        'flask.logging',
        'waitress',
        'werkzeug',
        'werkzeug.serving',
        'werkzeug.routing',
        'werkzeug.exceptions',
        'jinja2',
        'click',
        'itsdangerous',
        'blinker',
        'PIL',
        'PIL.Image',
        'PIL.ImageFile',
        'PIL._imaging',
    ] + numpy_hidden + imagecodecs_hidden + llvmlite_hidden + numba_hidden + [
        'imagecodecs',
        'imagecodecs._bcn',
        'imagecodecs._shared',
        'llvmlite',
        'llvmlite.binding',
        'numba',
        'ts4',
        'ts4.paths',
        'ts4.enums',
        'ts4.gameindex',
        'ts4.modinfo',
        'ts4.deformers',
        'ts4.cache_db',
        'ts4.indexer',
        'ts4.dbpf',
        'ts4.casp',
        'ts4.images',
        'ts4.rcol',
        'ts4.rmap',
        'ts4.tags',
        'ts4.worker',
        'ts4.merge',
        'ts4.dxt5',
        'ts4.stbl',
        'concurrent.futures',
        'concurrent.futures.process',
        'multiprocessing',
        'multiprocessing.pool',
        'sqlite3',
        'tkinter',
        'json',
        'struct',
        'zlib',
        'hashlib',
        'threading',
        'queue',
        'xml',
        'xml.etree',
        'xml.etree.ElementTree',
        'xml.etree.cElementTree',
    ],
    hookspath=[],
    hooksconfig={},
    excludes=[
        'torch',
        'torchvision',
        'torchaudio',
        'scipy',
        'skimage',
        'sklearn',
        'transformers',
        'onnxruntime',
        'numba.tests',
        'pandas',
        'sympy',
        'matplotlib',
        'tensorboard',
        'triton',
        'accelerate',
        'deepspeed',
        'datasets',
        'rich',
        'markdown_it',
        'huggingface_hub',
        'PyQt5',
        'IPython',
        'notebook',
        'sphinx',
        'pytest',
        'cryptography',
        'pyOpenSSL',
        'OpenSSL',
        'cramjam',
        'pythonwin',
        'win32ui',
        'lxml',
        'PIL.SpiderImagePlugin',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Post-Analysis filter: PyInstaller's hook-numpy automatically pulls in all MKL DLLs found in the environment.
# Filter out server, cluster, redundant libraries, and unused codecs from a.binaries so they are not bundled into the exe.
unwanted_binary_names = {
    'avif.dll', 'dav1d.dll', 'brotlienc.dll', 'brotlidec.dll', 'brotlicommon.dll',
    'blosc.dll', 'blosc2.dll', 'charls-2-x64.dll', 'snappy.dll', 'szip.dll', 'zfp.dll',
    'zopfli.dll', 'aec.dll', 'libcrypto-3-x64.dll', 'libssl-3-x64.dll', 'mfc140u.dll'
}
a.binaries = [
    item for item in a.binaries
    if os.path.basename(item[0]).lower() not in unwanted_binary_names
    and not (os.path.basename(item[0]).lower().startswith('mkl_') and any(ex in item[0].lower() for ex in mkl_bloat_excludes))
]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='SIMS4VIEWERZS',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='public/favicon.ico',
    version='file_version_info.txt',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='SIMS4VIEWERZS',
)
