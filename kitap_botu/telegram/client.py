"""
telegram/client.py
------------------
Telethon istemci nesnesi — tek örnek (singleton).

Tüm Telegram modülleri buradan import eder:
    from kitap_botu.telegram.client import client
"""

from telethon import TelegramClient

from kitap_botu.config import API_ID, API_HASH

# DÜZELTİLDİ: Telethon varsayılanı connection_retries=5, retry_delay=1:
# ağ birkaç saniye kesilirse (Wi-Fi, VPN, uyku) 5 hızlı denemeden sonra
# vazgeçip bağlantıyı kalıcı olarak kapatıyordu ve bot sessizce duruyordu.
# -1 = bağlantı geri gelene kadar sonsuza dek, 5 sn arayla dene.
client = TelegramClient(
    "user_oturumu", API_ID, API_HASH,
    connection_retries=-1,
    retry_delay=5,
    auto_reconnect=True,
    request_retries=5,
)
