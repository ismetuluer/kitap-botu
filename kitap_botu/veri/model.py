"""
veri/model.py
-------------
Veri modeli ve dosya durumu tespiti.

  - veri_kalibi   : Boş kitap veri şablonu döndürür.
  - durum_belirle : Dosya adından okunma/tarama durumu bilgisi çıkarır.
"""

import re


def veri_kalibi() -> dict:
    """
    Tüm scraper fonksiyonlarının doldurduğu standart veri şablonu.
    Yeni alan eklenirse buraya eklenmeli; diğer modüller otomatik devralır.
    """
    return {
        "baslik":     None,
        "yazar":      None,
        "aciklama":   None,
        "seri":       None,
        "yayinevi":   None,
        "cevirmen":   None,
        "orijinal_ad": None,
        "tarih":      None,
        "isbn":       None,
        "sayfa":      None,
        "link":       None,
        "turu":       None,
        "puan":       None,
        "oy_sayisi":  None,
    }


def durum_belirle(dosya_adi: str) -> str:
    """
    Dosya adındaki etiketlerden okunma / tarama durumunu çıkarır.

    EPUB:
      _okunmadı / _okunmadi  → "Okunmadı"
      storytel               → "Storytel, Orijinal"
      orj                    → "Orijinal"
      diğer                  → "Okundu"

    PDF:
      ham (belirli desende)  → "Ham Tarama"
      diğer                  → "Clear Scan"
    """
    ad = dosya_adi.lower()
    if ad.endswith(".epub"):
        if "okunmadı" in ad or "okunmadi" in ad:
            return "Okunmadı"
        if "storytel" in ad:
            return "Storytel, Orijinal"
        if "orj" in ad:
            return "Orijinal"
        return "Okundu"
    if ad.endswith(".pdf"):
        if re.search(r"(?:^|[\s_\-\(\[])ham[\s_\-\)\]]*\.pdf$", ad):
            return "Ham Tarama"
        return "Clear Scan"
    return "-"
