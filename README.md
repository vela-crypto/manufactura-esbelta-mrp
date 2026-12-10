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

## Publicar como Página Web (Render.com gratis desde GitHub)

El repositorio ya incluye `render.yaml` y `Procfile` (con soporte automático para `wss://` en HTTPS). Cuando terminemos los últimos cambios:
1. Entra a [render.com](https://render.com) e inicia sesión con tu cuenta de **GitHub**.
2. Elige **New + → Blueprint** (o **Web Service**) y selecciona `vela-crypto/manufactura-esbelta-mrp`.
3. Haz clic en **Apply / Deploy**. En ~2 minutos tendrás un link público `https://manufactura-esbelta-mrp.onrender.com` para abrir desde cualquier tablet o celular con datos móviles o Wi-Fi del laboratorio.
