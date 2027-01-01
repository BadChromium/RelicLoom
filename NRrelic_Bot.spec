# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
from shutil import copyfile

from PyInstaller.utils.hooks import collect_data_files


# Keep user settings, inventory and imported presets outside the executable.
_static_data = [
    ('data/normal.txt', 'data'),
    ('data/normal_special.txt', 'data'),
    ('data/deepnight_pos.txt', 'data'),
    ('data/deepnight_neg.txt', 'data'),
    ('data/affix_catalog.json', 'data'),
    ('data/affix_parameters/AttachEffectParam.csv', 'data/affix_parameters'),
    ('data/affix_parameters/LICENSE', 'data/affix_parameters'),
    ('data/icon_sale_currency.png', 'data'),
    ('data/icon_cup.png', 'data'),
    ('data/icon_bookmark.png', 'data'),
    ('data/build_requirements.json', 'data'),
    ('data/vessels.json', 'data'),
    ('data/default_presets.json', 'data'),
    ('data/default_screening_presets.json', 'data'),
    ('data/default_shop_presets.json', 'data'),
    ('data/preset_migration_v3.json', 'data'),
    ('data/official_relics.json', 'data'),
    ('data/relic_validation', 'data/relic_validation'),
    ('resources/models/PP-OCRv6_rec_small.onnx', 'resources/models'),
]

datas = list(_static_data)
datas += collect_data_files('rapidocr', excludes=['**/*.onnx'])

hiddenimports = [
    'rapidocr.inference_engine.onnxruntime',
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'matplotlib', 'pandas', 'tkinter', 'pytest',
        'sklearn', 'joblib', 'threadpoolctl',
        'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtPdf',
        'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets',
        'PIL._avif',
    ],
    noarchive=False,
)

# The app reads still screenshots; OpenCV's video decoder is not used.
a.binaries = [binary for binary in a.binaries
              if not binary[0].replace('\\', '/').split('/')[-1].lower().startswith('opencv_videoio_ffmpeg')]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='RelicLoom',
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    name='RelicLoom',
)

# Keep the project license and source locations visible next to the executable.
for notice in ('LICENSE', 'THIRD_PARTY_NOTICES.txt'):
    copyfile(Path(SPECPATH) / notice, Path(coll.name) / notice)
