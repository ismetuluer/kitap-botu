"""
logger.py
---------
Uygulama genelinde kullanılan merkezi logging yapılandırması.

- Hem konsola (INFO+) hem dosyaya (DEBUG+) yazar.
- RotatingFileHandler ile otomatik dosya rotasyonu (5 MB × 3 yedek).
- Tüm modüller bu modülden logger almalıdır:
    from kitap_botu.logger import get_logger
    logger = get_logger(__name__)
"""

import logging
import logging.handlers
import sys

_FORMATTER = logging.Formatter(
    fmt="[%(asctime)s] %(levelname)-8s %(name)-25s | %(message)s",
    # DÜZELTİLDİ: Tarih eklendi. Yalnızca saat yazıldığında günlerce süren
    # bir bot.log'da olayların hangi güne ait olduğu anlaşılamıyordu.
    datefmt="%d.%m %H:%M:%S",
)

def _kur() -> logging.Logger:
    root = logging.getLogger("kitap_botu")
    if root.handlers:          # Zaten kurulmuşsa tekrar kurma
        return root
    root.setLevel(logging.DEBUG)

    # --- Konsol handler (yalnızca ERROR ve üzeri; akış çıktısını panel.py yönetir) ---
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.ERROR)
    ch.setFormatter(_FORMATTER)
    root.addHandler(ch)

    # --- Dönen dosya handler (DEBUG ve üzeri, 5 MB × 3 yedek) ---
    fh = logging.handlers.RotatingFileHandler(
        "bot.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(_FORMATTER)
    root.addHandler(fh)

    # DÜZELTİLDİ: Telethon bağlantı kopması / yeniden bağlanma / FloodWait
    # gibi olayları "telethon" logger'ına yazar. Bu logger'a handler
    # bağlı olmadığı için bu mesajlar yalnızca konsola düşüyor, bot.log'da
    # HİÇ görünmüyordu — bot durduğunda nedenini log'dan anlamak mümkün
    # değildi. Aynı dosya/konsol handler'ları ona da bağlanır.
    tl = logging.getLogger("telethon")
    if not tl.handlers:
        tl.setLevel(logging.WARNING)
        tl.addHandler(ch)
        tl.addHandler(fh)
        tl.propagate = False

    return root


# Kök logger'ı başlat
_kur()


def get_logger(name: str) -> logging.Logger:
    """
    Modül ismine göre alt-logger döndürür.
    Kullanım: logger = get_logger(__name__)
    """
    return logging.getLogger(f"kitap_botu.{name}" if not name.startswith("kitap_botu") else name)
