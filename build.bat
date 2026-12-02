@echo off
setlocal
title Kitap Botu - EXE Derleyici

cd /d "%~dp0"

echo.
echo =============================================
echo      Kitap Botu - EXE Derleme Araci
echo =============================================
echo.

:: Python ve PyInstaller kontrolu
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [HATA] Python bulunamadi.
    pause & exit /b 1
)

python -c "import PyInstaller" >nul 2>&1
if %errorlevel% neq 0 (
    echo [BILGI] PyInstaller kuruluyor...
    pip install pyinstaller
)

:: Bagimliliklar
echo [BILGI] Bagimliliklar kontrol ediliyor...
pip install -r kitap_botu\requirements.txt >nul 2>&1

:: Derleme
echo [BILGI] Derleniyor... (1-3 dakika surebilir)
python -m PyInstaller kitap_botu.spec --noconfirm

if %errorlevel% neq 0 (
    echo [HATA] Derleme basarisiz.
    pause & exit /b 1
)

:: .env kopyala
if exist "kitap_botu\.env" (
    copy "kitap_botu\.env" "dist\KitapBotu\.env" >nul
    echo [OK] .env dist klasorune kopyalandi
)
if exist "kitap_botu\.env.example" (
    copy "kitap_botu\.env.example" "dist\KitapBotu\.env.example" >nul
)

echo.
echo [TAMAM] Derleme tamamlandi!
echo [BILGI] dist\KitapBotu\ klasorunu istediginiz yere kopyalayabilirsiniz.
echo [BILGI] .env dosyasini doldurun ve KitapBotu.exe calistirin.
echo.
pause
endlocal
