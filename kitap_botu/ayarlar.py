"""
ayarlar.py
----------
Çalışma zamanında değiştirilebilen bot ayarları.

config.py sabitler içerir (başlangıçta bir kez okunur).
ayarlar.py ise Telegram komutlarıyla anlık değiştirilebilen
ayarları thread-safe biçimde tutar ve diske (ayarlar.json) kaydeder.

Telegram'dan erişim:
    from kitap_botu import ayarlar
    ayarlar.al("gecmis_tarama")
    ayarlar.guncelle("benzerlik_orani", 0.4)
"""

import json
import threading
from pathlib import Path

from kitap_botu.logger import get_logger

logger = get_logger(__name__)

_DOSYA = Path("ayarlar.json")
_lock  = threading.Lock()

# ---------------------------------------------------------------------------
# Varsayılan değerler
# ---------------------------------------------------------------------------
_VARSAYILANLAR: dict = {
    # Tarama
    "gecmis_tarama":    False,
    "zorla_guncelleme": False,
    "tarama_limiti":    None,   # None = tüm kanal

    # Eşleşme
    "benzerlik_orani":      0.35,
    "kelime_eslesme_orani": 0.65,

    # Kaynak sırası ve aktiflik
    # Liste sırası öncelik sırasıdır.
    "kaynak_sirasi": ["Kitapyurdu", "1000Kitap", "BKM Kitap", "Goodreads", "Amazon TR", "Google Arama"],
    "pasif_kaynaklar": [],      # Bu listedeki kaynaklar atlanır

    # Goodreads davranışı
    "goodreads_zenginlestir": True,  # Her başarılı aramadan sonra GR çalışsın mı?

    # Evrensel kaynak (maymuncuk) — hiç kayıtlı olmayan bir sitenin linki
    # paylaşıldığında JSON-LD/meta veri varsa otomatik çekmeyi dener.
    "evrensel_kaynak_aktif": True,

    # Bilgi kartı
    "kart_goster_isbn":     True,
    "kart_goster_sayfa":    True,
    "kart_goster_tarih":    True,
    "kart_goster_yayinevi": True,
}

# Kaldırılmış kaynaklar: kullanıcının kayıtlı ayarlarında adı kalmış olsa bile
# sıradan/pasif listesinden ayıklanır (aksi hâlde her aramada "eşleşme
# bulunamadı" uyarısı verirdi).
_KALDIRILAN_KAYNAKLAR = {"Hardcover", "Google Books", "İdefix"}

_ayarlar: dict = {}


def _yukle() -> None:
    global _ayarlar
    with _lock:
        if _DOSYA.exists():
            try:
                okunan = json.loads(_DOSYA.read_text(encoding="utf-8"))
                _ayarlar = {**_VARSAYILANLAR, **okunan}
                # Yeni eklenen sabit kaynaklar
                # var olan kullanıcıların kaydedilmiş kaynak_sirasi listesinde
                # otomatik olarak GÖRÜNMEZ — çünkü okunan["kaynak_sirasi"]
                # yukarıdaki merge'de _VARSAYILANLAR'ın üzerine yazar. Yeni
                # varsayılan kaynakları, mevcut sırayı/pasif seçimlerini
                # bozmadan sona ekleyerek bu göçü otomatikleştiriyoruz.
                mevcut_sirasi = list(_ayarlar.get("kaynak_sirasi") or [])
                for yeni_kaynak in _VARSAYILANLAR["kaynak_sirasi"]:
                    if yeni_kaynak not in mevcut_sirasi:
                        mevcut_sirasi.append(yeni_kaynak)
                _ayarlar["kaynak_sirasi"] = [k for k in mevcut_sirasi if k not in _KALDIRILAN_KAYNAKLAR]
                _ayarlar["pasif_kaynaklar"] = [k for k in (_ayarlar.get("pasif_kaynaklar") or [])
                                               if k not in _KALDIRILAN_KAYNAKLAR]
                logger.info("Ayarlar yüklendi: %s", _DOSYA)
                return
            except Exception:
                logger.warning("Ayarlar dosyası okunamadı, varsayılanlar kullanılıyor", exc_info=True)
        _ayarlar = dict(_VARSAYILANLAR)


def _kaydet() -> None:
    try:
        _DOSYA.write_text(json.dumps(_ayarlar, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        logger.exception("Ayarlar kaydedilemedi")


def al(anahtar: str, varsayilan=None):
    """Ayar değerini döndürür."""
    with _lock:
        return _ayarlar.get(anahtar, _VARSAYILANLAR.get(anahtar, varsayilan))


def guncelle(anahtar: str, deger) -> None:
    """Ayarı günceller ve diske kaydeder."""
    with _lock:
        _ayarlar[anahtar] = deger
        _kaydet()
    logger.info("Ayar güncellendi: %s = %r", anahtar, deger)


def hepsini_al() -> dict:
    with _lock:
        return dict(_ayarlar)


def sifirla(anahtar: str) -> None:
    """Tek bir ayarı varsayılanına döndürür."""
    with _lock:
        _ayarlar[anahtar] = _VARSAYILANLAR[anahtar]
        _kaydet()


def tumu_sifirla() -> None:
    """Tüm ayarları varsayılana döndürür."""
    with _lock:
        _ayarlar.clear()
        _ayarlar.update(_VARSAYILANLAR)
        _kaydet()
    logger.info("Tüm ayarlar sıfırlandı.")


# Modül yüklendiğinde ayarları oku
_yukle()

# ---------------------------------------------------------------------------
# Dinamik kaynak ve tür yönetimi
# ---------------------------------------------------------------------------

def kaynak_ekle(ad: str, domain: str, oncelik: int = None) -> None:
    """
    Yeni bir scraper kaynağı ayarlara ekler.
    ad      : "Kaynak Adı" (görünen ad)
    domain  : "site.com" (URL eşleştirme için)
    oncelik : Kaynak sırasındaki pozisyon (0=en önce, None=sona ekle)
    """
    with _lock:
        # Kaynak sırasına ekle
        sirasi = list(_ayarlar.get("kaynak_sirasi", []))
        if ad not in sirasi:
            if oncelik is not None:
                sirasi.insert(oncelik, ad)
            else:
                sirasi.append(ad)
            _ayarlar["kaynak_sirasi"] = sirasi

        # Domain→ad eşlemesini sakla
        dinamik = _ayarlar.get("dinamik_kaynaklar", {})
        dinamik[domain] = ad
        _ayarlar["dinamik_kaynaklar"] = dinamik
        _kaydet()
    logger.info("Yeni kaynak eklendi: %s → %s", ad, domain)


def kaynak_sil(ad: str) -> bool:
    """Kaynağı sıra ve eşlemelerden kaldırır."""
    with _lock:
        sirasi = list(_ayarlar.get("kaynak_sirasi", []))
        if ad in sirasi:
            sirasi.remove(ad)
            _ayarlar["kaynak_sirasi"] = sirasi
        dinamik = _ayarlar.get("dinamik_kaynaklar", {})
        silindi = False
        for k, v in list(dinamik.items()):
            if v == ad:
                del dinamik[k]
                silindi = True
        _ayarlar["dinamik_kaynaklar"] = dinamik
        _kaydet()
    return silindi


def dinamik_kaynaklar() -> dict:
    """domain → ad eşlemesini döndürür."""
    with _lock:
        return dict(_ayarlar.get("dinamik_kaynaklar", {}))


def tur_ekle(ingilizce: str, turkce: str) -> None:
    """Tür çevirisi ekler veya günceller."""
    with _lock:
        turler = dict(_ayarlar.get("ozel_tur_cevirisi", {}))
        turler[ingilizce] = turkce
        _ayarlar["ozel_tur_cevirisi"] = turler
        _kaydet()
    logger.info("Tür çevirisi eklendi: %s → %s", ingilizce, turkce)


def tur_sil(ingilizce: str) -> bool:
    """Özel tür çevirisini kaldırır."""
    with _lock:
        turler = dict(_ayarlar.get("ozel_tur_cevirisi", {}))
        if ingilizce in turler:
            del turler[ingilizce]
            _ayarlar["ozel_tur_cevirisi"] = turler
            _kaydet()
            return True
    return False


def tum_tur_cevirileri() -> dict:
    """Hem yerleşik hem özel tür çevirilerini döndürür."""
    from kitap_botu.metin.tur_cevirisi import TUR_CEVIRI
    with _lock:
        ozel = dict(_ayarlar.get("ozel_tur_cevirisi", {}))
    return {**TUR_CEVIRI, **ozel}  # özel, yerleşiği ezer
