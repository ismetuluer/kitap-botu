"""
scrapers/kitapyurdu.py
----------------------
Kitapyurdu.com arama ve ayrıştırma.

Referans alınan orijinal implementasyona göre yeniden yazıldı:
  - Çoklu CSS selektör desteği (site değişikliklerine dayanıklı)
  - Benzerlik skoruna göre en iyi sonuç seçimi
  - Google + DuckDuckGo fallback araması
  - ISBN ile doğrudan arama
  - Kitap ID'si ile doğrudan erişim
"""

import re
import time
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.metin.benzerlik import benzerlik_orani
from kitap_botu.metin.temizleme import metin_duzelt, isbn_bul
from kitap_botu.metin.turkce import turkce_baslik, baslik_teknik_temizle
from kitap_botu.veri.model import veri_kalibi
from kitap_botu.veri.parser import extract_json_ld, extract_meta_tags

logger = get_logger(__name__)
KAYNAK = "Kitapyurdu"
BASE   = "https://www.kitapyurdu.com"

# Arama sonucu ürün selektörleri (öncelik sırasıyla)
_URUN_SELEKTORLERI = [
    ".ky-product",          # 2026 tasarımı
    ".product-cr",
    ".product-item",
    'div[data-product-id]',
    ".product-grid > div",
    ".product-card",
    ".item.product",
    ".products .item",
    ".product-list .product",
]

# Başlık selektörleri (ürün kartı içinde)
_BASLIK_SELEKTORLERI = [
    ".ky-product-title",    # 2026 tasarımı
    ".name span",
    ".name a",
    ".product-name",
    ".title",
    "h3",
    "h2",
]


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return content.decode("iso-8859-9", errors="replace")


def _normalize_url(url: str) -> str:
    # Yeni tasarımda arama sonucu linkleri ?filter_name=...&s_token=...
    # gibi oturuma özel parametreler taşıyor; kartta temiz link görünsün.
    if "/kitap/" in url:
        url = url.split("?", 1)[0]
    if url.startswith("http"):
        return url
    if url.startswith("/"):
        return BASE + url
    return BASE + "/" + url


def _ilk_urun_bul(soup) -> object | None:
    """Arama sayfasında ilk ürün elementini döndürür."""
    for sel in _URUN_SELEKTORLERI:
        try:
            sonuclar = soup.select(sel)
            if sonuclar:
                logger.debug("Selektör '%s' ile %d sonuç bulundu", sel, len(sonuclar))
                return sonuclar[0]
        except Exception:
            continue
    return None


def _tum_urunleri_bul(soup) -> list:
    """Arama sayfasındaki tüm ürün elementlerini döndürür."""
    for sel in _URUN_SELEKTORLERI:
        try:
            sonuclar = soup.select(sel)
            if sonuclar:
                logger.debug("Selektör '%s' ile %d sonuç bulundu", sel, len(sonuclar))
                return sonuclar
        except Exception:
            continue
    return []


def _detay_parse(soup, link: str) -> dict | None:
    """Kitapyurdu detay sayfasını ayrıştırır."""
    data = veri_kalibi()
    data["link"] = link

    try:
        extract_json_ld(soup, data)
        extract_meta_tags(soup, data)

        # Başlık — yeni tasarımda (2026) h1.ky-pd-title; meta etiketindeki
        # başlık "Rus Tarihi & Kısa Bir Giriş" gibi bozuk ayraç içerebildiği
        # için sayfa başlığı her zaman önceliklidir.
        h1 = soup.select_one("h1.ky-pd-title") or soup.select_one("h1.pr_header__heading")
        if h1 and metin_duzelt(h1.text):
            data["baslik"] = metin_duzelt(h1.text)
        if data["baslik"]:
            data["baslik"] = baslik_teknik_temizle(data["baslik"])

        # Yazar / Çevirmen — birden fazla kişi desteği
        # DÜZELTİLDİ: .pr_producers__manufacturer bloğunda "Çevir" rolü
        # görüldüğünde daha önce sadece atlanıyordu (continue), isim hiçbir
        # yere kaydedilmiyordu. Artık cevirmen_isimleri listesine ekleniyor.
        yazar_isimleri: list[str]    = []
        cevirmen_isimleri: list[str] = []
        for span in soup.select(".pr_producers__manufacturer"):
            label = span.select_one(".pr_producers__label")
            role  = label.text.strip() if label else "Yazar"
            hedef = cevirmen_isimleri if "Çevir" in role else yazar_isimleri
            for lnk in span.select(".pr_producers__link"):
                isim = metin_duzelt(lnk.text)
                if isim and isim not in hedef:
                    hedef.append(isim)

        # --- Yeni tasarım (2026): ky-pd-* sınıfları ---
        # Başlığın altındaki satırda yazar(lar) ve yayınevi aynı sınıfla
        # (ky-pd-heading__author) listeleniyor; ayrım href'e göre yapılır.
        yayinevi_yeni = None
        for a in soup.select(".ky-pd-heading__authors a[href]"):
            isim = metin_duzelt(a.get_text())
            if not isim:
                continue
            if "/yayinevi/" in a["href"]:
                yayinevi_yeni = yayinevi_yeni or isim
            elif "/yazar/" in a["href"] and isim not in yazar_isimleri:
                yazar_isimleri.append(isim)

        # Özellikler: <div.ky-pd-attributes__item> içinde label/value çiftleri
        ozellikler: list[tuple[str, object]] = []
        for item in soup.select(".ky-pd-attributes__item"):
            lbl = item.select_one(".ky-pd-attributes__label")
            val = item.select_one(".ky-pd-attributes__value")
            if lbl and val:
                ozellikler.append((lbl.get_text().strip().rstrip(":").strip(), val))
        # Eski tasarım: .attributes tablosu
        for row in soup.select(".attributes tr"):
            cols = row.select("td")
            if len(cols) == 2:
                ozellikler.append((cols[0].get_text().strip().rstrip(":").strip(), cols[1]))

        # Editör/derleyici gibi roller yalnızca asıl yazar yoksa yazar sayılır
        # (yeni tasarımda editör ayrı bir özellik satırı olarak geliyor).
        yardimci_yazarlar: list[str] = []
        for key, val_el in ozellikler:
            if "Çevirmen" in key:
                hedef = cevirmen_isimleri
            elif any(x in key for x in ["Derleyici", "Editör", "Hazırlayan"]):
                hedef = yardimci_yazarlar
            elif key == "Yazar":
                hedef = yazar_isimleri
            else:
                continue
            linkler = val_el.find_all("a")
            isimler = [metin_duzelt(a.get_text()) for a in linkler] if linkler \
                else [metin_duzelt(val_el.get_text())]
            for isim in isimler:
                if isim and isim not in hedef:
                    hedef.append(isim)
        if not yazar_isimleri:
            yazar_isimleri = yardimci_yazarlar

        if yazar_isimleri:
            data["yazar"] = ", ".join(yazar_isimleri)
        if cevirmen_isimleri:
            data["cevirmen"] = ", ".join(cevirmen_isimleri)

        # Açıklama — sayfadaki tam metin, meta etiketindeki kesik
        # açıklamanın ("Başlık - Yayınevi - Yazar - ...") yerine geçer.
        desc_raw = soup.select_one(".ky-pd-about__description") or soup.select_one(".info__text")
        if desc_raw:
            aciklama = metin_duzelt(desc_raw.get_text(separator=" "))
            if aciklama:
                data["aciklama"] = aciklama

        # Yayınevi
        pub_tag = soup.select_one(".pr_producers__publisher .pr_producers__link")
        if pub_tag:
            data["yayinevi"] = turkce_baslik(metin_duzelt(pub_tag.text))
        elif yayinevi_yeni:
            data["yayinevi"] = turkce_baslik(yayinevi_yeni)

        for key, val_el in ozellikler:
            val = metin_duzelt(val_el.get_text(separator=" "))
            if not val:
                continue
            if "Sayfa Sayısı" in key:    data["sayfa"]       = val
            elif "Yayın Tarihi" in key:  data["tarih"]       = val
            elif "ISBN" in key:          data["isbn"]        = val.replace("-", "")
            elif "Orijinal Adı" in key:  data["orijinal_ad"] = val

        if not data["isbn"]:
            data["isbn"] = isbn_bul(str(soup))

        return data
    except Exception:
        logger.exception("Kitapyurdu detay parse hatası: %s", link)
        return None


def _url_getir(url: str) -> dict | None:
    """Verilen URL'den direkt kitap bilgisi çeker."""
    try:
        resp = http.get(url, timeout=15)
        soup = BeautifulSoup(_decode(resp.content), "html.parser")
        return _detay_parse(soup, url)
    except (requests.Timeout, requests.ConnectionError) as exc:
        logger.warning("Kitapyurdu URL getir bağlantı hatası: %s", exc)
        return None
    except Exception:
        logger.exception("Kitapyurdu URL getir hatası: %s", url)
        return None


def ara_isbn(isbn: str) -> dict | None:
    """ISBN numarası ile Kitapyurdu'da arama yapar."""
    try:
        clean = isbn.replace("-", "").strip()
        if len(clean) < 10:
            return None
        # NOT (2026): Eski "product/search&filter_isbn=" adresi artık 404
        # veriyor; yeni arama da ISBN'i tanımıyor (sitenin kendi arama
        # kutusu dahil 0 sonuç). Yine de yeni adres deneniyor — site ISBN
        # desteğini geri getirirse bu fonksiyon kendiliğinden çalışır.
        url  = f"{BASE}/index.php?route=product/list&filter_name={clean}"
        resp = http.get(url, timeout=12)
        soup = BeautifulSoup(_decode(resp.content), "html.parser")
        urun = _ilk_urun_bul(soup)
        if not urun:
            return None
        link_elem = urun.select_one("a")
        if not link_elem or "href" not in link_elem.attrs:
            return None
        return _url_getir(_normalize_url(link_elem["href"]))
    except Exception:
        logger.exception("Kitapyurdu ISBN arama hatası: %s", isbn)
        return None


def _google_fallback(query: str) -> dict | None:
    """Google üzerinden site:kitapyurdu.com araması yapar."""
    try:
        time.sleep(1)
        g_url = f"https://www.google.com/search?q={quote_plus('site:kitapyurdu.com ' + query)}"
        resp  = http.get(g_url, timeout=15)
        soup  = BeautifulSoup(resp.content, "html.parser")
        for a in soup.select('div.g a[href*="kitapyurdu.com"]'):
            link = a.get("href", "")
            if "/url?q=" in link:
                link = link.split("/url?q=")[1].split("&")[0]
            if "kitapyurdu.com" not in link or "/kitap/" not in link:
                continue
            sonuc = _url_getir(link)
            if sonuc and sonuc.get("baslik"):
                skor = benzerlik_orani(query.lower(), sonuc["baslik"].lower())
                if skor >= 0.5:
                    logger.debug("Google fallback buldu (skor %.2f): %s", skor, link)
                    return sonuc
    except Exception:
        logger.debug("Google fallback hatası", exc_info=True)
    return None


def _duckduckgo_fallback(query: str) -> dict | None:
    """DuckDuckGo üzerinden site:kitapyurdu.com araması yapar."""
    try:
        time.sleep(2)
        ddg_url = f"https://duckduckgo.com/html/?q={quote_plus('site:kitapyurdu.com ' + query)}"
        resp    = http.get(ddg_url, timeout=15)
        soup    = BeautifulSoup(resp.content, "html.parser")
        for result in soup.select(".result"):
            link_elem = result.select_one("a.result__url")
            if not link_elem:
                continue
            link = link_elem.get("href", "")
            if link.startswith("//"):
                link = "https:" + link
            if "kitapyurdu.com" not in link or "/kitap/" not in link:
                continue
            sonuc = _url_getir(link)
            if sonuc and sonuc.get("baslik"):
                skor = benzerlik_orani(query.lower(), sonuc["baslik"].lower())
                if skor >= 0.5:
                    logger.debug("DDG fallback buldu (skor %.2f): %s", skor, link)
                    return sonuc
    except Exception:
        logger.debug("DuckDuckGo fallback hatası", exc_info=True)
    return None


def _fallback_ara(query: str) -> dict | None:
    """Google → DuckDuckGo sırasıyla fallback arama."""
    query_clean = query.replace("_okunmadı", "").replace("_", " ").strip()
    logger.info("Kitapyurdu fallback araması: %s", query_clean)
    sonuc = _google_fallback(query_clean)
    if sonuc:
        return sonuc
    sonuc = _duckduckgo_fallback(query_clean)
    return sonuc


def ara(arama_terimi: str, direct_url: str = None) -> dict | None:
    """
    Ana arama fonksiyonu.
    - direct_url verilirse doğrudan o URL'den çeker.
    - Aksi hâlde Kitapyurdu araması yapar; bulamazsa fallback devreye girer.
    """
    try:
        # Doğrudan URL
        if direct_url:
            logger.info("Kitapyurdu direkt URL: %s", direct_url[:60])
            sonuc = _url_getir(direct_url)
            if sonuc:
                http.kaynak_basarili(KAYNAK)
            return sonuc

        if not arama_terimi or len(arama_terimi.strip()) < 3:
            return None

        logger.info("Kitapyurdu aranıyor: %s", arama_terimi[:60])

        # Önce ISBN ile dene
        sadece_rakam = re.sub(r"\D", "", arama_terimi)
        if len(sadece_rakam) in (10, 13):
            sonuc = ara_isbn(sadece_rakam)
            if sonuc:
                http.kaynak_basarili(KAYNAK)
                return sonuc

        # Normal arama
        url  = f"{BASE}/index.php?route=product/search&filter_name={quote_plus(arama_terimi)}"
        resp = http.get(url, timeout=12)
        try:
            soup = BeautifulSoup(_decode(resp.content), "lxml")
        except Exception:
            soup = BeautifulSoup(_decode(resp.content), "html.parser")

        kitaplar = _tum_urunleri_bul(soup)

        if not kitaplar:
            logger.info("Kitapyurdu normal arama boş, fallback deneniyor")
            sonuc = _fallback_ara(arama_terimi)
            if sonuc:
                http.kaynak_basarili(KAYNAK)
            return sonuc

        logger.info("Kitapyurdu: %d sonuç bulundu", len(kitaplar))

        # Benzerlik skoruna göre en iyi bağlantıyı seç
        en_iyi_link: str | None = None
        en_yuksek_skor: float   = -1.0

        for kitap in kitaplar[:10]:
            try:
                link_elem = kitap.select_one("a")
                if not link_elem or "href" not in link_elem.attrs:
                    continue
                link = _normalize_url(link_elem["href"])

                # Başlık bul
                baslik_elem = None
                for sel in _BASLIK_SELEKTORLERI:
                    baslik_elem = kitap.select_one(sel)
                    if baslik_elem:
                        break
                if not baslik_elem:
                    baslik_elem = link_elem
                kitap_baslik = metin_duzelt(baslik_elem.text) if baslik_elem else ""

                if not kitap_baslik or len(kitap_baslik) < 3:
                    continue

                # DVD/CD/kırtasiye gibi kitap dışı ürünler (/cd/, /urun/ …)
                # atlanır; yalnızca /kitap/ linkleri aday olur.
                if "/kitap/" not in link:
                    continue

                # Arama terimi çoğu zaman "yazar + başlık" içerdiği için
                # yazar adı da hesaba katılır; aksi hâlde "Suç ve Ceza
                # Dostoyevski" araması, adı en kısa olan ürünü seçiyordu.
                yazar_elem = kitap.select_one(".ky-product-author")
                kitap_yazar = metin_duzelt(yazar_elem.get_text(" ")) if yazar_elem else ""
                skor = benzerlik_orani(arama_terimi.lower(), kitap_baslik.lower())
                if kitap_yazar:
                    skor = max(skor, benzerlik_orani(
                        arama_terimi.lower(), f"{kitap_baslik} {kitap_yazar}".lower()))
                logger.debug("  '%s' → %.2f", kitap_baslik[:50], skor)

                if skor > en_yuksek_skor:
                    en_yuksek_skor = skor
                    en_iyi_link    = link
            except Exception:
                continue

        # Skor çok düşükse ilk sonucu al
        if not en_iyi_link:
            logger.info("Benzerlik skoru düşük, ilk sonuç seçiliyor")
            first = kitaplar[0].select_one("a")
            if first and "href" in first.attrs:
                en_iyi_link = _normalize_url(first["href"])

        if not en_iyi_link:
            logger.info("Kitap seçilemedi, fallback deneniyor")
            sonuc = _fallback_ara(arama_terimi)
            if sonuc:
                http.kaynak_basarili(KAYNAK)
            return sonuc

        logger.info("Kitapyurdu en iyi sonuç (skor %.2f): %s", en_yuksek_skor, en_iyi_link[:60])
        sonuc = _url_getir(en_iyi_link)
        if sonuc:
            http.kaynak_basarili(KAYNAK)
        return sonuc

    except (requests.Timeout, requests.ConnectionError) as exc:
        http.kaynak_hatali(KAYNAK)
        logger.warning("Kitapyurdu bağlantı hatası: %s — fallback deneniyor", exc)
        return _fallback_ara(arama_terimi)
    except Exception:
        logger.exception("Kitapyurdu genel hatası: %s", arama_terimi)
        return None
