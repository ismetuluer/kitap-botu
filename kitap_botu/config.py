"""
config.py
---------
Uygulama genelindeki tüm sabit değerler ve .env yüklemesi.

Hiçbir iş mantığı içermez — yalnızca değer tanımları.
Diğer tüm modüller buradan import eder:
    from kitap_botu.config import API_ID, HEDEF_KANALLAR, ...
"""

import os
import sys
from kitap_botu.kurulum import env_yukle
from kitap_botu.logger import get_logger

logger = get_logger(__name__)

# Windows'ta konsol UTF-8 kodlaması
if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

env_yukle()

# ==============================================================================
# Sürüm
# ==============================================================================
from datetime import datetime
BASLANGIC_ZAMANI = datetime.now()

UYGULAMA_ADI = "MetaBot"
SURUM = "v1.0"

# ==============================================================================
# Telegram API
# ==============================================================================
try:
    API_ID   = int(os.getenv("TELEGRAM_API_ID"))
    API_HASH = os.getenv("TELEGRAM_API_HASH")
except (TypeError, ValueError) as exc:
    logger.critical("TELEGRAM_API_ID veya TELEGRAM_API_HASH eksik/hatalı: %s", exc)
    sys.exit(1)

# ==============================================================================
# Hedef Kanallar
# ==============================================================================
_kanallar_str = os.getenv("HEDEF_KANALLAR", "").strip()
if _kanallar_str:
    HEDEF_KANALLAR: list[int] = [int(k.strip()) for k in _kanallar_str.split(",") if k.strip()]
else:
    HEDEF_KANALLAR = []
    logger.warning("HEDEF_KANALLAR .env'de bulunamadı — izlenecek kanal tanımlı değil.")

# Başlangıç değeri — dinamik kanal eklemeleri için referans
HEDEF_KANALLAR_BASLANGIC: list[int] = list(HEDEF_KANALLAR)

# Kanal görünen adları (isteğe bağlı, .env: KANAL_ISIMLERI=-100123:Kanal1,-100456:Kanal2)
KANAL_ISIMLERI: dict[int, str] = {}
_kanal_isimleri_str = os.getenv("KANAL_ISIMLERI", "").strip()
if _kanal_isimleri_str:
    for _parca in _kanal_isimleri_str.split(","):
        if ":" in _parca:
            _kid, _kad = _parca.split(":", 1)
            _kid = _kid.strip()
            _kad = _kad.strip()
            if _kid.lstrip("-").isdigit() and _kad:
                KANAL_ISIMLERI[int(_kid)] = _kad

# ==============================================================================
# Yönetici
# ==============================================================================
_admin_str = os.getenv("BOT_ADMIN_ID", "").strip()
if _admin_str.isdigit():
    ADMIN_ID: int | None = int(_admin_str)
    logger.info("Yönetici ID: %d", ADMIN_ID)
else:
    ADMIN_ID = None
    logger.warning("BOT_ADMIN_ID ayarlanmamış — tüm yönetici komutları devre dışı.")


# ==============================================================================
# Bot Davranış Bayrakları
# ==============================================================================
GECMIS_TARAMA_AKTIF:   bool     = False
ZORLA_GUNCELLEME_MODU: bool     = False
GECMIS_TARAMA_LIMIT:   int|None = None   # None → tüm kanal

# ==============================================================================
# Geçmiş Tarama Durumu
# ==============================================================================
GECMIS_DURUM_DOSYA: str = "gecmis_tarama_durum.json"

# ==============================================================================
# Metin Eşleşme Eşikleri
# ==============================================================================
BENZERLIK_ORANI:      float = 0.35
KELIME_ESLESME_ORANI: float = 0.65

# ==============================================================================
# Puan Güvenilirlik Eşiği
# ==============================================================================
# Bir kitabın puanı, ancak bu sayıdan fazla oy/oy sayısına dayanıyorsa
# kart üzerinde gösterilir (oy sayısı azsa puan yanıltıcı olabilir).
# Goodreads ve 1000Kitap — tüm puan kaynakları bu tek eşiği kullanır.
PUAN_MIN_OY_SAYISI: int = 10

# ==============================================================================
# Scraper Sağlık Monitörü
# ==============================================================================
MAKS_ARDISIK_HATA: int = 5    # Bu kadar hatadan sonra kaynak dondurulur
DONDURMA_DAKIKA:   int = 30   # Kaç dakika devre dışı kalır

# ==============================================================================
# Gemini API (İsteğe Bağlı — /gemini komutu için)
# ==============================================================================
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL:   str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"

# ==============================================================================
# HTTP
# ==============================================================================
HTTP_TIMEOUT: int = 15

HTTP_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Connection": "keep-alive",
}

HTTP_HEADERS_EN: dict[str, str] = {
    **HTTP_HEADERS,
    "Accept-Language": "en-US,en;q=0.9",
}
