"""
gemini_client.py — Gemini API üzerinden kitap bilgi kartı üretimi.

/gemini komutu çalıştırıldığında /format ile aynı istemi Google Gemini
API'sine gönderir ve ham metin yanıtını döndürür. Ücretsiz katman (free tier)
kota veya hız sınırına (429) takılırsa otomatik olarak aramasız moda ve
alternatif modellere geçer.
"""

import re
import time
import requests

from kitap_botu.logger import get_logger

logger = get_logger(__name__)

_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

_YEDEK_MODELLER = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
]


def _kod_bloklarini_temizle(metin: str) -> str:
    """Gemini yanıtı ```...``` kod bloğu içindeyse dış çerçeveyi temizler."""
    s = (metin or "").strip()
    m = re.match(r"^```[a-zA-Z0-9_-]*\s*\n([\s\S]*?)\n```\s*$", s)
    if m:
        return m.group(1).strip()
    return s


def _istek_gonder(
    url: str,
    api_key: str,
    prompt: str,
    arama_destegi: bool,
    timeout: int = 45,
) -> requests.Response:
    payload: dict = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2},
    }
    if arama_destegi:
        payload["tools"] = [{"google_search": {}}]

    return requests.post(
        url,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        json=payload,
        timeout=timeout,
    )


def _model_listesi_olustur(ana_model: str) -> list[str]:
    ilk = (ana_model or "gemini-2.5-flash").strip()
    liste = [ilk]
    for m in _YEDEK_MODELLER:
        if m not in liste:
            liste.append(m)
    return liste


def gemini_kart_uret(
    prompt: str,
    api_key: str,
    model: str = "gemini-2.5-flash",
    timeout: int = 45,
) -> str:
    """
    Verilen kitap kartı istemini Gemini API'ye gönderir ve metin yanıtını döndürür.
    Ücretsiz katman 429 kota/hız sınırında önce Google Arama olmadan tekrar dener,
    ardından yedek modellere geçer.
    """
    anahtar = (api_key or "").strip()
    if not anahtar:
        raise ValueError("GEMINI_API_KEY tanımlı değil.")

    modeller = _model_listesi_olustur(model)
    son_hata = ""

    for idx, model_adi in enumerate(modeller):
        url = f"{_GEMINI_API_BASE}/{model_adi}:generateContent"

        # Önce Google Arama desteğiyle dene; 400 veya 429 gelirse aramasız tekrar dene
        arama_kullanildi = True
        resp = _istek_gonder(url, anahtar, prompt, arama_destegi=True, timeout=timeout)
        if resp.status_code in (400, 429):
            logger.info(
                "Gemini (%s) arama destekli istekte %d döndürdü (%s), aramasız tekrar deneniyor.",
                model_adi, resp.status_code, resp.text[:160].strip(),
            )
            arama_kullanildi = False
            aramasiz_ek = (
                "\n\nNot: Şu an internet erişimin yoksa sadece kendi bilginden emin olduğun "
                "alanları (yazar, tür, özgün ad, özet vb.) doldur, bilmediğin satırları "
                "(ISBN, sayfa, çevirmen gibi) tamamen sil. Asla açıklama veya özür metni yazma, "
                "yalnızca şablondaki kartı ver."
            )
            resp = _istek_gonder(
                url, anahtar, prompt + aramasiz_ek, arama_destegi=False, timeout=timeout,
            )

        if resp.status_code in (429, 404, 503):
            son_hata = f"{model_adi} ({resp.status_code}): {resp.text[:250].strip()}"
            logger.warning("Gemini model sınırı/hatası, sonraki modele geçiliyor: %s", son_hata)
            if idx + 1 < len(modeller):
                time.sleep(1)
            continue

        if not resp.ok:
            hata_ozet = resp.text[:300].strip()
            raise RuntimeError(f"Gemini API hatası ({model_adi} / {resp.status_code}): {hata_ozet}")

        veri = resp.json()
        adaylar = veri.get("candidates") or []
        if not adaylar:
            son_hata = f"{model_adi}: boş yanıt"
            continue

        parcalar = (adaylar[0].get("content") or {}).get("parts") or []
        metinler = [p["text"] for p in parcalar if isinstance(p, dict) and p.get("text")]
        sonuc = _kod_bloklarini_temizle("\n".join(metinler))
        if sonuc:
            logger.info("Gemini yanıtı alındı: model=%s, arama=%s", model_adi, arama_kullanildi)
            return sonuc

        son_hata = f"{model_adi}: yanıtta metin bulunamadı"

    raise RuntimeError(f"Tüm Gemini modelleri kota/hız sınırına takıldı. Son hata: {son_hata}")
