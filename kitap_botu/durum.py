"""
durum.py
--------
Anlık istatistik ve durum takibi.
Thread-safe: tüm yazma işlemleri Lock ile korunur.
"""

import threading
from datetime import datetime

_lock = threading.Lock()

_veri: dict = {
    "toplam_taranan": 0,
    "bulunan":        0,
    "bulunamayan":    0,
    "su_an_islenen":  "Bekleniyor...",
    "aktif_kanal_id": None,
    "islem_tipi":     "Boşta",
    "son_islem_zamani": datetime.now(),
}


def guncelle(**kwargs) -> None:
    """Durum bilgisini thread-safe olarak günceller."""
    with _lock:
        _veri.update(kwargs)
        _veri["son_islem_zamani"] = datetime.now()


def arttir(alan: str, miktar: int = 1) -> None:
    """Sayısal bir alanı thread-safe olarak artırır."""
    with _lock:
        _veri[alan] = _veri.get(alan, 0) + miktar
        _veri["son_islem_zamani"] = datetime.now()


def oku() -> dict:
    """Mevcut durumun bir kopyasını döndürür."""
    with _lock:
        return dict(_veri)
