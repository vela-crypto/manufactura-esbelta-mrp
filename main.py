from datetime import datetime
from io import BytesIO
from pathlib import Path
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from database import init_db, get_conn, compute_kanban_status, sync_inventories_from_excel, now_iso, calc_elapsed_sec
from mrp_engine import explode_mrp, get_bom_kit

init_db()
app = FastAPI(title="Célula Manufactura Esbelta - MRP / DBR / Kanban")

CURRENT_MODE = "PUSH_MRP"

STATIC_DIR = Path(__file__).parent / "static"
STATIC_DIR.mkdir(exist_ok=True)

class MPSRequest(BaseModel):
    PT_01: int = 2
    PT_02: int = 1
    PT_03: int = 2
    PT_04: int = 1

class AndonUpdate(BaseModel):
    station_level: int
    state: str
    message: str = ""

class MaterialRequestCreate(BaseModel):
    station_level: int
    sku_context: str
    qty_lots: int = 1
    target_type: str = "ALMACEN"  # "ALMACEN" o "ESTACION"
    target_station_level: int | None = None

class RestockRequest(BaseModel):
    sku: str
    qty: int

class InventorySetRequest(BaseModel):
    sku: str
    stock_actual: int

class StationInventoryAdjust(BaseModel):
    sku: str
    delta: int | None = None
    set_value: int | None = None
    stock_objetivo: int | None = None

class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, event: str):
        for ws in list(self.active):
            try:
                await ws.send_json({"event": event})
            except Exception:
                self.disconnect(ws)

manager = ConnectionManager()

@app.get("/")
def root():
    return FileResponse(STATIC_DIR / "index.html")

@app.post("/api/mrp/explode")
async def api_explode_mrp(req: MPSRequest):
    mps = {"PT-01": req.PT_01, "PT-02": req.PT_02, "PT-03": req.PT_03, "PT-04": req.PT_04}
    res = explode_mrp(mps, mode=CURRENT_MODE)
    await manager.broadcast("orders_updated")
    return res

@app.get("/api/orders")
def api_get_orders(station_level: int | None = None):
    conn = get_conn()
    if station_level is not None:
        rows = conn.execute("""
            SELECT w.*, i.descripcion
            FROM work_orders w
            JOIN items i ON w.sku = i.sku
            WHERE w.station_level = ?
            ORDER BY w.priority ASC
        """, (station_level,)).fetchall()
    else:
        rows = conn.execute("""
            SELECT w.*, i.descripcion
            FROM work_orders w
            JOIN items i ON w.sku = i.sku
            ORDER BY w.priority ASC
        """).fetchall()
    conn.close()

    result = []
    conn = get_conn()
    for r in rows:
        d = dict(r)
        kit = get_bom_kit(d["sku"], d["qty_planned"])
        for k in kit:
            if k["sku"].startswith("SUB-"):
                srow = conn.execute("SELECT stock_actual FROM station_inventory WHERE sku=?", (k["sku"],)).fetchone()
                brow = conn.execute(
                    "SELECT qty FROM station_input_buffer WHERE station_level=? AND sku=?",
                    (d["station_level"], k["sku"])
                ).fetchone()
                k["stock_available"] = (srow["stock_actual"] if srow else 0) + (brow["qty"] if brow else 0)
            else:
                irow = conn.execute("SELECT stock_actual FROM inventory WHERE sku=?", (k["sku"],)).fetchone()
                brow = conn.execute(
                    "SELECT qty FROM station_input_buffer WHERE station_level=? AND sku=?",
                    (d["station_level"], k["sku"])
                ).fetchone()
                k["stock_available"] = (irow["stock_actual"] if irow else 0) + (brow["qty"] if brow else 0)
        d["kit"] = kit
        d["has_stock_to_start"] = all(k["stock_available"] >= k["qty_total"] for k in kit)
        result.append(d)
    conn.close()
    return result

@app.post("/api/reset")
async def api_reset_system():
    conn = get_conn()
    conn.execute("DELETE FROM work_orders")
    conn.execute("DELETE FROM material_requests")
    conn.execute("DELETE FROM station_input_buffer")
    conn.execute("DELETE FROM andon_events")
    conn.execute("UPDATE andon_status SET state='VERDE', message='Operación normal'")
    excel_res = sync_inventories_from_excel(conn)
    if not excel_res.get("ok"):
        conn.execute("""
            UPDATE inventory
            SET stock_actual = CASE
                WHEN sku IN (SELECT sku FROM items WHERE nivel >= 3) THEN 100
                ELSE 50
            END
        """)
    conn.commit()
    conn.close()
    await manager.broadcast("system_reset")
    return {"ok": True, "excel_sync": excel_res}

@app.post("/api/config/reload-excel")
async def api_reload_excel():
    res = sync_inventories_from_excel()
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("reason", "Error recargando Excel"))
    await manager.broadcast("inventory_updated")
    return res

@app.get("/api/mode")
def api_get_mode():
    return {"mode": CURRENT_MODE}

@app.post("/api/mode/{mode}")
async def api_set_mode(mode: str):
    global CURRENT_MODE
    if mode not in ("PUSH_MRP", "DBR", "PULL_KANBAN"):
        raise HTTPException(status_code=400, detail="Modo inválido")
    CURRENT_MODE = mode
    await manager.broadcast("mode_updated")
    return {"mode": CURRENT_MODE}

@app.post("/api/orders/{order_id}/start")
async def api_start_order(order_id: int):
    conn = get_conn()
    order = conn.execute("SELECT * FROM work_orders WHERE id=?", (order_id,)).fetchone()
    if not order:
        conn.close()
        raise HTTPException(status_code=404, detail="Orden no encontrada")

    # Bloqueo y consumo real de stock: verificar que exista stock suficiente para TODA la orden (qty_per * qty_planned)
    bom_rows = conn.execute("""
        SELECT b.child_sku, b.qty
        FROM bill_of_materials b
        WHERE b.parent_sku = ?
    """, (order["sku"],)).fetchall()

    sub_consumptions = []
    comp_consumptions = []

    for b in bom_rows:
        child_sku = b["child_sku"]
        qty_needed = b["qty"] * order["qty_planned"]
        brow = conn.execute(
            "SELECT qty FROM station_input_buffer WHERE station_level=? AND sku=?",
            (order["station_level"], child_sku)
        ).fetchone()
        buf_qty = brow["qty"] if brow else 0

        if child_sku.startswith("SUB-"):
            st_inv = conn.execute(
                "SELECT stock_actual, stock_objetivo FROM station_inventory WHERE sku=?",
                (child_sku,)
            ).fetchone()
            st_qty = st_inv["stock_actual"] if st_inv else 0
            available = buf_qty + st_qty
            if available < qty_needed:
                conn.close()
                raise HTTPException(
                    status_code=400,
                    detail=f"BLOQUEADO: Stock insuficiente de {child_sku}. Necesitas {qty_needed} un. para esta orden, pero solo hay {available} un. disponibles. Solicita abastecimiento a la estación anterior."
                )
            sub_consumptions.append((child_sku, qty_needed, buf_qty, st_qty, st_inv["stock_objetivo"] if st_inv else 2))
        else:
            inv_row = conn.execute(
                "SELECT stock_actual FROM inventory WHERE sku=?",
                (child_sku,)
            ).fetchone()
            stock = (inv_row["stock_actual"] if inv_row else 0) + buf_qty
            if stock < qty_needed:
                conn.close()
                raise HTTPException(
                    status_code=400,
                    detail=f"BLOQUEADO: Stock insuficiente de {child_sku} en almacén. Necesitas {qty_needed} un., pero solo hay {stock} un. disponibles."
                )
            comp_consumptions.append((child_sku, qty_needed, buf_qty))

    # Regla DBR: en modo DBR, Nivel 3 (inicio) solo se libera si el Buffer antes del Drum (Nivel 2) tiene < 2 órdenes pendientes
    if CURRENT_MODE == "DBR" and order["station_level"] == 3:
        buf = conn.execute(
            "SELECT COUNT(*) as c FROM work_orders WHERE station_level=2 AND status='PENDIENTE'"
        ).fetchone()["c"]
        if buf > 2:
            conn.close()
            raise HTTPException(
                status_code=400,
                detail="BLOQUEADO (ROPE/DBR): Buffer antes del Drum lleno. Espera a que avance la Estación 2 (Drum)."
            )

    now = now_iso()

    # Descontar stock consumido al iniciar la orden (primero del buffer recibido en estación, luego de salida/almacén)
    for child_sku, qty_needed, buf_qty, st_qty, stock_obj in sub_consumptions:
        from_buf = min(buf_qty, qty_needed)
        rem = qty_needed - from_buf
        if from_buf > 0:
            conn.execute(
                "UPDATE station_input_buffer SET qty = MAX(0, qty - ?) WHERE station_level=? AND sku=?",
                (from_buf, order["station_level"], child_sku)
            )
        if rem > 0:
            new_stock = max(0, st_qty - rem)
            new_status = compute_kanban_status(new_stock, stock_obj)
            conn.execute(
                "UPDATE station_inventory SET stock_actual=?, status=?, updated_at=? WHERE sku=?",
                (new_stock, new_status, now, child_sku)
            )
    for child_sku, qty_needed, buf_qty in comp_consumptions:
        from_buf = min(buf_qty, qty_needed)
        rem = qty_needed - from_buf
        if from_buf > 0:
            conn.execute(
                "UPDATE station_input_buffer SET qty = MAX(0, qty - ?) WHERE station_level=? AND sku=?",
                (from_buf, order["station_level"], child_sku)
            )
        if rem > 0:
            conn.execute(
                "UPDATE inventory SET stock_actual = MAX(0, stock_actual - ?) WHERE sku=?",
                (rem, child_sku)
            )

    wait_sec = calc_elapsed_sec(order["created_at"], now)
    conn.execute(
        "UPDATE work_orders SET status='EN_PROCESO', started_at=?, wait_sec=? WHERE id=?",
        (now, wait_sec, order_id)
    )
    conn.commit()
    conn.close()
    await manager.broadcast("orders_updated")
    return {"ok": True}

@app.post("/api/orders/{order_id}/finish")
async def api_finish_order(order_id: int):
    conn = get_conn()
    order = conn.execute("SELECT * FROM work_orders WHERE id=?", (order_id,)).fetchone()
    if not order:
        conn.close()
        raise HTTPException(status_code=404, detail="Orden no encontrada")
    if order["status"] == "COMPLETADA":
        conn.close()
        return {"ok": True}
    now = now_iso()
    cycle_sec = calc_elapsed_sec(order["started_at"], now)
    lead_sec = calc_elapsed_sec(order["created_at"], now)
    conn.execute(
        "UPDATE work_orders SET status='COMPLETADA', qty_done=qty_planned, finished_at=?, cycle_sec=?, lead_sec=? WHERE id=?",
        (now, cycle_sec, lead_sec, order_id)
    )
    # Sumar las unidades terminadas al inventario de salida de la estación
    st_row = conn.execute("SELECT stock_actual, stock_objetivo FROM station_inventory WHERE sku=?", (order["sku"],)).fetchone()
    if st_row:
        new_stock = st_row["stock_actual"] + order["qty_planned"]
        new_status = compute_kanban_status(new_stock, st_row["stock_objetivo"])
        conn.execute(
            "UPDATE station_inventory SET stock_actual=?, status=?, updated_at=? WHERE sku=?",
            (new_stock, new_status, now, order["sku"])
        )
    conn.commit()
    conn.close()
    await manager.broadcast("orders_updated")
    return {"ok": True}

@app.get("/api/station-inventory")
def api_get_station_inventory(station_level: int | None = None):
    conn = get_conn()
    if station_level is not None:
        rows = conn.execute("""
            SELECT s.sku, s.station_level, i.descripcion, s.stock_actual, s.stock_objetivo, s.status, s.updated_at
            FROM station_inventory s
            JOIN items i ON s.sku = i.sku
            WHERE s.station_level = ?
            ORDER BY s.sku ASC
        """, (station_level,)).fetchall()
    else:
        rows = conn.execute("""
            SELECT s.sku, s.station_level, i.descripcion, s.stock_actual, s.stock_objetivo, s.status, s.updated_at
            FROM station_inventory s
            JOIN items i ON s.sku = i.sku
            ORDER BY s.station_level DESC, s.sku ASC
        """).fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/station-inventory/adjust")
async def api_adjust_station_inventory(req: StationInventoryAdjust):
    conn = get_conn()
    row = conn.execute("SELECT stock_actual, stock_objetivo FROM station_inventory WHERE sku=?", (req.sku,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="SKU de estación no encontrado")
    if req.set_value is not None:
        new_stock = max(0, req.set_value)
    elif req.delta is not None:
        new_stock = max(0, row["stock_actual"] + req.delta)
    else:
        new_stock = row["stock_actual"]
    new_obj = max(0, req.stock_objetivo) if req.stock_objetivo is not None else row["stock_objetivo"]
    new_status = compute_kanban_status(new_stock, new_obj)
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "UPDATE station_inventory SET stock_actual=?, stock_objetivo=?, status=?, updated_at=? WHERE sku=?",
        (new_stock, new_obj, new_status, now, req.sku)
    )
    conn.commit()
    conn.close()
    await manager.broadcast("station_inventory_updated")
    return {"ok": True, "sku": req.sku, "stock_actual": new_stock, "stock_objetivo": new_obj, "status": new_status}

@app.get("/api/inventory")
def api_get_inventory():
    conn = get_conn()
    rows = conn.execute("""
        SELECT inv.sku, i.descripcion, i.material, inv.stock_actual, inv.stock_minimo
        FROM inventory inv
        JOIN items i ON inv.sku = i.sku
        ORDER BY inv.sku ASC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/inventory/restock")
async def api_restock_inventory(req: RestockRequest):
    conn = get_conn()
    conn.execute("UPDATE inventory SET stock_actual = stock_actual + ? WHERE sku = ?", (req.qty, req.sku))
    conn.commit()
    conn.close()
    await manager.broadcast("inventory_updated")
    return {"ok": True}

@app.post("/api/inventory/set")
async def api_set_inventory(req: InventorySetRequest):
    conn = get_conn()
    conn.execute("UPDATE inventory SET stock_actual = ? WHERE sku = ?", (max(0, req.stock_actual), req.sku))
    conn.commit()
    conn.close()
    await manager.broadcast("inventory_updated")
    return {"ok": True}

@app.get("/api/material-requests")
def api_get_material_requests(
    target_type: str | None = None,
    target_station_level: int | None = None,
    station_level: int | None = None,
):
    conn = get_conn()
    clauses = []
    params = []
    if target_type:
        clauses.append("COALESCE(target_type, 'ALMACEN') = ?")
        params.append(target_type)
    if target_station_level is not None:
        clauses.append("target_station_level = ?")
        params.append(target_station_level)
    if station_level is not None:
        clauses.append("station_level = ?")
        params.append(station_level)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM material_requests {where_sql} ORDER BY id DESC LIMIT 40",
        params
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/material-requests")
async def api_create_material_request(req: MaterialRequestCreate):
    target_type = req.target_type.upper()
    if target_type not in ("ALMACEN", "ESTACION"):
        raise HTTPException(status_code=400, detail="target_type inválido")

    target_station_level = None
    if target_type == "ESTACION":
        if req.target_station_level == 4 and req.station_level == 2:
            target_station_level = 4
        elif req.station_level in (2, 1, 0):
            target_station_level = req.station_level + 1
        else:
            raise HTTPException(status_code=400, detail="La Estación 1 solo puede solicitar material al Almacén.")
        summary = f"{req.qty_lots}x {req.sku_context}"
    else:
        kit = get_bom_kit(req.sku_context, req.qty_lots)
        # Filtrar solo componentes de almacén (no SUB- ni COM-04 en Estación 2, ya que COM-04 lo hace el Externo)
        comp_kit = [k for k in kit if not k["sku"].startswith("SUB-") and not (req.station_level == 2 and k["sku"] == "COM-04")]
        if comp_kit:
            summary = ", ".join(f"{k['qty_total']}x {k['sku']}" for k in comp_kit)
        else:
            summary = f"{req.qty_lots}x {req.sku_context}"

    conn = get_conn()
    now = now_iso()
    conn.execute(
        """INSERT INTO material_requests
           (station_level, sku_context, items_summary, target_type, target_station_level, qty_requested, status, created_at)
           VALUES (?,?,?,?,?,?,'PENDIENTE',?)""",
        (req.station_level, req.sku_context, summary, target_type, target_station_level, req.qty_lots, now)
    )
    conn.commit()
    conn.close()
    await manager.broadcast("material_requested")
    return {"ok": True, "summary": summary, "target_type": target_type, "target_station_level": target_station_level}

@app.post("/api/material-requests/{req_id}/prepare")
async def api_prepare_material_request(req_id: int):
    conn = get_conn()
    mr = conn.execute("SELECT * FROM material_requests WHERE id=?", (req_id,)).fetchone()
    if not mr:
        conn.close()
        raise HTTPException(status_code=404, detail="Solicitud no encontrada")
    if mr["status"] != "PENDIENTE":
        conn.close()
        return {"ok": True}

    target_type = mr["target_type"] or "ALMACEN"
    if target_type != "ESTACION":
        for part in mr["items_summary"].split(","):
            part = part.strip()
            if "x " in part:
                qty_str, sku = part.split("x ", 1)
                try:
                    qty = int(qty_str)
                    conn.execute("UPDATE inventory SET stock_actual = MAX(0, stock_actual - ?) WHERE sku=?", (qty, sku.strip()))
                except ValueError:
                    pass

    now = now_iso()
    prep_sec = calc_elapsed_sec(mr["created_at"], now)
    conn.execute(
        "UPDATE material_requests SET status='LISTO_RECOJO', prepared_at=?, warehouse_prep_sec=? WHERE id=?",
        (now, prep_sec, req_id)
    )
    conn.commit()
    conn.close()
    await manager.broadcast("material_prepared")
    return {"ok": True}

@app.post("/api/material-requests/{req_id}/pickup")
async def api_pickup_material_request(req_id: int):
    conn = get_conn()
    mr = conn.execute("SELECT * FROM material_requests WHERE id=?", (req_id,)).fetchone()
    if not mr or mr["status"] != "LISTO_RECOJO":
        conn.close()
        return {"ok": True}
    now = now_iso()
    pickup_wait_sec = calc_elapsed_sec(mr["prepared_at"], now)
    conn.execute(
        "UPDATE material_requests SET status='EN_CAMINO', picked_up_at=?, pickup_wait_sec=? WHERE id=? AND status='LISTO_RECOJO'",
        (now, pickup_wait_sec, req_id)
    )
    conn.commit()
    conn.close()
    await manager.broadcast("material_picked_up")
    return {"ok": True}

@app.post("/api/material-requests/{req_id}/deliver")
async def api_deliver_material_request(req_id: int):
    conn = get_conn()
    mr = conn.execute("SELECT * FROM material_requests WHERE id=?", (req_id,)).fetchone()
    if not mr or mr["status"] != "EN_CAMINO":
        conn.close()
        return {"ok": True}
    now = now_iso()
    transport_sec = calc_elapsed_sec(mr["picked_up_at"], now)
    total_sec = calc_elapsed_sec(mr["created_at"], now)
    conn.execute(
        "UPDATE material_requests SET status='DESPACHADA', delivered_at=?, transport_sec=?, total_sec=? WHERE id=? AND status='EN_CAMINO'",
        (now, transport_sec, total_sec, req_id)
    )
    conn.commit()
    conn.close()
    await manager.broadcast("material_delivered")
    return {"ok": True}

@app.get("/api/station-input-buffer")
def api_get_station_input_buffer(station_level: int):
    conn = get_conn()
    rows = conn.execute("""
        SELECT b.sku, i.descripcion, b.qty
        FROM station_input_buffer b
        JOIN items i ON b.sku = i.sku
        WHERE b.station_level = ? AND b.qty > 0
        ORDER BY b.sku ASC
    """, (station_level,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/material-requests/{req_id}/dispatch")
async def api_dispatch_direct(req_id: int):
    conn = get_conn()
    mr = conn.execute("SELECT * FROM material_requests WHERE id=?", (req_id,)).fetchone()
    if not mr:
        conn.close()
        raise HTTPException(status_code=404, detail="Solicitud no encontrada")
    if mr["status"] == "DESPACHADA":
        conn.close()
        return {"ok": True}

    qty = mr["qty_requested"] or 1
    sku = mr["sku_context"]
    now = now_iso()

    if (mr["target_type"] or "ALMACEN") == "ESTACION":
        if sku.startswith("SUB-"):
            st_row = conn.execute("SELECT stock_actual, stock_objetivo FROM station_inventory WHERE sku=?", (sku,)).fetchone()
            if not st_row or st_row["stock_actual"] < qty:
                conn.close()
                raise HTTPException(
                    status_code=400,
                    detail=f"No tienes suficiente inventario de {sku} para despachar ({qty} un. pedidas, {st_row['stock_actual'] if st_row else 0} un. disponibles)."
                )
            new_stock = max(0, st_row["stock_actual"] - qty)
            new_status = compute_kanban_status(new_stock, st_row["stock_objetivo"])
            conn.execute(
                "UPDATE station_inventory SET stock_actual=?, status=?, updated_at=? WHERE sku=?",
                (new_stock, new_status, now, sku)
            )
        else:
            # Ej. Externo despachando COM-04 a Estación 2
            conn.execute("UPDATE inventory SET stock_actual = MAX(0, stock_actual - ?) WHERE sku=?", (qty, sku))

        # Sumar al inventario recibido de la estación que pidió
        conn.execute("""
            INSERT INTO station_input_buffer (station_level, sku, qty) VALUES (?, ?, ?)
            ON CONFLICT(station_level, sku) DO UPDATE SET qty = qty + excluded.qty
        """, (mr["station_level"], sku, qty))

    total_sec = calc_elapsed_sec(mr["created_at"], now)
    conn.execute(
        "UPDATE material_requests SET status='DESPACHADA', delivered_at=?, total_sec=? WHERE id=?",
        (now, total_sec, req_id)
    )
    conn.commit()
    conn.close()
    await manager.broadcast("material_dispatched")
    return {"ok": True}

@app.get("/api/andon")
def api_get_andon():
    conn = get_conn()
    stations = [dict(r) for r in conn.execute("SELECT * FROM andon_status ORDER BY station_level DESC").fetchall()]
    for s in stations:
        lvl = s["station_level"]
        active = conn.execute(
            "SELECT ot_code, sku, qty_planned FROM work_orders WHERE station_level=? AND status='EN_PROCESO' LIMIT 1",
            (lvl,)
        ).fetchone()
        counts = conn.execute(
            "SELECT status, COUNT(*) as c FROM work_orders WHERE station_level=? GROUP BY status",
            (lvl,)
        ).fetchall()
        s["active_ot"] = dict(active) if active else None
        s["counts"] = {c["status"]: c["c"] for c in counts}

    # Estado de trabajo de Almacén (solo si está trabajando o disponible, sin tarjetas de materiales)
    wh_pending = conn.execute("SELECT COUNT(*) as c FROM material_requests WHERE target_type='ALMACEN' AND status='PENDIENTE'").fetchone()["c"]
    wh_pickup = conn.execute("SELECT COUNT(*) as c FROM material_requests WHERE target_type='ALMACEN' AND status='LISTO_RECOJO'").fetchone()["c"]
    wh_transit = conn.execute("SELECT COUNT(*) as c FROM material_requests WHERE target_type='ALMACEN' AND status='EN_CAMINO'").fetchone()["c"]
    warehouse_status = {
        "is_working": (wh_pending + wh_pickup + wh_transit) > 0,
        "pending": wh_pending,
        "pickup": wh_pickup,
        "transit": wh_transit,
    }

    # Estado de pedidos finales (PT-01..PT-04)
    pt_orders = [dict(r) for r in conn.execute("""
        SELECT w.ot_code, w.sku, i.descripcion, w.qty_planned, w.qty_done, w.status
        FROM work_orders w
        JOIN items i ON w.sku = i.sku
        WHERE w.station_level = 0
        ORDER BY w.priority ASC
    """).fetchall()]

    # Inventario de salida (Kanban) por estación
    station_inv = [dict(r) for r in conn.execute("""
        SELECT s.sku, s.station_level, i.descripcion, s.stock_actual, s.stock_objetivo, s.status, s.updated_at
        FROM station_inventory s
        JOIN items i ON s.sku = i.sku
        ORDER BY s.station_level DESC, s.sku ASC
    """).fetchall()]

    # Contar solicitudes inter-estación pendientes por estación proveedora
    for s in stations:
        lvl = s["station_level"]
        pending_inter = conn.execute(
            "SELECT COUNT(*) as c FROM material_requests WHERE target_type='ESTACION' AND target_station_level=? AND status='PENDIENTE'",
            (lvl,)
        ).fetchone()["c"]
        s["pending_inter_requests"] = pending_inter
        s["kanban_alerts"] = sum(1 for item in station_inv if item["station_level"] == lvl and item["status"] != "OK")

    conn.close()
    return {
        "stations": stations,
        "warehouse_status": warehouse_status,
        "order_progress": pt_orders,
        "station_inventory": station_inv
    }

@app.post("/api/andon")
async def api_update_andon(upd: AndonUpdate):
    conn = get_conn()
    now = now_iso()
    new_state = upd.state.upper()
    st_row = conn.execute(
        "SELECT station_name, state FROM andon_status WHERE station_level=?",
        (upd.station_level,)
    ).fetchone()
    station_name = st_row["station_name"] if st_row else f"Estación Nivel {upd.station_level}"

    # Verificar si hay un evento Andon abierto (ROJO o AMARILLO) para esta estación
    open_ev = conn.execute(
        "SELECT id, state, started_at FROM andon_events WHERE station_level=? AND ended_at IS NULL ORDER BY id DESC LIMIT 1",
        (upd.station_level,)
    ).fetchone()

    if open_ev:
        if open_ev["state"] != new_state:
            dur = calc_elapsed_sec(open_ev["started_at"], now)
            conn.execute(
                "UPDATE andon_events SET ended_at=?, duration_sec=? WHERE id=?",
                (now, dur, open_ev["id"])
            )
            open_ev = None
        else:
            # Mismo estado de alerta/parada: solo actualizar mensaje si cambió
            conn.execute("UPDATE andon_events SET message=? WHERE id=?", (upd.message, open_ev["id"]))

    if new_state in ("ROJO", "AMARILLO") and open_ev is None:
        conn.execute(
            """INSERT INTO andon_events (station_level, station_name, state, message, started_at)
               VALUES (?,?,?,?,?)""",
            (upd.station_level, station_name, new_state, upd.message, now)
        )

    conn.execute(
        "UPDATE andon_status SET state=?, message=? WHERE station_level=?",
        (new_state, upd.message, upd.station_level)
    )
    conn.commit()
    conn.close()
    await manager.broadcast("andon_updated")
    return {"ok": True}


STATION_NAMES = {
    4: "Externo (Llantas COM-04)",
    3: "Estación 1: Chasis",
    2: "Estación 2: Rodante",
    1: "Estación 3: Cabina",
    0: "Estación 4: Ensamble Final",
}


def _fmt_ts(ts: str | None) -> str:
    if not ts:
        return ""
    try:
        return datetime.fromisoformat(ts).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ts


def _avg(values: list[float]) -> float:
    return round(sum(values) / len(values), 1) if values else 0.0


@app.get("/api/export/tiempos")
def api_export_tiempos():
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment

    conn = get_conn()
    orders = [dict(r) for r in conn.execute("""
        SELECT w.*, i.descripcion
        FROM work_orders w
        LEFT JOIN items i ON w.sku = i.sku
        ORDER BY w.id ASC
    """).fetchall()]
    requests = [dict(r) for r in conn.execute("SELECT * FROM material_requests ORDER BY id ASC").fetchall()]
    andon_events = [dict(r) for r in conn.execute("SELECT * FROM andon_events ORDER BY id ASC").fetchall()]
    conn.close()

    now_str = now_iso()

    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    bold_font = Font(bold=True)

    def style_sheet(ws):
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center")
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 12), 42)
        ws.freeze_panes = "A2"

    # 1. Hoja Órdenes
    ws_ord = wb.create_sheet("Ordenes")
    ws_ord.append([
        "OT", "Modo", "Estación", "SKU", "Descripción", "Cant. Plan", "Cant. Hecha",
        "Estado", "Creada", "Iniciada", "Terminada",
        "Espera Inicio (s)", "Tiempo Orden (s)", "Lead Time Total (s)"
    ])
    cycle_times = []
    lead_times = []
    completed_orders = 0
    for o in orders:
        wait_s = o["wait_sec"] if o["wait_sec"] is not None else (
            calc_elapsed_sec(o["created_at"], o["started_at"]) if o["started_at"] else None
        )
        cyc_s = o["cycle_sec"] if o["cycle_sec"] is not None else (
            calc_elapsed_sec(o["started_at"], o["finished_at"]) if o["finished_at"] else None
        )
        lead_s = o["lead_sec"] if o["lead_sec"] is not None else (
            calc_elapsed_sec(o["created_at"], o["finished_at"]) if o["finished_at"] else None
        )
        if o["status"] == "COMPLETADA":
            completed_orders += 1
        if cyc_s is not None:
            cycle_times.append(cyc_s)
        if lead_s is not None:
            lead_times.append(lead_s)
        ws_ord.append([
            o["ot_code"] or f"OT-{o['id']}",
            o["mode"],
            STATION_NAMES.get(o["station_level"], f"Nivel {o['station_level']}"),
            o["sku"],
            o["descripcion"] or "",
            o["qty_planned"],
            o["qty_done"],
            o["status"],
            _fmt_ts(o["created_at"]),
            _fmt_ts(o["started_at"]),
            _fmt_ts(o["finished_at"]),
            wait_s,
            cyc_s,
            lead_s,
        ])
    style_sheet(ws_ord)

    # 2. Hoja Almacén y Transporte
    ws_req = wb.create_sheet("Almacen_Transporte")
    ws_req.append([
        "ID", "Tipo", "Proveedor", "Estación Destino", "SKU Contexto", "Materiales",
        "Estado", "Solicitado", "Listo Almacén", "Recogido Transportista", "Entregado",
        "Despacho Almacén (s)", "Espera Recojo (s)", "Transporte (s)", "Tiempo Total (s)"
    ])
    wh_prep_times = []
    pickup_wait_times = []
    transport_times = []
    inter_times = []
    for r in requests:
        ttype = (r["target_type"] or "ALMACEN").upper()
        provider = "Almacén" if ttype == "ALMACEN" else STATION_NAMES.get(r["target_station_level"], f"Nivel {r['target_station_level']}")
        dest = STATION_NAMES.get(r["station_level"], f"Nivel {r['station_level']}")
        prep_s = r["warehouse_prep_sec"] if r["warehouse_prep_sec"] is not None else (
            calc_elapsed_sec(r["created_at"], r["prepared_at"]) if r["prepared_at"] else None
        )
        wait_s = r["pickup_wait_sec"] if r["pickup_wait_sec"] is not None else (
            calc_elapsed_sec(r["prepared_at"], r["picked_up_at"]) if r["picked_up_at"] else None
        )
        trans_s = r["transport_sec"] if r["transport_sec"] is not None else (
            calc_elapsed_sec(r["picked_up_at"], r["delivered_at"]) if r["delivered_at"] else None
        )
        tot_s = r["total_sec"] if r["total_sec"] is not None else (
            calc_elapsed_sec(r["created_at"], r["delivered_at"]) if r["delivered_at"] else None
        )
        if ttype == "ALMACEN":
            if prep_s is not None:
                wh_prep_times.append(prep_s)
            if wait_s is not None:
                pickup_wait_times.append(wait_s)
            if trans_s is not None:
                transport_times.append(trans_s)
        elif tot_s is not None:
            inter_times.append(tot_s)

        ws_req.append([
            r["id"],
            ttype,
            provider,
            dest,
            r["sku_context"],
            r["items_summary"],
            r["status"],
            _fmt_ts(r["created_at"]),
            _fmt_ts(r["prepared_at"]),
            _fmt_ts(r["picked_up_at"]),
            _fmt_ts(r["delivered_at"]),
            prep_s,
            wait_s,
            trans_s,
            tot_s,
        ])
    style_sheet(ws_req)

    # 3. Hoja Andon (Paradas Rojo / Alertas Amarillo)
    ws_and = wb.create_sheet("Andon")
    ws_and.append([
        "ID", "Estación", "Tipo Andon", "Motivo", "Inicio", "Fin", "Estado", "Duración (s)"
    ])
    red_durs = []
    yellow_durs = []
    for ev in andon_events:
        is_active = ev["ended_at"] is None
        dur_s = ev["duration_sec"] if ev["duration_sec"] is not None else calc_elapsed_sec(ev["started_at"], now_str)
        if ev["state"] == "ROJO" and dur_s is not None:
            red_durs.append(dur_s)
        elif ev["state"] == "AMARILLO" and dur_s is not None:
            yellow_durs.append(dur_s)
        ws_and.append([
            ev["id"],
            ev["station_name"] or STATION_NAMES.get(ev["station_level"], f"Nivel {ev['station_level']}"),
            ev["state"],
            ev["message"] or "",
            _fmt_ts(ev["started_at"]),
            _fmt_ts(ev["ended_at"]) if not is_active else "ACTIVO",
            "ACTIVO" if is_active else "RESUELTO",
            dur_s,
        ])
    style_sheet(ws_and)

    # 4. Hoja Resumen (primera pestaña)
    ws_sum = wb.active
    ws_sum.title = "Resumen"
    ws_sum.append(["Indicador", "Cantidad", "Promedio (s)", "Total (s)", "Total (min)"])
    summary_rows = [
        ("Órdenes completadas (tiempo de ensamble)", completed_orders, _avg(cycle_times), round(sum(cycle_times), 1), round(sum(cycle_times) / 60, 2)),
        ("Órdenes (Lead Time total desde creación)", len(lead_times), _avg(lead_times), round(sum(lead_times), 1), round(sum(lead_times) / 60, 2)),
        ("Almacén — Demora en despachar (Listo para Recojo)", len(wh_prep_times), _avg(wh_prep_times), round(sum(wh_prep_times), 1), round(sum(wh_prep_times) / 60, 2)),
        ("Espera en zona de recojo (Listo → Recogido)", len(pickup_wait_times), _avg(pickup_wait_times), round(sum(pickup_wait_times), 1), round(sum(pickup_wait_times) / 60, 2)),
        ("Transportistas — Demora llevando pedidos (Recogido → Entregado)", len(transport_times), _avg(transport_times), round(sum(transport_times), 1), round(sum(transport_times) / 60, 2)),
        ("Despacho inter-estación / Externo (Solicitado → Despachado)", len(inter_times), _avg(inter_times), round(sum(inter_times), 1), round(sum(inter_times) / 60, 2)),
        ("Andon ROJO (Paradas de línea)", len(red_durs), _avg(red_durs), round(sum(red_durs), 1), round(sum(red_durs) / 60, 2)),
        ("Andon AMARILLO (Alertas)", len(yellow_durs), _avg(yellow_durs), round(sum(yellow_durs), 1), round(sum(yellow_durs) / 60, 2)),
    ]
    for row in summary_rows:
        ws_sum.append(list(row))
    ws_sum.append([])
    ws_sum.append(["Generado el", _fmt_ts(now_str), "Modo activo", CURRENT_MODE, ""])
    ws_sum[ws_sum.max_row][0].font = bold_font
    ws_sum[ws_sum.max_row][2].font = bold_font
    style_sheet(ws_sum)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"tiempos_manufactura_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await manager.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(ws)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
