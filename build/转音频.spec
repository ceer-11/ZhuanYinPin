# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = ['ctypes.wintypes']
hiddenimports += collect_submodules('zhuanyinpin')


a = Analysis(
    ['E:/DouBaoWorkFiles/音乐转MP3工具/音乐转MP3工具/app.py'],
    pathex=['E:/DouBaoWorkFiles/音乐转MP3工具/音乐转MP3工具'],
    binaries=[],
    datas=[('E:/DouBaoWorkFiles/音乐转MP3工具/音乐转MP3工具/assets', 'assets'), ('E:/DouBaoWorkFiles/音乐转MP3工具/音乐转MP3工具/THIRD_PARTY_NOTICES.txt', '.'), ('E:/DouBaoWorkFiles/音乐转MP3工具/音乐转MP3工具/licenses', 'licenses')],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='转音频',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version='E:/DouBaoWorkFiles/音乐转MP3工具/音乐转MP3工具/build/version_info.txt',
    icon=['E:/DouBaoWorkFiles/音乐转MP3工具/音乐转MP3工具/assets/icon.ico'],
)
