"""
scrapers/bkm.py — BKMKitap.com arama ve ayrıştırma.

Hem doğrudan URL hem de metin araması desteklenir:
  - Metin araması: /arama?q=... sayfasındaki ItemList JSON-LD'den en uygun
    kitap bağlantısı seçilir ve detay sayfası ayrıştırılır.
  - Detay sayfası: JSON-LD (@graph dahil) önce denenir, ardından meta
    etiketleri, <h1>, tanım listesi ve .book-info-box yedek olarak okunur.
"""

import json
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.metin.benzerlik import benzerlik_orani
from kitap_botu.metin.temizleme import metin_duzelt, aciklama_duzelt, isbn_bul
from kitap_botu.metin.turkce import turkce_baslik, baslik_teknik_temizle
from kitap_botu.veri.model import veri_kalibi
from kitap_botu.veri.parser import (
    extract_json_ld, extract_meta_tags, extract_h1_baslik, extract_tanim_listesi,
)

logger = get_logger(__name__)
KAYNAK = "BKM Kitap"
BASE   = "https://www.bkmkitap.com"


def _detay_getir(direct_url: str) -> dict | None:
    resp = http.get(direct_url)
    soup = BeautifulSoup(resp.content, "html.parser")
    data = veri_kalibi()
    data["link"] = direct_url

    # 1. JSON-LD — en güvenilir kaynak (başlık, yazar, açıklama,
    #    ISBN, sayfa, yayınevi genelde tam ve doğru gelir)
    extract_json_ld(soup, data)

    # 2. Meta etiketleri (JSON-LD'de eksik kalanlar için)
    extract_meta_tags(soup, data)

    # 3. og:title kirliyse <h1>'e düş (örn. "Transatlantik - Bkmkitap")
    extract_h1_baslik(soup, data)

    # 4. Sayfadaki künye kutularını tara (Tür, Sayfa Sayısı,
    #    Basım Yılı gibi JSON-LD'de olmayan alanlar için)
    extract_tanim_listesi(soup, data)

    if data["baslik"]:
        data["baslik"] = baslik_teknik_temizle(data["baslik"])

    if not data["yayinevi"]:
        tag = soup.select_one("#brand-title")
        if tag:
            data["yayinevi"] = turkce_baslik(metin_duzelt(tag.text))

    # Künye kutuları (site yapısı değişse de sağlam bir yedek katman)
    for box in soup.select(".book-info-box"):
        title_tag = box.select_one(".book-info-title")
        val_tag   = box.select_one(".book-info-desc")
        if title_tag and val_tag:
            key = title_tag.text.strip()
            val = metin_duzelt(val_tag.text)
            if "Sayfa Sayısı" in key and not data["sayfa"]:  data["sayfa"] = val
            elif "Basım Yılı" in key and not data["tarih"]:  data["tarih"] = val
            elif "ISBN" in key and not data["isbn"]:         data["isbn"]  = val.replace("-", "")
            elif "Türü" in key and not data["turu"]:         data["turu"]  = val

    if not data["isbn"]:
        data["isbn"] = isbn_bul(str(soup))

    if not data["baslik"]:
        return None

    return data


def _arama_linki_bul(soup, arama_terimi: str) -> str | None:
    """Arama sayfasındaki ItemList JSON-LD'den en iyi kitap bağlantısını seçer."""
    adaylar: list[tuple[float, str]] = []
    for sc in soup.find_all("script", type="application/ld+json"):
        raw = sc.string or ""
        if not raw:
            continue
        try:
            js = json.loads(raw, strict=False)
        except Exception:
            continue
        nodes = js.get("@graph", [js]) if isinstance(js, dict) else (js if isinstance(js, list) else [])
        for node in nodes:
            if not isinstance(node, dict) or node.get("@type") != "ItemList":
                continue
            for elem in node.get("itemListElement") or []:
                if not isinstance(elem, dict):
                    continue
                item = elem.get("item") if isinstance(elem.get("item"), dict) else elem
                url = item.get("url") or elem.get("url")
                if not url:
                    continue
                if not url.startswith("http"):
                    url = BASE + ("/" + url.lstrip("/"))
                baslik = item.get("name") or ""
                yazar_obj = item.get("author")
                if isinstance(yazar_obj, dict):
                    yazar = yazar_obj.get("name") or ""
                elif isinstance(yazar_obj, str):
                    yazar = yazar_obj
                else:
                    yazar = ""
                skor = benzerlik_orani(arama_terimi.lower(), baslik.lower())
                if yazar:
                    skor = max(skor, benzerlik_orani(arama_terimi.lower(), f"{baslik} {yazar}".lower()))
                adaylar.append((skor, url))
    if not adaylar:
        return None
    adaylar.sort(key=lambda x: x[0], reverse=True)
    return adaylar[0][1]


def ara(arama_terimi: str, direct_url: str = None) -> dict | None:
    try:
        if direct_url:
            data = _detay_getir(direct_url)
            if data:
                http.kaynak_basarili(KAYNAK)
            return data

        if not arama_terimi or len(arama_terimi.strip()) < 3:
            return None

        logger.info("BKM Kitap aranıyor: %s", arama_terimi[:60])
        search_url = f"{BASE}/arama?q={quote_plus(arama_terimi)}"
        resp = http.get(search_url)
        soup = BeautifulSoup(resp.content, "html.parser")

        link = _arama_linki_bul(soup, arama_terimi)
        if not link:
            return None

        data = _detay_getir(link)
        if data:
            http.kaynak_basarili(KAYNAK)
        return data

    except (requests.Timeout, requests.ConnectionError) as exc:
        http.kaynak_hatali(KAYNAK)
        logger.warning("%s bağlantı hatası: %s", KAYNAK, exc)
    except Exception:
        logger.exception("%s genel hatası", KAYNAK)
    return None
