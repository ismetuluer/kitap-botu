"""
telegram/komutlar.py — MetaBot v1.0

INLINE BUTON NEDEN ÇALIŞMIYOR:
  Telegram API, user-account (kişisel hesap) ile inline buton (InlineKeyboardMarkup)
  göndermeyi YASAK ediyor. Bu Telegram'ın kısıtlaması — hiçbir kütüphane bunu
  aşamaz. Sadece Bot Token ile açılmış hesaplar inline buton gönderebilir.

ÇÖZÜM — Numaralı Sihirbaz Menüsü:
  Her menü numaralı seçenekler olarak gönderilir.
  Kullanıcı sayı veya komut yazarak seçim yapar.
  Tüm komutlar hem doğrudan hem de menüden erişilebilir.
"""

import asyncio
import os
import re
from datetime import datetime

from telethon import events, functions, types

from kitap_botu import ayarlar
from kitap_botu import durum as durum_mod
from kitap_botu import http_client as http
from kitap_botu.arama import TUM_KAYNAKLAR, _run
from kitap_botu.config import (
    ADMIN_ID, BASLANGIC_ZAMANI, HEDEF_KANALLAR, KANAL_ISIMLERI, SURUM,
)
from kitap_botu.logger import get_logger
from kitap_botu.telegram.client import client

logger = get_logger(__name__)

# ===========================================================================
# YARDIMCILAR
# ===========================================================================

def _admin_kontrol(event) -> bool:
    return not ADMIN_ID or event.sender_id != ADMIN_ID


def _kanal_adi(chat_id) -> str:
    if not chat_id:
        return "Bilinmiyor"
    return KANAL_ISIMLERI.get(chat_id) or \
           {str(k): v for k, v in KANAL_ISIMLERI.items()}.get(str(chat_id), f"ID:{chat_id}")


def _bool_emoji(v) -> str:
    return "✅" if v else "❌"


def _kisalt(s: str, n: int = 35) -> str:
    return s[:n] + "…" if len(s) > n else s


async def _yaz(event, mesaj: str) -> None:
    """Mesaj gönder. event hem NewMessage hem de chat_id olabilir."""
    if isinstance(event, int):
        await client.send_message(event, mesaj, parse_mode="html", link_preview=False)
    else:
        await client.send_message(await event.get_input_chat(), mesaj,
                                  parse_mode="html", link_preview=False)


BOT_KOMUTLARI = [
    ("menu",         "Ana menü"),
    ("durum",        "Durum ve istatistikler"),
    ("ayarlar",      "Bot ayarları"),
    ("kaynaklar",    "Kaynak yönetimi"),
    ("kanallar",     "Kanal ekleme/çıkarma"),
    ("tarama",       "Geçmiş / eksik kart tarama"),
    ("eksik_tara",   "Boş veya açıklamasız kartları geriye tara"),
    ("tarama_durdur","Aktif taramayı durdur"),
    ("csv",          "Kitap kartı arşivini CSV olarak dışa aktar"),
    ("excel",        "Kitap kartı arşivini biçimli Excel (.xlsx) olarak dışa aktar"),
    ("saglik",       "Scraper sağlık"),
    ("kaynak_ekle",  "Yeni kaynak ekle (sihirbaz)"),
    ("tur_ekle",     "Yeni tür çevirisi ekle"),
    ("ping",         "Gecikme testi"),
    ("logtemizle",   "Log sıfırla"),
    ("yardim",       "Tüm komutlar"),
    ("iptal",        "Aktif işlemi iptal et"),
    ("form",         "Kitap altına yazınca boş şablon gösterir (elle doldurma)"),
    ("format",       "Kitap altına yazınca yapay zeka için hazır prompt üretir"),
    ("gemini",       "Kitap altına yazınca Gemini API ile kartı otomatik doldurur"),
    ("uygula",       "Formu elle doldurduktan sonra kitap altına yazın"),
]


async def menu_ayarla() -> None:
    try:
        komutlar = [types.BotCommand(command=k, description=d) for k, d in BOT_KOMUTLARI]
        await client(functions.bots.SetBotCommandsRequest(
            scope=types.BotCommandScopeDefault(), lang_code="tr", commands=komutlar,
        ))
        logger.info("Telegram komut menüsü ayarlandı (%d komut).", len(komutlar))
    except Exception as exc:
        logger.debug("Komut menüsü ayarlanamadı (user-account normaldir): %s", exc)


# ===========================================================================
# DURUM
# ===========================================================================

async def _durum_metni() -> str:
    d       = durum_mod.oku()
    calisma = datetime.now() - BASLANGIC_ZAMANI
    son_s   = (datetime.now() - d["son_islem_zamani"]).seconds
    rapor   = http.saglik_raporu()
    sorunlu = [k for k, v in rapor.items()
               if v.get("devre_disi_kadar") and datetime.now() < v["devre_disi_kadar"]]
    msg  = f"📊 <b>MetaBot Durum Paneli</b> — <code>{SURUM}</code>\n\n"
    msg += f"⏱ Uptime: <code>{str(calisma).split('.')[0]}</code>\n"
    msg += f"📢 Kanal: <code>{len(HEDEF_KANALLAR)}</code>\n\n"
    msg += "<b>🔢 İstatistik</b>\n"
    msg += f"  Taranan : <code>{d['toplam_taranan']}</code>\n"
    msg += f"  Bulunan : <code>{d['bulunan']}</code>\n"
    msg += f"  Eksik   : <code>{d['bulunamayan']}</code>\n\n"
    msg += "<b>🔄 Anlık</b>\n"
    msg += f"  Mod   : <code>{d['islem_tipi']}</code>\n"
    msg += f"  Kanal : <code>{_kanal_adi(d['aktif_kanal_id'])}</code>\n"
    msg += f"  Dosya : <code>{_kisalt(d['su_an_islenen'])}</code>\n"
    msg += f"  Son   : <code>{son_s}</code> sn önce\n\n"
    msg += ("⚠️ Sorunlu: " + ", ".join(sorunlu)) if sorunlu else "✅ Tüm kaynaklar normal"
    return msg


@client.on(events.NewMessage(pattern=r"^/durum$"))
async def durum_handler(event):
    if _admin_kontrol(event): return
    await _yaz(event, await _durum_metni())


# ===========================================================================
# ANA MENÜ
# ===========================================================================

ANA_MENU = """🏠 <b>Ana Menü — Kitap Botu</b>

Bir komut seçin veya doğrudan yazın:

<b>📊 Bilgi &amp; İzleme</b>
  /durum — Bot durumu ve istatistikler
  /saglik — Scraper sağlık raporu
  /ping — Gecikme testi

<b>⚙️ Yönetim</b>
  /ayarlar — Bot ayarları
  /kaynaklar — Kaynak aktif/pasif
  /kanallar — Kanal yönetimi
  /tarama — Geçmiş / zorla tarama
  /csv — Arşivi CSV olarak dışa aktar
  /excel — Arşivi biçimli Excel olarak dışa aktar
  /logtemizle — Log sıfırla

<b>➕ Sihirbazlar</b>
  /kaynak_ekle — Yeni scraper kaynağı ekle
  /tur_ekle — Yeni tür çevirisi ekle

/yardim — Tüm komutlar ve açıklamalar"""


@client.on(events.NewMessage(pattern=r"^/menu$"))
async def menu_handler(event):
    if _admin_kontrol(event): return
    await _yaz(event, ANA_MENU)


@client.on(events.NewMessage(pattern=r"^/start$"))
async def start_handler(event):
    if _admin_kontrol(event): return
    await _yaz(event, ANA_MENU)


@client.on(events.NewMessage(pattern=r"^/admin$"))
async def admin_handler(event):
    if _admin_kontrol(event): return
    await _yaz(event, ANA_MENU)


# ===========================================================================
# SAĞLIK
# ===========================================================================

async def _saglik_metni() -> str:
    simdi    = datetime.now()
    rapor    = http.saglik_raporu()
    pasifler = set(ayarlar.al("pasif_kaynaklar") or [])
    lines    = ["🩺 <b>Scraper Sağlık Durumu</b>\n"]
    for k in TUM_KAYNAKLAR:
        v    = rapor.get(k, {})
        hata = v.get("hata", 0)
        dd   = v.get("devre_disi_kadar")
        if k in pasifler:
            satir = f"⏸ <b>{k}</b> — pasif"
        elif dd and simdi < dd:
            kalan = int((dd - simdi).total_seconds() / 60)
            satir = f"⛔ <b>{k}</b> — {kalan} dk devre dışı"
        elif hata > 0:
            satir = f"⚠️ <b>{k}</b> — {hata} hata"
        else:
            satir = f"✅ <b>{k}</b>"
        lines.append(satir)
    return "\n".join(lines)


@client.on(events.NewMessage(pattern=r"^/saglik$"))
async def saglik_handler(event):
    if _admin_kontrol(event): return
    await _yaz(event, await _saglik_metni())


# ===========================================================================
# AYARLAR — Numaralı sihirbaz
# ===========================================================================

AYARLAR_MENU = """⚙️ <b>Bot Ayarları</b>

Değiştirmek istediğiniz ayarın numarasını yazın:

<b>1</b> — Zenginleştirme (Goodreads/1000Kitap): {gr}
<b>2</b> — Benzerlik oranı: <code>{oran_b}</code>
<b>3</b> — Kelime eşleşme oranı: <code>{oran_k}</code>
<b>4</b> — Kart: ISBN göster: {isbn}
<b>5</b> — Kart: Sayfa göster: {sayfa}
<b>6</b> — Kart: Tarih göster: {tarih}
<b>7</b> — Kart: Yayınevi göster: {yayinevi}
<b>8</b> — Evrensel kaynak (maymuncuk): {evrensel}
<b>0</b> — Tüm ayarları varsayılana sıfırla

<i>Evrensel kaynak: kayıtlı olmayan bir sitenin linkini paylaştığınızda</i>
<i>JSON-LD/meta veri varsa otomatik çekmeyi dener.</i>

<i>Örnek: "2" yazıp Enter, sonra yeni değeri yazın.</i>
/iptal ile çık."""


@client.on(events.NewMessage(pattern=r"^/ayarlar$"))
async def ayarlar_handler(event):
    if _admin_kontrol(event): return
    msg = AYARLAR_MENU.format(
        gr=_bool_emoji(ayarlar.al("goodreads_zenginlestir")),
        oran_b=ayarlar.al("benzerlik_orani"),
        oran_k=ayarlar.al("kelime_eslesme_orani"),
        isbn=_bool_emoji(ayarlar.al("kart_goster_isbn")),
        sayfa=_bool_emoji(ayarlar.al("kart_goster_sayfa")),
        tarih=_bool_emoji(ayarlar.al("kart_goster_tarih")),
        yayinevi=_bool_emoji(ayarlar.al("kart_goster_yayinevi")),
        evrensel=_bool_emoji(ayarlar.al("evrensel_kaynak_aktif")),
    )
    _BEKLE[event.sender_id] = "ayarlar_secim"
    await _yaz(event, msg)


# ===========================================================================
# KAYNAK YÖNETİMİ — Numaralı sihirbaz
# ===========================================================================

async def _kaynak_menu_metni() -> str:
    sirasi   = ayarlar.al("kaynak_sirasi") or []
    pasifler = set(ayarlar.al("pasif_kaynaklar") or [])
    lines    = ["🗂 <b>Kaynak Yönetimi</b>\n",
                "Aktif/pasif değiştirmek için kaynak numarasını yazın:\n"]
    for i, k in enumerate(sirasi, 1):
        emo  = "⏸" if k in pasifler else "▶️"
        lines.append(f"  <b>{i}</b> — {emo} {k}")
    lines.append("\n<i>Örnek: \"2\" yazarsanız 2. kaynağı aktif/pasif yaparsınız.</i>")
    lines.append("/iptal ile çık.")
    return "\n".join(lines)


@client.on(events.NewMessage(pattern=r"^/kaynaklar$"))
async def kaynaklar_handler(event):
    if _admin_kontrol(event): return
    _BEKLE[event.sender_id] = "kaynak_secim"
    await _yaz(event, await _kaynak_menu_metni())


# ===========================================================================
# KANAL YÖNETİMİ
# ===========================================================================

async def _kanallar_metni() -> str:
    kanallar = ayarlar.al("dinamik_kanallar") or []
    sabit    = list(HEDEF_KANALLAR)
    lines    = ["📢 <b>Kanal Yönetimi</b>\n",
                "<b>Sabit kanallar</b> (config'den):"]
    for k in sabit:
        lines.append(f"  • <code>{k}</code> — {_kanal_adi(k)}")

    lines.append("\n<b>Dinamik kanallar</b> (ayarlardan):")
    if kanallar:
        for i, k in enumerate(kanallar, 1):
            lines.append(f"  <b>{i}</b> — <code>{k['id']}</code> — {k.get('ad','?')}")
    else:
        lines.append("  (Henüz eklenmedi)")

    lines.append(
        "\n<b>Komutlar:</b>\n"
        "  /kanal_ekle — Yeni kanal ekle\n"
        "  /kanal_sil &lt;ID&gt; — Kanalı kaldır\n"
    )
    return "\n".join(lines)


@client.on(events.NewMessage(pattern=r"^/kanallar$"))
async def kanallar_handler(event):
    if _admin_kontrol(event): return
    await _yaz(event, await _kanallar_metni())


@client.on(events.NewMessage(pattern=r"^/kanal_ekle$"))
async def kanal_ekle_handler(event):
    if _admin_kontrol(event): return
    _SIHIRBAZ[event.sender_id] = {"adim": "kanal_id", "veri": {}}
    await _yaz(event,
        "📢 <b>Kanal Ekleme Sihirbazı</b> (1/2)\n\n"
        "Kanalın <b>ID numarasını</b> girin.\n"
        "<i>Kanalın üzerinde sağ tıklayıp Bilgi → ID'yi kopyalayın.</i>\n"
        "<i>Örnek: -1001234567890</i>\n\n"
        "/iptal ile vazgeç.")


@client.on(events.NewMessage(pattern=r"^/kanal_sil\s+(-?\d+)$"))
async def kanal_sil_handler(event):
    if _admin_kontrol(event): return
    kanal_id = int(event.pattern_match.group(1))
    kanallar = ayarlar.al("dinamik_kanallar") or []
    onceki   = len(kanallar)
    kanallar = [k for k in kanallar if k.get("id") != kanal_id]
    if len(kanallar) < onceki:
        ayarlar.guncelle("dinamik_kanallar", kanallar)
        _dinamik_kanallar_guncelle()
        await _yaz(event, f"✅ Kanal kaldırıldı: <code>{kanal_id}</code>")
    else:
        await _yaz(event, f"❌ Kanal bulunamadı: <code>{kanal_id}</code>")


def _dinamik_kanallar_guncelle() -> None:
    """Dinamik kanalları HEDEF_KANALLAR'a yansıt."""
    from kitap_botu import config
    dinamik  = ayarlar.al("dinamik_kanallar") or []
    dinamik_idler = [k["id"] for k in dinamik]
    # HEDEF_KANALLAR'ı in-place güncelle
    yeni = list(config.HEDEF_KANALLAR_BASLANGIC) + dinamik_idler
    config.HEDEF_KANALLAR.clear()
    config.HEDEF_KANALLAR.extend(yeni)


# ===========================================================================
# TARAMA
# ===========================================================================

@client.on(events.NewMessage(pattern=r"^/tarama$"))
async def tarama_handler(event):
    if _admin_kontrol(event): return
    gecmis = ayarlar.al("gecmis_tarama")
    zorla  = ayarlar.al("zorla_guncelleme")
    limit  = ayarlar.al("tarama_limiti") or "Tümü"
    msg = (
        f"📡 <b>Tarama Ayarları</b>\n\n"
        f"<b>1</b> — Geçmiş Tarama: {_bool_emoji(gecmis)}\n"
        f"<b>2</b> — Zorla Güncelleme: {_bool_emoji(zorla)}\n"
        f"<b>3</b> — Mesaj Limiti: <code>{limit}</code>\n"
        f"<b>4</b> — Genel taramayı başlat\n"
        f"<b>5</b> — Eksik kartları geriye doğru tara\n"
        f"<b>6</b> — Aktif taramayı durdur\n"
        f"<b>7</b> — Eksik tarama yerini sıfırla\n\n"
        f"<i>Değiştirmek için numarasını yazın.</i>\n/iptal ile çık."
    )
    _BEKLE[event.sender_id] = "tarama_secim"
    await _yaz(event, msg)


async def _eksik_tarama_baslat(event, sifirla: bool = False) -> None:
    from kitap_botu.telegram.dinleyiciler import (
        eksik_tarama_gorevi, eksik_tarama_sifirla, tarama_calisiyor_mu,
    )
    if tarama_calisiyor_mu():
        await _yaz(event, "⏳ Zaten çalışan bir tarama var. Önce /tarama_durdur ile durdurun.")
        return
    if sifirla:
        eksik_tarama_sifirla()

    chat = await event.get_input_chat()

    async def _bitti_bildir(ozet: dict) -> None:
        durum_str = "durduruldu" if ozet.get("durduruldu") else "tamamlandı"
        await client.send_message(
            chat,
            f"📡 <b>Eksik kart taraması {durum_str}</b>\n\n"
            f"Kontrol edilen: <code>{ozet['kontrol']}</code>\n"
            f"Eksik bulunan: <code>{ozet['eksik']}</code>\n"
            f"Güncellenen: <code>{ozet['guncellenen']}</code>",
            parse_mode="html",
            link_preview=False,
        )

    asyncio.create_task(eksik_tarama_gorevi(bildirim_callback=_bitti_bildir))
    not_str = " (kaldığı yer sıfırlandı)" if sifirla else ""
    await _yaz(event, f"📡 Eksik kart taraması geriye doğru başlatıldı{not_str}. Durdurmak için /tarama_durdur yazın.")


@client.on(events.NewMessage(pattern=r"^/eksik_tara(?:\s+(sifirla|sıfırla))?$"))
async def eksik_tara_handler(event):
    if _admin_kontrol(event): return
    sifirla = bool(event.pattern_match.group(1))
    await _eksik_tarama_baslat(event, sifirla=sifirla)


@client.on(events.NewMessage(pattern=r"^/tarama_durdur$"))
async def tarama_durdur_handler(event):
    if _admin_kontrol(event): return
    from kitap_botu.telegram.dinleyiciler import taramayi_durdur
    if taramayi_durdur():
        await _yaz(event, "🛑 Tarama durdurma isteği alındı, mevcut kitap bitince duracak.")
    else:
        await _yaz(event, "ℹ️ Şu an çalışan bir tarama yok.")


def _gemini_sorgulari_coz(arg: str) -> list[str]:
    ham = (arg or "").strip()
    if not ham:
        return []
    tirnakli = re.findall(r'["“]([^"”]+)["”]', ham)
    if tirnakli:
        return [s.strip() for s in tirnakli if s.strip()]
    if ham.lower() == "eksik":
        return ["Açıklama bulunamadı", "Açıklama yok"]
    return [ham]


@client.on(events.NewMessage(pattern=r"^/gemini(?:\s+([\s\S]+))?$"))
async def gemini_toplu_handler(event):
    if getattr(event.message, "file", None):
        return
    if _admin_kontrol(event):
        return

    arg = (event.pattern_match.group(1) or "").strip()
    if not arg:
        await _yaz(
            event,
            "✨ <b>Gemini Toplu Eksik Tamamlama</b>\n\n"
            "Kanallarda tırnak içindeki ifadeyi arayıp eksik metaverili kitapları Gemini ile doldurur.\n\n"
            "<i>Örnekler:</i>\n"
            '<code>/gemini "Açıklama yok"</code>\n'
            '<code>/gemini "Açıklama yok" "bulunamadı"</code>\n'
            '<code>/gemini "Joseph Conrad"</code>\n'
            "<code>/gemini eksik</code>\n\n"
            "Tek kitap için ise kitap dosyasının altına doğrudan <code>/gemini</code> yazın.",
        )
        return

    from kitap_botu.telegram.islemci import gemini_anahtari_al
    api_key = gemini_anahtari_al()
    if not api_key:
        await _yaz(event, "⚠️ <code>GEMINI_API_KEY</code> tanımlı değil. .env dosyasına veya kurulum ekranına ekleyin.")
        return

    sorgular = _gemini_sorgulari_coz(arg)
    if not sorgular:
        await _yaz(event, "❌ Geçerli bir arama ifadesi girin.")
        return

    from kitap_botu.telegram.dinleyiciler import (
        gemini_toplu_tarama_gorevi, tarama_calisiyor_mu,
    )
    if tarama_calisiyor_mu():
        await _yaz(event, "⏳ Zaten çalışan bir tarama var. Önce /tarama_durdur ile durdurun.")
        return

    chat = await event.get_input_chat()
    sorgu_ozet = ", ".join(f'"{s}"' for s in sorgular)

    async def _bitti_bildir(ozet: dict) -> None:
        durum_str = "durduruldu" if ozet.get("durduruldu") else "tamamlandı"
        await client.send_message(
            chat,
            f"✨ <b>Gemini toplu tamamlama {durum_str}</b>\n\n"
            f"Arama: <code>{sorgu_ozet}</code>\n"
            f"Eksik bulunan: <code>{ozet['eksik']}</code>\n"
            f"Doldurulan: <code>{ozet['guncellenen']}</code>\n"
            f"Başarısız: <code>{ozet['basarisiz']}</code>",
            parse_mode="html",
            link_preview=False,
        )

    asyncio.create_task(gemini_toplu_tarama_gorevi(sorgular=sorgular, bildirim_callback=_bitti_bildir))
    await _yaz(
        event,
        f"✨ Gemini toplu tamamlama başlatıldı.\n"
        f"Arama: <code>{sorgu_ozet}</code>\n"
        f"Durdurmak için /tarama_durdur yazın.",
    )


# ===========================================================================
# CSV DIŞA AKTARIM
# ===========================================================================

async def _disa_aktar_baslat(event, arg: str, bicim: str = "csv") -> None:
    from kitap_botu.telegram.csv_aktarim import (
        kanallardan_csv_aktar, tarih_araligi_coz,
    )
    komut_adi = "/excel" if bicim == "xlsx" else "/csv"
    etiket_tur = "Excel (.xlsx)" if bicim == "xlsx" else "CSV"
    try:
        baslangic, bitis, etiket = tarih_araligi_coz(arg)
    except ValueError as e:
        await _yaz(
            event,
            f"❌ {e}\n\n"
            f"<i>Örnekler:</i>\n"
            f"<code>{komut_adi} tumu</code>\n"
            f"<code>{komut_adi} son 7</code>\n"
            f"<code>{komut_adi} 01.12.2026 - 13.12.2026</code>",
        )
        return

    kanallar = list(HEDEF_KANALLAR)
    if not kanallar:
        await _yaz(event, "❌ Tanımlı hedef kanal bulunamadı.")
        return

    chat = await event.get_input_chat()
    await _yaz(event, f"⏳ <b>{etiket_tur} hazırlanıyor...</b>\nAralık: <code>{etiket}</code>")

    async def _calistir() -> None:
        dosya_yolu = None
        try:
            dosya_yolu, ozet = await kanallardan_csv_aktar(
                client=client,
                kanallar=kanallar,
                kanal_adi_fn=_kanal_adi,
                baslangic=baslangic,
                bitis=bitis,
                bicim=bicim,
            )
            if ozet["toplam"] == 0:
                await client.send_message(
                    chat,
                    f"ℹ️ Seçilen aralıkta kitap dosyası bulunamadı.\n"
                    f"Aralık: <code>{etiket}</code>",
                    parse_mode="html",
                    link_preview=False,
                )
                return

            ozet_metin = (
                f"📥 <b>Kitap Kartı Arşivi ({etiket_tur})</b>\n\n"
                f"📅 Aralık: <code>{etiket}</code>\n"
                f"📢 Kanal: <code>{ozet['kanal_sayisi']}</code>\n"
                f"📚 Toplam: <code>{ozet['toplam']}</code>\n"
                f"✅ Dolu: <code>{ozet['dolu']}</code>  ·  "
                f"⚠️ Açıklamasız: <code>{ozet['aciklamasiz']}</code>  ·  "
                f"⏳ İşlenmemiş: <code>{ozet['islenmemis']}</code>"
            )
            await client.send_file(
                chat,
                dosya_yolu,
                caption=ozet_metin,
                parse_mode="html",
            )
        except Exception:
            logger.exception("%s dışa aktarma hatası", etiket_tur)
            await client.send_message(
                chat,
                f"❌ {etiket_tur} dosyası oluşturulurken bir hata oluştu.",
                parse_mode="html",
            )
        finally:
            if dosya_yolu and os.path.exists(dosya_yolu):
                try:
                    os.remove(dosya_yolu)
                except OSError:
                    pass

    asyncio.create_task(_calistir())


async def _disa_aktar_menu(event, bicim: str = "csv") -> None:
    baslik = "Excel (.xlsx) Dışa Aktarma" if bicim == "xlsx" else "CSV Dışa Aktarma"
    _BEKLE[event.sender_id] = f"disa_aktar_secim:{bicim}"
    await _yaz(
        event,
        f"📥 <b>{baslik}</b>\n\n"
        "<b>1</b> — Bugün\n"
        "<b>2</b> — Son 7 gün\n"
        "<b>3</b> — Son 30 gün\n"
        "<b>4</b> — Bu ay\n"
        "<b>5</b> — Özel tarih aralığı gir\n"
        "<b>6</b> — Tüm arşiv\n\n"
        "<i>Seçiminizi yazın veya /iptal ile çıkın.</i>",
    )


@client.on(events.NewMessage(pattern=r"^/csv(?:\s+(.+))?$"))
async def csv_handler(event):
    if _admin_kontrol(event): return
    arg = (event.pattern_match.group(1) or "").strip()
    if arg:
        await _disa_aktar_baslat(event, arg, bicim="csv")
        return
    await _disa_aktar_menu(event, bicim="csv")


@client.on(events.NewMessage(pattern=r"^/excel(?:\s+(.+))?$"))
async def excel_handler(event):
    if _admin_kontrol(event): return
    arg = (event.pattern_match.group(1) or "").strip()
    if arg:
        await _disa_aktar_baslat(event, arg, bicim="xlsx")
        return
    await _disa_aktar_menu(event, bicim="xlsx")


# ===========================================================================
# SİHİRBAZLAR — Kaynak Ekle / Tür Ekle / Kanal Ekle
# ===========================================================================

_SIHIRBAZ: dict[int, dict] = {}
_BEKLE:    dict[int, str]  = {}


@client.on(events.NewMessage(pattern=r"^/kaynak_ekle$"))
async def kaynak_ekle_handler(event):
    if _admin_kontrol(event): return
    _SIHIRBAZ[event.sender_id] = {"adim": "kaynak_ad", "veri": {}}
    await _yaz(event,
        "➕ <b>Yeni Kaynak Ekleme Sihirbazı</b> (1/2)\n\n"
        "Kaynağın <b>görünen adını</b> girin.\n"
        "<i>Örnek: Pandora Kitap</i>\n\n"
        "/iptal ile vazgeç.")


@client.on(events.NewMessage(pattern=r"^/tur_ekle$"))
async def tur_ekle_handler(event):
    if _admin_kontrol(event): return
    _SIHIRBAZ[event.sender_id] = {"adim": "tur_ingilizce", "veri": {}}
    await _yaz(event,
        "🏷 <b>Yeni Tür Çevirisi Sihirbazı</b> (1/2)\n\n"
        "Türün <b>İngilizce adını</b> girin.\n"
        "<i>Örnek: GraphicNovel</i>\n\n"
        "/iptal ile vazgeç.")


@client.on(events.NewMessage(pattern=r"^/iptal$"))
async def iptal_handler(event):
    if _admin_kontrol(event): return
    _SIHIRBAZ.pop(event.sender_id, None)
    _BEKLE.pop(event.sender_id, None)
    await _yaz(event, "❌ İptal edildi.")


# ===========================================================================
# ÖZEL MESAJ — tüm sihirbaz + menü seçimi akışı
# ===========================================================================

@client.on(events.NewMessage(func=lambda e: not e.is_group and not e.is_channel))
async def ozel_mesaj_handler(event):
    """Özel mesajlardan gelen sihirbaz adımları ve menü seçimlerini işler."""
    if _admin_kontrol(event): return
    text = (event.text or "").strip()
    if not text or text.startswith("/"): return

    uid = event.sender_id

    # ── SİHİRBAZ AKIŞI ──────────────────────────────────────────────────────
    if uid in _SIHIRBAZ:
        s = _SIHIRBAZ[uid]

        # Kaynak sihirbazı
        if s["adim"] == "kaynak_ad":
            s["veri"]["ad"] = text
            s["adim"] = "kaynak_domain"
            await _yaz(event,
                f"➕ <b>Yeni Kaynak</b> (2/2)\n\n"
                f"✅ Ad: <code>{text}</code>\n\n"
                f"Kaynağın <b>domain adresini</b> girin.\n"
                f"<i>Örnek: pandorakitap.com</i>\n\n"
                f"/iptal ile vazgeç.")
            return

        if s["adim"] == "kaynak_domain":
            domain = text.lower().strip("/").replace("https://","").replace("http://","").split("/")[0]
            ad     = s["veri"]["ad"]
            ayarlar.kaynak_ekle(ad, domain)
            _SIHIRBAZ.pop(uid)
            await _yaz(event,
                f"✅ <b>Kaynak eklendi!</b>\n\n"
                f"Ad     : <code>{ad}</code>\n"
                f"Domain : <code>{domain}</code>\n\n"
                f"<b>Nasıl çalışır:</b>\n"
                f"• Bu siteden bir link paylaşırsanız sayfadan otomatik "
                f"bilgi çekilmeye çalışılır.\n"
                f"• Dosya adından arama yapılırken de bu kaynak sıraya "
                f"girer; site:{domain} ile Google'da aranır.\n\n"
                f"<i>Not: Bu, kitapyurdu/1000kitap gibi özel yazılmış "
                f"scraper'lardan daha az güvenilirdir — sitenin "
                f"schema.org/JSON-LD meta verisi olmayan sayfalarında "
                f"veri bulunamayabilir.</i>\n\n"
                f"/kaynaklar ile aktif/pasif yapabilir veya sırasını "
                f"değiştirebilirsiniz.")
            return

        # Tür sihirbazı
        if s["adim"] == "tur_ingilizce":
            s["veri"]["ingilizce"] = text
            s["adim"] = "tur_turkce"
            await _yaz(event,
                f"🏷 <b>Tür Çevirisi</b> (2/2)\n\n"
                f"✅ İngilizce: <code>{text}</code>\n\n"
                f"<b>Türkçe karşılığını</b> girin.\n"
                f"<i>Örnek: GrafikRoman</i>\n\n"
                f"/iptal ile vazgeç.")
            return

        if s["adim"] == "tur_turkce":
            ing = s["veri"]["ingilizce"]
            ayarlar.tur_ekle(ing, text)
            _SIHIRBAZ.pop(uid)
            await _yaz(event,
                f"✅ <b>Tür çevirisi eklendi!</b>\n\n"
                f"<code>{ing}</code> → <code>{text}</code>\n\n"
                f"Bu tür artık Türkçe gösterilecek.")
            return

        # Kanal sihirbazı
        if s["adim"] == "kanal_id":
            try:
                kanal_id = int(text.strip())
            except ValueError:
                await _yaz(event, "❌ Geçersiz ID. Sayı girin (örn: -1001234567890)")
                return
            s["veri"]["id"] = kanal_id
            s["adim"] = "kanal_ad"
            await _yaz(event,
                f"📢 <b>Kanal Ekleme</b> (2/2)\n\n"
                f"✅ ID: <code>{kanal_id}</code>\n\n"
                f"Kanal için bir <b>görünen ad</b> girin.\n"
                f"<i>Örnek: PDF Kanalı</i>")
            return

        if s["adim"] == "kanal_ad":
            kanal_id = s["veri"]["id"]
            kanallar = list(ayarlar.al("dinamik_kanallar") or [])
            if not any(k["id"] == kanal_id for k in kanallar):
                kanallar.append({"id": kanal_id, "ad": text})
                ayarlar.guncelle("dinamik_kanallar", kanallar)
                _dinamik_kanallar_guncelle()
            _SIHIRBAZ.pop(uid)
            await _yaz(event,
                f"✅ <b>Kanal eklendi!</b>\n\n"
                f"ID  : <code>{kanal_id}</code>\n"
                f"Ad  : <code>{text}</code>\n\n"
                f"Bot bu kanalı artık izleyecek.")
            return

    # ── BEKLE AKIŞI (menü seçimi ve ayar değiştirme) ─────────────────────────
    if uid not in _BEKLE:
        return

    anahtar = _BEKLE[uid]

    # Ayarlar menüsü seçimi
    if anahtar == "ayarlar_secim":
        _BEKLE.pop(uid)
        secim_map = {
            "0": ("sifirla_tum", None),
            "1": ("toggle", "goodreads_zenginlestir"),
            "2": ("float", "benzerlik_orani"),
            "3": ("float", "kelime_eslesme_orani"),
            "4": ("toggle","kart_goster_isbn"),
            "5": ("toggle","kart_goster_sayfa"),
            "6": ("toggle","kart_goster_tarih"),
            "7": ("toggle","kart_goster_yayinevi"),
            "8": ("toggle","evrensel_kaynak_aktif"),
        }
        if text not in secim_map:
            await _yaz(event, "❌ Geçersiz seçim. /ayarlar tekrar yazın."); return
        tip, anahtar_ayar = secim_map[text]
        if tip == "sifirla_tum":
            ayarlar.tumu_sifirla()
            await _yaz(event, "✅ Tüm ayarlar varsayılana sıfırlandı."); return
        if tip == "toggle":
            yeni = not ayarlar.al(anahtar_ayar)
            ayarlar.guncelle(anahtar_ayar, yeni)
            await _yaz(event, f"✅ <code>{anahtar_ayar}</code> → {_bool_emoji(yeni)}")
            return
        # float: değer sor
        mevcut = ayarlar.al(anahtar_ayar)
        _BEKLE[uid] = f"ayar_deger:{anahtar_ayar}:{tip}"
        await _yaz(event,
            f"✏️ <b>{anahtar_ayar}</b> için yeni değer girin (0.05–1.0):\n"
            f"<i>Şu an: <code>{mevcut}</code></i>\n/iptal ile vazgeç.")
        return

    # Ayar değeri girişi
    if anahtar.startswith("ayar_deger:"):
        _, ayar_adi, tip = anahtar.split(":")
        _BEKLE.pop(uid)
        try:
            deger = float(text)
            if not (0.05 <= deger <= 1.0): raise ValueError("0.05–1.0 arası")
            ayarlar.guncelle(ayar_adi, deger)
            await _yaz(event, f"✅ <code>{ayar_adi}</code> = <code>{deger}</code>")
        except ValueError as e:
            await _yaz(event, f"❌ Geçersiz: {e}. Tekrar deneyin.")
            _BEKLE[uid] = anahtar
        return

    # Kaynak menüsü seçimi
    if anahtar == "kaynak_secim":
        _BEKLE.pop(uid)
        try:
            idx = int(text) - 1
            sirasi = ayarlar.al("kaynak_sirasi") or []
            if not (0 <= idx < len(sirasi)):
                await _yaz(event, "❌ Geçersiz numara."); return
            kaynak_adi = sirasi[idx]
            pasifler   = list(ayarlar.al("pasif_kaynaklar") or [])
            if kaynak_adi in pasifler:
                pasifler.remove(kaynak_adi)
                ayarlar.guncelle("pasif_kaynaklar", pasifler)
                await _yaz(event, f"▶️ <b>{kaynak_adi}</b> aktifleştirildi.")
            else:
                pasifler.append(kaynak_adi)
                ayarlar.guncelle("pasif_kaynaklar", pasifler)
                await _yaz(event, f"⏸ <b>{kaynak_adi}</b> pasifleştirildi.")
        except ValueError:
            await _yaz(event, "❌ Sayı girin.")
        return

    # Tarama menüsü seçimi
    if anahtar == "tarama_secim":
        _BEKLE.pop(uid)
        if text == "1":
            yeni = not ayarlar.al("gecmis_tarama")
            ayarlar.guncelle("gecmis_tarama", yeni)
            await _yaz(event, f"✅ Geçmiş Tarama: {_bool_emoji(yeni)}")
        elif text == "2":
            yeni = not ayarlar.al("zorla_guncelleme")
            ayarlar.guncelle("zorla_guncelleme", yeni)
            await _yaz(event, f"✅ Zorla Güncelleme: {_bool_emoji(yeni)}")
        elif text == "3":
            _BEKLE[uid] = "tarama_limit"
            await _yaz(event, "Yeni limit girin (sayı) veya sınırsız için 0:")
        elif text == "4":
            from kitap_botu.telegram.dinleyiciler import (
                gecmis_taramasi_gorevi, tarama_calisiyor_mu,
            )
            if tarama_calisiyor_mu():
                await _yaz(event, "⏳ Geçmiş taraması zaten çalışıyor; ikinci bir tarama başlatılmadı.")
            else:
                asyncio.create_task(gecmis_taramasi_gorevi(ayarlar.al("zorla_guncelleme")))
                await _yaz(event, "📡 Geçmiş taraması arka planda başlatıldı.")
        elif text == "5":
            await _eksik_tarama_baslat(event, sifirla=False)
        elif text == "6":
            from kitap_botu.telegram.dinleyiciler import taramayi_durdur
            if taramayi_durdur():
                await _yaz(event, "🛑 Tarama durdurma isteği alındı.")
            else:
                await _yaz(event, "ℹ️ Şu an çalışan bir tarama yok.")
        elif text == "7":
            from kitap_botu.telegram.dinleyiciler import eksik_tarama_sifirla
            eksik_tarama_sifirla()
            await _yaz(event, "✅ Eksik tarama kaldığı yer sıfırlandı. Yeniden en güncel mesajdan başlayacak.")
        else:
            await _yaz(event, "❌ Geçersiz seçim.")
        return

    if anahtar == "tarama_limit":
        _BEKLE.pop(uid)
        try:
            deger = int(text)
            ayarlar.guncelle("tarama_limiti", None if deger == 0 else deger)
            await _yaz(event, f"✅ Limit: {'Sınırsız' if deger==0 else deger}")
        except ValueError:
            await _yaz(event, "❌ Sayı girin.")
        return

    # CSV / Excel menüsü seçimi
    if anahtar.startswith("disa_aktar_secim:"):
        bicim = anahtar.split(":", 1)[1]
        komut_adi = "/excel" if bicim == "xlsx" else "/csv"
        _BEKLE.pop(uid)
        secim_map = {
            "1": "bugun",
            "2": "son 7",
            "3": "son 30",
            "4": "bu_ay",
            "6": "tumu",
        }
        if text == "5":
            _BEKLE[uid] = f"disa_aktar_tarih:{bicim}"
            await _yaz(
                event,
                "📅 <b>Özel Tarih Aralığı</b>\n\n"
                "Başlangıç ve bitiş tarihini yazın.\n"
                "<i>Örnekler:</i>\n"
                "<code>01.12.2026 - 13.12.2026</code>\n"
                "<code>2026-12-01 2026-12-13</code>\n"
                "<code>01.12.2026</code> (bu tarihten bugüne)\n\n"
                "/iptal ile çık.",
            )
            return
        if text in secim_map:
            await _disa_aktar_baslat(event, secim_map[text], bicim=bicim)
            return
        await _yaz(event, f"❌ Geçersiz seçim. {komut_adi} ile tekrar deneyin.")
        return

    if anahtar.startswith("disa_aktar_tarih:"):
        bicim = anahtar.split(":", 1)[1]
        _BEKLE.pop(uid)
        from kitap_botu.telegram.csv_aktarim import tarih_araligi_coz
        try:
            tarih_araligi_coz(text)
        except ValueError as e:
            _BEKLE[uid] = anahtar
            await _yaz(event, f"❌ {e}\nTekrar girin veya /iptal yazın.")
            return
        await _disa_aktar_baslat(event, text, bicim=bicim)
        return


# ===========================================================================
# YARDIM
# ===========================================================================

YARDIM_METNI = """ℹ️ <b>Tüm Komutlar</b>

<b>📋 Genel</b>
/menu — Ana menü ve komut listesi
/yardim — Bu yardım mesajı
/ping — Gecikme testi
/iptal — Aktif işlemi iptal et

<b>📊 Bilgi &amp; İzleme</b>
/durum — Durum, uptime, istatistik
/saglik — Scraper kaynak sağlığı

<b>⚙️ Yönetim</b>
/ayarlar — Zenginleştirme, eşleşme oranı, kart alanları
/kaynaklar — Kaynak aktif/pasif değiştir
/kanallar — İzlenen kanallar listesi
/kanal_ekle — Yeni kanal ekle (sihirbaz)
/kanal_sil &lt;ID&gt; — Kanalı kaldır
/tarama — Geçmiş ve zorla tarama ayarları
/csv — Kitap kartı arşivini tarih aralığıyla CSV olarak dışa aktar
/excel — Kitap kartı arşivini tarih aralığıyla biçimli Excel olarak dışa aktar
/logtemizle — Log dosyasını sıfırla

<b>➕ Sihirbazlar</b>
/kaynak_ekle — Adım adım yeni kaynak ekle
/tur_ekle — Yeni tür çevirisi ekle

<b>📩 Kanal içi komutlar</b>
Mesajın üzerine kitap linki yaz → Bilgiyi zorla güncelle
/good &lt;goodreads_linki&gt; → Puan/tür güncelle (mevcut veriyi ezmez)
/form → Boş şablon gösterir, elle doldurmak için
/format → Yapay zeka için hazır bilgi kartı istemi üretir
/gemini → Gemini API ile bilgi kartını otomatik doldurur
/uygula → Formu doldurduktan sonra yazın; hiçbir arama yapılmadan
          yazdığınız aynen kaydedilir

<i>Kayıtlı olmayan bir sitenin linkini paylaşırsanız bot birden fazla</i>
<i>yöntemi sırayla dener ve kartta gerçek site adını gösterir</i>
<i>(/ayarlar → 8 ile açık/kapalı yapılabilir).</i>

<i>Tüm sihirbazlarda /iptal komutu ile çıkılabilir.</i>"""


@client.on(events.NewMessage(pattern=r"^/yardim$"))
async def yardim_handler(event):
    if _admin_kontrol(event): return
    await _yaz(event, YARDIM_METNI)


# ===========================================================================
# YARDIMCI KOMUTLAR
# ===========================================================================

@client.on(events.NewMessage(pattern=r"^/ping$"))
async def ping_handler(event):
    start = datetime.now()
    await _yaz(event, f"🏓 Pong! <code>{(datetime.now()-start).microseconds//1000}ms</code>")


@client.on(events.NewMessage(pattern=r"^/logtemizle$"))
async def log_temizle_handler(event):
    if _admin_kontrol(event): return
    try:
        if os.path.exists("bot.log"):
            open("bot.log", "w").close()
            await _yaz(event, "✅ Log sıfırlandı.")
        else:
            await _yaz(event, "ℹ️ Log dosyası bulunamadı.")
    except Exception:
        logger.exception("Log temizleme hatası")
        await _yaz(event, "❌ Hata oluştu.")
