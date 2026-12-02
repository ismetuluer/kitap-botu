"""scrapers/marti.py — Martı Yayınları sitesi (yalnızca direct_url ile çalışır)."""

import re

import ftfy
import requests
from bs4 import BeautifulSoup

from kitap_botu import http_client as http
from kitap_botu.logger import get_logger
from kitap_botu.metin.temizleme import metin_duzelt
from kitap_botu.metin.turkce import baslik_teknik_temizle, yazar_adi_formatla
from kitap_botu.veri.model import veri_kalibi

logger = get_logger(__name__)
KAYNAK = "Martı Yayınları"

_RE_TIRE = re.compile(
    r"\s*[-–—]\s*(?:Karton Kapak|Ciltli|İnce Kapak|Cep Boy|Büyük Boy"
    r"|Ciltli Kapak|Tam Metin|Kutulu|Tek Baskı|Baskı Yok)\b",
    re.IGNORECASE,
)


def ara(arama_terimi: str, direct_url: str = None) -> dict | None:
    if not direct_url:
        return None
    try:
        resp = http.get(direct_url)
        try:
            html_content = resp.content.decode("utf-8")
        except UnicodeDecodeError:
            html_content = resp.content.decode("iso-8859-9", errors="replace")

        soup = BeautifulSoup(html_content, "html.parser")
        data = veri_kalibi()
        data["link"] = direct_url

        # Başlık
        h2 = soup.select_one("h2.color_dark")
        if h2:
            ham = metin_duzelt(h2.text)
            data["baslik"] = baslik_teknik_temizle(_RE_TIRE.sub("", ham))

        # Ana tablo (yazar, yayınevi, barkod)
        for table in soup.select("table.description_table"):
            for row in table.find_all("tr"):
                cols = row.find_all("td")
                if len(cols) < 2:
                    continue
                label = metin_duzelt(cols[0].text).lower()
                value = metin_duzelt(cols[1].text)
                if "yazar" in label:
                    data["yazar"] = yazar_adi_formatla(value)
                elif "yayınevi" in label:
                    data["yayinevi"] = "Martı Yayınları"
                elif "barkod" in label:
                    data["isbn"] = value.replace("-", "")

        # Sayfa sayısı tablosu
        for dt in soup.select("table.table_type_3"):
            for row in dt.find_all("tr"):
                cols = row.find_all("td")
                if len(cols) >= 2:
                    if "sayfa" in cols[0].get_text().strip().lower():
                        data["sayfa"] = metin_duzelt(cols[1].get_text())

        # Açıklama
        tab = soup.select_one("#tabDetaylar")
        if tab:
            for unwanted in tab.select("table, script, style, .f_size_ex_large, .m_top_20"):
                unwanted.decompose()
            raw_desc = ftfy.fix_text(tab.get_text(separator="\n"))
            clean_lines = []
            for line in raw_desc.split("\n"):
                line = line.replace("Â", "").replace("\u00A0", " ").strip()
                if not line:
                    continue
                if "Kitap Tanıtım Yazısı" in line or "KİTABIN ÖZELLİKLERİ" in line:
                    continue
                clean_lines.append(line)
            data["aciklama"] = "\n".join(clean_lines)

        http.kaynak_basarili(KAYNAK)
        return data

    except (requests.Timeout, requests.ConnectionError) as exc:
        http.kaynak_hatali(KAYNAK)
        logger.warning("%s bağlantı hatası: %s", KAYNAK, exc)
    except Exception:
        logger.exception("%s genel hatası", KAYNAK)
    return None
