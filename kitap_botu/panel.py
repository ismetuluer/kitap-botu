"""
panel.py
--------
MetaBot konsol gorunumu (Prototip A - numarali tek satir tablo).

- Tum satirlar atomik ve thread-safe yazilir; ayni anda cok sayida kitap
  islense bile sutun hizasi bozulmaz.
- Teknik ayrintilar bot.log dosyasina yazilmaya devam eder.
"""

import sys
import threading
from datetime import datetime

_lock = threading.Lock()
_sayac = 0

_W_KITAP = 30
_W_KAYNAK = 34


def _kes(metin: str, uzunluk: int) -> str:
    """Metni sutun genisligine gore tek satira sigdirir."""
    temiz = " ".join(str(metin or "").split())
    if len(temiz) <= uzunluk:
        return temiz
    return temiz[: max(uzunluk - 1, 1)].rstrip() + "…"


def _saat() -> str:
    return datetime.now().strftime("%H:%M:%S")


def baslik_goster(surum: str, kanal_sayisi: int, mod: str = "Canlı mod") -> None:
    """MetaBot acilis cercevesini ve tablo basligini yazdirir."""
    if sys.platform.startswith("win"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    icerik = f"  MetaBot {surum}  ·  {kanal_sayisi} kanal  ·  {mod}  ·  CTRL+C ile durdur  "
    genislik = max(72, len(icerik))
    ust = "╔" + "═" * genislik + "╗"
    orta = "║" + icerik.ljust(genislik) + "║"
    alt = "╚" + "═" * genislik + "╝"

    tablo_baslik = (
        f"  {'NO':<4} {'SAAT':<9} {'DURUM':<9} "
        f"{'KİTAP':<{_W_KITAP}}  {'KAYNAK':<{_W_KAYNAK}}  {'SÜRE'}"
    )
    with _lock:
        print(f"\n{ust}\n{orta}\n{alt}\n\n{tablo_baslik}", flush=True)


def sonuc_yaz(
    durum_etiket: str,
    kitap: str,
    kaynak: str,
    sure_sn: float | None = None,
) -> None:
    """Tamamlanan bir kitap islemini numarali tek satir olarak yazdirir."""
    global _sayac
    with _lock:
        _sayac += 1
        no_str = f"#{_sayac:02d}"
        sure_str = f"{sure_sn:.1f}s" if sure_sn is not None else ""
        satir = (
            f"  {no_str:<4} {_saat():<9} {durum_etiket:<9} "
            f"{_kes(kitap, _W_KITAP):<{_W_KITAP}}  "
            f"{_kes(kaynak, _W_KAYNAK):<{_W_KAYNAK}}  {sure_str}"
        )
        print(satir, flush=True)


def olay_yaz(durum_etiket: str, baslik: str, detay: str = "") -> None:
    """Numarasiz sistem olayini (FloodWait, tarama, hata) tek satir yazdirir."""
    with _lock:
        satir = (
            f"  {'--':<4} {_saat():<9} {durum_etiket:<9} "
            f"{_kes(baslik, _W_KITAP):<{_W_KITAP}}  "
            f"{_kes(detay, _W_KAYNAK)}"
        )
        print(satir, flush=True)
