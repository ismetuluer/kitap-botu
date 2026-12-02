"""scrapers/binkitap.py — 1000kitap.com arama ve ayrıştırma."""

import json
import re
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.veri.parser import parse_1000kitap_json

logger = get_logger(__name__)
KAYNAK = "1000Kitap"
BASE   = "https://1000kitap.com"


def ara(arama_terimi: str, direct_url: str = None) -> dict | None:
    try:
        # DÜZELTİLDİ (kullanıcı doğrulaması): &bolum=kitaplar parametresi
        # zaten doğru — bu, arama sonucunu "Her Şey" (yorumlar, eleştiriler
        # dahil karışık içerik) sekmesi yerine yalnızca "Kitaplar" sekmesine
        # filtreler. Sorun URL'de değil, sonuç linkini seçme mantığındaydı.
        url  = direct_url or f"{BASE}/ara?q={quote_plus(arama_terimi)}&bolum=kitaplar"
        resp = http.get(url)
        if resp.status_code == 403 or "blocked" in resp.text.lower():
            http.kaynak_hatali(KAYNAK)
            return None
        resp.encoding = "utf-8"
        soup = BeautifulSoup(resp.content, "html.parser")
        link = url

        if not direct_url:
            sonuc_link = None
            # DÜZELTİLDİ: Daha geniş ve güncel bir link kalıbı seti.
            # 1000Kitap'ın kitap detay sayfası URL'leri "/kitap/ad--12345"
            # veya "/kitap/ad-12345" gibi hem çift hem tek tire ile
            # bitebiliyor; önceki regex yalnızca çift tireyi kabul
            # ediyordu, bu da geçerli sonuçları atlayabiliyordu.
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if re.search(r"/kitap/[\w-]+-{1,2}\d+/?$", href):
                    sonuc_link = a
                    break
            if not sonuc_link:
                for sel in [".kn-content-item a", "article a[href*='/kitap/']",
                            "a.book-card[href*='/kitap/']", "div[class*='kitap'] a[href*='/kitap/']"]:
                    sonuc_link = soup.select_one(sel)
                    if sonuc_link and sonuc_link.get("href"):
                        break

            if sonuc_link:
                link = sonuc_link["href"]
                if not link.startswith("http"):
                    link = BASE + link
                resp = http.get(link)
                resp.encoding = "utf-8"
                soup = BeautifulSoup(resp.content, "html.parser")
            else:
                # Doğrudan detay sayfasında olabilir — kontrol et
                st = soup.find("script", id="__NEXT_DATA__")
                if not st:
                    logger.debug("1000Kitap: sonuç linki bulunamadı, __NEXT_DATA__ da yok")
                    return None
                try:
                    jd = json.loads(st.string)
                    if not (jd.get("props", {})
                              .get("pageProps", {})
                              .get("response", {})
                              .get("_sonuc", {})
                              .get("kitap")):
                        return None
                except Exception:
                    return None

        sonuc = parse_1000kitap_json(soup, link)
        if sonuc:
            http.kaynak_basarili(KAYNAK)
        return sonuc

    except (requests.Timeout, requests.ConnectionError) as exc:
        http.kaynak_hatali(KAYNAK)
        logger.warning("%s bağlantı hatası: %s", KAYNAK, exc)
    except Exception:
        logger.exception("%s genel hatası: %s", KAYNAK, arama_terimi)
    return None
