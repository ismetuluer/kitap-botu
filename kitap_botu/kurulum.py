"""
kurulum.py
----------
Ilk calistirmada .env dosyasini kontrol eder; eksik veya gecersizse
kullanicinin bilgileri kolayca girebilecegi bir form (tkinter GUI,
gerekirse terminal fallback) acar ve .env dosyasini kaydeder.
"""

import os
import sys
from pathlib import Path
from dotenv import dotenv_values, load_dotenv

_PLACEHOLDER_IDS = {"", "12345678"}
_PLACEHOLDER_HASHES = {"", "abcdef1234567890abcdef1234567890"}


def uygulama_dizini() -> Path:
    """Calisma dizinini dondurur (EXE ise .exe klasoru, kaynak ise paket klasoru)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def env_dosya_yolu() -> Path:
    """Kullanilacak .env dosyasinin tam yolunu dondurur."""
    if getattr(sys, "frozen", False):
        return uygulama_dizini() / ".env"
    cwd_env = Path.cwd() / ".env"
    if cwd_env.exists():
        return cwd_env
    return uygulama_dizini() / ".env"


def env_yukle() -> Path:
    """Mevcut .env dosyasini ortam degiskenlerine yukler."""
    yol = env_dosya_yolu()
    if yol.exists():
        load_dotenv(yol, override=True)
    else:
        load_dotenv()
    return yol


def env_gecerli_mi() -> bool:
    """Zorunlu Telegram API alanlarinin gecerli olup olmadigini kontrol eder."""
    api_id = (os.getenv("TELEGRAM_API_ID") or "").strip()
    api_hash = (os.getenv("TELEGRAM_API_HASH") or "").strip()
    if not api_id.isdigit() or api_id in _PLACEHOLDER_IDS:
        return False
    if len(api_hash) < 16 or api_hash in _PLACEHOLDER_HASHES:
        return False
    return True


def _dogrula(degerler: dict[str, str]) -> str | None:
    """Form alanlarini dogrular; hata varsa mesaj, yoksa None dondurur."""
    api_id = degerler.get("TELEGRAM_API_ID", "").strip()
    api_hash = degerler.get("TELEGRAM_API_HASH", "").strip()
    kanallar = degerler.get("HEDEF_KANALLAR", "").strip()
    admin_id = degerler.get("BOT_ADMIN_ID", "").strip()

    if not api_id.isdigit() or api_id in _PLACEHOLDER_IDS:
        return "TELEGRAM_API_ID gecerli bir sayi olmalidir (my.telegram.org)."
    if len(api_hash) < 16 or api_hash in _PLACEHOLDER_HASHES:
        return "TELEGRAM_API_HASH gecerli olmalidir (my.telegram.org)."
    if kanallar:
        for parca in kanallar.split(","):
            p = parca.strip()
            if p and not p.lstrip("-").isdigit():
                return f"HEDEF_KANALLAR icinde gecersiz kanal ID: {p}"
    if admin_id and not admin_id.isdigit():
        return "BOT_ADMIN_ID yalnizca rakamlardan olusmalidir."
    return None


def _env_yaz(yol: Path, degerler: dict[str, str]) -> None:
    """Dogrulanmis degerleri .env dosyasina UTF-8 olarak yazar."""
    satirlar = [
        "# Telegram API bilgileri (https://my.telegram.org)",
        f"TELEGRAM_API_ID={degerler['TELEGRAM_API_ID'].strip()}",
        f"TELEGRAM_API_HASH={degerler['TELEGRAM_API_HASH'].strip()}",
        "",
        "# Izlenecek kanal ID'leri (virgulle ayrilmis)",
        f"HEDEF_KANALLAR={degerler.get('HEDEF_KANALLAR', '').strip()}",
        "",
        "# Istege bagli kanal gorunen adlari (ID:Ad biciminde virgulle ayrilmis)",
        f"KANAL_ISIMLERI={degerler.get('KANAL_ISIMLERI', '').strip()}",
        "",
        "# Yonetici Telegram kullanici ID'si (istege bagli)",
        f"BOT_ADMIN_ID={degerler.get('BOT_ADMIN_ID', '').strip()}",
        "",
    ]
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text("\n".join(satirlar), encoding="utf-8")


def _mevcut_degerler(yol: Path) -> dict[str, str]:
    """Varsa mevcut .env dosyasindaki degerleri okur (sahte ornekleri temizler)."""
    mevcut: dict[str, str] = {}
    if yol.exists():
        for k, v in dotenv_values(yol).items():
            if v is not None:
                mevcut[k] = str(v).strip()
    if mevcut.get("TELEGRAM_API_ID") in _PLACEHOLDER_IDS:
        mevcut["TELEGRAM_API_ID"] = ""
    if mevcut.get("TELEGRAM_API_HASH") in _PLACEHOLDER_HASHES:
        mevcut["TELEGRAM_API_HASH"] = ""
    return mevcut


def _gui_form_ac(yol: Path) -> bool:
    """Tkinter tabanli kurulum formunu acar. Kaydedildiyse True dondurur."""
    import tkinter as tk
    from tkinter import messagebox, ttk

    mevcut = _mevcut_degerler(yol)
    sonuc = {"kaydedildi": False}

    root = tk.Tk()
    root.title("MetaBot - Ayar Kurulumu")
    root.resizable(False, False)
    try:
        meipass = getattr(sys, "_MEIPASS", None)
        ikon_adaylar = [
            Path(meipass) / "kitap_botu" / "metabot.ico" if meipass else None,
            Path(__file__).resolve().parent / "metabot.ico",
        ]
        for aday in ikon_adaylar:
            if aday and aday.exists():
                root.iconbitmap(str(aday))
                break
    except Exception:
        pass

    ana = ttk.Frame(root, padding=18)
    ana.grid(row=0, column=0, sticky="nsew")

    ttk.Label(
        ana,
        text="MetaBot - .env Kurulumu",
        font=("Segoe UI", 13, "bold"),
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))

    ttk.Label(
        ana,
        text=f"Ayar dosyasi: {yol}",
        font=("Segoe UI", 8),
        foreground="#555555",
    ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 12))

    alanlar = [
        ("TELEGRAM_API_ID", "Telegram API ID *", "my.telegram.org adresinden alinan sayi", False),
        ("TELEGRAM_API_HASH", "Telegram API Hash *", "my.telegram.org adresinden alinan 32 karakterli anahtar", False),
        ("HEDEF_KANALLAR", "Hedef Kanallar", "Virgulle ayrilmis kanal ID'leri, orn: -1001234567890,-1009876543210", False),
        ("KANAL_ISIMLERI", "Kanal Isimleri (Istege bagli)", "ID:Ad biciminde, orn: -1001234567890:PDF Kanali", False),
        ("BOT_ADMIN_ID", "Yonetici ID (Istege bagli)", "Telegram kullanici ID'niz (@userinfobot)", False),
    ]

    girdiler: dict[str, tk.StringVar] = {}
    satir = 2
    for anahtar, etiket, ipucu, gizli in alanlar:
        ttk.Label(ana, text=etiket, font=("Segoe UI", 9, "bold")).grid(
            row=satir, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )
        satir += 1
        var = tk.StringVar(value=mevcut.get(anahtar, ""))
        girdiler[anahtar] = var
        ent = ttk.Entry(ana, textvariable=var, width=54, show="*" if gizli else "")
        ent.grid(row=satir, column=0, columnspan=2, sticky="ew", pady=(2, 0))
        satir += 1
        ttk.Label(ana, text=ipucu, font=("Segoe UI", 8), foreground="#666666").grid(
            row=satir, column=0, columnspan=2, sticky="w", pady=(0, 4)
        )
        satir += 1

    buton_frame = ttk.Frame(ana)
    buton_frame.grid(row=satir, column=0, columnspan=2, sticky="e", pady=(14, 0))

    def kaydet():
        degerler = {k: v.get() for k, v in girdiler.items()}
        hata = _dogrula(degerler)
        if hata:
            messagebox.showerror("Gecersiz Bilgi", hata, parent=root)
            return
        try:
            _env_yaz(yol, degerler)
            load_dotenv(yol, override=True)
            sonuc["kaydedildi"] = True
            root.destroy()
        except Exception as exc:
            messagebox.showerror("Kayit Hatasi", f".env kaydedilemedi:\n{exc}", parent=root)

    def iptal():
        root.destroy()

    ttk.Button(buton_frame, text="Iptal", command=iptal).grid(row=0, column=0, padx=(0, 8))
    ttk.Button(buton_frame, text="Kaydet ve Baslat", command=kaydet).grid(row=0, column=1)

    root.bind("<Return>", lambda _e: kaydet())
    root.bind("<Escape>", lambda _e: iptal())

    # Pencereyi ekranda ortala
    root.update_idletasks()
    w = root.winfo_width()
    h = root.winfo_height()
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 2
    root.geometry(f"+{x}+{y}")

    root.mainloop()
    return sonuc["kaydedildi"]


def _terminal_form_ac(yol: Path) -> bool:
    """GUI acilamazsa terminal uzerinden .env bilgilerini toplar."""
    mevcut = _mevcut_degerler(yol)
    print("\n=== MetaBot - .env Kurulumu ===")
    print(f"Dosya: {yol}\n")
    while True:
        degerler = {
            "TELEGRAM_API_ID": input(f"TELEGRAM_API_ID [{mevcut.get('TELEGRAM_API_ID', '')}]: ").strip()
            or mevcut.get("TELEGRAM_API_ID", ""),
            "TELEGRAM_API_HASH": input(f"TELEGRAM_API_HASH [{mevcut.get('TELEGRAM_API_HASH', '')}]: ").strip()
            or mevcut.get("TELEGRAM_API_HASH", ""),
            "HEDEF_KANALLAR": input(f"HEDEF_KANALLAR [{mevcut.get('HEDEF_KANALLAR', '')}]: ").strip()
            or mevcut.get("HEDEF_KANALLAR", ""),
            "KANAL_ISIMLERI": input(f"KANAL_ISIMLERI (istege bagli) [{mevcut.get('KANAL_ISIMLERI', '')}]: ").strip()
            or mevcut.get("KANAL_ISIMLERI", ""),
            "BOT_ADMIN_ID": input(f"BOT_ADMIN_ID (istege bagli) [{mevcut.get('BOT_ADMIN_ID', '')}]: ").strip()
            or mevcut.get("BOT_ADMIN_ID", ""),
        }
        hata = _dogrula(degerler)
        if hata:
            print(f"[HATA] {hata}\n")
            continue
        _env_yaz(yol, degerler)
        load_dotenv(yol, override=True)
        print(f"[OK] Ayarlar kaydedildi: {yol}\n")
        return True


def env_kontrol_et_ve_kur(zorla_form: bool = False) -> bool:
    """
    .env dosyasini kontrol eder. Eksik/gecersizse veya zorla_form=True ise
    kurulum formunu acar. Bot baslatmaya hazirsa True, kullanici iptal
    ederse False dondurur.
    """
    yol = env_yukle()
    if not zorla_form and env_gecerli_mi():
        return True

    try:
        return _gui_form_ac(yol)
    except Exception:
        return _terminal_form_ac(yol)
