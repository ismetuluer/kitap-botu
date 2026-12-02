"""
veri/parser.py
--------------
Birden fazla scraper tarafından paylaşılan HTML ayrıştırma yardımcıları.
"""

import html
import json
import re
from datetime import datetime, timedelta

from bs4 import BeautifulSoup

from kitap_botu.config import PUAN_MIN_OY_SAYISI
from kitap_botu.logger import get_logger
from kitap_botu.metin.temizleme import metin_duzelt, aciklama_duzelt, isbn_bul
from kitap_botu.metin.turkce import turkce_baslik, baslik_teknik_temizle, turkce_kucult
from kitap_botu.metin.tur_cevirisi import tur_cevir_ve_filtrele
from kitap_botu.veri.model import veri_kalibi

logger = get_logger(__name__)

_AYLAR = ["Ocak","Şubat","Mart","Nisan","Mayıs","Haziran",
          "Temmuz","Ağustos","Eylül","Ekim","Kasım","Aralık"]

# 1000Kitap'ta scraper olmayan yazar rolleri — yazar sayılmaz
_YAZAR_OLMAYAN_ROLLER = {
    "editör", "editor", "kapak tasarım", "kapak tasarımı",
    "grafik tasarım", "grafik", "iç tasarım", "sayfa tasarım",
    "mizanpaj", "redaktör", "redaksiyon", "prova", "düzelti",
    "baskı", "yayın koordinatör", "koordinatör", "uygulama",
    "fotoğraf", "illustrasyon", "illüstrasyon", "resimleyen",
    "çeviri editör", "çeviri redaksiyon",
    # DÜZELTME: Bazı kitaplarda (örn. 1000kitap.com/kitap/gozlem--287007)
    # rol yalnızca sade "Tasarımcı" olarak geçiyor — önceki liste yalnızca
    # "kapak tasarım(ı)" / "grafik tasarım" gibi BİRLEŞİK kalıpları
    # tanıyordu, tek başına "tasarımcı" hiç kapsanmıyordu. Bu yüzden
    # örn. "Filiz Odabaş (Tasarımcı)" yanlışlıkla yazar sayılıp
    # kart üzerinde "Franz Kafka, Filiz Odabaş" gibi görünüyordu.
    "tasarımcı", "tasarım", "kapak", "dizgi", "son okuma",
}

# Yazar sayılacak özel roller (editör olmayan)
_YAZAR_SAYILAN_ROLLER = {"derleyici", "hazırlayan", "hazırlayan:"}

# ---------------------------------------------------------------------------
# Meta etiket çekimi
# ---------------------------------------------------------------------------

def extract_meta_tags(soup, data: dict) -> None:
    if not data["baslik"]:
        mt = soup.find("meta", property="og:title")
        if mt and mt.get("content", "").strip():
            data["baslik"] = metin_duzelt(mt.get("content"))

    if not data["aciklama"]:
        # DÜZELTİLDİ: og:description bazı sitelerde (örn. kitantik.com)
        # açıklama yerine yazar/marka adı gibi çok kısa, alakasız bir
        # metin içerebilir. Bu durumda eskiden hiç meta name="description"
        # denenmiyordu çünkü "or" zinciri ilk BULUNAN etiketi seçip
        # kilitliyordu, içeriği geçersiz olsa bile. Şimdi ikisi de
        # ayrı ayrı denenir, ilk GEÇERLİ olan kullanılır.
        def _gecerli_aciklama(md):
            if not md or not md.get("content", "").strip():
                return None
            desc = metin_duzelt(md.get("content"))
            gecersiz = (
                "okunma," in desc or "beğeni," in desc
                or len(desc) < 40
                or (" " not in desc.strip())  # tek kelime → muhtemelen isim
                # DÜZELTİLDİ: "Yazar: X | Çevirmen: Y | Sayfa: Z" gibi
                # yapılandırılmış mini-künye kalıbı (örn. puntokitap.com)
                # gerçek bir açıklama değildir; bu metin ayrıca
                # extract_yapisal_meta_description() tarafından ayrı
                # alanlara dağıtılır, açıklama olarak kullanılmamalı.
                or (desc.count("|") >= 2 and desc.count(":") >= 2)
            )
            return None if gecersiz else desc

        desc = _gecerli_aciklama(soup.find("meta", property="og:description"))
        if not desc:
            desc = _gecerli_aciklama(soup.find("meta", attrs={"name": "description"}))
        if desc:
            data["aciklama"] = desc

    mi = soup.find("meta", property="book:isbn") \
      or soup.find("meta", attrs={"name": "citation_isbn"})
    if mi and mi.get("content", "").strip():
        data["isbn"] = mi.get("content", "").replace("-", "")


def extract_yapisal_meta_description(soup, data: dict) -> None:
    """
    DÜZELTME: Bazı siteler (örn. puntokitap.com) meta name="description"
    alanına serbest metin açıklama yerine, dikey çizgiyle ayrılmış
    yapılandırılmış bir mini-künye yazar:
        "Yazar: Volker Kutscher | Çevirmen: Cem Sey | Dağ.Tar.: 09.05.25 | Sayfa: 550"

    extract_meta_tags() bu metni (kısa/kalıp-gibi olduğu için) açıklama
    olarak REDDEDER — doğru bir davranıştır, çünkü bu gerçek bir
    açıklama değildir. Ancak reddedilen bu metin aslında değerli
    yapılandırılmış veri içerir. Bu fonksiyon "Etiket: Değer" çiftlerini
    "|" ile ayırıp KEY_MAP üzerinden ilgili alanlara dağıtır.

    Kısaltılmış etiketler (örn. "Dağ.Tar." = Dağıtım Tarihi) için
    ayrıca birkaç yaygın kısaltma eşlemesi içerir.
    """
    md = soup.find("meta", attrs={"name": "description"})
    if not md or not md.get("content", "").strip():
        return
    icerik = md.get("content").strip()
    if "|" not in icerik or ":" not in icerik:
        return  # yapılandırılmış künye kalıbına benzemiyor

    KISALTMA_EK = {
        "dağ.tar.": "tarih", "dağıtım tarihi": "tarih", "basım tarihi": "tarih",
    }

    for parca in icerik.split("|"):
        if ":" not in parca:
            continue
        etiket_ham, _, deger_ham = parca.partition(":")
        deger_ham = deger_ham.strip()
        if not deger_ham:
            continue
        alan = _anahtar_bul_genel(etiket_ham, KISALTMA_EK)
        if not alan or data.get(alan):
            continue
        if alan == "isbn":
            deger_ham = deger_ham.replace("-", "").strip()
            if not deger_ham.isdigit():
                continue
        if alan == "sayfa":
            deger_ham = re.sub(r"[^\d]", "", deger_ham)
            if not deger_ham:
                continue
        data[alan] = deger_ham


def extract_h1_baslik(soup, data: dict) -> None:
    """
    DÜZELTME: og:title boş/eksik olduğunda (örn. koridoryayincilik.com.tr)
    son çare olarak sayfadaki ilk <h1> etiketini başlık olarak dener.

    AYRICA DÜZELTİLDİ: Bazı siteler (örn. pegem.net) og:title alanına
    başlığa ek olarak kategori, yayınevi ve TÜM yazar isimlerini de
    birleşik olarak yazar ("Kitap Adı Araştırma - İnceleme Yayınevi
    Yazar1, Yazar2"). Böyle bir durumda sayfadaki <h1> genelde çok daha
    temiz ve kısadır. Eğer <h1> mevcut başlığın bir ALT DİZESİYSE (yani
    kirli başlık, temiz h1'i baştan içeriyorsa) ve h1 belirgin şekilde
    kısaysa (en az %30 daha kısa), h1 tercih edilir. Emin olunamayan
    durumlarda dokunulmaz — orijinal (og:title) korunur.

    Bu, extract_meta_tags'ten SONRA çağrılmalıdır.
    """
    h1 = soup.find("h1")
    if not h1:
        return
    h1_text = metin_duzelt(h1.get_text(strip=True))
    if not h1_text or not (2 < len(h1_text) < 200):
        return

    mevcut = data.get("baslik")
    if not mevcut:
        data["baslik"] = h1_text
        return

    # Mevcut başlık (og:title) kirli mi? h1 onun bir ön-eki gibi duruyor
    # ve daha kısaysa, h1'i tercih et. startswith kontrolü zaten güvenli
    # bir garanti sağladığı için oran eşiği gevşek tutulabilir (0.85) —
    # site adı eki gibi kısa soneklerin de temizlenmesini sağlar
    # (örn. "... Satın Al: İstanbul Kitapçısı").
    if mevcut.lower().startswith(h1_text.lower()) and len(h1_text) < len(mevcut) * 0.85:
        data["baslik"] = h1_text


# ---------------------------------------------------------------------------
# Ortak etiket → alan eşlemesi (modül seviyesinde — birden fazla
# ayrıştırıcı fonksiyon tarafından paylaşılır)
# ---------------------------------------------------------------------------
_KEY_MAP_HAM = {
    "yazar":        "yazar",
    "yazarlar":     "yazar",           # çoğul (örn. pegem.net)
    "çevirmen":     "cevirmen",
    "çevirmenler":  "cevirmen",        # çoğul
    "çeviren":      "cevirmen",
    "çevirenler":   "cevirmen",        # çoğul (örn. pegem.net)
    "yayınevi":     "yayinevi",
    "yayıncı":      "yayinevi",
    "orijinal eser adı": "orijinal_ad",
    "orijinal adı": "orijinal_ad",
    "isbn no":      "isbn",
    "isbn":         "isbn",
    "barkod":       "isbn",            # bazı siteler ISBN yerine "Barkod" der
    "barkod no":    "isbn",
    "sayfa sayısı": "sayfa",
    "sayfa":        "sayfa",
    "basım tarihi": "tarih",
    "yayın tarihi": "tarih",
    "basım yılı":   "tarih",
    "türü":         "turu_ham",  # ham metin, tur_cevirisi'nden geçmez
    # İngilizce varyantlar (örn. openlibrary.org gibi uluslararası siteler)
    "author":       "yazar",
    "authors":      "yazar",
    "translator":   "cevirmen",
    "translators":  "cevirmen",
    "publisher":    "yayinevi",
    "pages":        "sayfa",
    "number of pages": "sayfa",
    "isbn 10":      "isbn",
    "isbn 13":      "isbn",
    "isbn10":       "isbn",
    "isbn13":       "isbn",
    "publish date": "tarih",
}


def _anahtar_bul_genel(metin: str, ek_eslesme: dict | None = None) -> str | None:
    """
    Hem turkce_kucult hem standart .lower() ile _KEY_MAP_HAM'de arar.

    DÜZELTME: Sayfadan gelen etiket metni "ISBN" gibi TAMAMEN BÜYÜK
    HARFLİ olabilir. turkce_kucult("ISBN") -> "ısbn" üretir (Türkçe İ/I
    kuralı: noktasız büyük I -> noktasız küçük ı), bu da standart
    .lower()'dan farklıdır. Bu fonksiyon her iki normalizasyonu da dener.

    ek_eslesme: Çağıran fonksiyona özel ek kısaltmalar (örn. Punto
    Kitap'ın "Dağ.Tar." gibi kısaltmaları) — varsa önce bunlar denenir.
    """
    if ek_eslesme:
        aday_ek = turkce_kucult(metin).strip().rstrip(".:")
        if aday_ek in ek_eslesme:
            return ek_eslesme[aday_ek]
    aday1 = turkce_kucult(metin).strip().rstrip(":")
    if aday1 in _KEY_MAP_HAM:
        return _KEY_MAP_HAM[aday1]
    aday2 = metin.strip().lower().rstrip(":")
    if aday2 in _KEY_MAP_HAM:
        return _KEY_MAP_HAM[aday2]
    return None


def extract_tanim_listesi(soup, data: dict) -> None:
    """
    DÜZELTME: Bazı siteler (örn. koridoryayincilik.com.tr) ürün bilgisini
    ne JSON-LD ne de meta etiketinde tutar; yalnızca sayfa içinde düz bir
    "Etiket: Değer" listesi olarak gösterir (dt/dd, tablo veya art arda
    <b>/<strong> + metin biçiminde). Bu fonksiyon böyle görünür metin
    kalıplarını tarar. Kesin değildir; yalnızca alan hâlâ boşsa kullanılır.
    """
    KEY_MAP = _KEY_MAP_HAM
    _anahtar_bul = _anahtar_bul_genel

    # Bu alanlar birden fazla kişi içerebilir (çoklu yazar/çevirmen desteği)
    COKLU_ALANLAR = {"yazar", "cevirmen"}

    # dt/dd çiftleri (bazı sitelerde tanım listesi kullanılır)
    for dt in soup.select("dt"):
        alan = _anahtar_bul(dt.get_text(strip=True))
        if alan:
            dd = dt.find_next_sibling("dd")
            if dd:
                val = metin_duzelt(dd.get_text(" ", strip=True))
                if val and not data.get(alan) and alan != "turu_ham":
                    if alan == "isbn":
                        val = val.replace("-", "").strip()
                    data[alan] = val

    # DÜZELTME (kök neden çözümü — İletişim Yayınları, Nadir Kitap gibi
    # sitelerde çevirmen/yazar alanına "Yayına Hazırlayan", "Dizi Yayın
    # Yönetmeni" gibi alakasız künye satırlarının karışması sorunu):
    #
    # Önceden yalnızca düz metin satır taraması vardı; bu yöntem hangi
    # satırın "değer", hangisinin "sıradaki etiket" olduğunu KEY_MAP'te
    # tanımlı olup olmamasına göre ayırt ediyordu. KEY_MAP'te olmayan
    # ama aslında bir etiket olan satırlar (örn. "Yayına Hazırlayan")
    # yanlışlıkla değer sanılıp toplanıyordu.
    #
    # Bu yeni katman, gerçek HTML YAPISINI kullanır — metne değil,
    # <table><tr><td>Etiket</td><td>Değer</td></tr></table> ve
    # <strong>Etiket</strong> + bitişik kardeş eleman kalıplarını
    # DOM üzerinden okur. Bu, hangi metnin "etiket" olduğunu KEY_MAP
    # bilgisine muhtaç kalmadan, HTML'in kendi yapısından anlar —
    # bu yüzden çok daha güvenilirdir ve kirlenmeye kapalıdır.
    # Satır-tabanlı yöntemden ÖNCE çalışır; alan zaten doluysa
    # sonraki adımlar dokunmaz.

    # 0) Yapılandırılmış <li> (.label/.value) ve "Etiket: <a>Değer</a>" kapsayıcıları
    # (örn. ithakiyayingrubu.com: <li id="Specificationyazar"><span class="label">Yazar:</span><a class="value">...</a></li>,
    #  dr.com.tr: <h2 class="author">Çevirmen: <a>Aslıhan Kuzucan</a></h2>)
    for li in soup.select("li"):
        lbl_el = li.select_one(".label")
        val_el = li.select_one(".value")
        if lbl_el and val_el:
            alan = _anahtar_bul(lbl_el.get_text(strip=True))
            if alan and alan != "turu_ham" and not data.get(alan):
                val = metin_duzelt(val_el.get_text(" ", strip=True))
                if val:
                    if alan == "isbn":
                        val = val.replace("-", "").strip()
                        if not val.isdigit():
                            continue
                    elif alan in COKLU_ALANLAR and val.isupper():
                        val = turkce_baslik(val)
                    data[alan] = val

    for box in soup.select("h2.author, div.author, p.author"):
        linkler = box.find_all("a")
        if not linkler:
            continue
        # Etiket metni linklerin dışındaki metindir
        tam = box.get_text(" ", strip=True)
        if ":" not in tam:
            continue
        etiket_kismi = tam.split(":", 1)[0]
        alan = _anahtar_bul(etiket_kismi)
        if not alan or alan == "turu_ham" or data.get(alan):
            continue
        isimler = [metin_duzelt(a.get_text(strip=True)) for a in linkler]
        isimler = [turkce_baslik(i) if (alan in COKLU_ALANLAR and i.isupper()) else i for i in isimler if i]
        if isimler:
            data[alan] = ", ".join(isimler)

    # 1) <table><tr><td>Etiket</td><td>Değer</td></tr></table> kalıbı
    for row in soup.select("table tr"):
        cells = row.find_all(["td", "th"])
        if len(cells) != 2:
            continue
        alan = _anahtar_bul(cells[0].get_text(strip=True))
        if not alan or alan == "turu_ham" or data.get(alan):
            continue
        val = metin_duzelt(cells[1].get_text(" ", strip=True))
        if not val:
            continue
        if alan == "isbn":
            val = val.replace("-", "").strip()
            if not val.isdigit():
                continue
        data[alan] = val

    # 2) <strong>Etiket</strong> (veya <b>) + bitişik kardeş elemanın
    #    metni/link(ler)i kalıbı (örn. iletisim.com.tr'nin üst bilgi
    #    kutusu: <div><strong>Çeviri</strong></div><div><a>Cem Sey</a></div>)
    for etiket_tag in soup.select("strong, b"):
        alan = _anahtar_bul(etiket_tag.get_text(strip=True))
        if not alan or alan == "turu_ham" or data.get(alan):
            continue
        # Etiketin bulunduğu kutunun (örn. <div>) bir sonraki kardeşini bul
        kapsayici = etiket_tag.find_parent(["div", "p", "li"]) or etiket_tag
        deger_kapsayici = kapsayici.find_next_sibling(["div", "p", "li"])
        if not deger_kapsayici:
            continue
        linkler = deger_kapsayici.find_all("a")
        if alan in COKLU_ALANLAR and linkler:
            isimler = [metin_duzelt(a.get_text(strip=True)) for a in linkler]
            isimler = [i for i in isimler if i]
            if isimler:
                data[alan] = ", ".join(isimler)
            continue
        val = metin_duzelt(deger_kapsayici.get_text(" ", strip=True))
        if not val or len(val) > 80:
            continue
        # Değer başka bir "Etiket: Değer" satırıysa (örn. "Yayınevi: İthaki") reddet
        if ":" in val and _anahtar_bul(val.split(":", 1)[0]):
            continue
        if alan == "isbn":
            val = val.replace("-", "").strip()
            if not val.isdigit():
                continue
        data[alan] = val

    # "Etiket\nDeğer" düz metin kalıbı (Koridor Yayıncılık, pegem.net gibi siteler)
    # Sayfa metnini satır satır tarar, bilinen bir etiketin hemen
    # ardından gelen satır(lar)ı değer olarak alır.
    # DÜZELTİLDİ: "Yazarlar" / "Çevirenler" gibi çoğul etiketlerin altında
    # birden fazla isim art arda ayrı satırlarda gelebilir (örn. pegem.net:
    # "Çevirenler" satırından sonra "Özlem Oktay" ve "Rıfat Çapan" iki ayrı
    # satır). Bu durumda bir sonraki bilinen etikete kadar olan tüm
    # satırları toplayıp virgülle birleştiriyoruz.
    #
    # AYRICA DÜZELTİLDİ: Bazı siteler "Etiket : Değer" kalıbını TEK SATIRDA
    # kullanır (örn. pegem.net: "Barkod : 9786052411315", "Sayfa Sayısı : 308").
    # Bu, ayrı-satır kalıbından ÖNCE denenir.
    if not data.get("yazar") or not data.get("isbn") or not data.get("cevirmen") or not data.get("sayfa"):
        satirlar = [
            s.strip() for s in soup.get_text("\n").split("\n") if s.strip()
        ]

        # 1) Tek satırlık "Etiket : Değer" kalıbı
        for satir in satirlar:
            if ":" not in satir:
                continue
            etiket_ham, ayrac, deger_ham = satir.partition(":")
            alan = _anahtar_bul(etiket_ham)
            deger_ham = deger_ham.strip()
            if not alan or not deger_ham:
                continue
            if alan == "turu_ham" or data.get(alan):
                continue
            if alan == "isbn":
                deger_ham = deger_ham.replace("-", "").strip()
                if not deger_ham.isdigit():
                    continue
            data[alan] = deger_ham

        # 2) Ayrı satır kalıbı: "Etiket" satırı, sonraki satır(lar) değer
        for i, satir in enumerate(satirlar[:-1]):
            # DÜZELTİLDİ: Türkçe büyük harf "İ" standart .lower() ile
            # yanlış dönüşür (combining dot üretir, "çevirmen" ile hiç
            # eşleşmez). _anahtar_bul() her iki normalizasyonu da dener.
            alan = _anahtar_bul(satir)
            if not alan:
                continue
            if alan == "turu_ham":
                continue
            if data.get(alan):
                continue

            if alan in COKLU_ALANLAR:
                # Bir sonraki bilinen etikete kadar tüm satırları topla
                degerler = []
                for j in range(i + 1, len(satirlar)):
                    # DÜZELTİLDİ: "<strong>Etiket</strong> : Değer" kalıbında
                    # get_text("\n") satırı etiket kapanışından hemen sonra
                    # böler, ayraç ":" değer satırının BAŞINDA kalır
                    # (örn. ": Cioran"). Baştaki ayracı temizle.
                    aday = satirlar[j].strip().lstrip(":").strip()
                    if _anahtar_bul(aday):
                        break
                    if not aday or len(aday) > 60:  # çok uzun satır muhtemelen değer değil
                        break
                    # Fiyat, indirim veya başka bir "Etiket: Değer" satırı isim değildir
                    if any(ch in aday for ch in ("₺", "%", "$", "€")) or re.search(r"\d", aday):
                        break
                    if aday.lower() in ("indirim", "sepete ekle", "tükendi", "stokta"):
                        break
                    if ":" in aday and _anahtar_bul(aday.split(":", 1)[0]):
                        break
                    # EK GÜVENLİK FRENİ: KEY_MAP'te tanımlı olmayan ama
                    # görünüşte bir etiket başlığı gibi duran satırlarda
                    # da dur (örn. "Yayına Hazırlayan", "Dizi Yayın
                    # Yönetmeni" — bunlar isim değil, 3+ kelimeli ve
                    # hepsi büyük harfle başlayan başlık metinleridir).
                    # Gerçek kişi isimleri genelde 1-3 kelimedir.
                    aday_kelimeler = aday.split()
                    if (len(aday_kelimeler) >= 3
                            and all(k[:1].isupper() for k in aday_kelimeler if k)
                            and "," not in aday):
                        break
                    degerler.append(aday)
                    # Tek satırlık siteler için de çalışsın diye 1 tur sonra
                    # devam edip etmeyeceğine mantıklı bir sınır koy (en fazla 5 isim)
                    if len(degerler) >= 5:
                        break
                if degerler:
                    data[alan] = ", ".join(degerler)
                continue

            val = satirlar[i + 1].strip().lstrip(":").strip()
            # Değerin kendisi de bir etiket olmasın (art arda etiket varsa atla)
            if _anahtar_bul(val):
                continue
            if alan == "isbn":
                val = val.replace("-", "").strip()
                if not val.isdigit():
                    continue
            if val:
                data[alan] = val

    # Merkezi temizlik: "sayfa" alanı bazen "550 sayfa" gibi birim
    # eki ile gelir (örn. iletisim.com.tr). Yalnızca rakamı bırak.
    if data.get("sayfa"):
        rakam = re.sub(r"[^\d]", "", data["sayfa"])
        if rakam:
            data["sayfa"] = rakam


# ---------------------------------------------------------------------------
# JSON-LD çekimi
# ---------------------------------------------------------------------------

def extract_json_ld(soup, data: dict) -> None:
    """
    JSON-LD (schema.org) script bloklarından kitap verisi çıkarır.

    DÜZELTMELER:
    1. 'description' alanı artık okunuyor (önceden hiç işlenmiyordu —
       bkmkitap.com gibi siteler tam açıklamayı burada tutuyor).
    2. İç içe 'DataFeed' / 'dataFeedElement' yapıları destekleniyor
       (örn. iletisim.com.tr: üst @type='DataFeed', gerçek Book/Product
       verisi dataFeedElement listesinin İÇİNDE gömülü).
    3. Kaçak (escape edilmemiş) satır sonu karakteri gibi hafif JSON
       bozukluklarına karşı toleranslı bir ikinci deneme yapılıyor
       (örn. dr.com.tr: açıklama metninde ham \\n karakteri JSON'ı
       geçersiz kılıyor, standart json.loads reddediyor).
    """
    for script in soup.find_all("script", type="application/ld+json"):
        raw = html.unescape(script.string or "")
        if not raw:
            continue
        js = _json_yukle_toleransli(raw)
        if js is None:
            continue
        _json_ld_item_isle(js, data)


def _json_yukle_toleransli(raw: str):
    """
    json.loads dener; başarısız olursa yaygın bozuklukları (kaçak
    kontrol karakterleri) temizleyip bir kez daha dener. Yine de
    başarısız olursa None döner (sessizce atlanır, script'in geri
    kalanını bozmaz).
    """
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    try:
        # Kaçak (escape edilmemiş) kontrol karakterlerini (\n, \t, \r vb.)
        # JSON string değerleri İÇİNDE kaldıkları için strict=False ile
        # ikinci bir deneme yapılır (Python json modülünün standart
        # esneme seçeneği).
        return json.loads(raw, strict=False)
    except (json.JSONDecodeError, ValueError):
        logger.debug("JSON-LD toleranslı parse de başarısız oldu")
        return None


def _json_ld_item_isle(js, data: dict) -> None:
    """Bir JSON-LD ağacını (tekil obje, liste, @graph veya DataFeed sarmalı) gezip veri çıkarır."""
    items = js if isinstance(js, list) else [js]
    for item in items:
        if not isinstance(item, dict):
            continue

        # @graph sarmalı (örn. bkmkitap.com, Yoast SEO, modern e-ticaret)
        if isinstance(item.get("@graph"), list):
            _json_ld_item_isle(item["@graph"], data)

        raw_type = item.get("@type")
        types    = raw_type if isinstance(raw_type, list) else [raw_type]
        types    = [str(t).strip() for t in types]

        # DataFeed / ItemList gibi sarmalayıcı tipler: gerçek veri
        # dataFeedElement veya itemListElement içinde gömülü olabilir.
        if any(t in ("DataFeed", "ItemList") for t in types):
            for alt_key in ("dataFeedElement", "itemListElement"):
                inner = item.get(alt_key)
                if inner:
                    _json_ld_item_isle(inner, data)
            continue

        if not any(t in ("Book", "Product", "ProductModel") for t in types):
            continue

        _kitap_alanlarini_doldur(item, data)


def _kitap_alanlarini_doldur(item: dict, data: dict) -> None:
    """Tek bir Book/Product JSON-LD objesinden veri_kalibi alanlarını doldurur."""
    if not data["baslik"] and item.get("name"):
        data["baslik"] = metin_duzelt(item["name"])

    # DÜZELTİLDİ: description hiç okunmuyordu.
    if not data["aciklama"] and item.get("description"):
        desc = aciklama_duzelt(str(item["description"]))
        if desc and len(desc) > 20:
            data["aciklama"] = desc

    if not data["isbn"]:
        isbn = item.get("isbn") or item.get("gtin13") or item.get("sku")
        if isbn and str(isbn).replace("-", "").isdigit():
            data["isbn"] = str(isbn).replace("-", "")

    if not data["sayfa"] and item.get("numberOfPages"):
        data["sayfa"] = str(item["numberOfPages"]).strip()

    if item.get("aggregateRating"):
        agg = item["aggregateRating"]
        rc  = agg.get("ratingCount")
        rv  = agg.get("ratingValue")
        best = agg.get("bestRating")
        if rc:
            data["oy_sayisi"] = str(rc)
        if rc and str(rc).isdigit() and int(rc) >= PUAN_MIN_OY_SAYISI and rv is not None:
            try:
                val = float(rv)
                if (best and float(best) == 10.0) or val > 5.0:
                    val = round(val / 2, 1)
                    data["puan"] = f"{val:.1f}"
                else:
                    data["puan"] = str(rv)
            except (ValueError, TypeError):
                data["puan"] = str(rv)

    if not data["yazar"]:
        author = item.get("author")
        if isinstance(author, list):
            names = [metin_duzelt(p.get("name")) for p in author
                     if isinstance(p, dict) and p.get("name")]
            if names:
                data["yazar"] = ", ".join(names)
        elif isinstance(author, dict):
            data["yazar"] = metin_duzelt(author.get("name"))
        elif isinstance(author, str):
            data["yazar"] = metin_duzelt(author)

    if not data["cevirmen"]:
        trans = item.get("translator")
        if isinstance(trans, list):
            names = [metin_duzelt(p.get("name")) for p in trans
                     if isinstance(p, dict) and p.get("name")]
            if names:
                data["cevirmen"] = ", ".join(names)
        elif isinstance(trans, dict):
            data["cevirmen"] = metin_duzelt(trans.get("name"))
        elif isinstance(trans, str):
            data["cevirmen"] = metin_duzelt(trans)

    if not data["tarih"] and item.get("datePublished"):
        raw_dt = str(item["datePublished"]).strip()
        m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", raw_dt)
        if m_iso:
            data["tarih"] = f"{m_iso.group(3)}.{m_iso.group(2)}.{m_iso.group(1)}"
        elif raw_dt:
            data["tarih"] = metin_duzelt(raw_dt)

    if not data["yayinevi"]:
        pub = item.get("publisher") or item.get("brand")
        if isinstance(pub, dict) and pub.get("name"):
            data["yayinevi"] = turkce_baslik(metin_duzelt(pub["name"]))
        elif isinstance(pub, str):
            data["yayinevi"] = turkce_baslik(metin_duzelt(pub))


# ---------------------------------------------------------------------------
# Goodreads Apollo State ayrıştırıcısı
# ---------------------------------------------------------------------------

def parse_goodreads_json(soup) -> dict | None:
    try:
        script = soup.find("script", id="__NEXT_DATA__")
        if not script or not script.string:
            return None
        apollo = (
            json.loads(script.string)
            .get("props", {})
            .get("pageProps", {})
            .get("apolloState", {})
        )
        book_data = next(
            (v for v in apollo.values()
             if v.get("__typename") == "Book"
             and (v.get("details") or v.get("bookSeries") or v.get("title"))),
            None,
        )
        if not book_data:
            return None

        parsed: dict = {}

        if book_data.get("title"):
            parsed["baslik"] = metin_duzelt(book_data["title"])

        if book_data.get("description"):
            desc = book_data["description"]
            try:
                parsed["aciklama"] = BeautifulSoup(str(desc), "html.parser").get_text("\n").strip()
            except Exception:
                parsed["aciklama"] = aciklama_duzelt(desc)

        authors: list[str]     = []
        translators: list[str] = []

        def _process_contributor(c_data: dict, role: str) -> None:
            name = metin_duzelt(c_data.get("name"))
            if not name:
                return
            _role_l = role.lower()
            target = translators if any(
                k in _role_l for k in ("translator", "çevirmen", "çeviren", "translated by")
            ) else authors
            if name not in target:
                target.append(name)

        def _process_edge_ref(ref: str) -> None:
            edge = apollo.get(ref)
            if not edge:
                return
            role   = edge.get("role", "Author")
            c_ref  = edge.get("node", {}).get("__ref")
            contrib = apollo.get(c_ref)
            if contrib:
                _process_contributor(contrib, role)

        def _process_edge(edge_item: dict) -> None:
            if edge_item.get("__ref"):
                _process_edge_ref(edge_item["__ref"])
            else:
                role = edge_item.get("role", "Author")
                node = edge_item.get("node", {})
                if node.get("__ref"):
                    c = apollo.get(node["__ref"])
                    if c:
                        _process_contributor(c, role)
                elif node.get("name"):
                    _process_contributor(node, role)

        p_edge = book_data.get("primaryContributorEdge")
        if isinstance(p_edge, dict):
            _process_edge(p_edge)
        for ei in book_data.get("secondaryContributorEdges", []):
            if isinstance(ei, dict):
                _process_edge(ei)

        if authors:
            parsed["yazar"] = ", ".join(authors)
        if translators:
            parsed["cevirmen"] = ", ".join(translators)

        stats = None
        work_ref = book_data.get("work", {}).get("__ref")
        if work_ref:
            wd = apollo.get(work_ref)
            if wd and wd.get("stats"):
                stats = wd["stats"]
            # Orijinal başlık: Work objesinde veya book_data'da olabilir
            if wd:
                orig = wd.get("titleComplete") or wd.get("originalTitle") or wd.get("title")
                if orig and orig != book_data.get("title"):
                    parsed["orijinal_ad"] = metin_duzelt(orig)
        if not stats:
            stats = book_data.get("stats")
        if stats:
            rc = stats.get("ratingsCount")
            parsed["oy_sayisi"] = str(rc) if rc else None
            if rc and int(rc) >= 1 and stats.get("averageRating"):
                parsed["puan"] = str(stats["averageRating"])

        try:
            raw_genres = [
                bg["genre"]["name"]
                for bg in book_data.get("bookGenres", [])
                if bg.get("genre", {}).get("name")
            ]
            if not raw_genres:
                raw_genres = [
                    v["name"] for v in apollo.values()
                    if v.get("__typename") == "Genre" and v.get("name")
                ]
            if raw_genres:
                parsed["turu"] = tur_cevir_ve_filtrele(list(dict.fromkeys(raw_genres)))
        except Exception:
            logger.debug("Goodreads tür ayrıştırma hatası", exc_info=True)

        try:
            series_list = book_data.get("bookSeries", [])
            if series_list:
                si    = series_list[0]
                pos   = si.get("userPosition", "")
                s_ref = si.get("series", {}).get("__ref")
                if s_ref and s_ref in apollo:
                    title = apollo[s_ref].get("title")
                    if title:
                        parsed["seri"] = f"{title} #{pos}" if pos else title
        except Exception:
            logger.debug("Goodreads seri ayrıştırma hatası", exc_info=True)

        details = book_data.get("details", {})
        if details:
            if details.get("publisher"):
                parsed["yayinevi"] = turkce_baslik(metin_duzelt(details["publisher"]))
            if details.get("numPages"):
                parsed["sayfa"] = str(details["numPages"])
            if details.get("isbn13"):
                parsed["isbn"] = str(details["isbn13"])
            pub_time = details.get("publicationTime")
            if pub_time:
                try:
                    # DÜZELTİLDİ: datetime.fromtimestamp() Windows'ta 1970 öncesi
                    # (negatif) zaman damgalarında OSError [Errno 22] veriyor —
                    # eski kitaplarda tarih bu yüzden hep kayboluyordu.
                    dt = datetime(1970, 1, 1) + timedelta(milliseconds=pub_time)
                    parsed["tarih"] = f"{dt.day} {_AYLAR[dt.month-1]} {dt.year}"
                except Exception:
                    logger.debug("Goodreads tarih dönüştürme hatası", exc_info=True)

        return parsed
    except Exception:
        logger.debug("parse_goodreads_json genel hata", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# Storytel __NEXT_DATA__ ayrıştırıcısı
# ---------------------------------------------------------------------------

def parse_storytel_json(soup, data: dict) -> bool:
    try:
        script = soup.find("script", id="__NEXT_DATA__")
        if not script or not script.string:
            return False
        book = json.loads(script.string).get("props", {}).get("pageProps", {}).get("book", {})
        if not book:
            return False
        if book.get("title"):
            data["baslik"] = metin_duzelt(book["title"])
        if book.get("description"):
            data["aciklama"] = aciklama_duzelt(book["description"])
        if book.get("authors"):
            names = [a.get("name") for a in book["authors"] if a.get("name")]
            if names:
                data["yazar"] = ", ".join(names)
        if book.get("publisher", {}).get("name"):
            data["yayinevi"] = turkce_baslik(book["publisher"]["name"])
        if book.get("category", {}).get("name"):
            data["turu"] = tur_cevir_ve_filtrele([book["category"]["name"]])
        if book.get("averageRating"):
            data["puan"] = str(book["averageRating"])
        if book.get("totalRatings"):
            data["oy_sayisi"] = str(book["totalRatings"])
        target = next((f for f in book.get("formats", []) if f.get("format") == "ebook"), None) \
              or next((f for f in book.get("formats", []) if f.get("format") == "audiobook"), None)
        if target:
            if target.get("isbn"):
                data["isbn"] = str(target["isbn"])
            if target.get("releaseDate"):
                try:
                    dt = datetime.fromisoformat(target["releaseDate"].replace("Z", "+00:00"))
                    data["tarih"] = f"{dt.day} {_AYLAR[dt.month-1]} {dt.year}"
                except Exception:
                    logger.debug("Storytel tarih dönüştürme hatası", exc_info=True)
        return True
    except Exception:
        logger.debug("parse_storytel_json hatası", exc_info=True)
        return False


# ---------------------------------------------------------------------------
# İdefix __NEXT_DATA__ ayrıştırıcısı
# ---------------------------------------------------------------------------

def parse_idefix_json(soup, data: dict) -> bool | None:
    try:
        script = soup.find("script", id="__NEXT_DATA__")
        if not script or not script.string:
            return None
        product = (
            json.loads(script.string)
            .get("props", {})
            .get("pageProps", {})
            .get("productDetail", {})
        )
        if not product:
            return None
        is_book = product.get("isBook", False) or any(
            "Kitap Formatı" in str(p.get("text", ""))
            for p in product.get("properties", [])
        )
        if not is_book:
            return False
        if not data["baslik"]:
            data["baslik"] = metin_duzelt(product.get("title"))
        if not data["yazar"]:
            data["yazar"] = metin_duzelt(product.get("authorName"))
        if not data["yayinevi"]:
            data["yayinevi"] = turkce_baslik(metin_duzelt(product.get("brandName")))
        if not data["aciklama"]:
            data["aciklama"] = aciklama_duzelt(product.get("description"))
        if not data["isbn"]:
            data["isbn"] = str(product.get("barcode", ""))
        if not data["sayfa"]:
            m = re.search(r"Sayfa Sayısı\s*[:\.]?\s*(\d+)", soup.get_text(), re.IGNORECASE)
            if m:
                data["sayfa"] = m.group(1)
        return True
    except Exception:
        logger.debug("parse_idefix_json hatası", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# 1000Kitap __NEXT_DATA__ ayrıştırıcısı
# DÜZELTİLDİ:
#   - Yazar filtrelemesi: editör, tasarımcı, redaktör vb. artık yazar sayılmıyor
#   - Puan: oySayisi alanından direkt çekiliyor (API formatı güncellendi)
#   - Tür: kidDizi yerine önce tags/genres alanı deneniyor
# ---------------------------------------------------------------------------

def _1000kitap_yazar_filtrele(yazarlar_raw: list) -> tuple[list, list]:
    """
    1000Kitap yazarlar listesini yazar / çevirmen olarak ayırır.
    Editör, tasarımcı, redaktör gibi rolleri dışlar.
    """
    yazarlar: list[str]   = []
    cevirmenler: list[str] = []

    for y in yazarlar_raw:
        ad  = metin_duzelt(y.get("adi", "")).strip()
        if not ad:
            continue

        # Rol bilgisi: kitapYazarTurBaslik veya kitapYazarTur
        rol_ham = (
            y.get("kitapYazarTurBaslik", "")
            or y.get("kitapYazarTur", "")
            or ""
        ).lower().strip()

        # Çevirmen mi?
        if "çevirmen" in rol_ham or "translator" in rol_ham:
            if ad not in cevirmenler:
                cevirmenler.append(ad)
            continue

        # Yazar sayılan özel rol? (derleyici, hazırlayan)
        if any(r in rol_ham for r in _YAZAR_SAYILAN_ROLLER):
            if ad not in yazarlar:
                yazarlar.append(ad)
            continue

        # Editör/tasarımcı gibi teknik rol → dışla
        if any(rol_ham.startswith(r) or r in rol_ham for r in _YAZAR_OLMAYAN_ROLLER):
            logger.debug("1000Kitap: '%s' rolü dışlandı: %s", ad, rol_ham)
            continue

        # Varsayılan: yazar
        if ad not in yazarlar:
            yazarlar.append(ad)

    return yazarlar, cevirmenler


def _parse_1000kitap_html(soup, link: str) -> dict | None:
    """
    1000Kitap'ın yeni (SSR + JSON-LD) sayfa yapısını ayrıştırır.
    __NEXT_DATA__ kaldırıldığı için Book JSON-LD + .profil-konular +
    .baski-bilgileri alanlarını okur.
    """
    data = veri_kalibi()
    data["link"] = link

    extract_json_ld(soup, data)

    # Tür ve konular: yalnızca "Konular" ve "Eser türü" bloklarından al
    # ("Okuma deneyimi" gibi öznel etiketler dahil edilmez).
    tur_adaylari: list[str] = []
    for blok in soup.select("div.profil-konular"):
        baslik_el = blok.find("strong")
        baslik_txt = baslik_el.get_text(strip=True).lower() if baslik_el else ""
        if baslik_txt not in ("konular", "eser türü"):
            continue
        for a in blok.find_all("a"):
            ad = metin_duzelt(a.get_text(" ", strip=True))
            if ad and ad not in tur_adaylari:
                tur_adaylari.append(ad)
    if tur_adaylari:
        data["turu"] = tur_cevir_ve_filtrele(tur_adaylari)

    # Baskı bilgileri (tarih / sayfa fallback)
    baski_div = soup.select_one("div.baski-bilgileri")
    if baski_div:
        for child in baski_div.find_all("div", recursive=False):
            txt = metin_duzelt(child.get_text(" ", strip=True))
            if not txt:
                continue
            if txt.lower().startswith("basım tarihi:") and not data["tarih"]:
                data["tarih"] = txt.split(":", 1)[1].strip()
            elif "sayfa" in txt.lower() and not data["sayfa"]:
                m_s = re.search(r"(\d+)\s*sayfa", txt, re.IGNORECASE)
                if m_s:
                    data["sayfa"] = m_s.group(1)

    if not data["baslik"]:
        h1 = soup.find("h1")
        if h1:
            data["baslik"] = metin_duzelt(h1.get_text(strip=True))

    if data["baslik"]:
        data["baslik"] = baslik_teknik_temizle(data["baslik"])

    return data if data["baslik"] else None


def parse_1000kitap_json(soup, link: str) -> dict | None:
    data = veri_kalibi()
    data["link"] = link
    try:
        script = soup.find("script", id="__NEXT_DATA__")
        if not script or not script.string:
            return _parse_1000kitap_html(soup, link)
        # DÜZELTİLDİ: Anahtar var ama değeri null olabiliyor (.get(..., {})
        # yalnızca anahtar YOKSA {} döndürür) → "'NoneType' object has no
        # attribute 'get'". Her basamakta "or {}" ile korunur.
        sonuc = (
            (json.loads(script.string) or {}).get("props") or {}
        )
        sonuc = ((sonuc.get("pageProps") or {}).get("response") or {}).get("_sonuc") or {}
        kitap = sonuc.get("kitap") or {}
        if not kitap:
            return _parse_1000kitap_html(soup, link)

        data["baslik"] = metin_duzelt(kitap.get("adi"))
        data["isbn"]   = str(kitap.get("isbn", "")).replace("-", "")

        # YAZAR FİLTRELEMESİ: editör/tasarımcı vb. dışlanır
        yazarlar, cevirmenler = _1000kitap_yazar_filtrele(kitap.get("yazarlar", []))
        if yazarlar:
            data["yazar"] = ", ".join(yazarlar)
        if cevirmenler:
            data["cevirmen"] = ", ".join(cevirmenler)

        # PUAN: oySayisi + puan alanlarından
        try:
            oy = kitap.get("oySayisi")
            if oy and int(oy) >= PUAN_MIN_OY_SAYISI:
                data["oy_sayisi"] = str(oy)
                raw_p = kitap.get("puan")
                if raw_p:
                    val = float(raw_p)
                    # 1000kitap bazen 10, bazen 5 üzerinden verir
                    if val > 5.0:
                        val = round(val / 2, 1)
                    data["puan"] = f"{val:.1f}"
        except (ValueError, TypeError):
            logger.debug("1000Kitap puan dönüştürme hatası", exc_info=True)

        # GÖNDERILER: açıklama, baskı bilgisi, tür
        # DÜZELTME: 1000Kitap API'si bu alanın adını "gonderiler"den
        # "liste"ye değiştirmiş (kullanıcı tarafından paylaşılan gerçek
        # sayfa kaynağıyla doğrulandı: turk-sinemasinda-cinsellik--485979).
        # Eski anahtar da (site tekrar değişirse diye) yedek olarak
        # denenir.
        gonderi_listesi = sonuc.get("liste") or sonuc.get("gonderiler") or []
        for gonderi in gonderi_listesi:
            if gonderi.get("renderTuru") != "kitapHakkinda":
                continue
            bilgi = gonderi.get("bilgi", "")
            if not bilgi or len(bilgi) < 5:
                pl = gonderi.get("bilgiParse", {}).get("parse", [])
                bilgi = "\n\n".join(str(p) for p in pl if isinstance(p, str))
            if bilgi:
                data["aciklama"] = aciklama_duzelt(bilgi)
            hakkinda = gonderi.get("hakkinda", {})
            baski    = hakkinda.get("baskiBilgileri", {})
            if baski:
                if baski.get("yayinevi"):
                    data["yayinevi"] = turkce_baslik(metin_duzelt(baski["yayinevi"]))
                if baski.get("sayfaSayisi"):
                    data["sayfa"] = str(baski["sayfaSayisi"])
                tarih_deger = baski.get("baskiYazi") or baski.get("baskiYili")
                if tarih_deger and str(tarih_deger) != "0":
                    data["tarih"] = metin_duzelt(str(tarih_deger))
                if baski.get("orijinalAdi"):
                    data["orijinal_ad"] = metin_duzelt(baski["orijinalAdi"])

            # TÜR: önce tags, sonra kidDizi
            try:
                # tags listesi (yeni API formatı)
                tags = hakkinda.get("tags") or hakkinda.get("turler") or []
                if tags:
                    tur_adlari = [metin_duzelt(t.get("adi", "") or t.get("ad", "")) for t in tags if isinstance(t, dict)]
                    tur_adlari = [t for t in tur_adlari if t]
                    if tur_adlari:
                        data["turu"] = tur_cevir_ve_filtrele(tur_adlari)

                # kidDizi (eski format, fallback)
                if not data["turu"]:
                    kid_dizi = hakkinda.get("kidDizi", [])
                    if kid_dizi:
                        data["turu"] = tur_cevir_ve_filtrele(
                            [metin_duzelt(k.get("adi", "")) for k in kid_dizi]
                        )
            except Exception:
                logger.debug("1000Kitap tür ayrıştırma hatası", exc_info=True)
            break

        # Açıklama fallback
        if not data["aciklama"]:
            desc = soup.select_one(".text-alt") or soup.select_one('div[property="description"]')
            if desc:
                data["aciklama"] = aciklama_duzelt(desc.text)

        if data["baslik"]:
            data["baslik"] = baslik_teknik_temizle(data["baslik"])
        return data if data["baslik"] else None
    except Exception:
        logger.warning("parse_1000kitap_json hatası", exc_info=True)
        return None
