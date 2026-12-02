"""
metin/benzerlik.py
------------------
Metin eşleşme ve benzerlik algoritmaları.

  - benzerlik_orani    : difflib SequenceMatcher tabanlı karakter benzerliği.
  - kelime_kumesi_orani: Kesişim / aranan_kelime_sayısı (Jaccard-like).
  - eslesme_skoru      : İki ölçütü ağırlıklı ortalamaya çevirir (0–1).
  - sonucu_kontrol_et  : Kaynak sonucunun arama terimiyle yeterince
                         eşleşip eşleşmediğini belirler.
"""

import difflib
import re

from kitap_botu.config import BENZERLIK_ORANI, KELIME_ESLESME_ORANI
from kitap_botu.metin.turkce import turkce_kucult


def benzerlik_orani(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, turkce_kucult(a), turkce_kucult(b)).ratio()


def kelime_kumesi_orani(aranan: str, bulunan: str) -> float:
    if not aranan or not bulunan:
        return 0.0
    def _token(text: str) -> set[str]:
        return set(re.findall(r"\w+", turkce_kucult(text)))
    a_set = _token(aranan)
    b_set = _token(bulunan)
    if not a_set:
        return 0.0
    return len(a_set & b_set) / len(a_set)


def eslesme_skoru(aranan: str, bulunan_tam: str) -> float:
    """
    Karakter benzerliği ve kelime kümesi oranını
    ağırlıklı ortalama ile birleştirir (0–1).
    """
    seq  = benzerlik_orani(aranan, bulunan_tam)
    kume = kelime_kumesi_orani(aranan, bulunan_tam)
    return 0.4 * seq + 0.6 * kume


def sonucu_kontrol_et(
    temiz_ad: str,
    sonuc: dict,
    manuel_mod: bool = False,
    is_isbn: bool = False,
) -> bool:
    """
    Bir scraper sonucunun arama terimiyle eşleşip eşleşmediğine karar verir.

    ISBN modunda: dönen kayıttaki ISBN'in arama ISBN'iyle bire bir eşleşmesi beklenir.
    Manuel modda: sonuç doğrudan kabul edilir.
    Normal modda: başlık içerme veya benzerlik eşikleri kontrol edilir.
    """
    if not sonuc:
        return False

    if is_isbn:
        gelen = re.sub(r"[^\d]", "", sonuc.get("isbn", "") or "")
        return bool(gelen) if manuel_mod else (temiz_ad == gelen)

    if manuel_mod:
        return True

    aranan   = turkce_kucult(temiz_ad)
    bulunan  = turkce_kucult(sonuc.get("baslik", "") or "")
    if bulunan in aranan or aranan in bulunan:
        return True

    bulunan_tam = f"{sonuc.get('baslik', '')} {sonuc.get('yazar', '')}"
    return (
        benzerlik_orani(temiz_ad, bulunan_tam)   >= BENZERLIK_ORANI
        or kelime_kumesi_orani(temiz_ad, bulunan_tam) >= KELIME_ESLESME_ORANI
    )
