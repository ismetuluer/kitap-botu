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
        "# Gemini API anahtari (istege bagli - /gemini komutu icin)",
        f"GEMINI_API_KEY={degerler.get('GEMINI_API_KEY', '').strip()}",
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
    """Tkinter tabanli sade kurulum formunu acar. Kaydedildiyse True dondurur."""
    import tkinter as tk
    import webbrowser
    from tkinter import messagebox, ttk

    mevcut = _mevcut_degerler(yol)
    sonuc = {"kaydedildi": False}

    root = tk.Tk()
    root.title("MetaBot - Kurulum")
    root.resizable(False, False)

    ikon_yolu = None
    try:
        meipass = getattr(sys, "_MEIPASS", None)
        ikon_adaylar = [
            Path(meipass) / "kitap_botu" / "metabot.ico" if meipass else None,
            Path(__file__).resolve().parent / "metabot.ico",
        ]
        for aday in ikon_adaylar:
            if aday and aday.exists():
                ikon_yolu = str(aday)
                root.iconbitmap(ikon_yolu)
                break
    except Exception:
        pass

    ana = ttk.Frame(root, padding=20)
    ana.grid(row=0, column=0, sticky="nsew")

    ttk.Label(
        ana,
        text="MetaBot Kurulumu",
        font=("Segoe UI", 13, "bold"),
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))

    def _yardim_ac(baslik: str, metin: str, url: str | None = None) -> None:
        win = tk.Toplevel(root)
        win.title(f"Yardım - {baslik}")
        win.resizable(False, False)
        win.transient(root)
        win.grab_set()
        if ikon_yolu:
            try:
                win.iconbitmap(ikon_yolu)
            except Exception:
                pass

        cerceve = ttk.Frame(win, padding=16)
        cerceve.grid(row=0, column=0, sticky="nsew")

        ttk.Label(cerceve, text=baslik, font=("Segoe UI", 11, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8)
        )
        ttk.Label(cerceve, text=metin, font=("Segoe UI", 9), justify="left", wraplength=380).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(0, 14)
        )

        alt = ttk.Frame(cerceve)
        alt.grid(row=2, column=0, columnspan=2, sticky="e")
        col = 0
        if url:
            ttk.Button(alt, text="Siteyi Aç", command=lambda: webbrowser.open(url)).grid(
                row=0, column=col, padx=(0, 8)
            )
            col += 1
        ttk.Button(alt, text="Kapat", command=win.destroy).grid(row=0, column=col)

        win.bind("<Escape>", lambda _e: win.destroy())
        win.update_idletasks()
        x = root.winfo_x() + (root.winfo_width() - win.winfo_width()) // 2
        y = root.winfo_y() + (root.winfo_height() - win.winfo_height()) // 2
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")

    alanlar = [
        (
            "TELEGRAM_API_ID",
            "Telegram API ID *",
            "Nasıl alınır?\n"
            "1. my.telegram.org adresine telefon numaranızla giriş yapın.\n"
            "2. 'API development tools' bölümüne girip yeni bir uygulama oluşturun.\n"
            "3. Ekrandaki 'App api_id' sayısını buraya yapıştırın.\n\n"
            "Örnek:\n12345678",
            "https://my.telegram.org/apps",
        ),
        (
            "TELEGRAM_API_HASH",
            "Telegram API Hash *",
            "Nasıl alınır?\n"
            "1. my.telegram.org > 'API development tools' sayfasını açın.\n"
            "2. 'App api_hash' alanındaki 32 karakterli kodu kopyalayın.\n\n"
            "Örnek:\na1b2c3d4e5f67890a1b2c3d4e5f67890",
            "https://my.telegram.org/apps",
        ),
        (
            "HEDEF_KANALLAR",
            "Hedef Kanallar",
            "MetaBot'un izleyeceği Telegram kanallarının ID numaralarıdır.\n\n"
            "Nasıl bulunur?\n"
            "1. Kanalınızdan bir mesajı @userinfobot veya @RawDataBot botuna iletin.\n"
            "2. 'Forward from chat' altındaki -100 ile başlayan ID değerini alın.\n"
            "3. Birden fazla kanal için aralarına virgül koyun.\n\n"
            "Örnek:\n-1001234567890,-1009876543210",
            None,
        ),
        (
            "KANAL_ISIMLERI",
            "Kanal İsimleri",
            "İsteğe bağlıdır. Loglarda ve durum panelinde kanal ID yerine isim görünmesini sağlar.\n\n"
            "Biçim: ID:Ad (birden fazla kanal için virgülle ayırın)\n\n"
            "Örnek:\n-1001234567890:PDF Kanalı,-1009876543210:EPUB Kanalı",
            None,
        ),
        (
            "BOT_ADMIN_ID",
            "Yönetici ID",
            "İsteğe bağlıdır. /menu, /ayarlar gibi yönetici komutlarını kullanabilecek Telegram kullanıcı ID'niz.\n\n"
            "Nasıl bulunur?\n"
            "Telegram'da @userinfobot botuna /start yazın, gelen sayısal ID değerini girin.\n\n"
            "Örnek:\n987654321",
            None,
        ),
        (
            "GEMINI_API_KEY",
            "Gemini API Anahtarı",
            "İsteğe bağlıdır. Telegram'da kitap altına /gemini yazdığınızda kartı otomatik doldurmak için kullanılır.\n\n"
            "Nasıl alınır?\n"
            "Google AI Studio'dan (aistudio.google.com/apikey) ücretsiz bir API anahtarı oluşturabilirsiniz.",
            "https://aistudio.google.com/apikey",
        ),
    ]

    girdiler: dict[str, tk.StringVar] = {}
    satir = 1
    for anahtar, etiket, rehber, url in alanlar:
        baslik_satir = ttk.Frame(ana)
        baslik_satir.grid(row=satir, column=0, columnspan=2, sticky="ew", pady=(8, 2))
        baslik_satir.columnconfigure(0, weight=1)

        ttk.Label(baslik_satir, text=etiket, font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Button(
            baslik_satir,
            text="?",
            width=3,
            command=lambda e=etiket.rstrip(" *"), r=rehber, u=url: _yardim_ac(e, r, u),
        ).grid(row=0, column=1, sticky="e")
        satir += 1

        var = tk.StringVar(value=mevcut.get(anahtar, ""))
        girdiler[anahtar] = var
        ttk.Entry(ana, textvariable=var, width=46).grid(
            row=satir, column=0, columnspan=2, sticky="ew", pady=(0, 2)
        )
        satir += 1

    buton_frame = ttk.Frame(ana)
    buton_frame.grid(row=satir, column=0, columnspan=2, sticky="e", pady=(16, 0))

    def kaydet():
        degerler = {k: v.get() for k, v in girdiler.items()}
        hata = _dogrula(degerler)
        if hata:
            messagebox.showerror("Geçersiz Bilgi", hata, parent=root)
            return
        try:
            _env_yaz(yol, degerler)
            load_dotenv(yol, override=True)
            sonuc["kaydedildi"] = True
            root.destroy()
        except Exception as exc:
            messagebox.showerror("Kayıt Hatası", f".env kaydedilemedi:\n{exc}", parent=root)

    def iptal():
        root.destroy()

    ttk.Button(buton_frame, text="İptal", command=iptal).grid(row=0, column=0, padx=(0, 8))
    ttk.Button(buton_frame, text="Kaydet ve Başlat", command=kaydet).grid(row=0, column=1)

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
            "GEMINI_API_KEY": input(f"GEMINI_API_KEY (istege bagli) [{mevcut.get('GEMINI_API_KEY', '')}]: ").strip()
            or mevcut.get("GEMINI_API_KEY", ""),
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
