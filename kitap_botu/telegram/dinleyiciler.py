"""
telegram/dinleyiciler.py
------------------------
Telegram olay dinleyicileri ve geçmiş tarama.

DÜZELTİLDİ:
  - Bot imzası kontrolü yeni kart formatıyla senkronize edildi (👤, 📘).
  - Geçmiş tarama zorla_modu ayarlar.py'den okunuyor (config sabiti değil).
"""

import asyncio
import json
import os
import re

from telethon import events

from kitap_botu import ayarlar
from kitap_botu import durum
from kitap_botu.config import (
    HEDEF_KANALLAR, GECMIS_TARAMA_LIMIT, GECMIS_DURUM_DOSYA, KANAL_ISIMLERI,
)
from kitap_botu.logger import get_logger
from kitap_botu.telegram.client import client
from kitap_botu.telegram.islemci import islem_yap, KILIT_SIMGESI, mesaj_bicimli_mi

logger = get_logger(__name__)

# Bot kartının imzası — burada tanımlanır, tüm kontroller buraya bakar
# islemci.py'deki _kart_olustur ile senkron olmalı
BOT_IMZALARI = ("👤", "📘", "💾")


def _kanal_adi_bul(chat_id) -> str:
    if not chat_id:
        return "Bilinmiyor"
    if chat_id in KANAL_ISIMLERI:
        return KANAL_ISIMLERI[chat_id]
    return {str(k): v for k, v in KANAL_ISIMLERI.items()}.get(str(chat_id), f"ID:{chat_id}")


def _bot_imzasi_mi(text: str) -> bool:
    """Mesajın bot tarafından yazılmış bir kart olup olmadığını kontrol eder."""
    return any(imza in text for imza in BOT_IMZALARI)


# ---------------------------------------------------------------------------
# Canlı Mod
# ---------------------------------------------------------------------------

@client.on(events.NewMessage(chats=HEDEF_KANALLAR))
async def yeni_mesaj_handler(event):
    durum.guncelle(islem_tipi="Canlı Mod")
    logger.info("Yeni mesaj: %s", _kanal_adi_bul(event.chat_id))
    await islem_yap(event.message)


@client.on(events.MessageEdited(chats=HEDEF_KANALLAR))
async def duzenleme_handler(event):
    text = event.message.text or ""
    # /format komutu kilitli mesajlarda bile yeniden prompt üretmek için çalışır.
    format_istegi = bool(re.search(r"(^|\s)/format(\s|$)", text))
    # 🔒 simgesi varsa MetaBot asla arama yapmaz.
    # Yalnızca henüz düz metin olan yeni yapıştırılmış kartı tek sefer
    # biçimlendirmek için islem_yap'a geçirir; zaten biçimli ise atlar.
    if KILIT_SIMGESI in text and not format_istegi:
        if mesaj_bicimli_mi(event.message) or "📝" not in text or "Aşağıdaki kitap için Telegram bilgi kartı hazırla" in text:
            return
        await islem_yap(event.message, zorla_guncelle=False)
        return
    # DÜZELTİLDİ: /form şablonu bot imzası emojilerini (👤📘💾) zaten
    # içerdiği için, kullanıcı formu doldurup /uygula eklediğinde
    # _bot_imzasi_mi() True dönüyordu ve link de yoksa aşağıdaki kısayol
    # islem_yap'ı hiç çağırmadan return ediyordu — yani /uygula komutu
    # asla işlenemiyordu. /form, /format veya /uygula içeren düzenlemeler
    # bu kısayoldan HER ZAMAN muaftır.
    ozel_komut_var = format_istegi or bool(re.search(r"(^|\s)/(form|uygula)(\s|$)", text))
    if _bot_imzasi_mi(text) and "http" not in text and not ozel_komut_var:
        return
    durum.guncelle(islem_tipi="Canlı Mod (Düzenleme)")
    logger.info("Düzenleme algılandı: %s", _kanal_adi_bul(event.chat_id))
    await islem_yap(event.message, zorla_guncelle=True)


# ---------------------------------------------------------------------------
# Geçmiş Tarama
# ---------------------------------------------------------------------------

def _durum_yukle() -> dict:
    try:
        if os.path.exists(GECMIS_DURUM_DOSYA):
            with open(GECMIS_DURUM_DOSYA, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        logger.warning("Geçmiş tarama durum dosyası okunamadı", exc_info=True)
    return {}


def _durum_kaydet(d: dict) -> None:
    try:
        with open(GECMIS_DURUM_DOSYA, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        logger.warning("Geçmiş tarama durumu kaydedilemedi", exc_info=True)


_tarama_calisiyor = False


async def gecmis_taramasi_gorevi(zorla_modu: bool = False) -> None:
    # DÜZELTİLDİ: Tarama zaten sürerken (/tarama menüsünden "4" ile ya da
    # açılışta) ikinci bir tarama başlatılabiliyordu. İki tarama aynı
    # kanalı aynı noktadan itibaren geziyor, HER kitabı iki kez işliyor
    # (iki kat site isteği, iki kat Telegram düzenlemesi, hızlı dolan
    # API kotaları, FloodWait) ve ortak durum dosyasını birbirine karşı
    # yazıyordu. Aynı anda yalnızca bir tarama çalışır.
    global _tarama_calisiyor
    if _tarama_calisiyor:
        logger.warning("Geçmiş taraması zaten çalışıyor — ikinci tarama başlatılmadı.")
        return
    _tarama_calisiyor = True
    try:
        await _gecmis_taramasi(zorla_modu)
    finally:
        _tarama_calisiyor = False


def tarama_calisiyor_mu() -> bool:
    return _tarama_calisiyor


async def _gecmis_taramasi(zorla_modu: bool) -> None:
    logger.info("Geçmiş taraması başlıyor... (zorla=%s)", zorla_modu)
    durum.guncelle(islem_tipi="Geçmiş Taraması")
    await asyncio.sleep(2)

    tarama_durum = _durum_yukle()
    limit = ayarlar.al("tarama_limiti") or GECMIS_TARAMA_LIMIT

    for kanal_id in HEDEF_KANALLAR:
        kanal_adi = _kanal_adi_bul(kanal_id)
        son_id    = tarama_durum.get(str(kanal_id))
        logger.info("Kanal taranıyor: %s (son ID: %s)", kanal_adi, son_id)

        try:
            async for mesaj in client.iter_messages(kanal_id, limit=limit):
                if son_id and mesaj.id >= son_id:
                    continue
                if not mesaj.file:
                    continue
                if mesaj.text and KILIT_SIMGESI in mesaj.text:
                    continue
                if not zorla_modu and mesaj.text and _bot_imzasi_mi(mesaj.text):
                    continue

                sadece_dosya_adi = zorla_modu and "http" not in (mesaj.text or "")
                await islem_yap(
                    mesaj,
                    zorla_guncelle=zorla_modu,
                    sadece_dosya_adi=sadece_dosya_adi,
                )

                tarama_durum[str(kanal_id)] = mesaj.id
                _durum_kaydet(tarama_durum)
                await asyncio.sleep(1)

        except Exception:
            logger.exception("Geçmiş tarama hatası: %s", kanal_adi)

    logger.info("Geçmiş taraması tamamlandı.")
    durum.guncelle(islem_tipi="Canlı Bekleme Modu")
