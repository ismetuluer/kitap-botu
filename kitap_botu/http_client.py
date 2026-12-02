"""
http_client.py
--------------
HTTP istek altyapısı ve scraper sağlık monitörü.

Neden yeni session / scraper örneği?
  requests.Session thread-safe değildir. Thread havuzundan eş zamanlı
  çağrılar aynı session'ı paylaşırsa race condition oluşur. Her çağrıda
  yeni bir örnek oluşturmak bunu önler.
"""

import threading
import requests
from datetime import datetime, timedelta

from kitap_botu.config import (
    HTTP_HEADERS, HTTP_TIMEOUT,
    MAKS_ARDISIK_HATA, DONDURMA_DAKIKA,
)
from kitap_botu.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# CloudScraper opsiyonel
# ---------------------------------------------------------------------------
try:
    import cloudscraper as _cs
    _HAS_SCRAPER = True
    logger.info("Cloudscraper kullanılabilir.")
except ImportError:
    _HAS_SCRAPER = False
    logger.warning("Cloudscraper bulunamadı — standart requests kullanılacak.")


def _yeni_session(ek_headers: dict | None = None):
    s = requests.Session()
    s.headers.update(HTTP_HEADERS)
    if ek_headers:
        s.headers.update(ek_headers)
    return s


def get(url: str, headers: dict | None = None, timeout: int = HTTP_TIMEOUT):
    """
    Thread-safe HTTP GET isteği.
    CloudScraper varsa onu, yoksa requests.Session kullanır.
    """
    if _HAS_SCRAPER:
        scraper = _cs.create_scraper(
            browser={"browser": "chrome", "platform": "windows", "desktop": True}
        )
        if headers:
            scraper.headers.update(headers)
        return scraper.get(url, timeout=timeout)
    sess = _yeni_session(headers)
    return sess.get(url, timeout=timeout)


# ---------------------------------------------------------------------------
# Scraper Sağlık Monitörü
# ---------------------------------------------------------------------------
_saglik: dict[str, dict] = {}
_saglik_lock = threading.Lock()


def kaynak_basarili(kaynak: str) -> None:
    """Başarılı istekten sonra hata sayacını sıfırlar."""
    with _saglik_lock:
        _saglik[kaynak] = {"hata": 0, "devre_disi_kadar": None}


def kaynak_hatali(kaynak: str) -> None:
    """Hata sayacını artırır; eşik aşılırsa kaynağı dondurur."""
    with _saglik_lock:
        bilgi = _saglik.get(kaynak, {"hata": 0, "devre_disi_kadar": None})
        bilgi["hata"] += 1
        simdi = datetime.now()
        dd    = bilgi.get("devre_disi_kadar")
        # DÜZELTİLDİ: Kaynak zaten donmuşken gelen her yeni hata süreyi
        # yeniden uzatıp aynı uyarıyı tekrar basıyordu (log'da binlerce
        # "2734 ardışık hata" satırı, 5 MB'lık log şişmesi). Artık yalnızca
        # donma ANINDA (ya da süre dolup kaynak yine hata verince) bir kez
        # uyarı yazılır.
        if bilgi["hata"] >= MAKS_ARDISIK_HATA and not (dd and simdi < dd):
            bilgi["devre_disi_kadar"] = simdi + timedelta(minutes=DONDURMA_DAKIKA)
            logger.warning(
                "⛔ %s: %d ardışık hata — %d dk devre dışı.",
                kaynak, bilgi["hata"], DONDURMA_DAKIKA,
            )
        _saglik[kaynak] = bilgi


def kaynak_aktif_mi(kaynak: str) -> bool:
    """Kaynağın şu an kullanılabilir olup olmadığını döndürür."""
    with _saglik_lock:
        bilgi = _saglik.get(kaynak)
        if not bilgi:
            return True
        dd = bilgi.get("devre_disi_kadar")
        return not (dd and datetime.now() < dd)


def saglik_raporu() -> dict[str, dict]:
    """Tüm kaynakların anlık sağlık bilgisini döndürür."""
    with _saglik_lock:
        return {k: dict(v) for k, v in _saglik.items()}
