import os
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(os.environ.get("MRP_DB_PATH", str(Path(__file__).parent / "mrp_cell_v2.db")))
EXCEL_CONFIG_PATH = Path(__file__).parent.parent / "BOM_Maquinas_Juguete_MRP_05-12.xlsx"
EXCEL_CONFIG_SHEET = "Config_App_Inventarios"

STATION_INVENTORY_SEED = [
    ("SUB-01", 3, 2, 2),
    ("SUB-02", 3, 2, 2),
    ("SUB-11", 2, 2, 2),
    ("SUB-21", 2, 2, 2),
    ("SUB-12", 1, 2, 2),
    ("SUB-22", 1, 2, 2),
    ("PT-01", 0, 0, 2),
    ("PT-02", 0, 0, 1),
    ("PT-03", 0, 0, 2),
    ("PT-04", 0, 0, 1),
]

def compute_kanban_status(stock_actual: int, stock_objetivo: int) -> str:
    if stock_actual <= 0:
        return "AGOTADO"
    if stock_actual < stock_objetivo:
        return "REPONER"
    return "OK"

ITEMS_SEED = [
    ("PT-01", "Producto Terminado", 0, "Camión Mezclador de Cemento", "Camión", "Plástico Amarillo/Negro", 1, "LFL", 0),
    ("PT-02", "Producto Terminado", 0, "Aplanadora / Rodillo Compactador", "Maquinaria", "Plástico Amarillo/Negro", 1, "LFL", 0),
    ("PT-03", "Producto Terminado", 0, "Pala Excavadora / Cargador Frontal", "Maquinaria", "Plástico Amarillo/Negro", 1, "LFL", 0),
    ("PT-04", "Producto Terminado", 0, "Camión Volquete", "Camión", "Plástico Amarillo/Negro", 1, "LFL", 0),
    ("SUB-12", "Subproducto (Etapa 2)", 1, "Camión base equipado", "Camión", "Ensamble Intermedio", 1, "LFL", 5),
    ("SUB-22", "Subproducto (Etapa 2)", 1, "Tractor base equipado", "Maquinaria", "Ensamble Intermedio", 1, "LFL", 5),
    ("SUB-11", "Subproducto (Etapa 1)", 2, "Cuerpo camión rodante", "Camión", "Ensamble Rodante", 1, "LFL", 10),
    ("SUB-21", "Subproducto (Etapa 1)", 2, "Cuerpo tractor rodante", "Maquinaria", "Ensamble Rodante", 1, "LFL", 10),
    ("SUB-01", "Subensamble Estructural", 3, "Cuerpo / Chasis camión armado", "Camión", "Ensamble Estructural", 1, "LFL", 10),
    ("SUB-02", "Subensamble Estructural", 3, "Cuerpo / Chasis tractor armado", "Maquinaria", "Ensamble Estructural", 1, "LFL", 10),
    ("CHA-01", "Componente / Inyección", 4, "Mitad de cuerpo camión alargado 1", "Camión", "Plástico Amarillo", 1, "LFL", 20),
    ("CHA-02", "Componente / Inyección", 4, "Mitad de cuerpo camión alargado 2", "Camión", "Plástico Amarillo", 1, "LFL", 20),
    ("CHA-03", "Componente / Inyección", 4, "Mitad de cuerpo tractor curvo 1", "Maquinaria", "Plástico Amarillo", 1, "LFL", 20),
    ("CHA-04", "Componente / Inyección", 4, "Mitad de cuerpo tractor curvo 2", "Maquinaria", "Plástico Amarillo", 1, "LFL", 20),
    ("COM-01", "Componente Común", 3, "Rueda de tracción grande", "Universal", "Plástico Negro", 2, "FOQ(200)", 50),
    ("COM-02", "Componente Común", 3, "Aro / tapacubo central", "Universal", "Plástico Amarillo", 2, "FOQ(200)", 50),
    ("COM-03", "Tornillería / Fijación", 3, "Tornillo de ensamble roscado", "Universal", "Plástico Gris", 1, "Min-Max(500)", 100),
    ("COM-04", "Subensamble Externo", 3, "Rueda armada (Llanta con Aro)", "Universal", "Plástico Negro/Amarillo", 1, "LFL", 20),
    ("CAB-01", "Componente Cabina", 2, "Cuerpo de cabina con faros", "Camión", "Plástico Amarillo", 2, "FOQ(50)", 10),
    ("CAB-02", "Componente Cabina", 2, "Ventana de cabina (negro/gris)", "Camión", "Plástico Negro/Gris", 2, "FOQ(50)", 10),
    ("CAB-03", "Componente Cabina", 2, "Rejilla frontal de cabina", "Camión", "Plástico Negro", 2, "FOQ(50)", 10),
    ("CAB-04", "Componente Cabina", 2, "Ventanas de módulo (jaula)", "Maquinaria", "Plástico Negro", 2, "FOQ(50)", 10),
    ("CAB-05", "Componente Cabina", 2, "Techo de módulo ranurado", "Maquinaria", "Plástico Amarillo", 2, "FOQ(50)", 10),
    ("CAB-06", "Componente Carrocería", 2, "Motor / Radiador posterior", "Maquinaria", "Plástico Amarillo", 2, "FOQ(50)", 10),
    ("CAB-07", "Componente Carrocería", 2, "Cuña de acople perfil en D", "Maquinaria", "Plástico Amarillo", 2, "FOQ(50)", 10),
    ("ESP-01", "Herramienta Específica", 1, "Tambor mezclador cónico", "Mezclador", "Plástico Amarillo", 2, "FOQ(50)", 10),
    ("ESP-02", "Soporte Específico", 1, "Cuna / soporte curvo de tambor", "Mezclador", "Plástico Amarillo", 2, "FOQ(50)", 10),
    ("ESP-03", "Herramienta Específica", 1, "Rodillo compactador ranurado", "Aplanadora", "Plástico Amarillo", 2, "FOQ(50)", 10),
    ("ESP-04", "Soporte Específico", 1, "Horquilla / brazo soporte rodillo", "Aplanadora", "Plástico Amarillo", 2, "FOQ(50)", 10),
    ("ESP-05", "Herramienta Específica", 1, "Cuchara / pala frontal con brazo", "Excavadora", "Plástico Amarillo", 2, "FOQ(50)", 10),
    ("ESP-06", "Herramienta Específica", 1, "Tolva / balde basculante", "Volquete", "Plástico Amarillo", 2, "FOQ(50)", 10),
]

BOM_SEED = [
    # Nivel 0 -> Nivel 1
    ("PT-01", "SUB-12", 1), ("PT-01", "ESP-01", 1), ("PT-01", "ESP-02", 1), ("PT-01", "COM-03", 2),
    ("PT-02", "SUB-22", 1), ("PT-02", "ESP-03", 1), ("PT-02", "ESP-04", 1), ("PT-02", "COM-03", 2),
    ("PT-03", "SUB-22", 1), ("PT-03", "ESP-05", 1), ("PT-03", "COM-03", 2),
    ("PT-04", "SUB-12", 1), ("PT-04", "ESP-06", 1), ("PT-04", "COM-03", 2),
    # Nivel 1 -> Nivel 2
    ("SUB-12", "SUB-11", 1), ("SUB-12", "CAB-01", 1), ("SUB-12", "CAB-02", 1), ("SUB-12", "CAB-03", 1), ("SUB-12", "COM-03", 3),
    ("SUB-22", "SUB-21", 1), ("SUB-22", "CAB-04", 1), ("SUB-22", "CAB-05", 1), ("SUB-22", "CAB-06", 1), ("SUB-22", "CAB-07", 1), ("SUB-22", "COM-03", 3),
    # Nivel 2 -> Nivel 3 (ahora usa COM-04: Llanta con Aro pre-armada externamente)
    ("SUB-11", "SUB-01", 1), ("SUB-11", "COM-04", 4), ("SUB-11", "COM-03", 4),
    ("SUB-21", "SUB-02", 1), ("SUB-21", "COM-04", 4), ("SUB-21", "COM-03", 4),
    # Pre-armado externo de llanta con aro
    ("COM-04", "COM-01", 1), ("COM-04", "COM-02", 1),
    # Nivel 3 -> Nivel 4 (mitades distintas + 2 tornillos de fijación del chasis)
    ("SUB-01", "CHA-01", 1), ("SUB-01", "CHA-02", 1), ("SUB-01", "COM-03", 2),
    ("SUB-02", "CHA-03", 1), ("SUB-02", "CHA-04", 1), ("SUB-02", "COM-03", 2),
]

def now_iso() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def calc_elapsed_sec(start_iso: str | None, end_iso: str | None = None) -> float | None:
    if not start_iso:
        return None
    try:
        start_dt = datetime.fromisoformat(start_iso)
        end_dt = datetime.fromisoformat(end_iso) if end_iso else datetime.now()
        return round(max(0.0, (end_dt - start_dt).total_seconds()), 1)
    except (TypeError, ValueError):
        return None


def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn

def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS items (
        sku TEXT PRIMARY KEY,
        tipo TEXT,
        nivel INTEGER,
        descripcion TEXT,
        familia TEXT,
        material TEXT,
        lead_time INTEGER,
        regla_loteo TEXT,
        stock_seguridad INTEGER
    );
    CREATE TABLE IF NOT EXISTS bill_of_materials (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        parent_sku TEXT,
        child_sku TEXT,
        qty INTEGER,
        FOREIGN KEY(parent_sku) REFERENCES items(sku),
        FOREIGN KEY(child_sku) REFERENCES items(sku)
    );
    CREATE TABLE IF NOT EXISTS work_orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ot_code TEXT,
        mode TEXT DEFAULT 'PUSH_MRP',
        station_level INTEGER,
        sku TEXT,
        qty_planned INTEGER,
        qty_done INTEGER DEFAULT 0,
        priority INTEGER,
        status TEXT DEFAULT 'PENDIENTE',
        created_at TEXT,
        started_at TEXT,
        finished_at TEXT,
        wait_sec REAL,
        cycle_sec REAL,
        lead_sec REAL
    );
    CREATE TABLE IF NOT EXISTS inventory (
        sku TEXT PRIMARY KEY,
        stock_actual INTEGER DEFAULT 100,
        stock_minimo INTEGER DEFAULT 20,
        FOREIGN KEY(sku) REFERENCES items(sku)
    );
    CREATE TABLE IF NOT EXISTS material_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        station_level INTEGER,
        sku_context TEXT,
        items_summary TEXT,
        target_type TEXT DEFAULT 'ALMACEN',
        target_station_level INTEGER,
        qty_requested INTEGER DEFAULT 1,
        status TEXT DEFAULT 'PENDIENTE',
        created_at TEXT,
        prepared_at TEXT,
        picked_up_at TEXT,
        delivered_at TEXT,
        warehouse_prep_sec REAL,
        pickup_wait_sec REAL,
        transport_sec REAL,
        total_sec REAL
    );
    CREATE TABLE IF NOT EXISTS station_inventory (
        sku TEXT PRIMARY KEY,
        station_level INTEGER NOT NULL,
        stock_actual INTEGER NOT NULL DEFAULT 0,
        stock_objetivo INTEGER NOT NULL DEFAULT 2,
        status TEXT NOT NULL DEFAULT 'OK',
        updated_at TEXT,
        FOREIGN KEY(sku) REFERENCES items(sku)
    );
    CREATE TABLE IF NOT EXISTS station_input_buffer (
        station_level INTEGER NOT NULL,
        sku TEXT NOT NULL,
        qty INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (station_level, sku)
    );
    CREATE TABLE IF NOT EXISTS andon_status (
        station_level INTEGER PRIMARY KEY,
        station_name TEXT,
        state TEXT DEFAULT 'VERDE',
        message TEXT DEFAULT 'Operación normal'
    );
    CREATE TABLE IF NOT EXISTS andon_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        station_level INTEGER NOT NULL,
        station_name TEXT,
        state TEXT NOT NULL,
        message TEXT,
        started_at TEXT NOT NULL,
        ended_at TEXT,
        duration_sec REAL
    );
    """)
    # Migración segura si ya existía work_orders sin columnas nuevas de tiempos
    cols = [r[1] for r in cur.execute("PRAGMA table_info(work_orders)").fetchall()]
    for col_name, col_type in [
        ("ot_code", "TEXT"),
        ("created_at", "TEXT"),
        ("wait_sec", "REAL"),
        ("cycle_sec", "REAL"),
        ("lead_sec", "REAL"),
    ]:
        if col_name not in cols:
            cur.execute(f"ALTER TABLE work_orders ADD COLUMN {col_name} {col_type}")

    # Migración segura para material_requests (pedidos inter-estación y tiempos de despacho/transporte)
    mr_cols = [r[1] for r in cur.execute("PRAGMA table_info(material_requests)").fetchall()]
    for col_name, col_type in [
        ("target_type", "TEXT DEFAULT 'ALMACEN'"),
        ("target_station_level", "INTEGER"),
        ("qty_requested", "INTEGER DEFAULT 1"),
        ("prepared_at", "TEXT"),
        ("picked_up_at", "TEXT"),
        ("delivered_at", "TEXT"),
        ("warehouse_prep_sec", "REAL"),
        ("pickup_wait_sec", "REAL"),
        ("transport_sec", "REAL"),
        ("total_sec", "REAL"),
    ]:
        if col_name not in mr_cols:
            cur.execute(f"ALTER TABLE material_requests ADD COLUMN {col_name} {col_type}")

    if cur.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        cur.executemany("INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?)", ITEMS_SEED)
    else:
        cur.execute("INSERT OR IGNORE INTO items VALUES (?,?,?,?,?,?,?,?,?)",
                    ("COM-04", "Subensamble Externo", 3, "Rueda armada (Llanta con Aro)", "Universal", "Plástico Negro/Amarillo", 1, "LFL", 20))
    if cur.execute("SELECT COUNT(*) FROM bill_of_materials").fetchone()[0] == 0:
        cur.executemany("INSERT INTO bill_of_materials (parent_sku, child_sku, qty) VALUES (?,?,?)", BOM_SEED)
    else:
        # Asegurar migración a COM-04 en SUB-11 y SUB-21
        has_com04 = cur.execute("SELECT COUNT(*) FROM bill_of_materials WHERE parent_sku='SUB-11' AND child_sku='COM-04'").fetchone()[0]
        if not has_com04:
            cur.execute("DELETE FROM bill_of_materials WHERE parent_sku IN ('SUB-11', 'SUB-21', 'COM-04')")
            cur.executemany("INSERT INTO bill_of_materials (parent_sku, child_sku, qty) VALUES (?,?,?)", [
                ("SUB-11", "SUB-01", 1), ("SUB-11", "COM-04", 4), ("SUB-11", "COM-03", 4),
                ("SUB-21", "SUB-02", 1), ("SUB-21", "COM-04", 4), ("SUB-21", "COM-03", 4),
                ("COM-04", "COM-01", 1), ("COM-04", "COM-02", 1),
            ])
    if cur.execute("SELECT COUNT(*) FROM inventory").fetchone()[0] == 0:
        inv_seed = [(row[0], 100 if row[2] >= 3 else 50, row[8]) for row in ITEMS_SEED if not row[0].startswith("PT-") and not row[0].startswith("SUB-")]
        cur.executemany("INSERT INTO inventory (sku, stock_actual, stock_minimo) VALUES (?,?,?)", inv_seed)
    else:
        cur.execute("INSERT OR IGNORE INTO inventory (sku, stock_actual, stock_minimo) VALUES ('COM-04', 100, 20)")
    if cur.execute("SELECT COUNT(*) FROM station_inventory").fetchone()[0] == 0:
        now = datetime.now().isoformat(timespec="seconds")
        st_seed = [(sku, lvl, qty, obj, compute_kanban_status(qty, obj), now) for sku, lvl, qty, obj in STATION_INVENTORY_SEED]
        cur.executemany(
            "INSERT INTO station_inventory (sku, station_level, stock_actual, stock_objetivo, status, updated_at) VALUES (?,?,?,?,?,?)",
            st_seed,
        )
        # Intentar cargar valores iniciales desde el Excel si la hoja existe
        sync_inventories_from_excel(conn)
    if cur.execute("SELECT COUNT(*) FROM andon_status").fetchone()[0] == 0:
        cur.executemany("INSERT INTO andon_status VALUES (?,?,?,?)", [
            (4, "Externo: Pre-armado Llantas (COM-04)", "VERDE", "Operación normal"),
            (3, "Estación 1: Chasis (Nivel 3)", "VERDE", "Operación normal"),
            (2, "Estación 2: Rodante (Nivel 2)", "VERDE", "Operación normal"),
            (1, "Estación 3: Cabina/Equipado (Nivel 1)", "VERDE", "Operación normal"),
            (0, "Estación 4: Ensamble Final (Nivel 0)", "VERDE", "Operación normal"),
        ])
    else:
        cur.execute("INSERT OR IGNORE INTO andon_status VALUES (4, 'Externo: Pre-armado Llantas (COM-04)', 'VERDE', 'Operación normal')")
    conn.commit()
    conn.close()


def sync_inventories_from_excel(conn=None):
    """Lee la hoja Config_App_Inventarios del Excel y actualiza almacén + inventario inicial de estaciones."""
    close_after = False
    if conn is None:
        conn = get_conn()
        close_after = True

    if not EXCEL_CONFIG_PATH.exists():
        if close_after:
            conn.close()
        return {"ok": False, "reason": f"No se encontró el archivo {EXCEL_CONFIG_PATH.name}"}

    try:
        import openpyxl
        wb = openpyxl.load_workbook(EXCEL_CONFIG_PATH, data_only=True)
    except Exception as exc:
        if close_after:
            conn.close()
        return {"ok": False, "reason": f"Error abriendo Excel: {exc}"}

    if EXCEL_CONFIG_SHEET not in wb.sheetnames:
        wb.close()
        if close_after:
            conn.close()
        return {"ok": False, "reason": f"No existe la hoja '{EXCEL_CONFIG_SHEET}' en el Excel"}

    ws = wb[EXCEL_CONFIG_SHEET]
    now = datetime.now().isoformat(timespec="seconds")
    updated_warehouse = 0
    updated_stations = 0

    def to_int(val, default=0):
        try:
            return max(0, int(round(float(val))))
        except (TypeError, ValueError):
            return default

    # Leer Tabla 1 (Almacén): filas 6..25 aprox (buscando filas con SKU en col A y número en col C)
    for r in range(6, 27):
        sku = ws.cell(r, 1).value
        if not isinstance(sku, str):
            continue
        sku = sku.strip()
        if not sku or sku.startswith("2.") or sku == "SKU":
            continue
        stock_ini = to_int(ws.cell(r, 3).value, 0)
        stock_min = to_int(ws.cell(r, 4).value, 10)
        conn.execute(
            """INSERT INTO inventory (sku, stock_actual, stock_minimo) VALUES (?,?,?)
               ON CONFLICT(sku) DO UPDATE SET stock_actual=excluded.stock_actual, stock_minimo=excluded.stock_minimo""",
            (sku, stock_ini, stock_min),
        )
        updated_warehouse += 1

    # Leer Tabla 2 (Estaciones): filas 30..45 aprox (Nivel en col A, SKU en col C, Inicial en col E, Objetivo en col F)
    for r in range(30, ws.max_row + 1):
        lvl_val = ws.cell(r, 1).value
        sku = ws.cell(r, 3).value
        if lvl_val is None or not isinstance(sku, str):
            continue
        sku = sku.strip()
        if not sku or sku == "SKU_Salida":
            continue
        lvl = to_int(lvl_val, 0)
        qty_ini = to_int(ws.cell(r, 5).value, 0)
        qty_obj = to_int(ws.cell(r, 6).value, 2)
        status = compute_kanban_status(qty_ini, qty_obj)
        conn.execute(
            """INSERT INTO station_inventory (sku, station_level, stock_actual, stock_objetivo, status, updated_at)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(sku) DO UPDATE SET
                   station_level=excluded.station_level,
                   stock_actual=excluded.stock_actual,
                   stock_objetivo=excluded.stock_objetivo,
                   status=excluded.status,
                   updated_at=excluded.updated_at""",
            (sku, lvl, qty_ini, qty_obj, status, now),
        )
        updated_stations += 1

    wb.close()
    conn.commit()
    if close_after:
        conn.close()
    return {
        "ok": True,
        "updated_warehouse": updated_warehouse,
        "updated_stations": updated_stations,
        "sheet": EXCEL_CONFIG_SHEET,
        "file": EXCEL_CONFIG_PATH.name,
    }
