"""
metin/temizleme.py
------------------
Genel metin temizleme ve normalleştirme araçları.

  - metin_duzelt   : HTML taglerini soyar, encoding bozukluklarını giderir,
                     tek satıra sıkıştırır.
  - aciklama_duzelt: metin_duzelt'in satır sonlarını koruyan versiyonu.
  - metni_temizle  : Dosya adından arama terimi üretir (gürültü kelimelerini
                     çıkarır, tire ayrımını ayrıştırır, ISBN tespiti yapar).
  - basit_bilgi_cikar: Dosya adından yazar + başlık tahmini üretir.
  - isbn_bul       : Ham metinden ISBN-13 çeker.
"""

import html
import re

from bs4 import BeautifulSoup
import ftfy

from kitap_botu.logger import get_logger
from kitap_botu.metin.turkce import turkce_kucult, turkce_baslik

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Gürültü kelimeleri (dosya adlarından temizlenir)
# ---------------------------------------------------------------------------
GURULTU_KELIMELERI: list[str] = [
    "yayınları", "yayınevi", "yayıncılık", "yayın", "kitabevi", "kitaplığı",
    "can yayınları", "can yayın", "remzi kitabevi", "remzi yayınları",
    "bilgi yayınevi", "bilgi yayınları", "dost kitabevi", "dost yayınları",
    "nesin yayınevi", "nesin vakfı", "nesin yayınları", "say yayınları",
    "oda yayınları", "cem yayınevi", "cem yayınları", "imge kitabevi",
    "sel yayıncılık", "sel yayınları", "iletişim yayınları", "metis yayınları",
    "ayrıntı yayınları", "kırmızı kedi", "doğan kitap", "iş bankası",
    "türkiye iş bankası", "yapı kredi", "kültür yayınları", "kredi yayınları",
    "yky yayınları", "martı yayınları", "pegasus yayınları", "ithaki yayınları",
    "altın kitaplar", "ötüken neşriyat", "yky", "timaş", "goa", "aprıl",
    "bütün eserleri", "toplu eserler", "seçme eserler", "tüm eserleri",
    "bütün öyküleri", "toplu öyküler", "tüm öyküleri", "bütün öyküler",
    "toplu şiirler", "bütün şiirleri", "tüm şiirleri", "bütün şiirler",
    "toplu masallar", "bütün masallar", "tüm masallar",
    "toplu oyunlar", "bütün oyunları",
    "modern klasikler", "hasan ali yücel", "dünya klasikleri",
    "türk klasikleri", "klasikler", "serisi", "dizisi",
    "cilt", "baskı", "türkçesi", "çeviri",
    "bls", "pdf", "epub", "okunmadı", "tam metin",
]

_GENEL_EKLER_RE = re.compile(
    r"\b\w+\s+(yayınları|yayınevi|yayıncılık|yayın|kitabevi|edebiyat)\b"
)


# ---------------------------------------------------------------------------
# Temel temizleyiciler
# ---------------------------------------------------------------------------

def metin_duzelt(metin) -> str:
    """
    HTML taglerini soyar, encoding sorunlarını (ftfy) giderir,
    birden fazla boşluğu tek boşluğa indirger. Tek satır döndürür.
    """
    if not metin:
        return ""
    metin = str(metin)
    try:
        if "<" in metin and ">" in metin:
            metin = BeautifulSoup(metin, "html.parser").get_text(separator=" ")
    except Exception:
        logger.debug("metin_duzelt HTML hatası", exc_info=True)
    metin = html.unescape(metin)
    metin = ftfy.fix_text(metin)
    return re.sub(r"\s+", " ", metin).strip()


def aciklama_duzelt(metin) -> str | None:
    """
    HTML taglerini soyar ama satır sonlarını korur.
    Kitapyurdu dışındaki kaynaklar için açıklama metni bu fonksiyondan geçer.
    """
    if not metin:
        return None
    metin = str(metin)
    try:
        if "<" in metin and ">" in metin:
            metin = BeautifulSoup(metin, "html.parser").get_text(separator="\n")
    except Exception:
        logger.debug("aciklama_duzelt HTML hatası", exc_info=True)
    metin = html.unescape(metin)
    metin = ftfy.fix_text(metin)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in metin.splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines) if lines else None


def isbn_bul(text: str) -> str | None:
    """Ham metinden ilk ISBN-13 (978...) örüntüsünü çeker."""
    if not text:
        return None
    m = re.search(r"978[\d-]{10,14}", text)
    return m.group(0).replace("-", "").replace(" ", "") if m else None


# ---------------------------------------------------------------------------
# Dosya adı → arama terimi
# ---------------------------------------------------------------------------

def metni_temizle(metin: str, manuel_mod: bool = False) -> str:
    """
    Dosya adını ya da kullanıcı metnini arama terimine dönüştürür.

    - ISBN tespit edilirse doğrudan döndürür.
    - Gürültü kelimeleri, teknik etiketler, parantez içleri temizlenir.
    - manuel_mod=False: dosya adı işleme kuralları (tire ayrımı vb.) uygulanır.
    - manuel_mod=True : kullanıcı girişi olarak işlenir, daha az müdahale.
    """
    # ISBN kontrolü
    saf = re.sub(r"[^\d]", "", metin)
    if len(saf) in (10, 13) and re.match(r"^[\d\-\sX]+$", metin.strip(), re.IGNORECASE):
        return saf

    temiz = turkce_kucult(metin)

    if not manuel_mod:
        temiz = temiz.replace(".pdf", "").replace(".epub", "")
        temiz = re.sub(r"\b(19|20)\d{2}\b", "", temiz)

    # Teknik etiketler
    temiz = re.sub(r"-km$", "", temiz)
    temiz = re.sub(r"(\[|\(|\{|_|-|\s)+(cs|ham|bls)(\]|\)|\}|\b)", "", temiz)
    temiz = temiz.replace("_okunmadı", "").replace("_okunmadi", "")

    # Parantez içlerini sil
    temiz = re.sub(r"\(.*?\)", "", temiz)
    temiz = re.sub(r"\[.*?\]", "", temiz)
    temiz = re.sub(r"\{.*?\}", "", temiz)
    temiz = temiz.replace("_", " ")

    # Gürültü kelimeleri
    for kelime in GURULTU_KELIMELERI:
        pattern = r"\b" + re.escape(kelime) + r"(\s+\d+)?\b"
        temiz = re.sub(pattern, "", temiz)
    temiz = _GENEL_EKLER_RE.sub("", temiz)

    if not manuel_mod:
        parcalar = temiz.split("-")
        if len(parcalar) >= 3:
            temiz = " ".join(f"{parcalar[0]} {parcalar[-1]}".split())
        else:
            temiz = temiz.replace("-", " ")
        temiz = re.sub(r"\s+\d+$", "", temiz)
    else:
        # DÜZELTİLDİ: Kullanıcı mesaja "Yazar - Kitap Adı" gibi bir tire
        # ile ayrılmış metin yapıştırdığında, tire OLDUĞU GİBİ arama
        # terimine karışıyordu (örn. "andreas kappeler - rus tarihi").
        # Bu, Kitapyurdu gibi bazı kaynaklarda aramayı SIFIR sonuca
        # düşürüyordu — aynı kitap, dosya adından (otomatik mod, tire
        # boşluğa çevriliyor) arandığında sorunsuz bulunuyordu. Yalnızca
        # BOŞLUKLARLA ÇEVRİLİ tireler (kelime ayıracı olarak kullanılan)
        # boşluğa çevrilir; "e-kitap" gibi bitişik tireler dokunulmadan
        # kalır — manuel modun "daha az müdahale" ilkesi korunur.
        temiz = re.sub(r"\s+-\s+", " ", temiz)

    return " ".join(temiz.split())


def basit_bilgi_cikar(metin: str) -> dict:
    """
    İnternet araması başarısız olduğunda dosya adından
    kaba bir yazar + başlık tahmini üretir.
    """
    temiz = metin.replace(".pdf", "").replace(".epub", "").replace("_", " ")
    parcalar = temiz.split("-")
    yazar = "Bilinmiyor"
    kitap = turkce_baslik(temiz)
    if len(parcalar) >= 2:
        yazar = turkce_baslik(parcalar[0].strip())
        kitap = turkce_baslik("-".join(parcalar[1:]).strip())
    return {"yazar": yazar, "baslik": kitap}
