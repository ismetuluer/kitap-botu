"""scrapers/goodreads.py — Goodreads.com arama ve ayrıştırma."""

import re
import time
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from kitap_botu import http_client as http
from kitap_botu.config import HTTP_HEADERS_EN, PUAN_MIN_OY_SAYISI
from kitap_botu.logger import get_logger
from kitap_botu.metin.temizleme import metin_duzelt, aciklama_duzelt, isbn_bul
from kitap_botu.metin.turkce import turkce_baslik, baslik_teknik_temizle
from kitap_botu.metin.tur_cevirisi import tur_cevir_ve_filtrele
from kitap_botu.veri.model import veri_kalibi
from kitap_botu.veri.parser import extract_json_ld, parse_goodreads_json

logger = get_logger(__name__)
KAYNAK = "Goodreads"
BASE   = "https://www.goodreads.com"


def _waf_engelli_mi(soup) -> bool:
    """
    Goodreads (Amazon), bot olduğundan şüphelendiği isteklere gerçek
    sayfa yerine bir AWS WAF JavaScript doğrulama ekranı döndürür
    (yalnızca <script src=".../token.awswaf.com/.../challenge.js">
    içeren, kitap verisi barındırmayan boş bir kabuk). requests ve
    cloudscraper bu doğrulamayı ÇÖZEMEZ — cloudscraper yalnızca
    Cloudflare'in kendi JS doğrulamasını çözer, AWS WAF farklı bir
    sistemdir. Bu kontrol olmadan kod bu boş sayfayı normal bir kitap
    sayfası gibi ayrıştırmaya çalışır, hiçbir alan bulamaz ve sessizce
    "zenginleştirme başarısız" gibi görünen ama aslında "Goodreads bu
    isteği hiç işleme almamış" olan bir sonuç üretir.
    """
    metin = soup.get_text()[:500].lower()
    if "verify that you're not a robot" in metin or "javascript is disabled" in metin:
        return True
    if soup.find("script", src=lambda s: s and "token.awswaf.com" in s):
        return True
    if soup.find(id="challenge-container"):
        return True
    return False


def _html_parse(soup, data: dict) -> None:
    """JSON ayrıştırmasını HTML fallback ile tamamlar."""
    if not data["baslik"]:
        for sel in ['h1[data-testid="bookTitle"]', "h1#bookTitle"]:
            tag = soup.select_one(sel)
            if tag:
                data["baslik"] = metin_duzelt(tag.text)
                break
    if data["baslik"]:
        data["baslik"] = baslik_teknik_temizle(data["baslik"])

    if not data["yazar"]:
        spans = soup.select('span[data-testid="name"]') or soup.select("a.authorName span")
        authors = []
        for s in spans:
            name = metin_duzelt(s.text)
            if name and name not in authors:
                authors.append(name)
        if authors:
            data["yazar"] = ", ".join(authors)

    if not data["aciklama"]:
        at = (soup.select_one('div[data-testid="description"] span')
              or soup.select_one("div#description span"))
        if at:
            data["aciklama"] = aciklama_duzelt(at.text)

    if not data["seri"]:
        for sel in [".BookPageTitleSection__title h3 a",
                    'h3[data-testid="bookSeries"] a',
                    "h2#bookSeries a"]:
            st = soup.select_one(sel)
            if st:
                data["seri"] = metin_duzelt(st.text)
                break

    if not data["sayfa"]:
        for sel in ['p[data-testid="pagesFormat"]', 'span[itemprop="numberOfPages"]']:
            pg = soup.select_one(sel)
            if pg:
                data["sayfa"] = pg.text.split()[0]
                break

    if not data.get("puan"):
        try:
            extract_json_ld(soup, data)
        except Exception:
            pass
        if not data.get("puan"):
            for sel in ["div.RatingStatistics__rating",
                        '[itemprop="ratingValue"]',
                        'span[data-testid="averageRating"]']:
                found = soup.select_one(sel)
                if found:
                    data["puan"] = found.text.strip()
                    break

    if not data.get("oy_sayisi"):
        for sel in ['span[data-testid="ratingsCount"]', 'meta[itemprop="ratingCount"]']:
            rc = soup.select_one(sel)
            if rc:
                val = rc.get("content") if rc.name == "meta" else rc.text
                data["oy_sayisi"] = re.sub(r"\D", "", val.strip())
                break

    if data.get("oy_sayisi"):
        try:
            if int(data["oy_sayisi"].replace(".", "").replace(",", "")) < PUAN_MIN_OY_SAYISI:
                data["puan"] = None
        except (ValueError, TypeError):
            pass

    if not data.get("turu"):
        genre_divs = (soup.select('div[data-testid="genresList"] a')
                      or soup.select(".elementList .left .bookPageGenreLink"))
        if genre_divs:
            data["turu"] = tur_cevir_ve_filtrele([g.text for g in genre_divs])

    if not data["isbn"]:
        data["isbn"] = isbn_bul(str(soup))

    if not data["tarih"] or not data["yayinevi"]:
        pub_info = (soup.select_one('p[data-testid="publicationInfo"]')
                    or soup.select_one("div#details"))
        if pub_info:
            text = pub_info.text.strip()
            if "by" in text:
                parts    = text.split("by")
                raw_date = parts[0].replace("Published", "").replace("First published", "").strip()
                raw_pub  = parts[1].strip()
                if not data["tarih"]:    data["tarih"]    = metin_duzelt(raw_date)
                if not data["yayinevi"]: data["yayinevi"] = turkce_baslik(metin_duzelt(raw_pub))
            else:
                raw_date = text.replace("Published", "").replace("First published", "").strip()
                if not data["tarih"]:
                    data["tarih"] = metin_duzelt(raw_date)


def _otomatik_tamamla(terim: str) -> list[dict]:
    """
    Goodreads'in arama kutusunun kullandığı JSON uç noktası
    (/book/auto_complete). Arama/kitap sayfalarının aksine AWS WAF
    doğrulamasına TAKILMIYOR; ISBN'i de destekliyor. Başlık, yazar,
    puan, oy sayısı, sayfa ve kitap linkini döndürür (tür/seri/açıklama
    yoktur — onlar için detay sayfası gerekir).
    """
    url  = f"{BASE}/book/auto_complete?format=json&q={quote_plus(terim)}"
    resp = http.get(url, headers=HTTP_HEADERS_EN, timeout=15)
    if resp.status_code != 200:
        return []
    try:
        js = resp.json()
    except ValueError:
        return []
    return js if isinstance(js, list) else []


def _json_veri(item: dict) -> dict:
    """auto_complete kaydını veri_kalibi() biçimine çevirir."""
    data = veri_kalibi()
    data["link"]   = BASE + item["bookUrl"].split("?")[0] if item.get("bookUrl") else None
    data["baslik"] = baslik_teknik_temizle(metin_duzelt(item.get("bookTitleBare") or item.get("title") or ""))
    yazar = (item.get("author") or {}).get("name")
    if yazar:
        data["yazar"] = metin_duzelt(yazar)
    if item.get("numPages"):
        data["sayfa"] = str(item["numPages"])
    oy = item.get("ratingsCount") or 0
    if oy:
        data["oy_sayisi"] = str(oy)
    try:
        puan = float(item.get("avgRating") or 0)
    except (TypeError, ValueError):
        puan = 0
    if puan and oy >= PUAN_MIN_OY_SAYISI:
        data["puan"] = f"{puan:.2f}"
    return data


# AWS WAF engeline takılınca sayfa istekleri bu süre boyunca hiç atılmaz.
# DÜZELTİLDİ: Önceden her kitap için engelli sayfaya yine istek atılıyor
# ve her seferinde uyarı basılıyordu (log'da ~4.800 WAF uyarısı); engel
# zaten birkaç dakika sürdüğünden bunların hepsi boşa gidiyordu ve
# Goodreads'in IP'yi daha uzun süre engellemesine yol açıyordu.
_WAF_BEKLEME_SN = 600
_waf_bitis      = 0.0


def _sayfa_getir(url: str):
    """Sayfayı getirir; WAF engeline takılırsa (ya da engel süresindeyse) None döner."""
    global _waf_bitis
    if time.time() < _waf_bitis:
        logger.debug("%s: WAF bekleme süresinde, sayfa isteği atlandı: %s", KAYNAK, url[:70])
        return None
    resp = http.get(url, headers=HTTP_HEADERS_EN)
    resp.encoding = "utf-8"
    soup = BeautifulSoup(resp.content, "html.parser")
    if _waf_engelli_mi(soup):
        _waf_bitis = time.time() + _WAF_BEKLEME_SN
        logger.warning(
            "%s: AWS WAF doğrulamasına takıldı — sayfa istekleri %d dk durduruldu, "
            "bu sürede yalnızca auto_complete (puan/oy/sayfa) kullanılacak. (%s)",
            KAYNAK, _WAF_BEKLEME_SN // 60, url[:70],
        )
        return None
    return soup


def ara(arama_terimi: str, direct_url: str = None, is_isbn_search: bool = False) -> dict | None:
    """
    DEĞİŞTİ: Goodreads'in /search ve /book/isbn sayfaları çok istekte
    AWS WAF'a takılıyor. Otomatik arama artık WAF'sız auto_complete
    JSON'u ile yapılıyor (1 hafif istek); ardından kitap sayfası
    TEK SEFER deneniyor. Sayfa engelliyse auto_complete'ten gelen
    puan/oy/sayfa/yazar yine de döndürülür — zenginleştirme boşa gitmez.
    """
    temel: dict | None = None
    try:
        if direct_url:
            link = direct_url
        else:
            terim = re.sub(r"\D", "", arama_terimi) if is_isbn_search else (arama_terimi or "").strip()
            if len(terim) < 2:
                return None
            sonuclar = _otomatik_tamamla(terim)
            if not sonuclar:
                logger.debug("%s auto_complete sonuç yok: %s", KAYNAK, terim)
                return None
            temel = _json_veri(sonuclar[0])
            link  = temel["link"]
            if not link:
                http.kaynak_basarili(KAYNAK)
                return temel

        soup = _sayfa_getir(link)
        if soup is None:
            if temel:
                # Sayfa engelli ama auto_complete verisi var → başarı sayılır
                http.kaynak_basarili(KAYNAK)
                return temel
            # Doğrudan link + WAF: bilinen/geçici bir engel; sağlık sayacına
            # hata yazılmaz (aksi hâlde çalışan auto_complete yolu da donardı).
            return None

    except (requests.Timeout, requests.ConnectionError) as exc:
        logger.warning("%s bağlantı hatası: %s", KAYNAK, exc)
        if temel:
            http.kaynak_basarili(KAYNAK)
            return temel
        http.kaynak_hatali(KAYNAK)
        return None

    data = temel or veri_kalibi()
    data["link"] = link

    try:
        json_data = parse_goodreads_json(soup)
        if json_data:
            for k, v in json_data.items():
                if v:
                    data[k] = v
    except Exception:
        logger.debug("Goodreads JSON ayrıştırma hatası", exc_info=True)

    try:
        _html_parse(soup, data)
    except Exception:
        logger.warning("Goodreads HTML ayrıştırma hatası", exc_info=True)

    http.kaynak_basarili(KAYNAK)
    return data
