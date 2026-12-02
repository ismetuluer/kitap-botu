"""scrapers/storytel.py — Storytel.com (yalnızca direct_url ile çalışır)."""

import re

import requests
from bs4 import BeautifulSoup

from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.metin.temizleme import metin_duzelt
from kitap_botu.metin.turkce import turkce_baslik
from kitap_botu.veri.model import veri_kalibi
from kitap_botu.veri.parser import extract_json_ld, extract_meta_tags, parse_storytel_json

logger = get_logger(__name__)
KAYNAK = "Storytel"


def ara(arama_terimi: str, direct_url: str = None) -> dict | None:
    if not direct_url:
        return None
    try:
        resp = http.get(direct_url)
        soup = BeautifulSoup(resp.content, "html.parser")
        data = veri_kalibi()
        data["link"] = direct_url

        parsed = parse_storytel_json(soup, data)
        if not parsed or not data["aciklama"]:
            extract_json_ld(soup, data)
            extract_meta_tags(soup, data)
            if data["baslik"]:
                clean = re.split(r"\s-\s(?:E-Kitap|Sesli Kitap)", data["baslik"], maxsplit=1)[0]
                data["baslik"] = metin_duzelt(clean)
            text_content = soup.get_text(separator="\n")
            if not data["yazar"]:
                m = re.search(r"Yazan\s+(.+)", text_content)
                if m:
                    data["yazar"] = metin_duzelt(m.group(1).strip())
            if not data["yayinevi"]:
                m = re.search(r"Yayınevi\s+(.+)", text_content)
                if m:
                    data["yayinevi"] = turkce_baslik(m.group(1).strip())
            if not data["isbn"]:
                m = re.search(r"\(E-Kitap\):\s*(\d{13})", text_content)
                if m:
                    data["isbn"] = m.group(1)
            if not data["tarih"]:
                m = re.search(r"E-Kitap:\s*(\d{1,2}\s+\w+\s+\d{4})", text_content)
                if m:
                    data["tarih"] = metin_duzelt(m.group(1))

        http.kaynak_basarili(KAYNAK)
        return data

    except (requests.Timeout, requests.ConnectionError) as exc:
        http.kaynak_hatali(KAYNAK)
        logger.warning("%s bağlantı hatası: %s", KAYNAK, exc)
    except Exception:
        logger.exception("%s genel hatası", KAYNAK)
    return None
