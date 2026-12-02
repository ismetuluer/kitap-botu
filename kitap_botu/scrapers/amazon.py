"""scrapers/amazon.py — Amazon.com.tr arama ve ayrıştırma.

Düzeltmeler:
  - Cloudscraper ile bot koruması aşılıyor
  - Daha güvenilir CSS selektörler (multiple fallback)
  - Direct URL desteği iyileştirildi
  - JSON-LD önce deneniyor (daha güvenilir)
"""

import re
import time
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.metin.temizleme import metin_duzelt, aciklama_duzelt, isbn_bul
from kitap_botu.metin.turkce import turkce_baslik, baslik_teknik_temizle
from kitap_botu.veri.model import veri_kalibi
from kitap_botu.veri.parser import extract_json_ld

logger = get_logger(__name__)
KAYNAK = "Amazon TR"
BASE   = "https://www.amazon.com.tr"

# Amazon bot koruması için başlıklar
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def _amazon_get(url: str):
    """Amazon için özel HTTP isteği — cloudscraper önce, requests sonra."""
    try:
        import cloudscraper
        scraper = cloudscraper.create_scraper()
        resp = scraper.get(url, headers=_HEADERS, timeout=20)
        if resp.status_code == 200 and len(resp.content) > 1000:
            return resp
    except Exception:
        pass
    # Fallback: normal http_client
    return http.get(url, headers=_HEADERS, timeout=20)


def _detay_parse(soup, link: str) -> dict | None:
    data = veri_kalibi()
    data["link"] = link

    # JSON-LD önce dene (daha güvenilir)
    extract_json_ld(soup, data)

    # Başlık — birden fazla selektör
    if not data["baslik"]:
        for sel in ["#productTitle", "span.a-size-large.product-title-word-break",
                    "h1#title span", ".book-title"]:
            bt = soup.select_one(sel)
            if bt:
                data["baslik"] = baslik_teknik_temizle(metin_duzelt(bt.text))
                break
    if not data["baslik"]:
        return None

    # Yazar
    if not data["yazar"]:
        authors: list[str] = []
        byline = soup.select_one("#bylineInfo") or soup.select_one(".author")
        if byline:
            for span in byline.select(".author"):
                lnk  = span.select_one("a")
                role = span.select_one(".contribution")
                if lnk:
                    name = metin_duzelt(lnk.text)
                    if role and "Çevirmen" in role.text:
                        cevirmen = data.get("cevirmen", "")
                        data["cevirmen"] = (cevirmen + ", " + name) if cevirmen else name
                    else:
                        authors.append(name)
        if not authors:
            # Fallback selektörler
            for sel in [".contributorNameID", "a.a-link-normal[href*='/s?k=']"]:
                tag = soup.select_one(sel)
                if tag:
                    authors.append(metin_duzelt(tag.text))
                    break
        if authors:
            data["yazar"] = ", ".join(authors)

    # Açıklama
    if not data["aciklama"]:
        for sel in [
            "#bookDescription_feature_div .a-expander-content",
            "#productDescription p",
            "#editorialReviews_feature_div .a-expander-content",
        ]:
            at = soup.select_one(sel)
            if at and len(at.text.strip()) > 20:
                data["aciklama"] = aciklama_duzelt(at.text)
                break

    # Özellikler tablosu
    for item in soup.select("#detailBullets_feature_div li, #productDetailsTable .content li"):
        text = item.text.strip().replace("\u200e", "").replace("\u200f", "")
        if not data["yayinevi"] and ("Yayınevi" in text or "Yayıncı" in text or "Publisher" in text):
            parts = text.split(":")
            if len(parts) > 1:
                data["yayinevi"] = turkce_baslik(
                    metin_duzelt(re.split(r"[;(]", parts[1].strip())[0].strip())
                )
        elif not data["sayfa"] and any(x in text for x in ["Sayfa sayısı", "Baskı Uzunluğu", "Print length"]):
            parts = text.split(":")
            if len(parts) > 1:
                data["sayfa"] = parts[1].lower().replace("sayfa", "").replace("pages", "").strip()
        elif not data["isbn"] and "ISBN-13" in text:
            parts = text.split(":")
            if len(parts) > 1:
                data["isbn"] = parts[1].replace("-", "").strip()

    # Tablo alternatifi
    if not data["isbn"]:
        for row in soup.select(".a-keyvalue tr, #productDetails_techSpec_section_1 tr"):
            th = row.select_one("th")
            td = row.select_one("td")
            if th and td:
                key = th.text.strip()
                val = td.text.strip()
                if "ISBN-13" in key:
                    data["isbn"] = val.replace("-", "").replace(" ", "")
                elif not data["yayinevi"] and ("Yayın" in key or "Publisher" in key):
                    data["yayinevi"] = turkce_baslik(
                        metin_duzelt(re.split(r"[;(]", val)[0].strip())
                    )

    if not data["isbn"]:
        data["isbn"] = isbn_bul(str(soup))

    return data if data["baslik"] else None


def ara(arama_terimi: str, direct_url: str = None) -> dict | None:
    try:
        if direct_url:
            logger.info("Amazon direkt URL: %s", direct_url[:60])
            time.sleep(1)  # Amazon rate limit
            resp = _amazon_get(direct_url)
            if not resp or resp.status_code != 200:
                logger.warning("Amazon direkt URL %d döndü", getattr(resp, 'status_code', 0))
                return None
            soup = BeautifulSoup(resp.content.decode("utf-8", errors="replace"), "html.parser")
            # CAPTCHA / bot ara ekranı kontrolü
            if any(k in soup.text for k in (
                "Robot Check", "Enter the characters",
                "Alışverişe devam etmek için", "Alışverişe Devam Et",
            )):
                logger.warning("Amazon TR bot/CAPTCHA engeli (direct URL)")
                return None
            sonuc = _detay_parse(soup, direct_url)
            if sonuc:
                http.kaynak_basarili(KAYNAK)
            return sonuc

        if not arama_terimi or len(arama_terimi.strip()) < 3:
            return None

        logger.info("Amazon TR aranıyor: %s", arama_terimi[:50])
        time.sleep(1)

        # DÜZELTİLDİ: Önceki "&rh=n%3A10898" kategori filtresi (muhtemelen
        # eskimiş/yanlış bir Amazon kategori ID'si) sonuçları boşaltıyordu.
        # Kullanıcı tarafından doğrulanan basit format kullanılıyor:
        url  = f"{BASE}/s?k={quote_plus(arama_terimi)}"
        resp = _amazon_get(url)
        if not resp or resp.status_code != 200:
            http.kaynak_hatali(KAYNAK)
            return None
        soup = BeautifulSoup(resp.content.decode("utf-8", errors="replace"), "html.parser")

        if any(k in soup.text for k in (
            "Robot Check", "Enter the characters",
            "Alışverişe devam etmek için", "Alışverişe Devam Et",
        )):
            logger.warning("Amazon TR bot/CAPTCHA engeli (arama)")
            http.kaynak_hatali(KAYNAK)
            return None

        # İlk sonucu bul
        sonuc_tag = None
        for sel in [
            'div[data-cy="title-recipe"] a',
            'div[data-component-type="s-search-result"] h2 a',
            '.s-result-item h2 a',
            '.a-size-mini a.a-link-normal',
        ]:
            sonuc_tag = soup.select_one(sel)
            if sonuc_tag and sonuc_tag.get("href"):
                break
        if not sonuc_tag:
            return None

        href = sonuc_tag["href"]
        link = BASE + href if href.startswith("/") else href
        # dp/ASIN formatı doğrula
        if "/dp/" not in link and "/gp/product/" not in link:
            return None

        time.sleep(1)
        detay_resp = _amazon_get(link)
        if not detay_resp or detay_resp.status_code != 200:
            return None
        detay_soup = BeautifulSoup(detay_resp.content.decode("utf-8", errors="replace"), "html.parser")
        sonuc = _detay_parse(detay_soup, link)
        if sonuc:
            http.kaynak_basarili(KAYNAK)
        return sonuc

    except (requests.Timeout, requests.ConnectionError) as exc:
        http.kaynak_hatali(KAYNAK)
        logger.warning("%s bağlantı hatası: %s", KAYNAK, exc)
    except Exception:
        logger.exception("%s genel hatası: %s", KAYNAK, arama_terimi)
    return None
