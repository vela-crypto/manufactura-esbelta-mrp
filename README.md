# Célula Flexible Manufactura Esbelta — Sistema MRP / DBR / Kanban

Aplicativo web en tiempo real (FastAPI + SQLite + WebSockets) para operar la célula de manufactura de máquinas de juguete modulares en red local desde tablets y celulares.

## Instalación rápida

```bash
git clone <URL-DEL-REPO>
cd app
python -m venv .venv
.venv\Scripts\activate      # En Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Ejecución

En Windows puedes hacer doble clic en `start.bat` o ejecutar:

```bash
python -m uvicorn main:app --host 0.0.0.0 --port 8001
```

Luego abre en el navegador:
- **Laptop:** `http://localhost:8001`
- **Tablets / Celulares (mismo Wi-Fi):** `http://<IP-LOCAL-DE-TU-LAPTOP>:8001`
