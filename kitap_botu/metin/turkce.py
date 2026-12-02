"""
metin/turkce.py
---------------
Türkçe dile özgü metin dönüşüm araçları.

  - turkce_kucult  : I/İ ve ı/i sorununu çözerek küçük harf yapar.
  - turkce_baslik_yap : Her kelimenin ilk harfini Türkçe kurallarla büyütür.
  - turkce_baslik  : Teknik detayları temizler + başlık yazımı uygular.
  - yazar_adi_formatla : "A.r. Torre" → "A. R. Torre"
"""

import re


def turkce_kucult(metin: str) -> str:
    if not metin:
        return ""
    return metin.replace("I", "ı").replace("İ", "i").lower()


def turkce_baslik_yap(metin: str) -> str | None:
    if not metin:
        return None
    kucuk = turkce_kucult(metin)
    kelimeler = []
    for kelime in kucuk.split():
        if not kelime:
            continue
        ilk = kelime[0]
        if ilk == "i":
            ilk = "İ"
        elif ilk == "ı":
            ilk = "I"
        else:
            ilk = ilk.upper()
        kelimeler.append(ilk + kelime[1:])
    return " ".join(kelimeler)


_RE_PARANTEZ = re.compile(
    r"\s*\((?:Karton Kapak|Ciltli|İnce Kapak|Cep Boy|Büyük Boy"
    r"|Ciltli Kapak|Bez Ciltli|Bez Cilt|Sert Kapak|Özel Baskı|Tam Metin|Kutulu|Tek Baskı|Baskı Yok)\)",
    re.IGNORECASE,
)
_RE_TIRE = re.compile(
    r"\s*[-–—]\s*(?:Karton Kapak|Ciltli|İnce Kapak|Cep Boy|Büyük Boy"
    r"|Ciltli Kapak|Bez Ciltli|Bez Cilt|Sert Kapak|Özel Baskı|Tam Metin|Kutulu|Tek Baskı|Baskı Yok)\b",
    re.IGNORECASE,
)


def baslik_teknik_temizle(baslik: str) -> str | None:
    if not baslik:
        return None
    baslik = _RE_PARANTEZ.sub("", baslik)
    baslik = _RE_TIRE.sub("", baslik)
    return baslik.strip() or None


def turkce_baslik(metin) -> str | None:
    if not metin:
        return None
    return turkce_baslik_yap(baslik_teknik_temizle(str(metin)))


def yazar_adi_formatla(isim: str) -> str | None:
    if not isim:
        return None
    # "A.r." → "A. R."
    isim = re.sub(r"\.([a-z])\b", lambda m: f". {m.group(1).upper()}", isim)
    # "A.R." → "A. R."
    isim = re.sub(r"\.([A-Z])", r". \1", isim)
    return " ".join(isim.split())
