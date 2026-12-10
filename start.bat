@echo off
cd /d "%~dp0"
echo Iniciando servidor de Manufactura Esbelta en el puerto 8001...
python -m uvicorn main:app --host 0.0.0.0 --port 8001
pause
