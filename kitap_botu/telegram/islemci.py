"""
telegram/islemci.py — MetaBot mesaj işleme çekirdeği v1.0
"""

import asyncio
import html
import os
import re
import time

from telethon.errors import MessageNotModifiedError

from kitap_botu import ayarlar
from kitap_botu import config
from kitap_botu import durum
from kitap_botu import panel
from kitap_botu.arama import kitap_bilgisi_getir, zenginlestir, katki_ekle, _run
from kitap_botu.gemini_client import gemini_kart_uret
from kitap_botu.kurulum import env_yukle
from kitap_botu.logger import get_logger
from kitap_botu.metin.temizleme import metni_temizle, basit_bilgi_cikar
from kitap_botu.scrapers import goodreads
from kitap_botu.veri.model import veri_kalibi, durum_belirle

logger = get_logger(__name__)

# Bot kartının imzası — dinleyiciler.py ile senkron olmalı
BOT_IMZALARI = ("👤", "📘", "💾")

# Bu simgeyi içeren mesajlara MetaBot asla dokunmaz (elle / yapay zeka ile doldurulan kartlar)
KILIT_SIMGESI = "🔒"

# Toplu yüklemelerde aynı anda çok sayıda mesaj.edit() çağrısının FloodWait
# tetiklemesini önlemek için düzenleme istekleri sıraya alınır.
_duzenleme_kilidi: asyncio.Lock | None = None


def _kilidi_al() -> asyncio.Lock:
    global _duzenleme_kilidi
    if _duzenleme_kilidi is None:
        _duzenleme_kilidi = asyncio.Lock()
    return _duzenleme_kilidi

# Kaynak URL → görünen ad
_KAYNAK_LABEL: dict[str, str] = {
    "kitapyurdu.com":     "Kitapyurdu",
    "amazon.com.tr":      "Amazon TR",
    "1000kitap.com":      "1000Kitap",
    "bkmkitap.com":       "BKM Kitap",
    "idefix.com":         "İdefix",
    "goodreads.com":      "Goodreads",
    "storytel.com":       "Storytel",
    "martiyayinlari.com": "Martı Yayınları",
    "openlibrary.org":    "Open Library",
}


def _kaynak_label(url: str) -> str:
    """URL'den kaynak adını çıkarır. Dinamik kaynakları ve tanınmayan siteleri de kapsar."""
    if not url:
        return None
    # Önce dinamik (sihirbazla eklenmiş) kaynaklara bak
    try:
        from kitap_botu import ayarlar as _ay
        for domain, ad in (_ay.dinamik_kaynaklar() or {}).items():
            if domain in url:
                return ad
    except Exception:
        pass
    # Sabit kod yazılmış kaynaklar
    for domain, label in _KAYNAK_LABEL.items():
        if domain in url:
            return label
    # DÜZELTİLDİ: Yerleşik listede olmayan (evrensel kaynaktan gelen)
    # bir site ise, "Evrensel" yazmak yerine dinamik.site_adi_uret()
    # ile gerçek site adını türet.
    try:
        from kitap_botu.scrapers.dinamik import site_adi_uret
        return site_adi_uret(url)
    except Exception:
        return None


def _oy_formatla(sayi_str: str) -> str:
    """59296 → 59.296  (binlik nokta ayracı)"""
    try:
        sayi = int(str(sayi_str).replace(".", "").replace(",", ""))
        return f"{sayi:,}".replace(",", ".")
    except (ValueError, TypeError):
        return str(sayi_str)


def _kart_olustur(bilgi: dict, dosya_turu: str, durum_bilgisi: str, kaynak: str = None,
                  aciklama_limit: int | None = None) -> str:
    """
    Telegram HTML bilgi kartı.

    Sıralama:
      1. KİMLİK   : Yazar · Başlık
      2. KİTAP    : Seri · Tür · Puan (okunur oy sayısı)
      3. YAYIN    : Yayınevi · Çevirmen · Özgün Ad · Tarih · Sayfa · ISBN
      4. DOSYA    : 💾 PDF · (Clear Scan)
      5. AÇIKLAMA : Genişleyebilir
      6. KAYNAK   : Kaynak: Kitapyurdu
      
    """
    e = html.escape

    baslik   = e(bilgi.get("baslik")  or "Bilinmiyor")
    yazar    = e(bilgi.get("yazar")   or "Bilinmiyor")
    ozet_raw = bilgi.get("aciklama")  or "Açıklama yok."
    if aciklama_limit is not None and len(ozet_raw) > aciklama_limit:
        ozet_raw = ozet_raw[:max(aciklama_limit - 3, 0)].rstrip() + "…"
    ozet = e(ozet_raw)

    # ── 1. KİMLİK
    m  = f"👤 <b>Yazar</b>  {yazar}\n"
    m += f"📘 <b>Kitap</b>  {baslik}\n"

    # ── 2. KİTAP BİLGİSİ
    if bilgi.get("seri"):
        m += f"🔖 <b>Seri</b>  {e(bilgi['seri'])}\n"
    if bilgi.get("turu"):
        m += f"🏷  <b>Tür</b>  {e(bilgi['turu'])}\n"
    if bilgi.get("puan"):
        puan_str = f"⭐ <b>Puan</b>  {e(str(bilgi['puan']))}"
        if bilgi.get("oy_sayisi"):
            puan_str += f"  <i>({_oy_formatla(bilgi['oy_sayisi'])} oy)</i>"
        m += puan_str + "\n"

    # ── 3. YAYIN BİLGİSİ
    if bilgi.get("yayinevi") and ayarlar.al("kart_goster_yayinevi"):
        m += f"🏢 <b>Yayınevi</b>  {e(bilgi['yayinevi'])}\n"
    if bilgi.get("cevirmen"):
        m += f"🌐 <b>Çevirmen</b>  {e(bilgi['cevirmen'])}\n"
    if bilgi.get("orijinal_ad"):
        m += f"🔤 <b>Özgün Ad</b>  {e(bilgi['orijinal_ad'])}\n"
    if bilgi.get("tarih") and ayarlar.al("kart_goster_tarih"):
        m += f"📅 <b>Tarih</b>  {e(str(bilgi['tarih']))}\n"
    if bilgi.get("sayfa") and ayarlar.al("kart_goster_sayfa"):
        m += f"📄 <b>Sayfa</b>  {e(str(bilgi['sayfa']))}\n"
    if bilgi.get("isbn") and ayarlar.al("kart_goster_isbn"):
        m += f"🔢 <b>ISBN</b>  {e(str(bilgi['isbn']))}\n"

    # ── 4. DOSYA BİLGİSİ  →  💾 PDF · (Clear Scan)
    m += f"\n💾 {e(dosya_turu)}  ·  ({e(durum_bilgisi)})\n"

    # ── 5. AÇIKLAMA
    m += f"\n📝 <b>Açıklama</b>\n<blockquote expandable>{ozet}</blockquote>"

    # ── 6. KAYNAKLAR  →  🔗 Kaynak: Kitapyurdu, Goodreads, 1000Kitap
    # Asıl kaynak + karta alan ekleyen diğer kaynaklar (bkz. arama.katki_ekle),
    # virgülle ayrılmış, her biri kendi sayfasına link.
    kaynaklar = []
    ana_label = None
    if bilgi.get("link"):
        ana_label = _kaynak_label(bilgi["link"]) or kaynak or "Kaynak"
        kaynaklar.append(f'<a href="{e(bilgi["link"])}">{e(ana_label)}</a>')
    for k in bilgi.get("ek_kaynaklar") or []:
        if k["ad"] == ana_label:
            continue
        if k.get("link"):
            kaynaklar.append(f'<a href="{e(k["link"])}">{e(k["ad"])}</a>')
        else:
            kaynaklar.append(e(k["ad"]))
    if kaynaklar:
        m += "\n\n🔗 Kaynak: " + ", ".join(kaynaklar)

    return m


# ---------------------------------------------------------------------------
# /form ve /uygula — Elle veri girişi akışı
# ---------------------------------------------------------------------------
#
# Kullanıcı bir kitap mesajının ÜZERİNE "/form" yazdığında bot, tüm
# alanları BOŞ olarak gösteren bir şablon kart üretir (yalnızca
# etiketler görünür, hiçbir arama yapılmaz). Kullanıcı bu şablonu elle
# doldurup en alta "/uygula" ekleyip tekrar düzenlediğinde, bot SADECE
# "/uygula" satırını siler ve mesajın geri kalanını olduğu gibi bırakır
# — hiçbir kaynakta arama yapılmaz, kullanıcının yazdığı METİN nihai
# kart olarak kabul edilir.

_FORM_SABLONU = (
    "👤 <b>Yazar</b>  \n"
    "📘 <b>Kitap</b>  \n"
    "🔖 <b>Seri</b>  \n"
    "🏷  <b>Tür</b>  \n"
    "⭐ <b>Puan</b>  \n"
    "🏢 <b>Yayınevi</b>  \n"
    "🌐 <b>Çevirmen</b>  \n"
    "🔤 <b>Özgün Ad</b>  \n"
    "📅 <b>Tarih</b>  \n"
    "📄 <b>Sayfa</b>  \n"
    "🔢 <b>ISBN</b>  \n"
    "\n💾 {dosya_turu}  ·  ({durum_bilgisi})\n"
    "\n📝 <b>Açıklama</b>\n<blockquote expandable></blockquote>"
    "\n\n<i>Yukarıdaki alanları doldurun. Bitirince en alta "
    "/uygula yazıp tekrar gönderin — bot hiçbir kaynakta arama yapmadan "
    "yazdığınızı olduğu gibi kaydedecek.</i>"
)


def form_sablonu_olustur(dosya_turu: str, durum_bilgisi: str) -> str:
    """/form komutu için boş şablon kartı üretir."""
    return _FORM_SABLONU.format(dosya_turu=html.escape(dosya_turu),
                                 durum_bilgisi=html.escape(durum_bilgisi))


def ai_format_promptu_olustur(
    yazar: str = "",
    baslik: str = "",
    dosya_turu: str = "EPUB",
    durum_bilgisi: str = "Okundu",
) -> str:
    """
    /format komutu için yapay zeka aracına kopyalanacak hazır prompt üretir.
    Yazar ve kitap adı dosya adından otomatik doldurulur.
    """
    yazar_temiz = (yazar or "").strip()
    baslik_temiz = (baslik or "").strip()
    if yazar_temiz and baslik_temiz:
        kitap_satiri = f"{yazar_temiz} - {baslik_temiz}"
    elif baslik_temiz:
        kitap_satiri = baslik_temiz
    elif yazar_temiz:
        kitap_satiri = yazar_temiz
    else:
        kitap_satiri = "[BURAYA KİTAP ADI VE YAZAR]"

    return (
        "Aşağıdaki kitap için Telegram bilgi kartı hazırla.\n"
        "Sadece emin olduğun bilgileri yaz, bilmediğin satırları tamamen sil.\n"
        "Açıklamayı Türkçe, akıcı ve spoiler vermeden yaz.\n"
        "Türleri Türkçe ve # etiketiyle ver.\n"
        "Bilgi kartındaki hiçbir alana (yazar, kitap, yayınevi, açıklama vb.) link, URL, hyperlink veya [1] gibi köşeli parantezli atıf ekleme.\n"
        "Yararlandığın kaynakları yalnızca en alttaki 🔗 Kaynak: satırında virgülle ayırarak yaz (örn. 🔗 Kaynak: Kitapyurdu, Goodreads).\n"
        "Çıktıda 'Kitap:' satırını yazma, doğrudan 👤 Yazar satırıyla başla ve bölümler arasındaki boş satırları koru.\n"
        "Çıktıyı başka hiçbir yorum eklemeden, birebir aşağıdaki şablonda ver:\n\n"
        f"Kitap: {kitap_satiri}\n\n"
        f"👤 Yazar  {yazar_temiz}\n"
        f"📘 Kitap  {baslik_temiz}\n"
        "🔖 Seri  \n"
        "🏷  Tür  \n"
        "⭐ Puan  \n"
        "🏢 Yayınevi  \n"
        "🌐 Çevirmen  \n"
        "🔤 Özgün Ad  \n"
        "📅 Tarih  \n"
        "📄 Sayfa  \n"
        "🔢 ISBN  \n\n"
        f"💾 {dosya_turu}  ·  ({durum_bilgisi})\n\n"
        "📝 Açıklama\n"
        "...\n\n"
        "🔗 Kaynak: \n\n"
        f"{KILIT_SIMGESI} Manuel"
    )


def mesaj_bicimli_mi(mesaj) -> bool:
    """Mesajın Telegram kalın/alıntı biçimlendirmesine zaten sahip olup olmadığını kontrol eder."""
    entities = getattr(mesaj, "entities", None) or []
    for ent in entities:
        ad = type(ent).__name__
        if ad in ("MessageEntityBlockquote", "MessageEntityBold"):
            return True
    return False


def _ic_linkleri_temizle(metin: str) -> str:
    """Kart gövdesinde yapay zekanın eklediği istenmeyen link ve atıfları temizler."""
    # 1. Parantez içi markdown atıfları: ([kitapyurdu.com](https://...))
    s = re.sub(r"\s*\(\s*\[[^\]]+\]\(https?://[^)]+\)\s*\)", "", metin)
    # 2. Satır içi markdown link: [Metin](https://...) -> Metin
    #    (Düz (https://...) temizliğinden ÖNCE çalışmalı, aksi hâlde [Metin] köşeli parantezli kalır.)
    s = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", s)
    # 3. Parantez içi düz URL: (https://...)
    s = re.sub(r"\s*\(\s*https?://[^)]+\s*\)", "", s)
    # 4. Köşeli parantezli sayısal atıflar: [1], [2, 3], [1][2]
    s = re.sub(r"\s*\[\d+(?:\s*[,–-]\s*\d+)*\]", "", s)
    # 5. Çıplak URL'ler
    s = re.sub(r"\s*https?://[^\s)\]>]+", "", s)
    # 6. Noktalama öncesi oluşan fazla boşlukları düzelt
    s = re.sub(r"[ \t]+([.,;:!?])", r"\1", s)
    return s


def _kaynak_satirini_bicimlendir(ham_satir: str) -> str:
    """🔗 Kaynak: satırını otomatik kartlarla aynı Telegram HTML biçimine çevirir."""
    govde = re.sub(r"^\s*🔗?\s*Kaynak\s*:\s*", "", ham_satir or "", flags=re.IGNORECASE).strip()
    if not govde or govde in ("...", "-"):
        return ""
    ogeler = []
    for parca in govde.split(","):
        p = parca.strip()
        if not p:
            continue
        # [Ad](https://...)
        m_md = re.match(r"^\[([^\]]+)\]\((https?://[^)]+)\)$", p)
        if m_md:
            ad, url = m_md.group(1).strip(), m_md.group(2).strip()
            ogeler.append(f'<a href="{html.escape(url)}">{html.escape(ad)}</a>')
            continue
        # Ad (https://...)
        m_par = re.match(r"^(.+?)\s*\((https?://[^)]+)\)$", p)
        if m_par:
            ad, url = m_par.group(1).strip(), m_par.group(2).strip()
            ogeler.append(f'<a href="{html.escape(url)}">{html.escape(ad)}</a>')
            continue
        # Çıplak URL
        if re.match(r"^https?://\S+$", p):
            ad = _kaynak_label(p) or p
            ogeler.append(f'<a href="{html.escape(p)}">{html.escape(ad)}</a>')
            continue
        # Düz kaynak adı (sayısal atıf varsa temizle)
        ad = re.sub(r"\s*\[\d+\]", "", p).strip()
        if ad:
            ogeler.append(html.escape(ad))
    return ("\n\n🔗 Kaynak: " + ", ".join(ogeler)) if ogeler else ""


def kilitli_kart_bicimlendir(text: str) -> str:
    """
    Yapay zekadan kopyalanıp yapıştırılan düz metin 🔒 kartını tek seferliğine
    Telegram HTML biçimine çevirir:
      - Başta kaldıysa 'Kitap: ...' satırını temizler.
      - Gövdedeki istenmeyen link, URL ve [1] atıflarını temizler.
      - Bilinen alan başlıklarını <b>kalın</b> yapar.
      - 📝 Açıklama gövdesini <blockquote expandable> içine alır.
      - Varsa 🔗 Kaynak: satırını otomatik kart formatında en alta koyar.
      - 🔒 satırını kaldırır.
    """
    temiz = (text or "").replace("\r\n", "\n").strip()
    temiz = re.sub(r"^\s*Kitap\s*:[^\n]*\n+", "", temiz, flags=re.IGNORECASE)
    # 🔒 satırını en başta temizle
    temiz = re.sub(r"\n?\s*" + re.escape(KILIT_SIMGESI) + r"[^\n]*$", "", temiz).strip()

    # En alttaki 🔗 Kaynak: satırını ayır
    kaynak_html = ""
    m_kaynak = re.search(r"\n?\s*🔗\s*Kaynak\s*:[^\n]*$", temiz, flags=re.IGNORECASE)
    if m_kaynak:
        kaynak_html = _kaynak_satirini_bicimlendir(m_kaynak.group(0))
        temiz = temiz[:m_kaynak.start()].strip()

    # Gövdedeki istenmeyen link ve atıfları temizle
    temiz = _ic_linkleri_temizle(temiz)

    # Yapay zeka alanları tek satırda yapıştırdıysa her alan emojisinden önce satır başı ekle
    temiz = re.sub(r"(?<!\n)(📘|🔖|🏷|⭐|🏢|🌐|🔤|📅|📄|🔢)", r"\n\1", temiz)

    def _kalinla(parca_escaped: str) -> str:
        etiket_deseni = (
            r"(👤|📘|🔖|🏷 ?|⭐|🏢|🌐|🔤|📅|📄|🔢|📝)\s+"
            r"(Yazar|Kitap|Seri|Tür|Puan|Yayınevi|Çevirmen|Özgün Ad|"
            r"Tarih|Sayfa|ISBN|Açıklama)"
        )
        return re.sub(etiket_deseni, lambda m: f"{m.group(1)} <b>{m.group(2)}</b>", parca_escaped)

    m_acik = re.search(r"(📝\s*Açıklama[ \t]*\n?)([\s\S]*)$", temiz)
    if m_acik:
        ust_kisim = temiz[:m_acik.start()].strip()
        ozet_kisim = m_acik.group(2).strip()

        ust_kisim = re.sub(r"(?<!\n)\n(💾)", r"\n\n\1", ust_kisim)
        ust_html = _kalinla(html.escape(ust_kisim))
        ozet_html = html.escape(ozet_kisim) if ozet_kisim else "Açıklama yok."

        return f"{ust_html}\n\n📝 <b>Açıklama</b>\n<blockquote expandable>{ozet_html}</blockquote>{kaynak_html}"

    temiz = re.sub(r"(?<!\n)\n(💾)", r"\n\n\1", temiz)
    return _kalinla(html.escape(temiz)) + kaynak_html


def uygula_komutu_mu(text: str) -> bool:
    """Mesajda /uygula komutu var mı (form doldurma sonrası) kontrol eder."""
    return bool(re.search(r"(^|\s)/uygula(\s|$)", text or ""))


def uygula_isle(text: str) -> str:
    """
    /uygula komutunu metinden temizler, geri kalanını GÜVENLİ HTML
    olarak döndürür.

    KRİTİK DÜZELTME: Önceki sürüm, Telethon'dan gelen mesaj metnini
    (mesaj.text) HAM HTML sanıp doğrudan parse_mode="html" ile tekrar
    gönderiyordu. Ancak kullanıcının kendi yazdığı serbest metin
    içinde "<", ">" gibi karakterler geçerse, bu metin GEÇERSİZ/YARIM
    HTML olarak yorumlanıyor ve Telethon'un parse_mode="html"
    ayrıştırıcısı "ValueError: Failed to parse message" hatasıyla
    çöküyordu — bu da botun tamamen kilitlenmesine (fatal error) yol
    açabiliyordu.

    ÇÖZÜM: Kullanıcının döndürdüğü metin ARTIK HTML olarak GÜVENİLMEZ.
    Önce tüm HTML özel karakterleri (<, >, &) escape edilir (böylece
    kullanıcının yazdığı hiçbir karakter asla etiket olarak
    yorumlanmaz), sonra yalnızca botun KENDİ eklediği ve güvenliği
    bilinen birkaç biçimlendirme kalıbı (📝 Açıklama başlığı vb.)
    tekrar HTML'e çevrilir. Bu sayede kullanıcı formda ne yazarsa
    yazsın (< > & dahil) mesaj ASLA bozulmaz veya botu çökertmez.
    """
    temiz = re.sub(r"(^|\s)/uygula(\s|$)", " ", text).strip()
    if not temiz:
        return temiz

    # Önce TÜMÜNÜ güvenli hale getir — kullanıcının yazdığı hiçbir
    # karakter artık HTML etiketi olarak yorumlanamaz.
    guvenli = html.escape(temiz)

    # Botun kendi şablonunda kullandığı sabit başlıkları (kullanıcı
    # silmediyse) tekrar kalın yapmak için, yalnızca satır başındaki
    # bilinen emoji+etiket kalıplarını arayıp GÜVENLİ şekilde <b> ile
    # sarıyoruz. Bu regex kullanıcı girdisiyle DEĞİL, yalnızca sabit
    # emoji listesiyle eşleşir; bu yüzden risksizdir.
    def _kalin_yap(m: "re.Match") -> str:
        return f"{m.group(1)} <b>{m.group(2)}</b>"

    etiket_deseni = (
        r"(👤|📘|🔖|🏷 ?|⭐|🏢|🌐|🔤|📅|📄|🔢|📝)\s+"
        r"(Yazar|Kitap|Seri|Tür|Puan|Yayınevi|Çevirmen|Özgün Ad|"
        r"Tarih|Sayfa|ISBN|Açıklama)"
    )
    guvenli = re.sub(etiket_deseni, _kalin_yap, guvenli)

    return guvenli





def gemini_anahtari_al() -> str:
    """GEMINI_API_KEY değerini okur; boşsa .env dosyasını yeniden yükler."""
    api_key = (os.getenv("GEMINI_API_KEY") or config.GEMINI_API_KEY or "").strip()
    if not api_key:
        env_yukle()
        api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    return api_key


async def gemini_ile_kart_doldur(mesaj, hata_yaz: bool = True) -> bool:
    """
    Bir PDF/EPUB mesajının dosya adından /format istemini oluşturup Gemini API
    üzerinden bilgi kartı üretir ve mesajı HTML kart olarak günceller.
    """
    if not getattr(mesaj, "file", None) or not getattr(mesaj.file, "name", None):
        return False
    dosya_adi = mesaj.file.name.lower()
    if not (dosya_adi.endswith(".pdf") or dosya_adi.endswith(".epub")):
        return False

    api_key = gemini_anahtari_al()
    if not api_key:
        if hata_yaz:
            try:
                await mesaj.edit(
                    text="⚠️ GEMINI_API_KEY tanımlı değil. .env dosyasına veya kurulum ekranına ekleyin.",
                    parse_mode=None,
                    link_preview=False,
                )
            except Exception:
                logger.warning("GEMINI_API_KEY eksik uyarısı yazılamadı", exc_info=True)
        return False

    baslangic_ts = time.monotonic()
    dosya_turu = "PDF" if dosya_adi.endswith(".pdf") else "EPUB"
    durum_bilgisi = durum_belirle(mesaj.file.name)
    basit = basit_bilgi_cikar(mesaj.file.name)
    prompt_metni = ai_format_promptu_olustur(
        yazar=basit.get("yazar") or "",
        baslik=basit.get("baslik") or "",
        dosya_turu=dosya_turu,
        durum_bilgisi=durum_bilgisi,
    )
    try:
        ham_yanit = await asyncio.to_thread(
            gemini_kart_uret,
            prompt_metni,
            api_key,
            os.getenv("GEMINI_MODEL") or config.GEMINI_MODEL,
        )
        if "👤" not in ham_yanit and "📘" not in ham_yanit:
            logger.warning("/gemini geçerli kart döndürmedi (%s): %s", mesaj.file.name, ham_yanit[:150])
            if hata_yaz:
                await mesaj.edit(
                    text="⚠️ Gemini bu kitap için doğrulanmış kart üretemedi (kitap verisi bulunamadı veya arama kotası doldu).",
                    parse_mode=None,
                    link_preview=False,
                )
            return False
        bicimli = kilitli_kart_bicimlendir(ham_yanit)
        async with _kilidi_al():
            await mesaj.edit(text=bicimli, parse_mode="html", link_preview=False)
        logger.info("✨ /gemini kartı dolduruldu: %s", mesaj.file.name)
        panel.sonuc_yaz(
            "GEMINI",
            basit.get("baslik") or mesaj.file.name,
            "Gemini ile dolduruldu",
            time.monotonic() - baslangic_ts,
        )
        return True
    except MessageNotModifiedError:
        return False
    except Exception as exc:
        logger.warning("/gemini kartı oluşturulurken hata: %s", exc, exc_info=True)
        if hata_yaz:
            try:
                await mesaj.edit(
                    text=f"❌ Gemini kartı oluşturulamadı: {exc}",
                    parse_mode=None,
                    link_preview=False,
                )
            except Exception:
                pass
        return False


async def islem_yap(
    mesaj,
    zorla_guncelle: bool = False,
    sadece_dosya_adi: bool = False,
    bos_ise_atla: bool = False,
) -> bool:
    if not mesaj.file or not mesaj.file.name:
        return False
    dosya_adi = mesaj.file.name.lower()
    if not (dosya_adi.endswith(".pdf") or dosya_adi.endswith(".epub")):
        return False

    baslangic_ts = time.monotonic()
    text = mesaj.text or ""
    dosya_turu    = "PDF" if dosya_adi.endswith(".pdf") else "EPUB"
    durum_bilgisi = durum_belirle(mesaj.file.name)

    # ── /format ────────────────────────────────────────────────────────────
    # Dosya adından yazar ve kitap adını otomatik çıkarıp yapay zeka aracına
    # kopyalanabilir hazır promptu doğrudan kitabın altına yazar.
    if re.search(r"(^|\s)/format(\s|$)", text):
        basit = basit_bilgi_cikar(mesaj.file.name)
        prompt_metni = ai_format_promptu_olustur(
            yazar=basit.get("yazar") or "",
            baslik=basit.get("baslik") or "",
            dosya_turu=dosya_turu,
            durum_bilgisi=durum_bilgisi,
        )
        try:
            await mesaj.edit(text=prompt_metni, parse_mode=None, link_preview=False)
            logger.info("📋 /format promptu yazıldı: %s", mesaj.file.name)
            panel.sonuc_yaz("FORMAT", basit.get("baslik") or mesaj.file.name, "AI promptu hazırlandı", time.monotonic() - baslangic_ts)
        except MessageNotModifiedError:
            pass
        except Exception:
            logger.warning("/format promptu yazılırken hata", exc_info=True)
        return

    # ── /gemini ────────────────────────────────────────────────────────────
    # /format ile aynı istemi Gemini API'sine gönderir, gelen yanıtı
    # kilitli_kart_bicimlendir() ile HTML karta çevirip mesajı günceller.
    if re.search(r"(^|\s)/gemini(\s|$)", text):
        await gemini_ile_kart_doldur(mesaj, hata_yaz=True)
        return

    # ── Kilitli mesaj (🔒) ─────────────────────────────────────────────────
    # Mesajda 🔒 varsa MetaBot hiçbir sitede arama yapmaz.
    # Yalnızca yapay zekadan yeni yapıştırılmış düz metin bir kartsa (henüz
    # kalın/katlanır biçimlendirme yoksa) tek seferliğine Telegram HTML
    # biçimine çevirir; sonraki tüm düzenlemelerde tamamen atlar.
    if KILIT_SIMGESI in text:
        prompt_imzasi = "Aşağıdaki kitap için Telegram bilgi kartı hazırla"
        if not mesaj_bicimli_mi(mesaj) and "📝" in text and prompt_imzasi not in text:
            bicimli = kilitli_kart_bicimlendir(text)
            try:
                await mesaj.edit(text=bicimli, parse_mode="html", link_preview=False)
                logger.info("🔒 Kilitli kart biçimlendirildi: %s", mesaj.file.name)
                panel.sonuc_yaz("MANUEL", mesaj.file.name, "Biçimlendirildi 🔒", time.monotonic() - baslangic_ts)
            except MessageNotModifiedError:
                pass
            except Exception:
                logger.warning("Kilitli kart biçimlendirilirken hata", exc_info=True)
        else:
            logger.debug("🔒 Kilitli mesaj atlandı: %s", mesaj.file.name)
        return

    # ── /form ──────────────────────────────────────────────────────────────
    # Kullanıcı boş bir şablon ister. Hiçbir arama/istatistik/önbellek
    # işlemi yapılmaz — yalnızca boş etiketli kart gösterilir.
    if re.search(r"(^|\s)/form(\s|$)", text):
        try:
            await mesaj.edit(
                text=form_sablonu_olustur(dosya_turu, durum_bilgisi),
                parse_mode="html", link_preview=False,
            )
        except MessageNotModifiedError:
            pass
        except Exception:
            logger.warning("/form kartı gösterilirken hata", exc_info=True)
        return

    # ── /uygula ────────────────────────────────────────────────────────────
    # Kullanıcı formu elle doldurup /uygula ekledi. HİÇBİR kaynakta arama
    # yapılmaz; yalnızca "/uygula" ibaresi temizlenip mesaj olduğu gibi
    # bırakılır (kullanıcının yazdığı metin GÜVENLİ HTML olarak escape
    # edilip yeniden kalınlaştırılır — bkz. uygula_isle). Veritabanına
    # da kaydedilmez — bu tamamen kullanıcının kendi elle girdiği, tek
    # seferlik bir düzenlemedir; sonraki bir /good veya link paylaşımı
    # normal şekilde çalışmaya devam eder.
    if uygula_komutu_mu(text):
        temiz_metin = uygula_isle(text)
        try:
            await mesaj.edit(text=temiz_metin, parse_mode="html", link_preview=False)
            logger.info("✅ /uygula: kullanıcı verisi hiçbir arama yapılmadan kaydedildi (%s)",
                        mesaj.file.name)
            panel.sonuc_yaz("MANUEL", mesaj.file.name, "Elle kaydedildi", time.monotonic() - baslangic_ts)
        except MessageNotModifiedError:
            pass
        except Exception:
            logger.warning("/uygula HTML ile başarısız oldu, düz metin deneniyor", exc_info=True)
            # Son çare güvenlik ağı: HTML parse'ı beklenmedik bir
            # nedenle yine başarısız olursa, en azından kullanıcının
            # verisini düz metin olarak kaydedip mesajı boş/hatalı
            # bırakmayalım.
            try:
                duz_metin = re.sub(r"(^|\s)/uygula(\s|$)", " ", text).strip()
                await mesaj.edit(text=duz_metin, parse_mode=None, link_preview=False)
                logger.info("✅ /uygula: düz metin olarak kaydedildi (%s)", mesaj.file.name)
            except Exception:
                logger.error("/uygula düz metin denemesi de başarısız oldu", exc_info=True)
        return

    durum.arttir("toplam_taranan")
    durum.guncelle(su_an_islenen=mesaj.file.name, aktif_kanal_id=mesaj.chat_id)

    # Manuel Goodreads kısmi güncelleme
    manuel_gr_link = None
    if "/good" in text:
        m = re.search(r"/good(?:reads)?\s+(https?://[^\s]+)", text)
        if m:
            manuel_gr_link = m.group(1)
            text           = text.replace(m.group(0), "").strip()
            zorla_guncelle = True

    bot_imzasi      = any(s in text for s in BOT_IMZALARI)
    has_link        = "http" in text
    manuel_mudahale = has_link or (text.strip() and not bot_imzasi)

    if bot_imzasi and not zorla_guncelle and not has_link:
        return

    if sadece_dosya_adi:
        adaylar = [(mesaj.file.name, False)]
    elif has_link:
        adaylar = [(text, True)]
    elif manuel_mudahale:
        adaylar = [(text, True)]
    else:
        adaylar = [(mesaj.file.name, False)]

    bilgi: dict | None = None
    kaynak: str | None = None

    for arama_metni, manuel_mod in adaylar:
        if not arama_metni.strip():
            continue
        bilgi, kaynak = await kitap_bilgisi_getir(
            arama_metni, manuel_mod=manuel_mod
        )
        if bilgi:
            break

    # NOT: Kullanıcı yalnızca SADE bir Goodreads linki paylaşırsa (örn.
    # "https://goodreads.com/book/show/..." — /good komutu OLMADAN),
    # bu zaten yukarıdaki kitap_bilgisi_getir() → arama.py'deki
    # DIREKT_URL_KAYNAKLAR eşleşmesiyle goodreads.ara(direct_url=...)
    # çağrılır ve TÜM alanlar (yazar, açıklama, orijinal ad, çevirmen
    # varsa, puan, tür, seri) doldurulur. Bu, her Türkçe kitabın ayrı
    # bir Goodreads sayfası olmayabileceği gerçeğiyle tutarlıdır —
    # kullanıcı özellikle bir Goodreads linki verdiyse, o an elindeki
    # TEK kaynak odur ve tam veri beklenir.
    #
    # /good <link> KOMUTU ise farklı bir niyeti temsil eder: kullanıcı
    # zaten başka bir kaynaktan (Kitapyurdu vb.) doğru Türkçe veriyi
    # bulmuştur, yalnızca Goodreads'in EK verilerini (puan/oy/tür/seri)
    # istemektedir — bu yüzden /good'da yalnızca zenginleştirme
    # yapılır, mevcut doğru veriler asla Goodreads verisiyle ezilmez.
    if manuel_gr_link and bilgi:
        try:
            ek = await _run(goodreads.ara, None, direct_url=manuel_gr_link)
            gr_alanlar = ("puan", "oy_sayisi", "turu", "seri")
            guncellendi = False
            if ek:
                # /good yalnızca EK bir zenginleştirmedir — asıl bilgi
                # başka bir kaynaktan (Kitapyurdu vb.) zaten gelmiştir,
                # Goodreads yalnızca puan/tür/seri/oy tamamlar. Mevcut
                # doğru Türkçe veriler asla ezilmez.
                for field in gr_alanlar:
                    if ek.get(field):
                        bilgi[field] = ek[field]
                        guncellendi = True
                # Kaynak linki asıl kaynakta (örn. Kitapyurdu) kalır;
                # Goodreads, katkı yaptıysa kartta "Zenginleştirme"
                # satırında kendi linkiyle gösterilir.
                if guncellendi:
                    katki_ekle(bilgi, "Goodreads", manuel_gr_link)

            if not guncellendi:
                # Goodreads linki bir şey vermedi (muhtemelen WAF engeli).
                # Kullanıcının niyeti "bu kitabı zenginleştir" olduğu için
                # sessizce vazgeçmek yerine yedek kaynağı (1000Kitap)
                # dener — bkz. arama.py.
                logger.info("/good: Goodreads linki veri döndürmedi, yedek kaynaklar deneniyor")
                from kitap_botu.arama import zenginlestir_yedek_kaynaklar
                await zenginlestir_yedek_kaynaklar(bilgi)
        except Exception:
            logger.warning("/good GR güncellemesi hatası", exc_info=True)

    if bilgi:
        if not manuel_gr_link:
            await zenginlestir(bilgi)

    if not bilgi:
        durum.arttir("bulunamayan")
        if bos_ise_atla and bot_imzasi:
            logger.info("Eksik tarama: hâlâ bulunamadı, mevcut kart korundu (%s)", mesaj.file.name)
            return False
        basit  = basit_bilgi_cikar(mesaj.file.name)
        bilgi  = veri_kalibi()
        bilgi["baslik"]   = basit["baslik"]
        bilgi["yazar"]    = basit["yazar"]
        bilgi["aciklama"] = "Açıklama bulunamadı."
        kaynak = "Tahmin"
        logger.info("Bulunamadı, tahmin: %s", mesaj.file.name)
    else:
        durum.arttir("bulunan")

    metin_msg = _kart_olustur(bilgi, dosya_turu, durum_bilgisi, kaynak)
    # İlk denemede açıklama kısaltılmaz (Telegram Premium sınırı yüksek).
    # Telegram API yine de MediaCaptionTooLongError döndürürse (çok uzun
    # açıklamalarda veya Premium olmayan hesapta) kademeli kısaltılır.
    _limitler = [3500, 2800, 1800, 1400, 900, 500, 250, 0]

    # FloodWaitError: Telegram hız sınırına takıldık.
    # Toplu atışlarda çok sık düzenleme yapıldığında bu olur.
    # Kilit sayesinde düzenlemeler sırayla ve aralıklı yapılır.
    kitap_gosterim = bilgi.get("baslik") or mesaj.file.name
    if kaynak == "Tahmin":
        kaynak_ozet = "Kaynak bulunamadı"
    else:
        ekler = [k["ad"] for k in (bilgi.get("ek_kaynaklar") or []) if k.get("ad") and k["ad"] != kaynak]
        kaynak_ozet = f"{kaynak} + {', '.join(ekler)}" if ekler else (kaynak or "-")

    duzenlendi = False
    async with _kilidi_al():
        for _deneme in range(12):
            try:
                await mesaj.edit(text=metin_msg, parse_mode="html", link_preview=False)
                duzenlendi = True
                etiket = "BULUNDU" if kaynak != "Tahmin" else "TAHMİN"
                logger.info("✅ %s: %s (%s)", etiket,
                            html.escape(bilgi.get("baslik") or ""), kaynak)
                panel.sonuc_yaz(etiket, kitap_gosterim, kaynak_ozet, time.monotonic() - baslangic_ts)
                # Sonraki düzenleme için minimum bekleme (hız sınırı önlemi)
                await asyncio.sleep(6)
                break
            except MessageNotModifiedError:
                break
            except Exception as _exc:
                _exc_type = type(_exc).__name__
                if "FloodWait" in _exc_type or "FloodWaitError" in _exc_type:
                    # Bekleme süresini al
                    _bekleme = getattr(_exc, "seconds", None) or getattr(_exc, "capture", None) or 60
                    logger.warning("FloodWait: %d saniye bekleniyor...", _bekleme)
                    panel.olay_yaz("BEKLE", "Telegram hız sınırı", f"{int(_bekleme)} sn bekleniyor")
                    await asyncio.sleep(int(_bekleme) + 5)
                    continue
                if "MediaCaptionTooLong" in _exc_type and _limitler:
                    _lim = _limitler.pop(0)
                    logger.info("Kart caption sınırını aştı — açıklama %d karaktere kısaltılıyor.", _lim)
                    metin_msg = _kart_olustur(bilgi, dosya_turu, durum_bilgisi, kaynak,
                                              aciklama_limit=_lim)
                    continue
                logger.warning("Mesaj düzenleme hatası", exc_info=True)
                panel.olay_yaz("HATA", kitap_gosterim, _exc_type)
                break
    return duzenlendi
