"""
metin/tur_cevirisi.py
---------------------
Kitap türü çeviri tabloları ve filtre fonksiyonu.

tur_cevir_ve_filtrele:
  - İngilizce tür adlarını Türkçeye çevirir (büyük/küçük harf duyarsız).
  - Sesli kitap, audiobook gibi alakasız türleri eler.
  - 12 karakterden uzun türleri eler (istisna listesi hariç).
  - En fazla 5 tür döndürür, hashtag (#) formatında.
"""

import re

from kitap_botu.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Yasaklı türler (scraper sonuçlarından dışlanır)
# ---------------------------------------------------------------------------
YASAKLI_TURLER: list[str] = [
    "audiobook", "audible", "sesli kitap", "audio", "cd", "kaset",
    "ebooks", "bookclub", "book club",
]

# ---------------------------------------------------------------------------
# Uzun tür istisnaları (12 karakter üzerindeyken filtrelenmez)
# ---------------------------------------------------------------------------
UZUN_TUR_ISTISNALARI: list[str] = [
    "historical fiction", "science fiction", "artificial intelligence",
    "tarihsel kurgu", "bilim kurgu", "yapay zeka",
    "historicalfiction", "sciencefiction", "artificialintelligence",
    "magicalrealism", "BüyülüGerçeklik", "MerakUyandırıcı",
    "KişiselGelişim", "NobelÖdüllü", "GençYetişkin", "HayattaKalma",
    "MedyaUyarlaması", "TarihselKurgu", "ŞehirKültürü",
    "KendineYeterlilik", "BilimTeknoloji",
]

# ---------------------------------------------------------------------------
# Çeviri sözlüğü
# ---------------------------------------------------------------------------
TUR_CEVIRI: dict[str, str] = {
    "MagicalRealism": "BüyülüGerçeklik",    "Magic": "Büyü",
    "ShortStories": "KısaÖyküler",          "Fiction": "Kurmaca",
    "Historical Fiction": "TarihselKurgu",   "HistoricalFiction": "TarihselKurgu",
    "Economics": "Ekonomi",                  "Nonfiction": "Kurgudışı",
    "Politics": "Politika",                  "History": "Tarih",
    "Business": "İş",                        "Literature": "EdebiRoman",
    "Art": "Sanat",                          "Mystery": "Gizem",
    "Thriller": "Gerilim",                   "Crime": "Polisiye",
    "Suspense": "MerakUyandırıcı",           "Fantasy": "Fantastik",
    "SpaceOpera": "UzayOperası",             "Novels": "Roman",
    "Romance": "Aşk",                        "YoungAdult": "GençYetişkin",
    "Psychology": "Psikoloji",               "Addiction": "Bağımlılık",
    "Health": "Sağlık",                      "SelfHelp": "KişiselGelişim",
    "Horror": "Korku",                       "Technology": "Teknoloji",
    "Asia": "UzakDoğu",                      "Classics": "Klasikler",
    "Adventure": "Macera",                   "Race": "Irksal",
    "Adult": "Yetişkin",                     "Survival": "HayattaKalma",
    "NobelPrize": "NobelÖdüllü",             "TrueCrime": "GerçekSuç",
    "Feminism": "Feminizm",                  "MiddleEast": "OrtaDoğu",
    "Poetry": "Şiir",                        "Philosophy": "Felsefe",
    "Parenting": "Ebeveynlik",               "Education": "Eğitim",
    "Detective": "Dedektiflik",              "Mythology": "Mitoloji",
    "Biography": "Biyografi",               "Music": "Müzik",
    "Criticism": "Eleştiri",                "MediaTieIn": "MedyaUyarlaması",
    "Espionage": "Casusluk",                "War": "Savaş",
    "Erotica": "Erotik",                    "Smut": "Müstehcen",
    "Dark": "Karanlık",                     "Essays": "Deneme",
    "Historical": "Tarihsel",              "Contemporary": "Çağdaş",
    "Friendship": "Dostluk",               "Memoir": "Anı",
    "HugoAwards": "HugoÖdüllü",            "Aliens": "Uzaylılar",
    "Science": "Bilim",                     "Sociology": "Sosyoloji",
    "Religion": "Din",                      "Academic": "Akademik",
    "Family": "Aile",                       "Theory": "Kuram",
    "Finance": "Finans",                    "Cities": "ŞehirKültürü",
    "Prehistory": "TarihÖncesi",            "ChickLit": "PembeRoman",
    "Childrens": "Çocuk",                   "Comics": "ÇizgiRoman",
    "GraphicNovels": "GrafikRoman",         "ScienceFiction": "BilimKurgu",
    "Spirutuality": "Spiritüel",            "Sports": "Spor",
    "Travel": "Gezi",                       "Anthologies": "Antoloji",
    "Diary": "Günlük",                      "Animals": "Hayvanlar",
    "Aviation": "Havacılık",               "ArtificialIntelligence": "YapayZeka",
    "Equality": "Eşitlik",                  "Drugs": "Uyuşturucu",
    "FamilyDrama": "AileDraması",           "FamilyLife": "AileHayatı",
    "Football": "Futbol",                   "Justice": "Adalet",
    "legal": "Hukuk",                       "Love": "Aşk",
    "Medical": "Medikal",                   "Meditation": "Meditasyon",
    "Pornography": "Pornografi",            "Relationships": "İlişkiler",
    "Renaissance": "Rönesans",              "Sexuality": "Cinsellik",
    "SerialKiller": "SeriKatil",            "SelfEsteem": "Özgüven",
    "SelfReliance": "KendineYeterlilik",    "Singularity": "Tekillik",
    "Sleuth": "AmatörDedektif",             "Soccer": "Futbol",
    "Social": "Sosyal",                     "Space": "Uzay",
    "Stem": "BilimTeknoloji",               "Surreal": "Sürreal",
    "Teaching": "Öğretim",                 "Womens": "Kadın",
    "Vampire": "Vampir",                    "Zombie": "Zombi",
    "Wildlife": "VahşiYaşam",              "Testbooks": "SoruBankası",
    "Transport": "Ulaşım",                 "Tsars": "Çarlık",
    "Urban": "ŞehirYaşamı",               "Wholesome": "İyiHissettiren",
    "Witchcraft": "Büyücülük",             "TimeTravel": "ZamandaYolculuk",
    "Cozy": "İyiHissettiren",              "Retellings": "YenidenYorumlama",
    "Gothic": "Gotik",                     "Dystopia": "Distopya",
    "Utopia": "Ütopya",                    "Occult": "Ezoterik",
    "Turkish": "YerliEdebiyat",            "Comedy": "Komedi",
    "Satire": "Hiciv",                     "Humor": "Mizah",
    "School": "Okul",                      "Westerns": "VahşiBatı",
    "ArtHistory": "SanatTarihi",           "Reference": "Referans",
    "Biology": "Biyoloji",                 "Chemistry": "Kimya",
    "Geology": "Jeoloji",                  "Meteorology": "Meteoroloji",
    "Astronomy": "Astronomi",              "Astrophysics": "Astrofizik",
    "Oceanography": "Oşinografi",          "Mathematics": "Matematik",
    "Maths": "Matematik",                  "Statistics": "İstatistik",
    "Engineering": "Mühendislik",          "Robotics": "Robotik",
    "Aerospace": "Havacılık",              "Medicine": "Tıp",
    "Anatomy": "Anatomi",                  "Genetics": "Genetik",
    "Neuroscience": "Nörobilim",           "Microbiology": "Mikrobiyoloji",
    "Ecology": "Ekoloji",                  "Logic": "Mantık",
    "Archaeology": "Arkeoloji",            "Genomics": "Genomik",
}


def tur_cevir_ve_filtrele(tur_listesi: list[str]) -> str | None:
    """
    Ham tür listesini alır; filtreler, çevirir ve
    en fazla 5 hashtag döndürür.

    Büyük/küçük harf duyarsız arama.
    Özel tür çevirileri (ayarlar.py) yerleşiği ezer.
    """
    if not tur_listesi:
        return None

    # Özel tür çevirilerini de dahil et
    try:
        from kitap_botu import ayarlar as _ayarlar
        _ozel = dict(_ayarlar.al("ozel_tur_cevirisi") or {})
        _ceviri = {**TUR_CEVIRI, **_ozel}
    except Exception:
        _ceviri = TUR_CEVIRI

    formatted: list[str] = []
    for g in tur_listesi:
        raw = g.strip()
        if not raw:
            continue
        if any(banned in raw.lower() for banned in YASAKLI_TURLER):
            continue

        # DÜZELTME: Bazı siteler (örn. 1000kitap.com) tür adını parantez
        # içi bir eş anlamlı/alt tür ile birlikte verir, örn.
        # "Hikaye (Öykü)". Önceden bu parantez hiç temizlenmiyordu ve
        # sonuçta "#Hikaye(Öykü)" gibi bozuk bir hashtag üretiliyordu.
        # Artık: parantez içeriği ayrı bir tür adayı olarak ayrılır
        # (örn. "Hikaye" ve "Öykü" ayrı ayrı işlenir), böylece ikisi de
        # (çeviri sözlüğünde varsa) doğru hashtag'e dönüşebilir.
        parca_listesi = [raw]
        parantez_eslesme = re.search(r"^(.*?)\s*\(([^)]+)\)\s*$", raw)
        if parantez_eslesme:
            parca_listesi = [parantez_eslesme.group(1).strip(),
                              parantez_eslesme.group(2).strip()]

        for parca in parca_listesi:
            if not parca:
                continue

            # Çeviri denemeleri (büyük/küçük harf toleranslı)
            translated = (
                _ceviri.get(parca)
                or _ceviri.get(parca.replace(" ", ""))
                or _ceviri.get(parca.title())
                or _ceviri.get(parca.title().replace(" ", ""))
                or parca
            )

            # DÜZELTME: Yalnızca boşluk değil, hashtag'i bozacak TÜM
            # noktalama işaretleri (parantez, virgül, tire, nokta vb.)
            # temizlenir.
            clean = re.sub(r"[^\wÇĞİÖŞÜçğıöşü]", "", translated)
            if not clean:
                continue

            is_exception = any(exc.lower() in clean.lower() for exc in UZUN_TUR_ISTISNALARI)
            if len(clean) > 12 and not is_exception:
                continue

            tag = f"#{clean}"
            if tag not in formatted:
                formatted.append(tag)
            if len(formatted) >= 5:
                break
        if len(formatted) >= 5:
            break

    return " ".join(formatted) if formatted else None
