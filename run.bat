@echo off
setlocal
chcp 65001 >nul
title MetaBot v1.0

cd /d "%~dp0"

:: Python kontrolu
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [HATA] Python bulunamadi. python.org adresinden kurun.
    echo        Kurulumda "Add Python to PATH" secenegini isaretleyin.
    pause
    exit /b 1
)

:: Klasor kontrolu
if not exist "kitap_botu\main.py" (
    echo [HATA] kitap_botu\main.py bulunamadi.
    echo        run.bat dosyasi, kitap_botu\ klasorunun YANINDA olmali.
    pause
    exit /b 1
)

:: Bagimlilik kontrolu
python -c "import telethon" >nul 2>&1
if %errorlevel% neq 0 (
    echo [BILGI] Bagimliliklar kuruluyor...
    pip install -r kitap_botu\requirements.txt
    if %errorlevel% neq 0 (
        echo [HATA] Kurulum basarisiz.
        pause
        exit /b 1
    )
)

set YENIDEN=0

:basla
python -m kitap_botu.main
set KOD=%errorlevel%

echo.
echo [BILGI] MetaBot durdu. (cikis kodu: %KOD%)

if %KOD% GEQ -1000000000 goto bitti
if %KOD%==-1073741510 goto bitti
set /a YENIDEN+=1
if %YENIDEN% GTR 20 goto cok_coktu
echo [UYARI] Python coktu - 10 sn sonra yeniden baslatiliyor (%YENIDEN%/20).
echo         Cokme ayrintilari: crash.log. Durdurmak icin CTRL+C.
timeout /t 10 >nul
goto basla

:cok_coktu
echo [HATA] 20 kez ust uste coktu, yeniden baslatma durduruldu.

:bitti
pause
endlocal
