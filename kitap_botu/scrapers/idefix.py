"""scrapers/idefix.py — İdefix.com arama ve ayrıştırma."""

from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.metin.turkce import baslik_teknik_temizle
from kitap_botu.veri.model import veri_kalibi
from kitap_botu.veri.parser import extract_json_ld, extract_meta_tags, parse_idefix_json

logger = get_logger(__name__)
KAYNAK = "İdefix"
BASE   = "https://www.idefix.com"

_SELECTORS = [
    ".product-item-link",
    'div[data-test-id="product-card"] a',
    ".cart-product-box a",
    'a[href*="-p-"]',
]


def ara(arama_terimi: str, direct_url: str = None) -> dict | None:
    try:
        if direct_url:
            resp = http.get(direct_url)
            soup = BeautifulSoup(resp.content, "html.parser")
            data = veri_kalibi()
            data["link"] = direct_url
            result = parse_idefix_json(soup, data)
            if result is False:
                return None
            if data["baslik"]:
                data["baslik"] = baslik_teknik_temizle(data["baslik"])
            extract_json_ld(soup, data)
            extract_meta_tags(soup, data)
            http.kaynak_basarili(KAYNAK)
            return data

        url  = f"{BASE}/arama?q={quote_plus(arama_terimi)}"
        resp = http.get(url)
        soup = BeautifulSoup(resp.content, "html.parser")

        ilk = None
        for sel in _SELECTORS:
            ilk = soup.select_one(sel)
            if ilk:
                break
        if not ilk:
            return None

        link = ilk["href"]
        if not link.startswith("http"):
            link = BASE + link
        detay_resp = http.get(link)
        detay_soup = BeautifulSoup(detay_resp.content, "html.parser")

        data = veri_kalibi()
        data["link"] = link
        result = parse_idefix_json(detay_soup, data)
        if result is False:
            return None
        if data["baslik"]:
            data["baslik"] = baslik_teknik_temizle(data["baslik"])
        extract_json_ld(detay_soup, data)
        extract_meta_tags(detay_soup, data)
        http.kaynak_basarili(KAYNAK)
        return data

    except (requests.Timeout, requests.ConnectionError) as exc:
        http.kaynak_hatali(KAYNAK)
        logger.warning("%s bağlantı hatası: %s", KAYNAK, exc)
    except Exception:
        logger.exception("%s genel hatası: %s", KAYNAK, arama_terimi)
    return None
