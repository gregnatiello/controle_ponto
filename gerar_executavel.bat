@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Execute executar.bat uma vez para instalar as dependencias.
    pause
    exit /b 1
)
call .venv\Scripts\activate.bat
python -m PyInstaller --noconfirm --clean --windowed --onefile --name OlieplanPonto --distpath . --workpath build\OlieplanPonto --specpath build --collect-all reportlab --collect-all psycopg app.py
if errorlevel 1 (
    echo.
    echo Falha ao gerar o executavel.
    pause
    exit /b 1
)
echo.
echo Executavel gerado em OlieplanPonto.exe na pasta Olieplan.
pause
