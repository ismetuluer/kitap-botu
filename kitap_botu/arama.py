"""
arama.py — Kitap arama orkestrasyon katmanı.

Düzeltmeler (v9.2):
  - Manuel müdahale her zaman önbellekten üstündür (sorun 3).
  - Link verildiğinde bile Goodreads zenginleştirme çalışır (sorun 2).
  - Kaynak sırası ve aktiflik ayarlar.py'den okunur (sorun 5).
"""

import asyncio
import functools
import re

from kitap_botu import ayarlar
from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.metin.benzerlik import benzerlik_orani, kelime_kumesi_orani, sonucu_kontrol_et
from kitap_botu.metin.temizleme import metni_temizle
from kitap_botu.scrapers import (
    kitapyurdu, binkitap, amazon, goodreads,
    idefix, bkm, storytel, marti, open_library, dinamik,
    google_arama,
)

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Tüm bilinen kaynak fonksiyonları (ad → fonksiyon)
# ---------------------------------------------------------------------------
TUM_KAYNAKLAR: dict[str, object] = {
    "Kitapyurdu":      kitapyurdu.ara,
    "1000Kitap":       binkitap.ara,
    "Amazon TR":       amazon.ara,
    "Goodreads":       goodreads.ara,
    "İdefix":          idefix.ara,
    "BKM Kitap":       bkm.ara,
    "Storytel":        storytel.ara,
    "Martı Yayınları": marti.ara,
    "OpenLibrary":     open_library.ara_isbn,
    "Google Arama":    google_arama.ara,
}

# URL → (fonksiyon, kaynak adı)
DIREKT_URL_KAYNAKLAR: list[tuple] = [
    ("kitapyurdu.com",      kitapyurdu.ara,  "Kitapyurdu"),
    ("amazon.com.tr",       amazon.ara,      "Amazon TR"),
    ("1000kitap.com",       binkitap.ara,    "1000Kitap"),
    ("bkmkitap.com",        bkm.ara,         "BKM Kitap"),
    ("idefix.com",          idefix.ara,      "İdefix"),
    ("goodreads.com",       goodreads.ara,   "Goodreads"),
    ("storytel.com",        storytel.ara,    "Storytel"),
    ("martiyayinlari.com",  marti.ara,       "Martı Yayınları"),
]

ACIKLAMA_KAYNAKLARI = [
    (kitapyurdu.ara, "Kitapyurdu"),
    (idefix.ara,     "İdefix"),
    (bkm.ara,        "BKM Kitap"),
]


def _aktif_kaynaklar() -> list[tuple]:
    """
    Ayarlar.py'den kaynak sırası ve pasif listesini okur,
    (fonksiyon, ad) tuple listesi döndürür.

    DÜZELTİLDİ: /kaynak_ekle sihirbazıyla eklenen kaynaklar TUM_KAYNAKLAR
    sabit sözlüğünde bulunmadığı için önceden sessizce atlanıyordu (hiç
    aranmıyordu). Artık böyle bir kaynak görülürse dinamik.ara_jenerik()
    fonksiyonuna domain bilgisiyle birlikte bağlanıyor.
    """
    sirasi   = ayarlar.al("kaynak_sirasi")
    pasifler = set(ayarlar.al("pasif_kaynaklar") or [])
    dinamik_map = ayarlar.dinamik_kaynaklar()  # domain -> ad
    ad_to_domain = {ad: domain for domain, ad in dinamik_map.items()}

    sonuc = []
    for ad in sirasi:
        if ad in pasifler:
            continue
        func = TUM_KAYNAKLAR.get(ad)
        if func:
            sonuc.append((func, ad))
            continue
        # Sabit kod yoksa, sihirbazla eklenmiş dinamik kaynak olabilir
        domain = ad_to_domain.get(ad)
        if domain:
            jenerik_func = functools.partial(dinamik.ara_jenerik, domain=domain, kaynak_adi=ad)
            sonuc.append((jenerik_func, ad))
        else:
            logger.warning("Kaynak sırasında '%s' var ama ne sabit ne dinamik eşleşme bulunamadı.", ad)
    return sonuc


# ---------------------------------------------------------------------------
# Asenkron yardımcı
# ---------------------------------------------------------------------------
# DÜZELTİLDİ: Eşzamanlı site isteği sayısına üst sınır. Önceden sınır
# yoktu: canlı olaylar + geçmiş taraması aynı anda çalışınca iş parçacığı
# havuzu 27+ iş parçacığına çıkıyor, her biri kendi SSL oturumunu açıyordu.
# Bu hem sitelerin hız sınırlarını/WAF'ını tetikliyor hem de yoğun
# çok iş parçacıklı yerel (C) kod yükü yorumlayıcı çökme riskini artırıyordu.
_ESZAMANLI_ISTEK = 4
_istek_semaforu: asyncio.Semaphore | None = None


async def _run(func, *args, **kwargs):
    global _istek_semaforu
    if _istek_semaforu is None:
        _istek_semaforu = asyncio.Semaphore(_ESZAMANLI_ISTEK)
    async with _istek_semaforu:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, functools.partial(func, *args, **kwargs))


def katki_ekle(veri: dict, kaynak_adi: str, link: str | None = None) -> None:
    """
    Karta veri katkısı yapan (asıl kaynak dışındaki) kaynağı kaydeder.
    Kartta "Zenginleştirme: Goodreads · 1000Kitap" satırı bundan üretilir
    (bkz. telegram/islemci.py:_kart_olustur). Aynı kaynak iki kez eklenmez.
    """
    liste = veri.setdefault("ek_kaynaklar", [])
    if any(k["ad"] == kaynak_adi for k in liste):
        return
    liste.append({"ad": kaynak_adi, "link": link})


_ZENGINLESTIRME_ESIGI = 0.6


def _yazar_benzer(a: str, b: str) -> bool:
    def parcalar(s: str) -> list[str]:
        return [p for p in re.findall(r"\w+", s.lower()) if len(p) >= 3]
    return any(benzerlik_orani(x, y) >= 0.7 for x in parcalar(a) for y in parcalar(b))


def _isbn_temiz(veri: dict) -> str | None:
    clean = re.sub(r"\D", "", veri.get("isbn") or "")
    return clean if len(clean) in (10, 13) else None


def _ayni_kitap_mi(veri: dict, ek: dict, isbn: str | None = None) -> bool:
    """
    Zenginleştirme sonucunun GERÇEKTEN aynı kitaba ait olup olmadığını
    denetler. Önceden serbest metin aramasının ilk sonucu doğrulanmadan
    kabul ediliyordu; "Rus Tarihi" için bir kaynak "Şubat Devrimi"ni
    döndürüp karta başka kitabın
    puanını/türünü yazabiliyordu.

    - ISBN eşleşmesi varsa kesin kabul.
    - Aksi hâlde başlık (veya özgün ad) benzerliği aranır. Kelime oranı
      iki yönlü alınır: "Rus" gibi kısa bir başlık, "Rus Tarihi Kısa Bir
      Giriş"in içinde geçiyor diye eşleşmiş sayılmaz.
    """
    if isbn:
        ek_isbn = re.sub(r"\D", "", ek.get("isbn") or "")
        if ek_isbn and ek_isbn == isbn:
            return True
    # Yazar da biliniyorsa en az bir ad parçası benzemeli: "1984" için
    # SparkNotes'un "1984: George Orwell" özet kitabı başlıkça geçse de
    # yazarı tutmadığı için reddedilir. Harf çevirisi farkları
    # ("Dostoyevski" / "Dostoevsky") parça benzerliğiyle tolere edilir.
    if veri.get("yazar") and ek.get("yazar") and not _yazar_benzer(veri["yazar"], ek["yazar"]):
        logger.info("Zenginleştirme sonucu reddedildi (farklı yazar): '%s' ≠ '%s'",
                    veri.get("yazar"), ek.get("yazar"))
        return False
    ek_baslik = (ek.get("baslik") or "").split(":")[0]
    if not ek_baslik:
        return False
    for aday in (veri.get("baslik"), veri.get("orijinal_ad")):
        if not aday:
            continue
        aday = aday.split(":")[0]
        skor = max(
            benzerlik_orani(aday, ek_baslik),
            min(kelime_kumesi_orani(aday, ek_baslik), kelime_kumesi_orani(ek_baslik, aday)),
        )
        if skor >= _ZENGINLESTIRME_ESIGI:
            return True
    logger.info("Zenginleştirme sonucu reddedildi (farklı kitap): '%s' ≠ '%s'",
                veri.get("baslik"), ek.get("baslik"))
    return False


# ---------------------------------------------------------------------------
# Zenginleştirme
# ---------------------------------------------------------------------------
async def zenginlestir_goodreads(veri: dict) -> None:
    """
    Goodreads'ten puan / oy / tür / seri ekler.
    Türkçe başlık/açıklama asla ezilmez.
    Zayıf açıklama (< 25 karakter) varsa GR açıklaması kullanılır.
    """
    if not veri:
        return
    if not ayarlar.al("goodreads_zenginlestir"):
        logger.debug("Goodreads zenginleştirme devre dışı (ayar).")
        return

    # DÜZELTİLDİ: ISBN artık İLK denenen strateji. ISBN, Goodreads'in
    # /book/isbn/<isbn> uç noktasıyla DOĞRUDAN doğru kitap sayfasına
    # gider — serbest metin araması (search?q=...) gibi "ilk sonucu
    # aynen kabul et" riski taşımaz. Başlık+Yazar ve Sadece Başlık
    # stratejileri yalnızca ISBN yoksa veya bulunamazsa devreye girer.
    stratejiler = []
    if veri.get("isbn"):
        clean = re.sub(r"\D", "", veri["isbn"])
        if len(clean) in (10, 13):
            stratejiler.append(("ISBN", clean, True))
    if veri.get("baslik") and veri.get("yazar"):
        stratejiler.append(("Başlık+Yazar", f"{veri['baslik']} {veri['yazar']}", False))
    if veri.get("baslik"):
        stratejiler.append(("Sadece Başlık", veri["baslik"], False))
    # Çeviri kitapların Türkçe baskısı Goodreads'te çoğu zaman yok
    # ("Mankafa Wilson" → yalnızca "Pudd'nhead Wilson" var). Kitapyurdu
    # özgün adı verdiyse son çare olarak onunla aranır.
    if veri.get("orijinal_ad"):
        terim = veri["orijinal_ad"]
        if veri.get("yazar"):
            terim += " " + veri["yazar"]
        stratejiler.append(("Özgün Ad", terim, False))

    if not http.kaynak_aktif_mi("Goodreads"):
        logger.debug("Goodreads geçici olarak devre dışı — zenginleştirme atlandı.")
        return

    for ad, terim, is_isbn in stratejiler:
        if not http.kaynak_aktif_mi("Goodreads"):
            return
        logger.debug("Goodreads zenginleştirme: %s → '%s'", ad, terim)
        try:
            # DÜZELTİLDİ: Önceden sonuç BOŞ döndüğünde de aynı sorgu ikinci
            # kez gönderiliyordu — her strateji Goodreads'e çift istek
            # atıyor ve AWS WAF engelini hızla tetikliyordu. Yeniden deneme
            # yalnızca beklenmedik bir istisnada yapılır (ağ hataları
            # goodreads.ara içinde zaten yakalanıp None döner).
            try:
                gr = await _run(goodreads.ara, terim, is_isbn_search=is_isbn)
            except Exception:
                await asyncio.sleep(3)
                gr = await _run(goodreads.ara, terim, is_isbn_search=is_isbn)
            if not gr:
                continue
            # ISBN stratejisi /book/isbn/<isbn> ile doğrudan doğru sayfaya
            # gider; serbest metin sonuçları ise doğrulanmalı.
            if not is_isbn and not _ayni_kitap_mi(veri, gr):
                continue
            updated = False
            for field in ("puan", "oy_sayisi", "turu", "seri"):
                if gr.get(field):
                    veri[field] = gr[field]
                    updated = True
            # orijinal_ad ve cevirmen: yalnızca mevcut değilse ekle
            # (Kitapyurdu/1000Kitap'ın bulduğu doğru değer asla ezilmez)
            if gr.get("orijinal_ad") and not veri.get("orijinal_ad"):
                veri["orijinal_ad"] = gr["orijinal_ad"]
                updated = True
            if gr.get("cevirmen") and not veri.get("cevirmen"):
                veri["cevirmen"] = gr["cevirmen"]
                updated = True
            mevcut = (veri.get("aciklama") or "").lower()
            zayif  = (
                not veri.get("aciklama")
                or len(veri["aciklama"]) < 25
                or "açıklama bulunamadı" in mevcut
                or "açıklama yok" in mevcut
            )
            if zayif and gr.get("aciklama") and len(gr["aciklama"]) > 25:
                veri["aciklama"] = gr["aciklama"]
                updated = True
            if updated:
                veri["guncellendi"] = True
                katki_ekle(veri, "Goodreads", gr.get("link"))
                logger.info("Goodreads zenginleştirme başarılı: %s", ad)
                return
        except Exception:
            logger.warning("Goodreads zenginleştirme hatası: %s", ad, exc_info=True)


async def zenginlestir_1000kitap(veri: dict) -> None:
    """
    1000Kitap'tan puan / oy / tür / seri ekler. Goodreads bulunamazsa
    (örn. AWS WAF engeli) PUAN için ikinci tercih budur — çünkü
    1000Kitap'ın kendi ayrıştırıcısı (veri/parser.py:parse_1000kitap_json)
    puanı zaten 5 üzerinden normalize ediyor (10 üzerinden geldiğinde
    2'ye bölüyor, bkz. "1000kitap bazen 10, bazen 5 üzerinden verir")
    ve yalnızca 100+ oyu olan kitaplarda puan döndürüyor — bu yüzden
    burada ek bir ölçek dönüşümüne gerek yoktur, güvenilirlik zaten
    kaynağında sağlanmış durumda.
    """
    if not veri:
        return
    if not ayarlar.al("goodreads_zenginlestir"):
        return

    # DÜZELTİLDİ: ISBN artık İLK denenen strateji (bkz. zenginlestir_goodreads).
    stratejiler = []
    if veri.get("isbn"):
        clean = re.sub(r"\D", "", veri["isbn"])
        if len(clean) in (10, 13):
            stratejiler.append(clean)
    if veri.get("baslik") and veri.get("yazar"):
        stratejiler.append(f"{veri['baslik']} {veri['yazar']}")
    if veri.get("baslik"):
        stratejiler.append(veri["baslik"])

    if not http.kaynak_aktif_mi("1000Kitap"):
        logger.debug("1000Kitap geçici olarak devre dışı — zenginleştirme atlandı.")
        return

    for terim in stratejiler:
        try:
            bk = await _run(binkitap.ara, terim)
            if not bk or not _ayni_kitap_mi(veri, bk, _isbn_temiz(veri)):
                continue
            updated = False
            for field in ("puan", "oy_sayisi", "turu", "seri"):
                if bk.get(field) and not veri.get(field):
                    veri[field] = bk[field]
                    updated = True
            if updated:
                veri["guncellendi"] = True
                katki_ekle(veri, "1000Kitap", bk.get("link"))
                logger.info("1000Kitap zenginleştirme başarılı: %s", terim)
                return
        except Exception:
            logger.warning("1000Kitap zenginleştirme hatası: %s", terim, exc_info=True)


async def zenginlestir_yedek_kaynaklar(veri: dict) -> None:
    """
    Goodreads bulunamadığında (veya doğrudan atlandığında, bkz. /good
    komutu) denenen yedek zenginleştirme kaynağı: 1000Kitap.
    (Hardcover ve Google Books, yanlış/boş veri getirdiği için kaldırıldı.)
    """
    if not veri:
        return
    await zenginlestir_1000kitap(veri)


async def zenginlestir(veri: dict) -> None:
    """
    Birden fazla kaynaktan SIRAYLA zenginleştirme dener:
    Goodreads → 1000Kitap.

    Goodreads şu an (Eylül 2026) Amazon'un AWS WAF bot korumasına
    takıldığı için genelde boş dönüyor (bkz. scrapers/goodreads.py);
    1000Kitap bu durumda devreye giren yedektir
    (bkz. zenginlestir_yedek_kaynaklar). Her kaynak yalnızca hâlâ BOŞ
    olan alanları doldurur — hiçbiri mevcut doğru veriyi ezmez. Puan
    VE tür ikisi de dolmuşsa sonraki kaynaklar hiç denenmez.
    """
    if not veri:
        return
    # DÜZELTİLDİ: Bağlantı içeren mesajlarda zenginleştirme iki kez
    # çalışıyordu — bir kez kitap_bilgisi_getir() içinde, bir kez de
    # islem_yap()'ta. Her kitap için tüm kaynaklara (Goodreads,
    # 1000Kitap) çift istek gidiyordu. Aynı veri nesnesi için yalnızca
    # bir kez çalışır.
    if veri.get("zenginlestirildi"):
        return
    veri["zenginlestirildi"] = True
    await zenginlestir_goodreads(veri)
    if veri.get("puan") and veri.get("turu"):
        return
    await zenginlestir_yedek_kaynaklar(veri)


async def aciklama_tamamla(veri: dict) -> None:
    if not veri or not veri.get("baslik"):
        return
    desc = veri.get("aciklama", "")
    if desc and len(desc) > 50 and "açıklama bulunamadı" not in desc.lower():
        return
    arama = veri["baslik"]
    if veri.get("yazar"):
        arama += " " + veri["yazar"]
    for func, kaynak_adi in ACIKLAMA_KAYNAKLARI:
        try:
            ek = await _run(func, arama)
            if ek and ek.get("aciklama") and len(ek["aciklama"]) > 50:
                if benzerlik_orani(veri["baslik"], ek.get("baslik", "")) > 0.6:
                    veri["aciklama"]   = ek["aciklama"]
                    veri["guncellendi"] = True
                    katki_ekle(veri, kaynak_adi, ek.get("link"))
                    return
        except Exception:
            logger.debug("Açıklama tamamlama hatası", exc_info=True)


# ---------------------------------------------------------------------------
# Ana arama fonksiyonu
# ---------------------------------------------------------------------------
async def kitap_bilgisi_getir(
    arama_metni: str,
    manuel_mod: bool = False,
) -> tuple[dict | None, str | None]:
    """
    Dönüş: (veri | None, kaynak_adı | None)

    manuel_mod=True  → Kullanıcının yazdığı metin/link.
    manuel_mod=False → Dosya adından otomatik arama.
    """

    # 1. Doğrudan URL → ilgili kaynağa yönlendir
    if "http" in arama_metni:
        m = re.search(r"(https?://[^\s]+)", arama_metni)
        if m:
            direct_url = m.group(1).rstrip(".,:;)]}\"'")

            # 1a. Sabit (özel yazılmış) scraper'lardan biri mi?
            for domain, func, kaynak_adi in DIREKT_URL_KAYNAKLAR:
                if domain in direct_url:
                    sonuc = await _run(func, None, direct_url=direct_url)
                    # DÜZELTİLDİ (sorun 2): Link verilse de zenginleştirme çalışır.
                    if sonuc and ayarlar.al("goodreads_zenginlestir"):
                        await zenginlestir(sonuc)
                    return sonuc, kaynak_adi

            # 1b. /kaynak_ekle ile eklenmiş kayıtlı bir dinamik kaynak mı?
            dinamik_map = ayarlar.dinamik_kaynaklar()  # domain -> ad
            for domain, kaynak_adi in dinamik_map.items():
                if domain in direct_url:
                    sonuc = await _run(dinamik.ara_jenerik, None, domain, kaynak_adi,
                                        direct_url=direct_url)
                    if sonuc and ayarlar.al("goodreads_zenginlestir"):
                        await zenginlestir(sonuc)
                    return sonuc, kaynak_adi

            # 1c. MAYMUNCUK (evrensel kaynak) — hiç kayıtlı olmayan,
            # tamamen tanınmayan bir site. Kayıt gerektirmeden, çoklu
            # yöntemle (bkz. scrapers/dinamik.py) veri çekmeyi dener.
            # ayarlar.al ile açık/kapalı yapılabilir (varsayılan: açık).
            if ayarlar.al("evrensel_kaynak_aktif"):
                # DÜZELTİLDİ: ara_evrensel artık (veri, site_adi) tuple
                # döndürüyor — kartta artık "Kaynak: Evrensel" yerine
                # gerçek site adı ("Kaynak: BKM Kitap" gibi) gösterilir.
                sonuc, site_adi = await _run(dinamik.ara_evrensel, direct_url)
                if sonuc:
                    if ayarlar.al("goodreads_zenginlestir"):
                        await zenginlestir(sonuc)
                    return sonuc, site_adi

            return None, None

    temiz_ad = metni_temizle(arama_metni, manuel_mod=manuel_mod)
    logger.info("🔎 Aranıyor: %s", temiz_ad)
    is_isbn = temiz_ad.isdigit() and len(temiz_ad) in (10, 13)

    # 2. Open Library ISBN hızlı yolu
    if is_isbn and http.kaynak_aktif_mi("OpenLibrary"):
        ol = await _run(open_library.ara_isbn, temiz_ad)
        if ol:
            await aciklama_tamamla(ol)
            return ol, "Open Library"

    # 3. Sıralı kaynak denemesi (ayarlar'dan sıra ve pasifler okunur)
    #
    # DÜZELTİLDİ: Önceden İLK eşleşen kaynakta duruluyordu — o kaynak
    # yalnızca yazar+başlık gibi eksik bir kart döndürse bile (örn.
    # Amazon TR'nin bazı ürün sayfalarında olduğu gibi) kart o kadarıyla
    # kalıyordu. Artık ilk eşleşen kaynak "asıl" sonuç kabul edilir
    # (Kaynak etiketi ve doğru bulunmuş başlık/yazar ondan gelir) ama
    # açıklama/yayınevi/ISBN/sayfa/tarih gibi ZORUNLU alanlardan biri
    # hâlâ eksikse sıradaki kaynaklar da denenmeye devam eder — ilk
    # bulunan kaynağın doğru verisi asla ezilmez, yalnızca BOŞ alanlar
    # doldurulur. Çevirmen/özgün ad gibi alanlar (Türkçe özgün eserlerde
    # zaten olmaması NORMAL olduğundan) tamamlanma kontrolünü tetiklemez,
    # ama bir sonraki kaynak zaten sorgulanmışsa fırsatçı biçimde alınır.
    oran_benzerlik    = ayarlar.al("benzerlik_orani")
    oran_kelime       = ayarlar.al("kelime_eslesme_orani")

    ZORUNLU_ALANLAR      = ("aciklama", "yayinevi", "isbn", "sayfa", "tarih")
    ALANLAR_TAMAMLANMALI = ZORUNLU_ALANLAR + ("cevirmen", "orijinal_ad")

    birlesik:   dict | None = None
    ilk_kaynak: str | None  = None

    for func, kaynak_adi in _aktif_kaynaklar():
        if birlesik and not any(not birlesik.get(alan) for alan in ZORUNLU_ALANLAR):
            break  # Kart zaten yeterince dolu — daha fazla kaynağa gerek yok
        if not http.kaynak_aktif_mi(kaynak_adi):
            logger.debug("⛔ %s geçici olarak atlandı (sağlık).", kaynak_adi)
            continue
        await asyncio.sleep(0.5)
        sonuc = await _run(func, temiz_ad)
        if not sonuc:
            continue
        logger.debug("%s buldu: %s", kaynak_adi, (sonuc.get("baslik") or "")[:40])
        if not sonucu_kontrol_et(temiz_ad, sonuc, manuel_mod, is_isbn):
            logger.debug("%s eşleşme yetersiz.", kaynak_adi)
            continue

        if birlesik is None:
            birlesik   = sonuc
            ilk_kaynak = kaynak_adi
        else:
            # Sonraki kaynak başka bir kitabı bulmuş olabilir (manuel
            # modda sonucu_kontrol_et her sonucu kabul eder) — asıl
            # sonuçla aynı kitap değilse eksik alanlar ondan alınmaz.
            if not _ayni_kitap_mi(birlesik, sonuc, _isbn_temiz(birlesik)):
                continue
            eklenen = [alan for alan in ALANLAR_TAMAMLANMALI
                       if sonuc.get(alan) and not birlesik.get(alan)]
            for alan in eklenen:
                birlesik[alan] = sonuc[alan]
            if eklenen:
                birlesik["guncellendi"] = True
                katki_ekle(birlesik, kaynak_adi, sonuc.get("link"))
                logger.info("%s eksik alanları tamamladı: %s", kaynak_adi, ", ".join(eklenen))

    if birlesik:
        if not birlesik.get("aciklama") or len(birlesik.get("aciklama") or "") < 50:
            await aciklama_tamamla(birlesik)
        return birlesik, ilk_kaynak

    return None, None
