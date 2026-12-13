"""
telegram/csv_aktarim.py — Kitap bilgi kartı arşivini CSV olarak dışa aktarma.

Telegram kanallarındaki PDF ve EPUB kitap kartlarını tarih aralığına göre
okur, alanlarına ayırır ve Excel uyumlu (UTF-8 BOM) CSV dosyası üretir.
"""

import csv
import os
import re
import tempfile
from datetime import date, datetime, timedelta

from kitap_botu.logger import get_logger

logger = get_logger(__name__)

CSV_SUTUNLARI = [
    "Mesaj Tarihi",
    "Kanal",
    "Mesaj ID",
    "Dosya Adı",
    "Dosya Türü",
    "Durum",
    "Yazar",
    "Kitap",
    "Seri",
    "Tür",
    "Puan",
    "Yayınevi",
    "Çevirmen",
    "Özgün Ad",
    "Tarih",
    "Sayfa",
    "ISBN",
    "Açıklama",
    "Kaynak",
    "Kart Durumu",
    "Mesaj Linki",
]

_ALAN_ESLESMELERI: list[tuple[str, str]] = [
    (r"👤\s*Yazar", "yazar"),
    (r"📘\s*Kitap", "kitap"),
    (r"🔖\s*Seri", "seri"),
    (r"🏷\s*Tür", "tur"),
    (r"⭐\s*Puan", "puan"),
    (r"🏢\s*Yayınevi", "yayinevi"),
    (r"🌐\s*Çevirmen", "cevirmen"),
    (r"🔤\s*Özgün Ad", "ozgun_ad"),
    (r"📅\s*Tarih", "tarih"),
    (r"📄\s*Sayfa", "sayfa"),
    (r"🔢\s*ISBN", "isbn"),
]


def _gun_basi(d: date, tz) -> datetime:
    return datetime(d.year, d.month, d.day, 0, 0, 0, 0, tzinfo=tz)


def _gun_sonu(d: date, tz) -> datetime:
    return datetime(d.year, d.month, d.day, 23, 59, 59, 999999, tzinfo=tz)


def _tarih_parse(metin: str) -> date:
    s = metin.strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Geçersiz tarih biçimi: {metin}")


def tarih_araligi_coz(
    arg: str,
    simdi: datetime | None = None,
) -> tuple[datetime | None, datetime | None, str]:
    """
    Kullanıcıdan gelen tarih aralığı ifadesini (baslangic, bitis, etiket)
    üçlüsüne çevirir. Döndürülen datetime nesneleri yerel saat dilimine sahiptir.
    """
    if simdi is None:
        simdi = datetime.now().astimezone()
    elif simdi.tzinfo is None:
        simdi = simdi.astimezone()

    tz = simdi.tzinfo
    bugun = simdi.date()
    ham = (arg or "").strip()
    if not ham:
        raise ValueError("Tarih aralığı boş olamaz.")

    kucuk = ham.lower()

    if kucuk in ("tumu", "tümü", "hepsi", "all"):
        return None, None, "Tüm arşiv"

    if kucuk in ("bugun", "bugün"):
        return _gun_basi(bugun, tz), _gun_sonu(bugun, tz), f"Bugün ({bugun.strftime('%d.%m.%Y')})"

    if kucuk in ("bu_ay", "buay", "bu ay"):
        ay_basi = bugun.replace(day=1)
        return _gun_basi(ay_basi, tz), _gun_sonu(bugun, tz), f"Bu ay ({bugun.strftime('%m.%Y')})"

    m_son = re.match(r"^son\s+(\d+)$", kucuk)
    if m_son:
        gun = int(m_son.group(1))
        if gun < 1:
            raise ValueError("Gün sayısı en az 1 olmalıdır.")
        baslangic_gun = bugun - timedelta(days=gun - 1)
        return (
            _gun_basi(baslangic_gun, tz),
            _gun_sonu(bugun, tz),
            f"Son {gun} gün ({baslangic_gun.strftime('%d.%m.%Y')} - {bugun.strftime('%d.%m.%Y')})",
        )

    # İki tarih arası: "01.12.2026 - 13.12.2026", "01.12.2026 13.12.2026" veya "2026-12-01 2026-12-13"
    tarih_parcalari = re.findall(r"\d{2}[./]\d{2}[./]\d{4}|\d{4}-\d{2}-\d{2}", ham)
    if len(tarih_parcalari) == 2:
        d1 = _tarih_parse(tarih_parcalari[0])
        d2 = _tarih_parse(tarih_parcalari[1])
        if d1 > d2:
            d1, d2 = d2, d1
        return (
            _gun_basi(d1, tz),
            _gun_sonu(d2, tz),
            f"{d1.strftime('%d.%m.%Y')} - {d2.strftime('%d.%m.%Y')}",
        )

    if len(tarih_parcalari) == 1 and ham.strip() == tarih_parcalari[0]:
        d1 = _tarih_parse(tarih_parcalari[0])
        if d1 > bugun:
            return _gun_basi(d1, tz), _gun_sonu(d1, tz), d1.strftime("%d.%m.%Y")
        return (
            _gun_basi(d1, tz),
            _gun_sonu(bugun, tz),
            f"{d1.strftime('%d.%m.%Y')} - {bugun.strftime('%d.%m.%Y')}",
        )

    raise ValueError(
        "Tarih aralığı anlaşılamadı. Örnekler: tumu, bugun, son 7, "
        "01.12.2026 - 13.12.2026 veya 2026-12-01 2026-12-13"
    )


def kart_metnini_ayristir(metin: str, dosya_adi: str = "") -> dict[str, str]:
    """Telegram kart metnini (raw_text) yapılandırılmış sözlüğe ayrıştırır."""
    sonuc = {
        "dosya_turu": "",
        "durum": "",
        "yazar": "",
        "kitap": "",
        "seri": "",
        "tur": "",
        "puan": "",
        "yayinevi": "",
        "cevirmen": "",
        "ozgun_ad": "",
        "tarih": "",
        "sayfa": "",
        "isbn": "",
        "aciklama": "",
        "kaynak": "",
        "kart_durumu": "İşlenmemiş",
    }

    if dosya_adi:
        alt = dosya_adi.lower()
        if alt.endswith(".pdf"):
            sonuc["dosya_turu"] = "PDF"
        elif alt.endswith(".epub"):
            sonuc["dosya_turu"] = "EPUB"

    temiz = (metin or "").replace("\r\n", "\n").strip()
    if not temiz:
        return sonuc

    # Kaynak satırını ayır
    m_kaynak = re.search(r"(?:^|\n)\s*🔗\s*Kaynak\s*:\s*([^\n]*)", temiz, flags=re.IGNORECASE)
    if m_kaynak:
        sonuc["kaynak"] = m_kaynak.group(1).strip()

    # Açıklama bölümünü ayır
    ust_bolum = temiz
    m_acik = re.search(r"(?:^|\n)\s*📝\s*Açıklama[ \t]*\n([\s\S]*)$", temiz)
    if m_acik:
        ust_bolum = temiz[:m_acik.start()].strip()
        aciklama_ham = m_acik.group(1)
        aciklama_ham = re.sub(r"\n?\s*🔗\s*Kaynak\s*:[^\n]*[\s\S]*$", "", aciklama_ham, flags=re.IGNORECASE)
        aciklama_ham = re.sub(r"\n?\s*🔒[^\n]*$", "", aciklama_ham)
        sonuc["aciklama"] = aciklama_ham.strip()

    # Üst bölümdeki alanları satır satır oku
    for satir in ust_bolum.splitlines():
        s = satir.strip()
        if not s:
            continue

        m_dosya = re.match(r"^💾\s*(\S+)\s*·\s*\(([^)]+)\)", s)
        if m_dosya:
            sonuc["dosya_turu"] = m_dosya.group(1).strip()
            sonuc["durum"] = m_dosya.group(2).strip()
            continue

        for desen, anahtar in _ALAN_ESLESMELERI:
            m_alan = re.match(rf"^{desen}\s+(.*)$", s)
            if m_alan:
                sonuc[anahtar] = m_alan.group(1).strip()
                break

    if sonuc["yazar"] or sonuc["kitap"]:
        aciklama = sonuc["aciklama"]
        if aciklama and aciklama not in ("Açıklama yok.", "Açıklama bulunamadı."):
            sonuc["kart_durumu"] = "Dolu"
        else:
            sonuc["kart_durumu"] = "Açıklamasız"

    return sonuc


def _mesaj_linki(kanal_id: int, mesaj_id: int) -> str:
    s = str(kanal_id)
    if s.startswith("-100"):
        return f"https://t.me/c/{s[4:]}/{mesaj_id}"
    return ""


def csv_dosyasi_olustur(satirlar: list[dict[str, str]], dosya_yolu: str) -> str:
    """Satır listesini UTF-8 BOM CSV dosyasına yazar."""
    with open(dosya_yolu, "w", encoding="utf-8-sig", newline="") as f:
        yazici = csv.DictWriter(f, fieldnames=CSV_SUTUNLARI, extrasaction="ignore")
        yazici.writeheader()
        for satir in satirlar:
            yazici.writerow(satir)
    return dosya_yolu


async def kanallardan_csv_aktar(
    client,
    kanallar: list[int],
    kanal_adi_fn,
    baslangic: datetime | None = None,
    bitis: datetime | None = None,
) -> tuple[str, dict[str, int]]:
    """
    Verilen kanallardaki PDF/EPUB mesajlarını tarih aralığına göre tarar,
    geçici bir CSV dosyası oluşturur ve (dosya_yolu, ozet) döndürür.
    """
    yerel_tz = datetime.now().astimezone().tzinfo
    satirlar: list[dict[str, str]] = []
    ozet = {
        "kanal_sayisi": len(kanallar),
        "toplam": 0,
        "dolu": 0,
        "aciklamasiz": 0,
        "islenmemis": 0,
    }

    for kanal_id in kanallar:
        kanal_adi = kanal_adi_fn(kanal_id)
        try:
            async for msg in client.iter_messages(kanal_id, offset_date=bitis):
                msg_date = msg.date
                if msg_date is None:
                    continue
                if baslangic is not None and msg_date < baslangic:
                    break
                if bitis is not None and msg_date > bitis:
                    continue
                if not getattr(msg, "file", None) or not getattr(msg.file, "name", None):
                    continue

                dosya_adi = msg.file.name
                if not dosya_adi.lower().endswith((".pdf", ".epub")):
                    continue

                kart = kart_metnini_ayristir(getattr(msg, "raw_text", None) or "", dosya_adi)
                yerel_tarih = msg_date.astimezone(yerel_tz).strftime("%Y-%m-%d %H:%M")

                satirlar.append({
                    "Mesaj Tarihi": yerel_tarih,
                    "Kanal": kanal_adi,
                    "Mesaj ID": str(msg.id),
                    "Dosya Adı": dosya_adi,
                    "Dosya Türü": kart["dosya_turu"],
                    "Durum": kart["durum"],
                    "Yazar": kart["yazar"],
                    "Kitap": kart["kitap"],
                    "Seri": kart["seri"],
                    "Tür": kart["tur"],
                    "Puan": kart["puan"],
                    "Yayınevi": kart["yayinevi"],
                    "Çevirmen": kart["cevirmen"],
                    "Özgün Ad": kart["ozgun_ad"],
                    "Tarih": kart["tarih"],
                    "Sayfa": kart["sayfa"],
                    "ISBN": kart["isbn"],
                    "Açıklama": kart["aciklama"],
                    "Kaynak": kart["kaynak"],
                    "Kart Durumu": kart["kart_durumu"],
                    "Mesaj Linki": _mesaj_linki(kanal_id, msg.id),
                })

                ozet["toplam"] += 1
                if kart["kart_durumu"] == "Dolu":
                    ozet["dolu"] += 1
                elif kart["kart_durumu"] == "Açıklamasız":
                    ozet["aciklamasiz"] += 1
                else:
                    ozet["islenmemis"] += 1
        except Exception:
            logger.exception("CSV aktarımı sırasında kanal okunamadı: %s", kanal_id)

    zaman_damgasi = datetime.now().strftime("%Y%m%d_%H%M%S")
    dosya_yolu = os.path.join(tempfile.gettempdir(), f"metabot_arsiv_{zaman_damgasi}.csv")
    csv_dosyasi_olustur(satirlar, dosya_yolu)
    return dosya_yolu, ozet
