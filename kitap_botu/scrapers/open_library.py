"""scrapers/open_library.py — Open Library API (ISBN ile ücretsiz sorgulama)."""

import re

import requests

from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.metin.temizleme import metin_duzelt
from kitap_botu.metin.turkce import turkce_baslik
from kitap_botu.metin.tur_cevirisi import tur_cevir_ve_filtrele
from kitap_botu.veri.model import veri_kalibi

logger = get_logger(__name__)
KAYNAK = "OpenLibrary"
BASE   = "https://openlibrary.org"


def ara_isbn(isbn: str) -> dict | None:
    """
    Open Library JSON API üzerinden ISBN ile kitap bilgisi çeker.
    Rate-limit gerektirmez, tamamen açık ve ücretsizdir.
    """
    clean = re.sub(r"\D", "", isbn)
    if len(clean) not in (10, 13):
        return None
    try:
        url  = f"{BASE}/api/books?bibkeys=ISBN:{clean}&format=json&jscmd=data"
        resp = http.get(url, timeout=10)
        resp.raise_for_status()
        js   = resp.json()
        book = js.get(f"ISBN:{clean}")
        if not book:
            return None

        data = veri_kalibi()
        data["link"]  = book.get("url")
        data["baslik"] = metin_duzelt(book.get("title", ""))
        data["isbn"]   = clean

        authors = book.get("authors", [])
        if authors:
            data["yazar"] = ", ".join(
                a.get("name", "") for a in authors if a.get("name")
            )
        publishers = book.get("publishers", [])
        if publishers:
            data["yayinevi"] = turkce_baslik(publishers[0].get("name", ""))

        data["tarih"] = metin_duzelt(book.get("publish_date", ""))
        pages = book.get("number_of_pages")
        if pages:
            data["sayfa"] = str(pages)

        subjects = [s.get("name", "") for s in book.get("subjects", []) if s.get("name")]
        if subjects:
            data["turu"] = tur_cevir_ve_filtrele(subjects[:8])

        http.kaynak_basarili(KAYNAK)
        return data if data["baslik"] else None

    except (requests.Timeout, requests.ConnectionError) as exc:
        http.kaynak_hatali(KAYNAK)
        logger.warning("%s bağlantı hatası: %s", KAYNAK, exc)
    except Exception:
        logger.warning("%s genel hatası: isbn=%s", KAYNAK, isbn, exc_info=True)
    return None
