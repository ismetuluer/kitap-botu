"""
scrapers/google_arama.py — Genel (site kısıtlaması olmayan) Google araması.

Kayıtlı hiçbir kaynakta (sabit, dinamik) bulunamayan kitaplar için SON
ÇARE: dosya adından/serbest metinden düz bir Google araması yapar,
dönen sonuçlardan zaten özel bir scraper'ı olmayan/sosyal medya
olmayan ilk makul linki, scrapers/dinamik.py'deki çok katmanlı jenerik
ayrıştırıcıyla (ara_evrensel — JSON-LD → meta → h1 → tanım listesi →
sezgisel yazar tespiti) işler.

Kartta "Kaynak: Google Arama" DEĞİL, bulunan sitenin gerçek adı görünür
— bu, telegram/islemci.py:_kaynak_label() zaten döndürülen "link"
alanının domain'ine bakıp gerçek adı türettiği için otomatik olur,
tıpkı evrensel kaynakla aynı mekanizma.

NOT: Yalnızca dosya adından/serbest metinden ARAMA için kullanılır.
Doğrudan bir link paylaşıldığında zaten arama.py'deki 1c adımı
(scrapers/dinamik.py:ara_evrensel) devreye girer; bu modüle gerek
kalmaz — bu yüzden direct_url verilirse hiçbir şey yapmadan None döner.
"""

import time
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.metin.benzerlik import benzerlik_orani, kelime_kumesi_orani
from kitap_botu.scrapers import dinamik

logger = get_logger(__name__)
KAYNAK = "Google Arama"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
}

# Zaten kendi özel scraper'ı olan (tekrar aramaya gerek yok) veya kitap
# verisi için anlamsız (sosyal medya, video, sözlük vb.) domainler —
# Google sonuçlarından elenir.
_HARIC_TUTULAN_DOMAINLER = (
    "google.com", "youtube.com", "facebook.com", "instagram.com",
    "twitter.com", "x.com", "pinterest.com", "wikipedia.org",
    "reddit.com", "eksisozluk.com", "ekşisözlük.com", "tiktok.com",
    "kitapyurdu.com", "1000kitap.com", "amazon.com.tr", "amazon.com",
    "goodreads.com", "idefix.com", "bkmkitap.com", "storytel.com",
    "martiyayinlari.com", "hardcover.app", "books.google.", "openlibrary.org",
)


def _uygun_mu(link: str) -> bool:
    if not link.startswith("http"):
        return False
    return not any(d in link for d in _HARIC_TUTULAN_DOMAINLER)


def ara(arama_terimi: str, direct_url: str = None) -> dict | None:
    if direct_url:
        return None
    if not arama_terimi or len(arama_terimi.strip()) < 3:
        return None
    try:
        time.sleep(1)
        q    = quote_plus(f"{arama_terimi.strip()} kitap")
        url  = f"https://www.google.com/search?q={q}"
        resp = http.get(url, headers=_HEADERS, timeout=15)
        soup = BeautifulSoup(resp.content, "html.parser")

        metin_bas = soup.get_text(" ", strip=True)[:400].lower()
        if any(k in metin_bas for k in ("yönlendirilmezseniz", "enablejs", "unusual traffic", "not a robot")):
            logger.warning("%s bot/JS doğrulama ekranına takıldı.", KAYNAK)
            http.kaynak_hatali(KAYNAK)
            return None

        adaylar: list[str] = []
        for a in soup.select("a[href]"):
            link = a.get("href", "")
            if "/url?q=" in link:
                link = link.split("/url?q=")[1].split("&")[0]
            if _uygun_mu(link) and link not in adaylar:
                adaylar.append(link)

        for link in adaylar[:5]:
            sonuc, _site_adi = dinamik.ara_evrensel(link)
            if not sonuc or not sonuc.get("baslik"):
                continue
            skor = max(
                benzerlik_orani(arama_terimi, sonuc["baslik"]),
                kelime_kumesi_orani(arama_terimi, f"{sonuc.get('baslik','')} {sonuc.get('yazar','')}"),
            )
            if skor >= 0.4:
                logger.info("Google Arama buldu (skor %.2f): %s", skor, link[:70])
                http.kaynak_basarili(KAYNAK)
                return sonuc

        return None

    except (requests.Timeout, requests.ConnectionError) as exc:
        http.kaynak_hatali(KAYNAK)
        logger.warning("%s bağlantı hatası: %s", KAYNAK, exc)
        return None
    except Exception:
        logger.exception("%s genel hatası: %s", KAYNAK, arama_terimi)
        return None
