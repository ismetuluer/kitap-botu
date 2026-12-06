# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec dosyasi
# Kullanim: pyinstaller kitap_botu.spec --noconfirm

import os, sys
from PyInstaller.utils.hooks import collect_all, collect_submodules

# Tum alt paketleri topla
datas     = []
binaries  = []
hiddenimports = []

for pkg in ['telethon', 'bs4', 'requests', 'ftfy', 'cloudscraper', 'dotenv']:
    d, b, h = collect_all(pkg)
    datas     += d
    binaries  += b
    hiddenimports += h

# Yalnizca ornek .env sablonu ve uygulama ikonu dahil edilir (gercek .env veya loglar asla paketlenmez)
datas += [
    ('kitap_botu/.env.example', '.'),
    ('kitap_botu/metabot.ico', 'kitap_botu'),
]

a = Analysis(
    ['kitap_botu/main.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + [
        'kitap_botu',
        'kitap_botu.kurulum',
        'kitap_botu.panel',
        'kitap_botu.config',
        'kitap_botu.ayarlar',
        'kitap_botu.logger',
        'kitap_botu.durum',
        'kitap_botu.http_client',
        'kitap_botu.arama',
        'kitap_botu.metin.turkce',
        'kitap_botu.metin.temizleme',
        'kitap_botu.metin.benzerlik',
        'kitap_botu.metin.tur_cevirisi',
        'kitap_botu.veri.model',
        'kitap_botu.veri.parser',
        'kitap_botu.scrapers.kitapyurdu',
        'kitap_botu.scrapers.google_arama',
        'kitap_botu.scrapers.binkitap',
        'kitap_botu.scrapers.amazon',
        'kitap_botu.scrapers.goodreads',
        'kitap_botu.scrapers.idefix',
        'kitap_botu.scrapers.bkm',
        'kitap_botu.scrapers.storytel',
        'kitap_botu.scrapers.marti',
        'kitap_botu.scrapers.open_library',
        'kitap_botu.scrapers.dinamik',
        'kitap_botu.telegram.client',
        'kitap_botu.telegram.islemci',
        'kitap_botu.telegram.komutlar',
        'kitap_botu.telegram.dinleyiciler',
        'cryptg', 'pyaes', 'rsa',
        'aiohttp', 'async_timeout',
        'sqlite3', '_sqlite3',
        'tkinter', 'tkinter.ttk', 'tkinter.messagebox',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'numpy', 'PIL', 'PyQt5'],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MetaBot',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,           # Konsol penceresi acik kalmali (log icin)
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon='kitap_botu/metabot.ico',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='MetaBot',
)
