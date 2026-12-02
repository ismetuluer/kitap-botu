# 📚 Kitap Botu

Telegram kanallarındaki PDF ve EPUB dosyalarına otomatik kitap meta verisi ekleyen, tamamen Türkçe arayüzlü Telegram botu.

![Python](https://img.shields.io/badge/Python-3.10+-blue)
![Telethon](https://img.shields.io/badge/Telethon-1.x-green)
![License](https://img.shields.io/badge/License-MIT-yellow)
![Platform](https://img.shields.io/badge/Platform-Windows-lightgrey)

---

## 📖 İçindekiler

- [Özellikler](#-özellikler)
- [Nasıl Çalışır](#-nasıl-çalışır)
- [Kurulum](#-kurulum)
- [Proje Yapısı](#-proje-yapısı)
- [Bilgi Kartı Formatı](#-bilgi-kartı-formatı)
- [Komutlar](#-komutlar)
- [Ayarlar](#️-ayarlar)
- [Kaynak Sistemi](#-kaynak-sistemi)
- [Evrensel Kaynak (Maymuncuk)](#-evrensel-kaynak-maymuncuk)
- [Sihirbazlar](#-sihirbazlar)
- [EXE Olarak Derleme](#-exe-olarak-derleme-windows)
- [Sık Karşılaşılan Sorunlar](#-sık-karşılaşılan-sorunlar)
- [Bilinen Sınırlamalar](#-bilinen-sınırlamalar)
- [Katkı](#-katkı)

---

## ✨ Özellikler

- 📖 **Otomatik meta veri** — PDF/EPUB dosya adından yazar ve başlık algılar, Türkçe dosya adı temizleme kuralları içerir
- 🔍 **Çoklu kaynak** — Kitapyurdu, 1000Kitap, Amazon TR, Goodreads, İdefix, BKM Kitap, Storytel, Martı Yayınları, Open Library
- 🌐 **Evrensel kaynak (maymuncuk) + Google Arama** — Kayıtlı olmayan **herhangi bir** kitap sitesinin linkini paylaştığınızda, ya da dosya adından hiçbir kaynak bulamadığında, son çare olarak genel bir web araması dener
- ➕ **Kaynak/Tür ekleme sihirbazları** — Programlama bilgisi gerektirmeden yeni scraper kaynağı veya tür çevirisi ekleyebilirsiniz
- ⭐ **Çok kaynaklı zenginleştirme** — Goodreads → 1000Kitap sırasıyla denenir; puan, oy sayısı, tür, seri, orijinal ad, çevirmen bilgisi otomatik tamamlanır
- 🧩 **Eksik alan tamamlama** — İlk bulunan kaynağın kartı eksikse (açıklama, ISBN, sayfa, yayınevi, tarih), sıradaki kaynaklar sadece BOŞ alanları doldurmak için otomatik denenir
- 🔄 **Canlı + Geçmiş tarama** — Hem anlık hem geçmiş kanal mesajlarını işler
- ⚙️ **Telegram üzerinden tam yönetim** — Tüm ayarlar, kaynak sırası, kanal listesi bot komutlarıyla değiştirilebilir
- 🌍 **Türkçe dil desteği** — Büyük/küçük harf dönüşümü, İ/I ayrımı gibi Türkçe'ye özgü tuzaklar için özel çözümler

---

## 🧠 Nasıl Çalışır

Bot, izlediği Telegram kanallarına düşen her PDF/EPUB dosyası için şu sırayla bilgi arar:

```
1. Dosya adı temizlenir (yazar/başlık tahmini çıkarılır)
2. Kaynak sırasına göre siteler denenir:
   Kitapyurdu → 1000Kitap → Amazon TR → Goodreads → ... → Google Arama
3. İlk bulunan kaynağın kartı eksikse (açıklama/ISBN/sayfa/yayınevi/tarih),
   sıradaki kaynaklar yalnızca BOŞ alanları doldurmak için denenmeye devam eder
4. Bulunan sonuç Goodreads → 1000Kitap sırasıyla
   zenginleştirilir (puan, tür, seri)
5. Açıklama eksikse ek kaynaklardan tamamlanır
6. Hiçbiri bulamazsa dosya adından tahmin yapılır
7. Sonuç bir "bilgi kartı" olarak Telegram mesajı düzenlenir
```

Kullanıcı bir mesajın **üzerine kitap linki yazarsa**, bot önce bu linkin hangi kaynağa ait olduğuna bakar (sabit → dinamik → evrensel), ilgili scraper'ı çalıştırır ve bilgiyi **zorla** günceller.

---

## 🚀 Kurulum

### Gereksinimler

- Python 3.10 veya üzeri
- Telegram hesabı (kişisel kullanıcı hesabı — bot token **değil**)
- [Telegram API kimlik bilgileri](https://my.telegram.org/apps)

### 1. Depoyu İndirin

```bash
git clone https://github.com/KULLANICI_ADI/kitap-botu.git
cd kitap-botu
```

### 2. Bağımlılıkları Yükleyin

```bash
pip install -r kitap_botu/requirements.txt
```

### 3. API Bilgilerini Alın

1. [my.telegram.org/apps](https://my.telegram.org/apps) adresine gidin, telefon numaranızla giriş yapın
2. **API development tools** sekmesine tıklayın, yeni bir uygulama oluşturun
3. `api_id` ve `api_hash` değerlerini kopyalayın

### 4. .env Dosyasını Oluşturun

```bash
# Windows
copy kitap_botu\.env.example kitap_botu\.env

# Linux/Mac
cp kitap_botu/.env.example kitap_botu/.env
```

`.env` dosyasını doldurun:

```env
# Telegram API (my.telegram.org/apps'ten alın)
TELEGRAM_API_ID=12345678
TELEGRAM_API_HASH=abcdef1234567890abcdef1234567890

# İzlenecek kanalların ID'leri (virgülle ayırın, -100 ile başlar)
HEDEF_KANALLAR=-1001234567890,-1009876543210

# Yönetici Telegram kullanıcı ID'niz (@userinfobot'a mesaj atarak bulabilirsiniz)
BOT_ADMIN_ID=987654321
```

### 5. Botu Başlatın

**Windows — Çift tıkla:**
```
run.bat
```

**Manuel:**
```bash
# Proje kök dizininden (kitap_botu/ klasörünün üstünden)
python -m kitap_botu.main
```

İlk çalıştırmada Telegram doğrulama kodu isteyecek — telefon numaranızı ve gelen kodu girin.

---

## 🗂 Proje Yapısı

```
kitap-botu/
├── kitap_botu/
│   ├── main.py               # Giriş noktası
│   ├── config.py              # Sabitler, .env yüklemesi, BASLANGIC_ZAMANI
│   ├── ayarlar.py             # Çalışma zamanı ayarları (ayarlar.json'a kaydeder)
│   ├── arama.py                # Kaynak orkestrasyon katmanı (TUM_KAYNAKLAR, _aktif_kaynaklar)
│   ├── http_client.py          # HTTP istekleri + scraper sağlık monitörü
│   ├── logger.py               # Merkezi loglama (bot.log)
│   ├── durum.py                # Thread-safe çalışma zamanı istatistikleri
│   │
│   ├── metin/
│   │   ├── turkce.py            # turkce_kucult, turkce_baslik (İ/I sorunları için)
│   │   ├── temizleme.py         # Dosya adı temizleme, ISBN bulma
│   │   ├── benzerlik.py         # SequenceMatcher tabanlı eşleşme skoru
│   │   └── tur_cevirisi.py      # 130+ tür çevirisi + özel tür desteği
│   │
│   ├── veri/
│   │   ├── model.py             # veri_kalibi() şablonu, durum_belirle()
│   │   └── parser.py            # JSON-LD, meta etiket, tanım-listesi ayrıştırıcıları
│   │
│   ├── scrapers/
│   │   ├── kitapyurdu.py        # Kitapyurdu.com (çoklu selektör + Google/DDG fallback)
│   │   ├── binkitap.py          # 1000Kitap.com
│   │   ├── amazon.py            # Amazon TR (cloudscraper + CAPTCHA tespiti)
│   │   ├── goodreads.py         # Goodreads (Apollo State JSON ayrıştırma)
│   │   ├── idefix.py            # İdefix.com
│   │   ├── bkm.py               # BKM Kitap
│   │   ├── storytel.py          # Storytel
│   │   ├── marti.py             # Martı Yayınları
│   │   ├── open_library.py      # Open Library (ISBN tabanlı)
│   │   ├── google_arama.py      # Genel Google araması (son çare)
│   │   └── dinamik.py           # 🌐 Evrensel/dinamik kaynak — "maymuncuk" motoru
│   │
│   └── telegram/
│       ├── client.py             # Telethon singleton istemci
│       ├── islemci.py            # Mesaj işleme çekirdeği + bilgi kartı oluşturma
│       ├── komutlar.py           # Tüm bot komutları + sihirbazlar
│       └── dinleyiciler.py       # Canlı mod + geçmiş tarama event handler'ları
│
├── run.bat                    # Windows başlatıcı (ASCII-only, hata kontrollü)
├── build.bat                  # PyInstaller EXE derleyici
├── kitap_botu.spec             # PyInstaller yapılandırması
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

---

## 📋 Bilgi Kartı Formatı

```
👤 Yazar   Orhan Pamuk
📘 Kitap   Kar
🔖 Seri    ...
🏷  Tür    #Kurmaca #Gerilim
⭐ Puan   4.2  (59.296 oy)
🏢 Yayınevi  Yapı Kredi Yayınları
🌐 Çevirmen  ...
🔤 Özgün Ad  Schnee
📅 Tarih   2002
📄 Sayfa   426
🔢 ISBN    9789750827587

💾 PDF  ·  (Clear Scan)

📝 Açıklama
[Genişleyebilir özet...]

🔗 Kaynak: Kitapyurdu
```

Kartın hangi alanları göstereceği `/ayarlar` komutundan (seçenek 4-7) değiştirilebilir.

---

## 💬 Komutlar

### Genel
| Komut | Açıklama |
|-------|----------|
| `/menu`, `/start` | Ana menü ve komut listesi |
| `/yardim` | Tüm komutlar ve açıklamalar |
| `/ping` | Gecikme testi |
| `/iptal` | Aktif sihirbazı veya ayar girişini iptal et |

### Bilgi & İzleme
| Komut | Açıklama |
|-------|----------|
| `/durum` | Bot durumu, uptime, istatistikler, scraper özet |
| `/saglik` | Tüm kaynakların sağlık durumu (aktif/pasif/devre dışı) |

### Yönetim
| Komut | Açıklama |
|-------|----------|
| `/ayarlar` | Zenginleştirme, eşleşme oranı, kart alanları, evrensel kaynak |
| `/kaynaklar` | Kaynak aktif/pasif değiştir |
| `/kanallar` | İzlenen kanalları listele |
| `/kanal_ekle` | Yeni kanal ekle (sihirbaz) |
| `/kanal_sil <ID>` | Kanalı kaldır |
| `/tarama` | Geçmiş / zorla tarama ayarları ve başlatma |
| `/logtemizle` | Log dosyasını sıfırla |

### Sihirbazlar (programlama bilgisi gerektirmez)
| Komut | Açıklama |
|-------|----------|
| `/kaynak_ekle` | Adım adım yeni scraper kaynağı ekle |
| `/tur_ekle` | Yeni tür çevirisi ekle |

### Kanal içi komutlar
```
<kitap_sitesi_linki>       → Bilgiyi o kaynaktan zorla çeker
/good <goodreads_linki>    → Sadece puan/tür/seri bilgisini Goodreads'ten günceller
<ISBN numarası>            → ISBN ile arama yapar
```

> **Not:** Inline (tıklanabilir) buton menüsü Telegram API'nin bir kısıtlaması nedeniyle **kişisel hesaplarda çalışmaz** — yalnızca Bot Token ile açılmış hesaplarda desteklenir. Bu yüzden bot, sayı yazarak seçim yapılan **numaralı metin menüleri** kullanır (örn. `/ayarlar` yazıp ardından değiştirmek istediğiniz seçeneğin numarasını yazarsınız).

---

## ⚙️ Ayarlar

`ayarlar.json` dosyası ilk çalıştırmada otomatik oluşturulur, `/ayarlar` komutuyla değiştirilir.

| Ayar | Varsayılan | Açıklama |
|------|-----------|----------|
| `goodreads_zenginlestir` | `true` | Bulunan her sonucu Goodreads → 1000Kitap sırasıyla zenginleştir |
| `evrensel_kaynak_aktif` | `true` | Kayıtsız sitelerde "maymuncuk" (evrensel kaynak) devrede olsun mu |
| `benzerlik_orani` | `0.35` | Başlık eşleşme benzerlik eşiği (0.05–1.0) |
| `kelime_eslesme_orani` | `0.65` | Kelime örtüşme eşiği (0.05–1.0) |
| `kaynak_sirasi` | Kitapyurdu, 1000Kitap, Amazon TR, Goodreads, Google Arama | Arama öncelik sırası |
| `pasif_kaynaklar` | `[]` | Aramada atlanacak kaynaklar |
| `kart_goster_isbn/sayfa/tarih/yayinevi` | `true` | Bilgi kartında ilgili alanın gösterilip gösterilmeyeceği |
| `gecmis_tarama` | `false` | Bot başlarken geçmiş mesajları da taransın mı |
| `zorla_guncelleme` | `false` | Geçmiş taramada bot imzalı mesajlar da yeniden işlensin mi |
| `tarama_limiti` | `null` (sınırsız) | Geçmiş taramada kanal başına mesaj limiti |

---

## 🔌 Kaynak Sistemi

Bot üç katmanlı bir kaynak sistemi kullanır:

### 1. Sabit Kaynaklar (`TUM_KAYNAKLAR`)
Özel yazılmış scraper'ı olan, en güvenilir kaynaklar:

| Kaynak | Dosya | Not |
|--------|-------|-----|
| Kitapyurdu | `scrapers/kitapyurdu.py` | Çoklu CSS selektör, Google/DuckDuckGo fallback |
| 1000Kitap | `scrapers/binkitap.py` | Yazar/editör/tasarımcı rol filtresi |
| Amazon TR | `scrapers/amazon.py` | cloudscraper + CAPTCHA tespiti |
| Goodreads | `scrapers/goodreads.py` | Apollo State JSON ayrıştırma (puan, seri, orijinal ad) |
| İdefix | `scrapers/idefix.py` | — |
| BKM Kitap | `scrapers/bkm.py` | — |
| Storytel | `scrapers/storytel.py` | — |
| Martı Yayınları | `scrapers/marti.py` | — |
| Open Library | `scrapers/open_library.py` | Sadece ISBN tabanlı arama |

### 2. Dinamik Kaynaklar (`/kaynak_ekle` ile eklenenler)
Sihirbazla eklenen kaynaklar `ayarlar.json`'da `dinamik_kaynaklar` (domain → ad eşlemesi) olarak saklanır. Bu kaynaklar için özel scraper kodu yoktur; `scrapers/dinamik.py`'deki jenerik ayrıştırıcı kullanılır — JSON-LD, meta etiketleri ve sayfa içindeki "Etiket: Değer" kalıplarını tarar.

### 3. Evrensel Kaynak (Kayıtsız siteler)
Bkz. [Evrensel Kaynak](#-evrensel-kaynak-maymuncuk) bölümü.

---

## 🌐 Evrensel Kaynak (Maymuncuk)

`scrapers/dinamik.py`, hiçbir kaynak listesinde (sabit veya dinamik) kayıtlı olmayan bir sitenin linki paylaşıldığında **son çare** olarak devreye girer. Kayıt gerektirmez.

### Ayrıştırma Katmanları (sırasıyla denenir)

1. **JSON-LD** (`schema.org/Book` veya `Product`) — en güvenilir, varsa
2. **Open Graph / meta etiketleri** (`og:title`, `og:description`, `book:isbn`)
3. **`<h1>` fallback** — `og:title` boş veya aşırı kirliyse (örn. kategori + yayınevi + tüm yazarlar tek satırda birleşikse), sayfadaki `<h1>` tercih edilir
4. **Tanım listesi taraması** (`extract_tanim_listesi`) — "Yazar: Ahmet Yılmaz" gibi düz metin kalıplarını, dt/dd çiftlerini, `<strong>Etiket</strong> : Değer` yapılarını tarar. Türkçe (Yazar, Çevirmen, Barkod, Sayfa Sayısı...) ve İngilizce (Author, Translator, Publisher, ISBN 13...) etiketleri destekler. Çoklu yazar/çevirmen (art arda birden fazla isim) desteklenir.
5. **Başlık-yazar ayrımı** — `og:title`'da "Kitap Adı - Yazar Adı" birleşik geldiğinde ayırmayı dener
6. **Sezgisel link taraması** — Yazar hâlâ bulunamadıysa, `vendor`/`yazar`/`author`/`/kisi/` içeren linkleri dener (genel navigasyon metinleri elenir)
7. **Kısa açıklama → yazar** — Bazı siteler `og:description`'a açıklama yerine sadece yazar adı yazar; bu son çare olarak değerlendirilir

### Ek Sağlamlaştırmalar

- **Bot koruması tespiti** — CAPTCHA/Cloudflare gibi engellenmiş sayfalar tespit edilip veri üretilmeden vazgeçilir
- **Akıllı encoding tespiti** — `<meta charset>` etiketini okur, iso-8859-9 gibi UTF-8 dışı kodlanmış Türkçe siteleri doğru çözer
- **Türkçe İ/I güvenliği** — `_anahtar_bul()` yardımcı fonksiyonu hem Türkçe (`turkce_kucult`) hem standart (`.lower()`) normalizasyon dener, böylece "ISBN" gibi büyük harfli İngilizce kısaltmalar Türkçe kurallarına takılmaz

### Açık/Kapalı

`/ayarlar` → seçenek **8** ile açılıp kapatılabilir (varsayılan: açık). Kartta kaynak "Kaynak: Evrensel" olarak görünür.

### Doğrulanmış Site Örnekleri

Aşağıdaki farklı yapıdaki siteler test edilip doğrulanmıştır: Domingo Yayınevi, Koridor Yayıncılık, kitantik, İletişim Yayınları, pegem.net, İstanbul Kitapçısı, kitapsec.com, Kronik Kitap, Open Library. Hepsiburada gibi tam JS-render / bot korumalı siteler bu yöntemle **erişilemez** (bkz. Bilinen Sınırlamalar).

---

## ➕ Sihirbazlar

### Kaynak Ekleme (`/kaynak_ekle`)

```
1/2 → Kaynağın görünen adını girin (örn. "Pandora Kitap")
2/2 → Domain adresini girin (örn. "pandorakitap.com")
```

Kaynak eklendikten sonra:
- Bu siteden bir link paylaşıldığında otomatik bilgi çekilmeye çalışılır (jenerik ayrıştırıcı ile)
- Dosya adından arama yapılırken bu kaynak sıraya girer; `site:domain terim` ile Google'da aranır

### Tür Çevirisi Ekleme (`/tur_ekle`)

```
1/2 → Türün İngilizce adını girin (örn. "GraphicNovel")
2/2 → Türkçe karşılığını girin (örn. "GrafikRoman")
```

Eklenen çeviri yerleşik listeyi ezerek anında aktif olur.

---

## 🔨 EXE Olarak Derleme (Windows)

Taşınabilir EXE oluşturmak için proje kök dizininde:

```bash
build.bat
```

`dist/KitapBotu/` klasörü oluşur. `.env` dosyasını oraya kopyalayın ve `KitapBotu.exe`'yi çalıştırın.

---

## 🆕 Yeni Scraper Kaynak Ekleme (Kod ile)

Sihirbaz yerine kalıcı, özel bir scraper yazmak isterseniz:

1. `kitap_botu/scrapers/yenisite.py` oluşturun — `ara(arama_terimi, direct_url=None)` fonksiyonu tanımlayın
2. `kitap_botu/arama.py`'de `TUM_KAYNAKLAR` sözlüğüne ekleyin:
   ```python
   "Yeni Site": yenisite.ara,
   ```
3. Doğrudan link desteği için `DIREKT_URL_KAYNAKLAR` listesine ekleyin:
   ```python
   ("yenisite.com", yenisite.ara, "Yeni Site"),
   ```

---

## 🐛 Sık Karşılaşılan Sorunlar

**`ModuleNotFoundError: No module named 'kitap_botu'`**
→ `run.bat`'ı kullanın veya `kitap_botu/` klasörünün **üst** dizininden çalıştırın:
```bash
python -m kitap_botu.main
```

**Kanal ID nasıl bulunur?**
→ `/kanal_ekle` komutunu kullanın (sihirbaz ID'yi sorar)
→ Alternatif: Kanalda bir mesajın linkini kopyalayın (`https://t.me/c/XXXXXXXXX/123`), ID `-100XXXXXXXXX` formatındadır

**Bot mesajları işlemiyor**
→ `.env`'deki `HEDEF_KANALLAR` ID'lerini kontrol edin
→ `/kanallar` ile izlenen kanalları doğrulayın
→ `/saglik` ile scraper durumunu kontrol edin

**Inline butonlar / komut menüsü (`/`) görünmüyor**
→ Beklenen davranış. Telegram API, kişisel hesaplara inline buton ve komut menüsü gönderme izni vermiyor (yalnızca Bot Token'lı hesaplarda çalışır). Bot bunun yerine sayı yazarak seçim yapılan numaralı metin menüleri kullanır.

**`FloodWaitError` alıyorum**
→ Toplu kitap gönderiminde çok hızlı art arda mesaj düzenlemek Telegram'ın hız sınırına takılır. Bot bu hatayı otomatik yakalayıp bildirilen süre kadar bekler ve tekrar dener; ekstra bir işlem yapmanıza gerek yok.

**Çevirmen/yazar bilgisi bazı kitaplarda gelmiyor**
→ Kaynağa göre değişir. Kitapyurdu ve 1000Kitap için düzeltilmiştir; evrensel kaynakta site yapısına bağlı olarak bazı alanlar eksik kalabilir (bkz. Bilinen Sınırlamalar).

---

## ⚠️ Bilinen Sınırlamalar

- **Bot korumalı siteler** (Hepsiburada gibi Cloudflare/JS-render kullanan siteler) evrensel kaynak tarafından okunamaz — bu, headless tarayıcı gerektiren ayrı bir mimari sorunu, mevcut kapsamın dışındadır.
- **Evrensel kaynak yalnızca link paylaşıldığında çalışır** — kayıtsız bir site için dosya adından otomatik arama yapamaz, çünkü hangi domain'in aranacağı bilinmez.
- **Sezgisel yazar/açıklama tespiti %100 garantili değildir** — özellikle standart olmayan HTML yapısına sahip sitelerde yanlış sonuç üretebilir. Üretilen kartları özellikle "Kaynak: Evrensel" etiketli olduğunda gözden geçirmeniz önerilir.
- **Inline butonlar ve BotFather komut menüsü** kişisel Telegram hesaplarında hiçbir zaman çalışmaz (Telegram API kısıtlaması, kütüphane bağımsız).

---

## 📄 Lisans

MIT License — dilediğiniz gibi kullanabilir, değiştirebilir ve dağıtabilirsiniz.

---

## 🤝 Katkı

Pull request ve issue'lar hoş karşılanır!

1. Fork yapın
2. Branch oluşturun: `git checkout -b yeni-ozellik`
3. Değişikliklerinizi commit edin: `git commit -m 'Yeni özellik eklendi'`
4. Push yapın: `git push origin yeni-ozellik`
5. Pull Request açın
