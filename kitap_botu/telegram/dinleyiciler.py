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
from telethon.tl import types

from kitap_botu import ayarlar
from kitap_botu import durum
from kitap_botu import panel
from kitap_botu.config import (
    HEDEF_KANALLAR, GECMIS_TARAMA_LIMIT, GECMIS_DURUM_DOSYA, KANAL_ISIMLERI,
)
from kitap_botu.logger import get_logger
from kitap_botu.telegram.client import client
from kitap_botu.telegram.islemci import (
    gemini_ile_kart_doldur, islem_yap, KILIT_SIMGESI, mesaj_bicimli_mi,
)

logger = get_logger(__name__)

EKSIK_DURUM_DOSYA = "eksik_tarama_durum.json"

# Bot kartının imzası — burada tanımlanır, tüm kontroller buraya bakar
# islemci.py'deki _kart_olustur ile senkron olmalı
BOT_IMZALARI = ("👤", "📘", "💾")

_EKSIK_ACIKLAMA_ISARETLERI = (
    "açıklama bulunamadı",
    "açıklama yok",
)


def _kanal_adi_bul(chat_id) -> str:
    if not chat_id:
        return "Bilinmiyor"
    if chat_id in KANAL_ISIMLERI:
        return KANAL_ISIMLERI[chat_id]
    return {str(k): v for k, v in KANAL_ISIMLERI.items()}.get(str(chat_id), f"ID:{chat_id}")


def _bot_imzasi_mi(text: str) -> bool:
    """Mesajın bot tarafından yazılmış bir kart olup olmadığını kontrol eder."""
    return any(imza in text for imza in BOT_IMZALARI)


def eksik_kart_mi(text: str | None) -> bool:
    """
    Mesajın kartı boşsa, bot kartı hiç oluşmamışsa,
    'Açıklama bulunamadı.' / 'Açıklama yok.' içeriyorsa veya
    kaynağında İdefix geçiyorsa True döner.
    🔒 kilitli kartlar asla eksik sayılmaz.
    """
    metin = (text or "").strip()
    if not metin:
        return True
    if KILIT_SIMGESI in metin:
        return False
    if not _bot_imzasi_mi(metin):
        return True
    if "İdefix" in metin or "idefix" in metin.lower():
        return True
    kucuk = metin.lower()
    return any(isaret in kucuk for isaret in _EKSIK_ACIKLAMA_ISARETLERI)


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
    # /format ve /gemini komutları kilitli mesajlarda bile çalışır.
    format_istegi = bool(re.search(r"(^|\s)/(format|gemini)(\s|$)", text))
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
_tarama_durdur    = False


def taramayi_durdur() -> bool:
    """Çalışan geçmiş veya eksik kart taramasını güvenle durdurur."""
    global _tarama_durdur
    if not _tarama_calisiyor:
        return False
    _tarama_durdur = True
    return True


def eksik_tarama_sifirla() -> None:
    """Eksik kart taraması kaldığı yer bilgisini sıfırlar."""
    try:
        if os.path.exists(EKSIK_DURUM_DOSYA):
            os.remove(EKSIK_DURUM_DOSYA)
    except Exception:
        logger.warning("Eksik tarama durum dosyası silinemedi", exc_info=True)


def _eksik_durum_yukle() -> dict:
    try:
        if os.path.exists(EKSIK_DURUM_DOSYA):
            with open(EKSIK_DURUM_DOSYA, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        logger.warning("Eksik tarama durum dosyası okunamadı", exc_info=True)
    return {}


def _eksik_durum_kaydet(d: dict) -> None:
    try:
        with open(EKSIK_DURUM_DOSYA, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        logger.warning("Eksik tarama durumu kaydedilemedi", exc_info=True)


async def gecmis_taramasi_gorevi(zorla_modu: bool = False) -> None:
    # DÜZELTİLDİ: Tarama zaten sürerken (/tarama menüsünden "4" ile ya da
    # açılışta) ikinci bir tarama başlatılabiliyordu. İki tarama aynı
    # kanalı aynı noktadan itibaren geziyor, HER kitabı iki kez işliyor
    # (iki kat site isteği, iki kat Telegram düzenlemesi, hızlı dolan
    # API kotaları, FloodWait) ve ortak durum dosyasını birbirine karşı
    # yazıyordu. Aynı anda yalnızca bir tarama çalışır.
    global _tarama_calisiyor, _tarama_durdur
    if _tarama_calisiyor:
        logger.warning("Geçmiş taraması zaten çalışıyor — ikinci tarama başlatılmadı.")
        return
    _tarama_calisiyor = True
    _tarama_durdur = False
    try:
        await _gecmis_taramasi(zorla_modu)
    finally:
        _tarama_calisiyor = False
        _tarama_durdur = False


async def eksik_tarama_gorevi(bildirim_callback=None) -> None:
    """
    Kanalları yeniden eskiye doğru tarayarak yalnızca boş veya
    'Açıklama bulunamadı.' içeren kitap kartlarını yeniden arar.
    Dolu kartlara ve 🔒 kilitli kartlara dokunmaz.
    """
    global _tarama_calisiyor, _tarama_durdur
    if _tarama_calisiyor:
        logger.warning("Zaten aktif bir tarama var — eksik kart taraması başlatılmadı.")
        return
    _tarama_calisiyor = True
    _tarama_durdur = False
    try:
        ozet = await _eksik_tarama()
        if bildirim_callback:
            try:
                await bildirim_callback(ozet)
            except Exception:
                logger.debug("Eksik tarama bildirim hatası", exc_info=True)
    finally:
        _tarama_calisiyor = False
        _tarama_durdur = False


def tarama_calisiyor_mu() -> bool:
    return _tarama_calisiyor


async def _eksik_tarama() -> dict:
    """
    Telegram'ın sunucu tarafı arama indeksini kullanarak (messages.Search)
    yüzbinlerce mesajı tek tek çekmeden YALNIZCA 'Açıklama bulunamadı' ve
    'Açıklama yok' içeren belge mesajlarını doğrudan çeker ve yeniden arar.
    """
    logger.info("Hızlı eksik kart taraması başlıyor (sunucu araması)...")
    durum.guncelle(islem_tipi="Eksik Kart Taraması")
    panel.olay_yaz("TARAMA", "Hızlı eksik kart araması", f"{len(HEDEF_KANALLAR)} kanal")
    await asyncio.sleep(1)

    tarama_durum = _eksik_durum_yukle()
    limit = ayarlar.al("tarama_limiti") or GECMIS_TARAMA_LIMIT
    eksik_bulunan = 0
    guncellenen = 0
    durduruldu = False
    arama_ifadeleri = ("Açıklama bulunamadı", "Açıklama yok", "İdefix")

    for kanal_id in HEDEF_KANALLAR:
        if _tarama_durdur:
            durduruldu = True
            break
        kanal_adi = _kanal_adi_bul(kanal_id)
        gorulen_idler: set[int] = set()

        for ifade in arama_ifadeleri:
            if _tarama_durdur:
                durduruldu = True
                break
            durum_anahtar = f"{kanal_id}:{ifade}"
            son_id = tarama_durum.get(durum_anahtar) or 0
            logger.info("Sunucu araması: %s | '%s' (offset_id=%s)", kanal_adi, ifade, son_id)

            try:
                async for mesaj in client.iter_messages(
                    kanal_id,
                    limit=limit,
                    search=ifade,
                    filter=types.InputMessagesFilterDocument(),
                    offset_id=son_id,
                ):
                    if _tarama_durdur:
                        durduruldu = True
                        break
                    if mesaj.id in gorulen_idler:
                        continue
                    gorulen_idler.add(mesaj.id)

                    tarama_durum[durum_anahtar] = mesaj.id
                    _eksik_durum_kaydet(tarama_durum)

                    if not mesaj.file or not mesaj.file.name:
                        continue
                    ad_kucuk = mesaj.file.name.lower()
                    if not (ad_kucuk.endswith(".pdf") or ad_kucuk.endswith(".epub")):
                        continue
                    if not eksik_kart_mi(mesaj.text):
                        continue

                    eksik_bulunan += 1
                    basarili = await islem_yap(
                        mesaj,
                        zorla_guncelle=True,
                        sadece_dosya_adi=True,
                        bos_ise_atla=True,
                    )
                    if basarili:
                        guncellenen += 1
                    await asyncio.sleep(1)

            except Exception:
                logger.exception("Eksik kart sunucu araması hatası: %s (%s)", kanal_adi, ifade)

    durum_metni = "Durduruldu" if durduruldu else "Tamamlandı"
    logger.info(
        "Hızlı eksik kart taraması %s — eksik: %d, güncellenen: %d",
        durum_metni, eksik_bulunan, guncellenen,
    )
    panel.olay_yaz(
        "TARAMA",
        f"Eksik tarama {durum_metni.lower()}",
        f"{guncellenen}/{eksik_bulunan} kart güncellendi",
    )
    durum.guncelle(islem_tipi="Canlı Bekleme Modu")
    return {
        "kontrol": eksik_bulunan,
        "eksik": eksik_bulunan,
        "guncellenen": guncellenen,
        "durduruldu": durduruldu,
    }


async def gemini_toplu_tarama_gorevi(
    sorgular: list[str],
    bildirim_callback=None,
) -> None:
    """
    Telegram sunucu aramasıyla verilen sorgu ifadelerini kanallarda arar,
    eksik metaverili PDF/EPUB kartlarını Gemini API ile tamamlar.
    """
    global _tarama_calisiyor, _tarama_durdur
    if _tarama_calisiyor:
        logger.warning("Zaten aktif bir tarama var — Gemini toplu taraması başlatılmadı.")
        return
    _tarama_calisiyor = True
    _tarama_durdur = False
    try:
        ozet = await _gemini_toplu_tarama(sorgular)
        if bildirim_callback:
            try:
                await bildirim_callback(ozet)
            except Exception:
                logger.debug("Gemini tarama bildirim hatası", exc_info=True)
    finally:
        _tarama_calisiyor = False
        _tarama_durdur = False


async def _gemini_toplu_tarama(sorgular: list[str]) -> dict:
    logger.info("Gemini toplu eksik kart taraması başlıyor: %s", sorgular)
    durum.guncelle(islem_tipi="Gemini Taraması")
    panel.olay_yaz("TARAMA", "Gemini eksik kart araması", ", ".join(sorgular))
    await asyncio.sleep(1)

    limit = ayarlar.al("tarama_limiti") or GECMIS_TARAMA_LIMIT
    eksik_bulunan = 0
    guncellenen = 0
    basarisiz = 0
    durduruldu = False

    for kanal_id in HEDEF_KANALLAR:
        if _tarama_durdur:
            durduruldu = True
            break
        kanal_adi = _kanal_adi_bul(kanal_id)
        gorulen_idler: set[int] = set()

        for ifade in sorgular:
            if _tarama_durdur:
                durduruldu = True
                break
            logger.info("Gemini sunucu araması: %s | '%s'", kanal_adi, ifade)

            try:
                async for mesaj in client.iter_messages(
                    kanal_id,
                    limit=limit,
                    search=ifade,
                    filter=types.InputMessagesFilterDocument(),
                ):
                    if _tarama_durdur:
                        durduruldu = True
                        break
                    if mesaj.id in gorulen_idler:
                        continue
                    gorulen_idler.add(mesaj.id)

                    if not mesaj.file or not mesaj.file.name:
                        continue
                    ad_kucuk = mesaj.file.name.lower()
                    if not (ad_kucuk.endswith(".pdf") or ad_kucuk.endswith(".epub")):
                        continue
                    if not eksik_kart_mi(mesaj.text):
                        continue

                    eksik_bulunan += 1
                    basarili = await gemini_ile_kart_doldur(mesaj, hata_yaz=False)
                    if basarili:
                        guncellenen += 1
                    else:
                        basarisiz += 1
                    await asyncio.sleep(5)
            except Exception:
                logger.exception("Gemini sunucu araması hatası: %s (%s)", kanal_adi, ifade)

    durum_metni = "Durduruldu" if durduruldu else "Tamamlandı"
    logger.info(
        "Gemini toplu tarama %s — eksik: %d, güncellenen: %d, başarısız: %d",
        durum_metni, eksik_bulunan, guncellenen, basarisiz,
    )
    panel.olay_yaz(
        "TARAMA",
        f"Gemini tarama {durum_metni.lower()}",
        f"{guncellenen}/{eksik_bulunan} kart dolduruldu",
    )
    durum.guncelle(islem_tipi="Canlı Bekleme Modu")
    return {
        "eksik": eksik_bulunan,
        "guncellenen": guncellenen,
        "basarisiz": basarisiz,
        "durduruldu": durduruldu,
    }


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
                if _tarama_durdur:
                    break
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
