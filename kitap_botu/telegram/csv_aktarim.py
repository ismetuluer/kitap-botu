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


def excel_dosyasi_olustur(satirlar: list[dict[str, str]], dosya_yolu: str) -> str:
    """Satır listesini biçimli Excel (.xlsx) dosyasına yazar."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Kitap Arşivi"
    ws.views.sheetView[0].showGridLines = True

    baslik_dolgu = PatternFill("solid", fgColor="1E3A5F")
    baslik_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    cift_dolgu = PatternFill("solid", fgColor="F5F8FC")
    link_font = Font(name="Calibri", size=10, color="1155CC", underline="single")
    normal_font = Font(name="Calibri", size=10, color="1F2937")
    ince_kenar = Side(style="thin", color="D9E1F2")
    kenarlik = Border(left=ince_kenar, right=ince_kenar, top=ince_kenar, bottom=ince_kenar)

    durum_stilleri = {
        "Dolu": (PatternFill("solid", fgColor="E6F4EA"), Font(name="Calibri", size=10, bold=True, color="137333")),
        "Açıklamasız": (PatternFill("solid", fgColor="FEF7E0"), Font(name="Calibri", size=10, bold=True, color="B06000")),
        "İşlenmemiş": (PatternFill("solid", fgColor="FCE8E6"), Font(name="Calibri", size=10, bold=True, color="C5221F")),
    }

    ws.append(CSV_SUTUNLARI)
    ws.row_dimensions[1].height = 26
    for col_idx in range(1, len(CSV_SUTUNLARI) + 1):
        hucre = ws.cell(row=1, column=col_idx)
        hucre.fill = baslik_dolgu
        hucre.font = baslik_font
        hucre.alignment = Alignment(horizontal="left", vertical="center")
        hucre.border = kenarlik

    uzunluklar = [len(s) for s in CSV_SUTUNLARI]

    for satir_no, satir in enumerate(satirlar, start=2):
        degerler = [satir.get(sutun, "") for sutun in CSV_SUTUNLARI]
        ws.append(degerler)
        cift_satir = satir_no % 2 == 0

        for col_idx, sutun_adi in enumerate(CSV_SUTUNLARI, start=1):
            hucre = ws.cell(row=satir_no, column=col_idx)
            deger = str(degerler[col_idx - 1] or "")
            hucre.border = kenarlik
            hucre.font = normal_font
            if cift_satir:
                hucre.fill = cift_dolgu

            if sutun_adi == "Açıklama":
                hucre.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            elif sutun_adi == "Kart Durumu" and deger in durum_stilleri:
                d_fill, d_font = durum_stilleri[deger]
                hucre.fill = d_fill
                hucre.font = d_font
                hucre.alignment = Alignment(horizontal="center", vertical="top")
            elif sutun_adi == "Mesaj Linki" and deger.startswith("http"):
                hucre.hyperlink = deger
                hucre.font = link_font
                hucre.alignment = Alignment(horizontal="left", vertical="top")
            else:
                hucre.alignment = Alignment(horizontal="left", vertical="top")

            if sutun_adi != "Açıklama":
                uzunluklar[col_idx - 1] = max(uzunluklar[col_idx - 1], min(len(deger), 42))

    for col_idx, sutun_adi in enumerate(CSV_SUTUNLARI, start=1):
        harf = get_column_letter(col_idx)
        if sutun_adi == "Açıklama":
            ws.column_dimensions[harf].width = 58
        elif sutun_adi == "Mesaj Linki":
            ws.column_dimensions[harf].width = 36
        else:
            ws.column_dimensions[harf].width = max(10, min(uzunluklar[col_idx - 1] + 4, 44))

    ws.freeze_panes = "A2"
    son_harf = get_column_letter(len(CSV_SUTUNLARI))
    ws.auto_filter.ref = f"A1:{son_harf}{len(satirlar) + 1}"

    wb.save(dosya_yolu)
    return dosya_yolu


async def kanallardan_csv_aktar(
    client,
    kanallar: list[int],
    kanal_adi_fn,
    baslangic: datetime | None = None,
    bitis: datetime | None = None,
    bicim: str = "csv",
) -> tuple[str, dict[str, int]]:
    """
    Verilen kanallardaki PDF/EPUB mesajlarını tarih aralığına göre tarar,
    geçici bir CSV veya Excel (.xlsx) dosyası oluşturur ve (dosya_yolu, ozet) döndürür.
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
    uzanti = "xlsx" if bicim == "xlsx" else "csv"
    dosya_yolu = os.path.join(tempfile.gettempdir(), f"metabot_arsiv_{zaman_damgasi}.{uzanti}")
    if uzanti == "xlsx":
        excel_dosyasi_olustur(satirlar, dosya_yolu)
    else:
        csv_dosyasi_olustur(satirlar, dosya_yolu)
    return dosya_yolu, ozet
