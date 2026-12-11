from collections import defaultdict
from database import get_conn, now_iso

def explode_mrp(mps_demand: dict[str, int], mode: str = "PUSH_MRP"):
    """
    mps_demand: e.g. {"PT-01": 2, "PT-02": 1, "PT-03": 2, "PT-04": 1}
    Returns gross requirements (GR) for all items and generates prioritized work orders
    for levels 3, 2, 1, 0.
    """
    conn = get_conn()
    cur = conn.cursor()

    items = {r["sku"]: dict(r) for r in cur.execute("SELECT * FROM items").fetchall()}
    bom_rows = cur.execute("SELECT parent_sku, child_sku, qty FROM bill_of_materials").fetchall()

    children_map = defaultdict(list)
    for r in bom_rows:
        children_map[r["parent_sku"]].append((r["child_sku"], r["qty"]))

    gr = defaultdict(int)
    for sku, qty in mps_demand.items():
        if qty > 0:
            gr[sku] += qty

    # Low-level coding traversal: Level 0 -> 1 -> 2 -> 3
    for level in [0, 1, 2, 3]:
        for sku, item in items.items():
            if item["nivel"] == level and gr[sku] > 0:
                for child_sku, qty_per in children_map[sku]:
                    gr[child_sku] += gr[sku] * qty_per

    # Clear previous orders of the same mode and insert new prioritized ones
    cur.execute("DELETE FROM work_orders WHERE mode = ?", (mode,))

    now = now_iso()
    priority = 1
    # Generate work orders from bottom-up (Level 3 -> 2 -> 1 -> 0)
    for level in [3, 2, 1, 0]:
        for sku, item in items.items():
            if item["nivel"] == level and gr[sku] > 0 and (sku.startswith("SUB-") or sku.startswith("PT-")):
                ot_code = f"OT-{priority:03d}"
                cur.execute(
                    """INSERT INTO work_orders (ot_code, mode, station_level, sku, qty_planned, priority, status, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, 'PENDIENTE', ?)""",
                    (ot_code, mode, level, sku, gr[sku], priority, now)
                )
                priority += 1

    conn.commit()
    conn.close()

    return {
        "mps": mps_demand,
        "gross_requirements": {k: v for k, v in gr.items() if v > 0}
    }

def get_bom_kit(sku: str, qty: int):
    conn = get_conn()
    rows = conn.execute("""
        SELECT b.child_sku, b.qty, i.descripcion, i.material
        FROM bill_of_materials b
        JOIN items i ON b.child_sku = i.sku
        WHERE b.parent_sku = ?
    """, (sku,)).fetchall()
    conn.close()
    return [
        {
            "sku": r["child_sku"],
            "qty_per": r["qty"],
            "qty_total": r["qty"] * qty,
            "descripcion": r["descripcion"],
            "material": r["material"],
        }
        for r in rows
    ]
