@echo off
setlocal

title Kitap Botu v9.3

:: Bu dosya kitap_botu\ KLASORUNUN YANINA koyulur.
:: Yapi:
::   herhangi_bir_konum\
::     kitap_botu\   <- paket klasoru (bu isimde kalmali)
::       main.py
::       ...
::     run.bat       <- bu dosya BURAYA koyulur

cd /d "%~dp0"

echo.
echo =============================================
echo          Kitap Botu v9.3
echo =============================================
echo.

:: Python kontrolu
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [HATA] Python bulunamadi. python.org adresinden kurun.
    echo        Kurulumda "Add Python to PATH" secenegini isaretleyin.
    pause
    exit /b 1
)
echo [OK] Python mevcut

:: Klasor kontrolu
if not exist "kitap_botu\main.py" (
    echo [HATA] kitap_botu\main.py bulunamadi.
    echo        run.bat dosyasi, kitap_botu\ klasorünün YANINDA olmali.
    echo.
    echo        Dogru yapi:
    echo          masaustu\
    echo            kitap_botu\   ^<- bu klasor
    echo            run.bat       ^<- bu dosya
    pause
    exit /b 1
)
echo [OK] kitap_botu paketi bulundu

:: .env kontrolu
if not exist "kitap_botu\.env" (
    echo.
    echo [UYARI] kitap_botu\.env dosyasi bulunamadi^^!
    if exist "kitap_botu\.env.example" (
        echo         Asagidaki komutu calistirin:
        echo           copy kitap_botu\.env.example kitap_botu\.env
        echo         Sonra .env dosyasini bir metin editoru ile acip
        echo         API bilgilerinizi doldurun.
    )
    pause
    exit /b 1
)
echo [OK] .env mevcut

:: Bagimlilik kontrolu
python -c "import telethon" >nul 2>&1
if %errorlevel% neq 0 (
    echo.
    echo [BILGI] Bagimliliklar kuruluyor...
    pip install -r kitap_botu\requirements.txt
    if %errorlevel% neq 0 (
        echo [HATA] Kurulum basarisiz.
        pause
        exit /b 1
    )
    echo [OK] Bagimliliklar kuruldu
) else (
    echo [OK] Bagimliliklar mevcut
)

echo.
echo [BASLIYOR] Bot baslatiliyor...
echo [BILGI]    Durdurmak icin bu pencereyi kapatin veya CTRL+C basin.
echo.

set YENIDEN=0

:basla
python -m kitap_botu.main
set KOD=%errorlevel%

echo.
echo [BILGI] Bot durdu. (cikis kodu: %KOD%)

:: Python yorumlayicisinin kendisi COKERSE (Windows "bellek erisim ihlali"
:: 0xC0000005 = -1073741819 gibi NTSTATUS kodlari) hicbir hata mesaji ve
:: log olusmaz; bot sessizce olur. Bu durumda otomatik yeniden baslatilir.
:: CTRL+C (-1073741510) ve normal cikis (0) yeniden BASLATMAZ.
:: Sonsuz dongu olmasin diye en fazla 20 yeniden baslatma yapilir.
:: (Parantezli blok KULLANILMAZ: blok icinde %YENIDEN% ayristirma aninda
:: genislediginden sayac hic artmaz ve 20 siniri calismazdi.)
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
