"""
scrapers/__init__.py
--------------------
Tüm scraper modüllerini tek noktadan dışa aktarır.

Yeni bir scraper eklemek için:
  1. scrapers/ altına yeni dosyayı oluştur.
  2. Buraya import ekle.
  3. arama.py'deki OTOMATIK_KAYNAKLAR veya DIREKT_URL_KAYNAKLAR listesine ekle.
"""

from kitap_botu.scrapers import (
    kitapyurdu,
    binkitap,
    amazon,
    goodreads,
    idefix,
    bkm,
    storytel,
    marti,
    open_library,
)

__all__ = [
    "kitapyurdu",
    "binkitap",
    "amazon",
    "goodreads",
    "idefix",
    "bkm",
    "storytel",
    "marti",
    "open_library",
]
