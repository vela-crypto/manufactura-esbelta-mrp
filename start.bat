@echo off
cd /d "%~dp0"
if not exist "%TEMP%\mrp_live" mkdir "%TEMP%\mrp_live"
if not exist "%TEMP%\mrp_live\mrp_cell_v2.db" (
  if exist "mrp_cell_v2.db" copy /Y "mrp_cell_v2.db" "%TEMP%\mrp_live\mrp_cell_v2.db" >nul
)
set MRP_DB_PATH=%TEMP%\mrp_live\mrp_cell_v2.db
echo Iniciando servidor de Manufactura Esbelta en el puerto 8001 (BD rapida en SSD)...
python -m uvicorn main:app --host 0.0.0.0 --port 8001 --no-access-log
pause
