"""
main.py
-------
Uygulama giriş noktası.

Başlatma yöntemleri:
  1. Üst klasörden : python -m kitap_botu.main   (önerilen)
  2. run.bat        : çift tıkla                  (Windows, önerilen)
  3. Klasör içinden: python main.py               (sys.path otomatik ayarlanır)
"""

import asyncio
import sys
import os

# "python main.py" ile klasör içinden çalıştırıldığında
# kitap_botu paketinin üst dizinini sys.path'e ekle.
if getattr(sys, "frozen", False):
    os.chdir(os.path.dirname(os.path.abspath(sys.executable)))
else:
    _burada = os.path.dirname(os.path.abspath(__file__))
    _ust    = os.path.dirname(_burada)
    if _ust not in sys.path:
        sys.path.insert(0, _ust)

# config.py yüklenmeden önce .env dosyasını kontrol et; eksikse kurulum formunu aç.
from kitap_botu.kurulum import env_kontrol_et_ve_kur
_zorla_kurulum = any(arg in ("--kurulum", "--ayar") for arg in sys.argv[1:])
if not env_kontrol_et_ve_kur(zorla_form=_zorla_kurulum):
    sys.exit(0)

from kitap_botu import panel
from kitap_botu.config import (
    SURUM, HEDEF_KANALLAR,
    GECMIS_TARAMA_AKTIF, ZORLA_GUNCELLEME_MODU,
)
from kitap_botu.logger import get_logger
from kitap_botu.telegram.client import client
from kitap_botu.telegram.komutlar import menu_ayarla

# Olay handler'larını kaydetmek için import yeterli
import kitap_botu.telegram.komutlar      # noqa: F401
import kitap_botu.telegram.dinleyiciler  # noqa: F401
from kitap_botu.telegram.dinleyiciler import gecmis_taramasi_gorevi

logger = get_logger(__name__)

# DÜZELTİLDİ: Python yorumlayıcısının kendisi çöktüğünde (Windows
# 0xC0000005 "bellek erişim ihlali") hiçbir Python istisnası oluşmaz ve
# bot.log'a tek satır yazılamaz — bot dünkü gibi izsiz ölür. faulthandler,
# böyle bir çökmede TÜM iş parçacıklarının Python yığınını crash.log'a
# yazar; çöken kodun hangisi olduğu sonradan anlaşılabilir.
import faulthandler
import datetime as _dt
_crash_dosyasi = open("crash.log", "a", encoding="utf-8", buffering=1)
_crash_dosyasi.write(f"\n===== Başlatıldı: {_dt.datetime.now():%d.%m.%Y %H:%M:%S} =====\n")
faulthandler.enable(file=_crash_dosyasi, all_threads=True)


async def main() -> None:
    logger.info("MetaBot başlatılıyor... (%s)", SURUM)

    # Telegram'a bağlan
    await client.start()
    logger.info("MetaBot aktif! İzlenen kanal sayısı: %d", len(HEDEF_KANALLAR))

    # Komut menüsünü ayarla (bot hesabı modunda çalışır)
    await menu_ayarla()

    mod_etiket = "Geçmiş + Canlı" if GECMIS_TARAMA_AKTIF else "Canlı mod"
    panel.baslik_goster(SURUM, len(HEDEF_KANALLAR), mod_etiket)

    if GECMIS_TARAMA_AKTIF:
        asyncio.create_task(gecmis_taramasi_gorevi(ZORLA_GUNCELLEME_MODU))

    logger.info("Canlı mod aktif — yeni mesajlar bekleniyor...")
    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
