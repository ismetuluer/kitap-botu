"""
scrapers/dinamik.py
--------------------
Kayıtlı olmayan sitelerden kitap verisi çekmek için ÇOK YÖNTEMLİ sistem.

MİMARİ (kullanıcı isteği üzerine yeniden tasarlandı):
  Tek bir monolitik "maymuncuk" yerine, her biri ayrı bir kilit açma
  denemesi gibi davranan, SIRAYLA denenen adlandırılmış yöntemler var.
  Her yöntem kendi logunu bırakır, böylece hangi sitenin hangi yöntemle
  açıldığı (veya hiçbirinin işe yaramadığı) net görülebilir.

  YÖNTEM 1 — Doğrudan istek (requests/http_client)
    En hızlı, en az iz bırakan yöntem. Çoğu site (yayınevleri, küçük
    kitapçılar) için yeterlidir.

  YÖNTEM 2 — Cloudscraper (bot koruması aşma)
    YÖNTEM 1 boş/engellenmiş sonuç döndürürse (CAPTCHA, Cloudflare,
    "Just a moment" vb. tespit edilirse) devreye girer. cloudscraper
    kütüphanesi TLS parmak izi ve JS-challenge çözme gibi tekniklerle
    bazı temel bot korumalarını aşabilir. NOT: Bu, tam JS-render
    (Pandora gibi React/Vue siteleri) veya gelişmiş korumaları (Amazon,
    D&R gibi kurumsal WAF'lar) HER ZAMAN aşamaz — ama bazı orta
    seviye korumaları (basit Cloudflare "Just a moment" ekranı gibi)
    aşabilir.

  Her iki yöntemde de aynı çok katmanlı ayrıştırma (JSON-LD → meta →
  h1 → tanım listesi → sezgisel) uygulanır.

KULLANICI NOTU: Kullanıcı günde birkaç kitap paylaştığını belirtmiştir
(düşük hacim). Bu yüzden agresif/riskli tekniklerden (proxy rotasyonu,
çok sayıda paralel istek vb.) kaçınılmış, yalnızca standart HTTP ve
cloudscraper'ın kendi dahili nezaket mekanizmaları kullanılmıştır.
"""

import re
import time
from urllib.parse import quote_plus, urlparse

import requests
from bs4 import BeautifulSoup

from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.metin.benzerlik import benzerlik_orani
from kitap_botu.metin.temizleme import aciklama_duzelt
from kitap_botu.metin.turkce import baslik_teknik_temizle
from kitap_botu.veri.model import veri_kalibi
from kitap_botu.veri.parser import (
    extract_json_ld, extract_meta_tags, extract_h1_baslik,
    extract_tanim_listesi, extract_yapisal_meta_description,
)

logger = get_logger(__name__)

_HEADERS_TARAYICI = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


# ---------------------------------------------------------------------------
# Site adı türetme — kart üzerinde artık "Evrensel" DEĞİL, gerçek site adı
# ---------------------------------------------------------------------------

# Bazı siteler için özel/güzelleştirilmiş adlar. Burada olmayan bir domain
# için otomatik türetme yapılır (bkz. site_adi_uret).
_BILINEN_SITE_ADLARI: dict[str, str] = {
    "bkmkitap.com":            "BKM Kitap",
    "dr.com.tr":               "D&R",
    "ithakiyayingrubu.com":    "İthaki Yayınları",
    "iletisim.com.tr":         "İletişim Yayınları",
    "istanbulkitapcisi.com":   "İstanbul Kitapçısı",
    "kitapsec.com":            "Kitapsec",
    "nadirkitap.com":          "Nadir Kitap",
    "puntokitap.com":          "Punto Kitap",
    "pandora.com.tr":          "Pandora",
    "domingo.com.tr":          "Domingo Yayınevi",
    "koridoryayincilik.com.tr":"Koridor Yayıncılık",
    "kitantik.com":            "Kitantik",
    "pegem.net":               "Pegem Akademi",
}


def site_adi_uret(url: str) -> str:
    """
    URL'den kullanıcı dostu bir site adı üretir.

    DÜZELTME (kullanıcı isteği): Kartta artık "Kaynak: Evrensel" YAZMAZ.
    Bilinen bir site ise _BILINEN_SITE_ADLARI'ndan güzel ad kullanılır;
    değilse domain otomatik olarak başlık formatına çevrilir
    (örn. "sahafcafe.com" -> "Sahafcafe").
    """
    try:
        domain = urlparse(url).netloc.lower()
        domain = re.sub(r"^www\.", "", domain)
    except Exception:
        return "Bilinmeyen Site"

    if domain in _BILINEN_SITE_ADLARI:
        return _BILINEN_SITE_ADLARI[domain]

    # Otomatik türetme: "sahafcafe.com" -> "Sahafcafe"
    ana_isim = domain.split(".")[0]
    ana_isim = ana_isim.replace("-", " ").replace("_", " ")
    return ana_isim.title()


# ---------------------------------------------------------------------------
# Bot koruması / engellenme tespiti
# ---------------------------------------------------------------------------

def _engellenmis_mi(soup: BeautifulSoup) -> bool:
    """Sayfanın bot koruması / CAPTCHA ile engellenip engellenmediğini kaba şekilde tespit eder."""
    metin = soup.get_text()[:2000].lower()
    isaretler = (
        "captcha", "robot check", "are you a human", "access denied",
        "erişim engellendi", "güvenlik doğrulaması", "cloudflare",
        "just a moment", "attention required", "checking your browser",
        "enable javascript", "javascript gerekli",
    )
    return any(s in metin for s in isaretler)


def _icerik_bos_mu(soup: BeautifulSoup) -> bool:
    """
    Sayfanın tamamen JS-render olup olmadığını (Pandora gibi) tespit eder.

    DÜZELTME: İlk versiyon yalnızca body metninin toplam uzunluğuna
    bakıyordu (< 80 karakter). Ancak bazı Next.js/React siteleri (örn.
    pandora.com.tr) menü, footer gibi sayfa iskeletini statik HTML'de
    barındırır — bu yüzden body metni yüzlerce karakter olabilir, ama
    gerçek ürün verisi yine de yalnızca "Kitap detayları yükleniyor..."
    gibi bir placeholder'dan ibarettir. Artık hem uzunluk hem de
    yaygın "yükleniyor" placeholder metinleri kontrol ediliyor.
    """
    govde = soup.find("body")
    if not govde:
        return True
    metin = govde.get_text(" ", strip=True)
    if len(metin) < 80:
        return True

    metin_kucuk = metin.lower()
    yukleniyor_isaretleri = (
        "yükleniyor", "loading...", "detaylar yükleniyor",
        "içerik yükleniyor", "sayfa yükleniyor",
    )
    # Placeholder metni body içeriğinin BÜYÜK KISMIYSA (kısa toplam
    # metne rağmen "yükleniyor" ifadesi geçiyorsa) JS-render kabul
    # edilir. Menü/footer gibi sabit metinler genelde 600+ karakterdir;
    # bu yüzden "yükleniyor" ifadesi varsa VE toplam metin nispeten
    # kısaysa (< 1500 karakter — gerçek bir kitap açıklaması + künye
    # bundan çok daha uzun olurdu) JS-render olarak değerlendirilir.
    if any(s in metin_kucuk for s in yukleniyor_isaretleri) and len(metin) < 1500:
        return True

    return False


# ---------------------------------------------------------------------------
# Encoding tespiti
# ---------------------------------------------------------------------------

def _decode_akilli(content: bytes, http_encoding: str | None) -> str:
    """
    Bazı siteler (örn. kitapsec.com: iso-8859-9, windows-1254) sayfayı
    UTF-8 dışı kodlamayla sunar ama bunu yalnızca HTML içindeki
    <meta charset=...> etiketinde belirtir. content'i doğrudan UTF-8
    olarak decode etmek exception FIRLATMAZ ama karakterleri bozar
    (örn. "Büyüdüm" -> "B�y�d�m").

    Öncelik sırası:
      1. HTML içindeki <meta charset="..."> beyanı
      2. HTTP yanıtının Content-Type header'ından gelen encoding
      3. UTF-8 (varsayılan)
      4. iso-8859-9 / windows-1254 (Türkçe siteler için son çare)
    """
    baslangic = content[:2048].decode("ascii", errors="ignore")
    m = re.search(
        r'charset=["\']?\s*([a-zA-Z0-9_\-]+)', baslangic, re.IGNORECASE
    )
    aday_encodingler = []
    if m:
        aday_encodingler.append(m.group(1).lower())
    if http_encoding:
        aday_encodingler.append(http_encoding.lower())
    aday_encodingler += ["utf-8", "iso-8859-9", "windows-1254", "cp1254"]

    denenmis = set()
    for enc in aday_encodingler:
        if enc in denenmis:
            continue
        denenmis.add(enc)
        try:
            return content.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return content.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Yazar tespiti — sezgisel katmanlar
# ---------------------------------------------------------------------------

def _sezgisel_yazar_bul(soup: BeautifulSoup, baslik: str) -> str | None:
    """
    JSON-LD ve meta etiketlerinde yazar bulunamadığında son çare.

    Birçok küçük yayınevi/kitap sitesi (özellikle Shopify tabanlı) yazar
    adını meta etiketine koymaz, yalnızca ürün sayfasında bir link olarak
    gösterir. DİKKAT: Yalnızca href kalıbı "vendor/yazar/author" içeren
    VE genel navigasyon metni olmayan linkleri kabul eder.
    """
    _GENEL_METINLER = {
        "tüm yazarlar", "yazarlarımız", "yazarlar", "vendors", "vendor",
        "tüm ürünler", "koleksiyon", "collections", "yazara göre",
        "authors", "all authors", "browse authors", "kişiler",
    }
    for a in soup.select(
        'a[href*="vendor"], a[href*="yazar"], a[href*="author"], '
        'a[href*="/kisi/"], a[href*="writer"]'
    ):
        text = a.get_text(strip=True)
        if not text or not (2 < len(text) < 60):
            continue
        if text.lower() in _GENEL_METINLER:
            continue
        if text.lower() in (baslik or "").lower():
            continue
        return text
    return None


def _baslik_yazar_ayir(data: dict) -> None:
    """
    Bazı siteler og:title'da "Kitap Adı - Yazar Adı" kalıbını kullanır.
    Yazar zaten biliniyorsa başlıktan temizler; bilinmiyorsa ayırmayı dener.
    """
    baslik = data.get("baslik") or ""
    if " - " not in baslik:
        return
    parca1, _, parca2 = baslik.rpartition(" - ")

    if data.get("yazar"):
        if parca2.strip().lower() == data["yazar"].strip().lower():
            data["baslik"] = parca1.strip()
        return

    kelimeler = parca2.split()
    isim_gibi = (
        1 <= len(kelimeler) <= 4
        and all(k[:1].isupper() for k in kelimeler if k)
    )
    if isim_gibi and parca1.strip():
        data["baslik"] = parca1.strip()
        data["yazar"]  = parca2.strip()


def _kisa_aciklamadan_yazar_bul(soup: BeautifulSoup, baslik: str) -> str | None:
    """
    Bazı siteler og:description alanına açıklama yerine sadece yazar
    adını yazar. Bu son çare, reddedilen kısa metni yazar adayı olarak
    değerlendirir.
    """
    mt = soup.find("meta", property="og:description")
    if not mt or not mt.get("content", "").strip():
        return None
    aday = mt.get("content").strip()
    kelimeler = aday.split()
    isim_gibi = (
        1 <= len(kelimeler) <= 4
        and all(k[:1].isupper() for k in kelimeler if k)
        and aday.lower() != (baslik or "").lower()
        and len(aday) < 40
    )
    return aday if isim_gibi else None


# ---------------------------------------------------------------------------
# Tek bir HTML kaynağını (hangi yöntemle alınmış olursa olsun) ayrıştırma
# ---------------------------------------------------------------------------

def _html_ayristir(soup: BeautifulSoup, url: str) -> dict | None:
    """
    Zaten indirilmiş bir sayfanın (soup) içinden kitap verisi çıkarır.
    Bu fonksiyon HTTP isteği YAPMAZ — yalnızca ayrıştırma katmanlarını
    çalıştırır. Farklı YÖNTEM'ler (doğrudan istek, cloudscraper) aynı
    ayrıştırma mantığını paylaşabilsin diye ayrı fonksiyona çıkarıldı.
    """
    if _engellenmis_mi(soup):
        return None
    if _icerik_bos_mu(soup):
        return None

    data = veri_kalibi()
    data["link"] = url

    extract_json_ld(soup, data)
    extract_meta_tags(soup, data)
    extract_h1_baslik(soup, data)
    extract_yapisal_meta_description(soup, data)
    extract_tanim_listesi(soup, data)
    _baslik_yazar_ayir(data)

    # HTML açıklama katmanı: açıklama hâlâ boşsa (örn. ithakiyayingrubu.com)
    # veya JSON-LD açıklaması paragrafları boşluksuz birleştirmişse (örn. dr.com.tr)
    # sayfadaki bilinen açıklama kutularından temiz metin al.
    html_aciklama = None
    for sel in (".js-detail-product", ".product-details-preview", ".product-description", "#product-description"):
        el = soup.select_one(sel)
        if el:
            aday = aciklama_duzelt(el.get_text("\n", strip=True))
            if aday and len(aday) > 40:
                html_aciklama = aday
                break
    if html_aciklama:
        mevcut = data.get("aciklama") or ""
        if not mevcut or ("\n" not in mevcut and "\n" in html_aciklama and len(html_aciklama) >= len(mevcut) * 0.8):
            data["aciklama"] = html_aciklama

    if data.get("baslik") and not data.get("yazar"):
        tahmin = _sezgisel_yazar_bul(soup, data["baslik"])
        if tahmin:
            data["yazar"] = tahmin

    if data.get("baslik") and not data.get("yazar"):
        tahmin = _kisa_aciklamadan_yazar_bul(soup, data["baslik"])
        if tahmin:
            data["yazar"] = tahmin

    if data.get("baslik"):
        data["baslik"] = baslik_teknik_temizle(data["baslik"])
        return data
    return None


# ---------------------------------------------------------------------------
# YÖNTEM 1 — Doğrudan istek
# ---------------------------------------------------------------------------

def _yontem_1_dogrudan(url: str) -> dict | None:
    """En hızlı, en az iz bırakan yöntem — çoğu site için yeterlidir."""
    try:
        resp = http.get(url, timeout=15, headers=_HEADERS_TARAYICI)
        html_metin = _decode_akilli(resp.content, getattr(resp, "encoding", None))
        soup = BeautifulSoup(html_metin, "html.parser")
        return _html_ayristir(soup, url)
    except (requests.Timeout, requests.ConnectionError) as exc:
        logger.debug("Yöntem 1 (doğrudan istek) bağlantı hatası: %s", exc)
        return None
    except Exception:
        logger.debug("Yöntem 1 (doğrudan istek) genel hata", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# YÖNTEM 2 — Cloudscraper (hafif bot koruması aşma)
# ---------------------------------------------------------------------------

def _yontem_2_cloudscraper(url: str) -> dict | None:
    """
    Yöntem 1 engellendiğinde (CAPTCHA/Cloudflare tespit edildiğinde)
    denenir. cloudscraper bazı temel JS-challenge ekranlarını aşabilir.

    NOT: Bu, Amazon/D&R gibi kurumsal düzey WAF korumalarını veya
    Pandora gibi tam JS-render (React/Vue) sitelerini AŞAMAZ — bu
    durumlarda da None döner ve evrensel kaynak sessizce vazgeçer.
    """
    try:
        import cloudscraper
    except ImportError:
        logger.debug("cloudscraper kütüphanesi kurulu değil, Yöntem 2 atlanıyor")
        return None
    try:
        scraper = cloudscraper.create_scraper()
        resp = scraper.get(url, headers=_HEADERS_TARAYICI, timeout=20)
        if resp.status_code != 200 or len(resp.content) < 500:
            return None
        html_metin = _decode_akilli(resp.content, resp.encoding)
        soup = BeautifulSoup(html_metin, "html.parser")
        return _html_ayristir(soup, url)
    except Exception:
        logger.debug("Yöntem 2 (cloudscraper) genel hata", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# Google fallback (yalnızca dosya adından arama için — direct_url'de kullanılmaz)
# ---------------------------------------------------------------------------

def _google_ara(domain: str, terim: str) -> dict | None:
    """site:domain sınırlamasıyla Google araması yapıp ilk uygun sonucu döndürür."""
    try:
        time.sleep(1)
        q   = quote_plus(f"site:{domain} {terim}")
        url = f"https://www.google.com/search?q={q}"
        resp = http.get(url, timeout=15, headers=_HEADERS_TARAYICI)
        html_metin = _decode_akilli(resp.content, getattr(resp, "encoding", None))
        soup = BeautifulSoup(html_metin, "html.parser")
        for a in soup.select(f'a[href*="{domain}"]'):
            link = a.get("href", "")
            if "/url?q=" in link:
                link = link.split("/url?q=")[1].split("&")[0]
            if domain not in link:
                continue
            sonuc = _yontem_1_dogrudan(link)
            if sonuc and sonuc.get("baslik"):
                skor = benzerlik_orani(terim.lower(), sonuc["baslik"].lower())
                if skor >= 0.4:
                    return sonuc
    except Exception:
        logger.debug("Google arama hatası", exc_info=True)
    return None


# ---------------------------------------------------------------------------
# Ortak "birden fazla yöntemi sırayla dene" mantığı
# ---------------------------------------------------------------------------

def _sayfayi_coklu_yontemle_getir(url: str, kaynak_adi: str) -> dict | None:
    """
    Bir URL için tüm yöntemleri SIRAYLA dener; ilk başarılı olanda durur.
    Her adım ayrı loglanır — hangi sitenin hangi yöntemle açıldığı
    (veya hiçbirinin işe yaramadığı) net görülebilir.
    """
    logger.info("[%s] Yöntem 1 (doğrudan istek) deneniyor: %s", kaynak_adi, url[:70])
    sonuc = _yontem_1_dogrudan(url)
    if sonuc:
        logger.info("[%s] Yöntem 1 BAŞARILI", kaynak_adi)
        return sonuc
    logger.info("[%s] Yöntem 1 başarısız (engellenmiş/boş/veri yok)", kaynak_adi)

    logger.info("[%s] Yöntem 2 (cloudscraper) deneniyor", kaynak_adi)
    sonuc = _yontem_2_cloudscraper(url)
    if sonuc:
        logger.info("[%s] Yöntem 2 BAŞARILI", kaynak_adi)
        return sonuc
    logger.info("[%s] Yöntem 2 de başarısız — bu site şu an erişilemiyor", kaynak_adi)

    return None


# ---------------------------------------------------------------------------
# Dış API — dinamik (sihirbazla eklenmiş) kaynaklar için
# ---------------------------------------------------------------------------

def ara_jenerik(arama_terimi: str, domain: str, kaynak_adi: str,
                 direct_url: str = None) -> dict | None:
    """
    /kaynak_ekle sihirbazıyla eklenmiş bir kaynak için arama.

    domain     : sihirbazda girilen domain (örn. "pandorakitap.com")
    kaynak_adi : sihirbazda girilen görünen ad (kartta ve loglarda kullanılır)
    """
    try:
        if direct_url:
            sonuc = _sayfayi_coklu_yontemle_getir(direct_url, kaynak_adi)
            if sonuc:
                http.kaynak_basarili(kaynak_adi)
            return sonuc

        if not arama_terimi or len(arama_terimi.strip()) < 3:
            return None

        logger.info("[%s] Google üzerinden aranıyor: %s", kaynak_adi, arama_terimi[:50])
        sonuc = _google_ara(domain, arama_terimi)
        if sonuc:
            http.kaynak_basarili(kaynak_adi)
        return sonuc
    except Exception:
        logger.exception("[%s] genel hata: %s", kaynak_adi, arama_terimi)
        return None


# ---------------------------------------------------------------------------
# Dış API — evrensel kaynak (hiçbir yerde kayıtlı olmayan siteler)
# ---------------------------------------------------------------------------

def ara_evrensel(direct_url: str) -> tuple[dict | None, str]:
    """
    Hiçbir kaynakta (sabit veya sihirbazla eklenmiş) kayıtlı olmayan,
    tamamen tanınmayan bir sitenin linki paylaşıldığında son çare
    olarak devreye girer. Kayıt gerektirmez.

    Yalnızca doğrudan URL için çalışır — dosya adından arama yapma
    yeteneği YOKTUR, çünkü hangi domain'in aranacağı bilinmiyor.

    Dönüş: (veri | None, site_adi)
    DÜZELTME (kullanıcı isteği): Artık ikinci elemanla birlikte gerçek
    site adını da döndürür — çağıran taraf "Evrensel" yerine bu adı
    kaynak etiketi olarak kullanabilir.
    """
    site_adi = site_adi_uret(direct_url)
    if not direct_url:
        return None, site_adi
    try:
        sonuc = _sayfayi_coklu_yontemle_getir(direct_url, site_adi)
        if sonuc:
            http.kaynak_basarili(site_adi)
        return sonuc, site_adi
    except Exception:
        logger.exception("Evrensel kaynak genel hatası: %s", direct_url)
        return None, site_adi
