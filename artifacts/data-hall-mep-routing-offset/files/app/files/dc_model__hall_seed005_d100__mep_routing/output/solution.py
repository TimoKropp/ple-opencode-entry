"""Self-contained IFC4 generator for Meridian Data Center Hall 1 (hall_seed005_d100).

Builds the complete coordination background (access floor, structural columns,
94 server/distributor racks, 12 in-row CRAHs, 4 perimeter CRAHs, 4 PDUs,
cold-aisle containment CAC-BC, 104 sprinkler heads) and routes all three MEP
services (CT-1 telecom cable tray, BW-1 power busway, CHW-1 chilled water)
clash-free in the under-floor plenum with supports, terminations, Psets,
and drawing-note reconciliation log.

Usage:
    python3 output/solution.py [OUT_IFC_PATH]
"""

import json
import math
import os
import sys
import numpy as np
import ifcopenshell
import ifcopenshell.api
import ifcopenshell.geom
import ifcopenshell.validate


# ==============================================================================
# 1. DESIGN PARAMETERS (baked in from 7-sheet drawing set A-101..F-101)
# ==============================================================================

ROOM_W = 27000.0
ROOM_H = 24000.0
NOTCH_W = 8400.0
NOTCH_H = 8400.0
NOTCH_X = ROOM_W - NOTCH_W  # 18600.0
NOTCH_Y = ROOM_H - NOTCH_H  # 15600.0

ROOM_POLYGON = [
    (0.0, 0.0),
    (ROOM_W, 0.0),
    (ROOM_W, NOTCH_Y),
    (NOTCH_X, NOTCH_Y),
    (NOTCH_X, ROOM_H),
    (0.0, ROOM_H),
]

TILE_PITCH = 600.0
FLOOR_TOP_Z = 0.0
FLOOR_THK = 35.0
FLOOR_BOT_Z = -FLOOR_THK          # -35.0
SLAB_TOP_Z = -600.0
UNDERFLOOR_CLEAR = 20.0
UNDERFLOOR_MAX_Z = FLOOR_BOT_Z - UNDERFLOOR_CLEAR  # -55.0
CEILING_SOFFIT_Z = 3050.0
MIN_CLEAR_HEIGHT = 2600.0
SPRINKLER_DROP = 25.4
SPRINKLER_DEFLECTOR_Z = CEILING_SOFFIT_Z - SPRINKLER_DROP  # 3024.6
SPRINKLER_STANDOFF = 460.0

COL_SIZE = 600.0
COLUMNS = [
    ("COL-A1", 7050.0, 7050.0),
    ("COL-B1", 14250.0, 7050.0),
    ("COL-C1", 21450.0, 7050.0),
    ("COL-A2", 7050.0, 14250.0),
    ("COL-B2", 14250.0, 14250.0),
    ("COL-C2", 21450.0, 14250.0),
    ("COL-A3", 7050.0, 21450.0),
    ("COL-B3", 14250.0, 21450.0),
]

CAB_TYPES = {
    "C1": {"w": 600.0, "d": 1200.0, "h": 2000.0, "ru": 42},
    "C2": {"w": 600.0, "d": 1070.0, "h": 2000.0, "ru": 42},
    "N1": {"w": 800.0, "d": 1200.0, "h": 2000.0, "ru": 42},
    "N2": {"w": 800.0, "d": 1070.0, "h": 2000.0, "ru": 42},
}

ROW_META = {
    "A": {"yc": 3000.0, "depth": 1200.0, "front": "SOUTH", "rot_z": 0.0, "kw": 8.0, "kg": 1363.0},
    "B": {"yc": 5935.0, "depth": 1070.0, "front": "NORTH", "rot_z": math.pi, "kw": 8.0, "kg": 1363.0},
    "C": {"yc": 8400.0, "depth": 1200.0, "front": "SOUTH", "rot_z": 0.0, "kw": 8.0, "kg": 1363.0},
    "D": {"yc": 11335.0, "depth": 1070.0, "front": "NORTH", "rot_z": math.pi, "kw": 8.0, "kg": 1363.0},
}

ROW_BAYS = {
    "A": [
        ("C1", 1800.0, 4), ("CU", 4200.0, 1), ("C1", 4800.0, 4), ("N1", 7200.0, 1),
        ("C1", 8000.0, 4), ("CU", 10400.0, 1), ("C1", 12600.0, 7), ("CU", 17400.0, 1),
        ("C1", 18000.0, 6),
    ],
    "B": [
        ("C2", 1800.0, 4), ("CU", 4200.0, 1), ("C2", 4800.0, 3), ("C2", 7800.0, 2),
        ("N2", 9000.0, 2), ("CU", 10600.0, 1), ("C2", 12600.0, 2), ("C2", 15000.0, 3),
        ("CU", 16800.0, 1), ("C2", 18000.0, 5),
    ],
    "C": [
        ("C1", 1800.0, 4), ("CU", 4200.0, 1), ("C1", 4800.0, 3), ("C1", 7800.0, 2),
        ("CU", 9000.0, 1), ("C1", 9600.0, 2), ("N1", 12600.0, 1), ("C1", 14600.0, 4),
        ("CU", 17600.0, 1), ("C1", 18200.0, 4),
    ],
    "D": [
        ("C2", 1800.0, 5), ("CU", 4800.0, 1), ("C2", 5400.0, 3), ("N2", 7200.0, 2),
        ("C2", 8800.0, 3), ("CU", 10600.0, 1), ("C2", 12600.0, 8), ("CU", 18000.0, 1),
        ("C2", 18600.0, 6),
    ],
}

PERIM_CRAHS = [
    ("CRAH-01", 600.0, 0.0, 1200.0, 900.0, 2000.0, "NORTH", math.pi, "B01"),
    ("CRAH-02", 9000.0, 0.0, 1200.0, 900.0, 2000.0, "NORTH", math.pi, "P01"),
    ("CRAH-03", 16800.0, 0.0, 1200.0, 900.0, 2000.0, "NORTH", math.pi, "AC01"),
    ("CRAH-04", 25200.0, 0.0, 1200.0, 900.0, 2000.0, "NORTH", math.pi, "AQ01"),
]

PDUS = [
    ("PDU-01", "A", 23400.0, 2400.0, 762.0, 813.0, 1959.0, "SOUTH", 0.0, "AN05"),
    ("PDU-02", "B", 22800.0, 5657.0, 762.0, 813.0, 1959.0, "NORTH", math.pi, "AM10"),
    ("PDU-03", "C", 22200.0, 7800.0, 762.0, 813.0, 1959.0, "SOUTH", 0.0, "AL14"),
    ("PDU-04", "D", 24000.0, 11057.0, 762.0, 813.0, 1959.0, "NORTH", math.pi, "AO19"),
]
PDU_DEDICATED_H = 1800.0

CAC_YC = 7135.0
CAC_ROOF_W = 1530.0
CAC_ROOF_THK = 55.5
CAC_ROOF_Z0 = 2000.0
CAC_ROOF_PANELS = [
    ("CAC-BC-ROOF-1", 1800.0, 6750.0),
    ("CAC-BC-ROOF-2", 7350.0, 11200.0),
    ("CAC-BC-ROOF-3", 12600.0, 13950.0),
    ("CAC-BC-ROOF-4", 14550.0, 21000.0),
]
CAC_DOOR_W = 1330.0
CAC_DOOR_THK = 60.0
CAC_DOOR_H = 2055.5
CAC_DOORS = [
    ("CAC-BC-DOOR-1", 1740.0, 1800.0),
    ("CAC-BC-DOOR-2", 11200.0, 11260.0),
    ("CAC-BC-DOOR-3", 12540.0, 12600.0),
    ("CAC-BC-DOOR-4", 21000.0, 21060.0),
]

IN_AISLE_DEFLECTOR_Z = 1890.0
IN_AISLE_SPRINKLERS_X = [2300.0, 4275.0, 6250.0, 7850.0, 10880.0, 13275.0, 15050.0, 16850.0, 18650.0, 20450.0]

ENTRY_X = 0.0
ENTRY_Y = 12470.0
CT_W, CT_H = 683.0, 127.0
BW_W, BW_H = 128.0, 147.0
CHW_BARE_OD = 114.3
CHW_INSUL = 25.4
CHW_OD = 168.3
TRAY_BUSWAY_SEP = 300.0
BW_MAX_SUPPORT_SPACING = 1500.0


def tile_address(x_mm, y_mm):
    col_idx = int(math.floor((x_mm + 1e-6) / TILE_PITCH))
    row_idx = int(math.floor((y_mm + 1e-6) / TILE_PITCH)) + 1
    if col_idx < 26:
        col_str = chr(ord("A") + col_idx)
    else:
        col_str = "A" + chr(ord("A") + (col_idx - 26))
    return f"{col_str}{row_idx:02d}"


def get_ceiling_sprinklers():
    heads = []
    xs_reg = [1250.0 + 2500.0 * i for i in range(11)]
    ys_reg = [1250.0 + 2500.0 * j for j in range(10)]
    for y in ys_reg:
        for x in xs_reg:
            if y >= NOTCH_Y and x > NOTCH_X:
                continue
            if y >= 16250.0 and x == 16250.0:
                heads.append((17350.0, y))
                continue
            if y == 13750.0 and x in (18750.0, 23750.0, 26250.0):
                heads.append((x, 14350.0))
                continue
            heads.append((x, y))
    return heads


# ==============================================================================
# 2. GEOMETRY & ROUTING BUILDER
# ==============================================================================

def make_seg(service, tag, p0, p1, w, h, zc, is_pipe=False):
    x0, y0 = p0
    x1, y1 = p1
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    length = max(dx, dy)
    cx = (x0 + x1) / 2.0
    cy = (y0 + y1) / 2.0
    if dx >= dy:
        sx0, sx1 = min(x0, x1), max(x0, x1)
        sy0, sy1 = cy - w / 2.0, cy + w / 2.0
        axis = "X"
    else:
        sx0, sx1 = cx - w / 2.0, cx + w / 2.0
        sy0, sy1 = min(y0, y1), max(y0, y1)
        axis = "Y"
    return {
        "service": service, "tag": tag, "p0": (min(x0, x1), min(y0, y1)), "p1": (max(x0, x1), max(y0, y1)),
        "axis": axis, "length": length, "w": w, "h": h, "zc": zc, "is_pipe": is_pipe,
        "x0": sx0, "x1": sx1, "y0": sy0, "y1": sy1,
        "z0": zc - h / 2.0, "z1": zc + h / 2.0,
    }


def build_data():
    racks = []
    crah_inrow = []
    for row in ("A", "B", "C", "D"):
        meta = ROW_META[row]
        yc = meta["yc"]
        d = meta["depth"]
        y0, y1 = yc - d / 2.0, yc + d / 2.0
        cab_idx = 1
        crah_idx = 1
        for kind, x_start, count in ROW_BAYS[row]:
            if kind == "CU":
                w = 600.0
                for k in range(count):
                    x0 = x_start + k * w
                    crah_inrow.append({
                        "tag": f"CRAH-{row}{crah_idx:02d}", "row": row,
                        "x0": x0, "y0": y0, "x1": x0 + w, "y1": y1, "z0": 0.0, "z1": 2000.0,
                        "w": w, "d": d, "h": 2000.0, "front": meta["front"], "rot_z": meta["rot_z"],
                        "placement": f"IN ROW {row}", "capacity_kw": 50.0, "airflow_m3h": 9000.0,
                        "branch": "DN50", "tile": tile_address(x0, y0),
                    })
                    crah_idx += 1
            else:
                spec = CAB_TYPES[kind]
                w = spec["w"]
                for k in range(count):
                    x0 = x_start + k * w
                    racks.append({
                        "tag": f"RACK-{row}{cab_idx:02d}", "row": row, "type": kind,
                        "x0": x0, "y0": y0, "x1": x0 + w, "y1": y1, "z0": 0.0, "z1": spec["h"],
                        "w": w, "d": d, "h": spec["h"], "ru": spec["ru"],
                        "front": meta["front"], "rot_z": meta["rot_z"],
                        "kw": meta["kw"], "kg": meta["kg"], "tile": tile_address(x0, y0),
                    })
                    cab_idx += 1

    perim_crahs = [
        {
            "tag": tag, "row": "PERIMETER", "x0": x0, "y0": y0, "x1": x0 + w, "y1": y0 + d,
            "z0": 0.0, "z1": h, "w": w, "d": d, "h": h, "front": front, "rot_z": rot_z,
            "placement": "PERIMETER", "capacity_kw": 100.0, "airflow_m3h": 20000.0,
            "branch": "DN100", "tile": tile,
        }
        for tag, x0, y0, w, d, h, front, rot_z, tile in PERIM_CRAHS
    ]

    pdus = [
        {
            "tag": tag, "row": row, "x0": x0, "y0": y0, "x1": x0 + w, "y1": y0 + d,
            "z0": 0.0, "z1": h, "w": w, "d": d, "h": h, "front": front, "rot_z": rot_z,
            "tile": tile,
        }
        for tag, row, x0, y0, w, d, h, front, rot_z, tile in PDUS
    ]

    half_c = COL_SIZE / 2.0
    cols = [
        {
            "tag": tag, "cx": cx, "cy": cy,
            "x0": cx - half_c, "y0": cy - half_c, "x1": cx + half_c, "y1": cy + half_c,
            "z0": 0.0, "z1": CEILING_SOFFIT_Z,
        }
        for tag, cx, cy in COLUMNS
    ]

    roofs = [
        {
            "tag": tag, "x0": x0, "y0": CAC_YC - CAC_ROOF_W / 2.0,
            "x1": x1, "y1": CAC_YC + CAC_ROOF_W / 2.0,
            "z0": CAC_ROOF_Z0, "z1": CAC_ROOF_Z0 + CAC_ROOF_THK,
        }
        for tag, x0, x1 in CAC_ROOF_PANELS
    ]

    doors = [
        {
            "tag": tag, "x0": x0, "y0": CAC_YC - CAC_DOOR_W / 2.0,
            "x1": x1, "y1": CAC_YC + CAC_DOOR_W / 2.0,
            "z0": 0.0, "z1": CAC_DOOR_H,
        }
        for tag, x0, x1 in CAC_DOORS
    ]

    sprinklers = []
    for i, (sx, sy) in enumerate(get_ceiling_sprinklers(), 1):
        sprinklers.append({
            "tag": f"SPK-C{i:02d}", "kind": "CEILING",
            "x": sx, "y": sy, "z_def": SPRINKLER_DEFLECTOR_Z, "z_top": CEILING_SOFFIT_Z,
        })
    for i, sx in enumerate(IN_AISLE_SPRINKLERS_X, 1):
        sprinklers.append({
            "tag": f"SPK-A{i:02d}", "kind": "IN_AISLE",
            "x": sx, "y": CAC_YC, "z_def": IN_AISLE_DEFLECTOR_Z, "z_top": CAC_ROOF_Z0,
        })

    # --- MEP Services (all under-floor plenum z in [-600, -55]) ---
    segs = []
    # CT-1: 683 x 127, z in [-182, -55], zc = -118.5
    ct_zc = UNDERFLOOR_MAX_Z - CT_H / 2.0
    ct_hw = CT_W / 2.0
    ct_entry_y = 12120.0  # edge at 12461.5 (8.5 mm from ENTRY_Y=12470)
    segs.append(make_seg("CT", "CT-ENTRY", (0.0, ct_entry_y), (1200.0 - ct_hw + 1.0, ct_entry_y), CT_W, CT_H, ct_zc))
    segs.append(make_seg("CT", "CT-SPINE-W", (1200.0, 3200.0 - ct_hw), (1200.0, ct_entry_y + ct_hw), CT_W, CT_H, ct_zc))
    ct_xs = 1200.0 + ct_hw - 1.0
    for rname, yp, xe in [("D", 11535.0, 21000.0), ("C", 8600.0, 20000.0), ("B", 6135.0, 20800.0), ("A", 3200.0, 21000.0)]:
        segs.append(make_seg("CT", f"CT-ROW-{rname}", (ct_xs, yp), (xe, yp), CT_W, CT_H, ct_zc))

    # BW-1: 128 x 147, z in [-202, -55], zc = -128.5
    bw_zc = UNDERFLOOR_MAX_Z - BW_H / 2.0
    bw_hw = BW_W / 2.0
    bw_feed_y = 12826.0  # edge at 12762.0 (300.5 mm north of CT-ENTRY y_max=12461.5, 292 mm from ENTRY_Y=12470)
    bw_spine_x = 22100.0
    segs.append(make_seg("BW", "BW-FEED-N", (0.0, bw_feed_y), (bw_spine_x - bw_hw + 1.0, bw_feed_y), BW_W, BW_H, bw_zc))
    segs.append(make_seg("BW", "BW-SPINE-E", (bw_spine_x, 2480.0 - bw_hw), (bw_spine_x, bw_feed_y + bw_hw), BW_W, BW_H, bw_zc))
    bw_xs = bw_spine_x - bw_hw + 1.0
    for rname, yp, xe in [("D", 10800.0, 2400.0), ("C", 7880.0, 2400.0), ("B", 5400.0, 2400.0), ("A", 2480.0, 2400.0)]:
        segs.append(make_seg("BW", f"BW-ROW-{rname}", (xe, yp), (bw_xs, yp), BW_W, BW_H, bw_zc))

    # CHW-1: OD 168.3, z in [-559.15, -390.85], zc = -475.0
    chw_zc = -475.0
    chw_r = CHW_OD / 2.0
    segs.append(make_seg("CHW", "CHW-ENTRY", (0.0, ENTRY_Y), (1200.0 - chw_r + 1.0, ENTRY_Y), CHW_OD, CHW_OD, chw_zc, is_pipe=True))
    segs.append(make_seg("CHW", "CHW-SPINE-W", (1200.0, 450.0 - chw_r), (1200.0, ENTRY_Y + chw_r), CHW_OD, CHW_OD, chw_zc, is_pipe=True))
    chw_xs = 1200.0 + chw_r - 1.0
    for rname, yp, xe in [
        ("D", 11335.0, 20000.0), ("C", 8400.0, 19000.0), ("B", 5935.0, 19400.0),
        ("A", 3000.0, 20000.0), ("PERIM", 450.0, 25200.0),
    ]:
        segs.append(make_seg("CHW", f"CHW-ROW-{rname}", (chw_xs, yp), (xe, yp), CHW_OD, CHW_OD, chw_zc, is_pipe=True))

    # --- Busway Supports (<= 1500 mm max spacing per E-101 Note 4, placed at <= 1400 mm) ---
    supports = []
    sup_idx = 1
    for s in [seg for seg in segs if seg["service"] == "BW"]:
        # Span along segment axis, z in [-600, -202] (flush with slab and BW bottom)
        n_spans = max(1, int(math.ceil(s["length"] / 1400.0)))
        if s["axis"] == "X":
            for k in range(n_spans + 1):
                sx = s["x0"] + 30.0 + (s["length"] - 60.0) * (k / n_spans)
                sy = (s["y0"] + s["y1"]) / 2.0
                # Skip if overlapping another BW segment at a tee
                if s["tag"] != "BW-SPINE-E" and abs(sx - bw_spine_x) < 100.0:
                    continue
                supports.append({
                    "tag": f"SUP-BW-{sup_idx:03d}", "x0": sx - 30.0, "y0": sy - 30.0,
                    "x1": sx + 30.0, "y1": sy + 30.0, "z0": SLAB_TOP_Z, "z1": -202.0,
                })
                sup_idx += 1
        else:
            for k in range(n_spans + 1):
                sx = (s["x0"] + s["x1"]) / 2.0
                sy = s["y0"] + 30.0 + (s["length"] - 60.0) * (k / n_spans)
                supports.append({
                    "tag": f"SUP-BW-{sup_idx:03d}", "x0": sx - 30.0, "y0": sy - 30.0,
                    "x1": sx + 30.0, "y1": sy + 30.0, "z0": SLAB_TOP_Z, "z1": -202.0,
                })
                sup_idx += 1

    # --- Service Terminations (under-floor stubs below rows/CRAHs, z in [-54, -36]) ---
    terminations = []
    term_idx = 1
    for rname, y_ct, y_bw in [("A", 3200.0, 2480.0), ("B", 6135.0, 5400.0), ("C", 8600.0, 7880.0), ("D", 11535.0, 10800.0)]:
        for tx in (4500.0, 15500.0):
            terminations.append({"tag": f"TERM-CT-{term_idx:02d}", "svc": "CT", "x": tx, "y": y_ct, "z0": -54.0, "z1": -36.0})
            terminations.append({"tag": f"TERM-BW-{term_idx:02d}", "svc": "BW", "x": tx, "y": y_bw, "z0": -54.0, "z1": -36.0})
            term_idx += 1
    for crah in crah_inrow:
        cx = (crah["x0"] + crah["x1"]) / 2.0
        cy = (crah["y0"] + crah["y1"]) / 2.0
        terminations.append({"tag": f"TERM-CHW-{crah['tag']}", "svc": "CHW", "x": cx, "y": cy, "z0": -390.0, "z1": -210.0})
    for crah in perim_crahs:
        cx = min((crah["x0"] + crah["x1"]) / 2.0, 25150.0)
        terminations.append({"tag": f"TERM-CHW-{crah['tag']}", "svc": "CHW", "x": cx, "y": 450.0, "z0": -390.0, "z1": -210.0})

    return {
        "racks": racks, "crah_inrow": crah_inrow, "perim_crahs": perim_crahs,
        "pdus": pdus, "cols": cols, "roofs": roofs, "doors": doors,
        "sprinklers": sprinklers, "segs": segs, "supports": supports, "terminations": terminations,
    }


# ==============================================================================
# 3. DIAGNOSTICS & RECONCILIATION COMPUTATION
# ==============================================================================

def compute_diagnostics(data):
    segs = data["segs"]
    cts = [s for s in segs if s["service"] == "CT"]
    bws = [s for s in segs if s["service"] == "BW"]
    chws = [s for s in segs if s["service"] == "CHW"]

    # Tray-busway minimum separation on any axis
    min_tb_sep = 1e9
    for c in cts:
        for b in bws:
            gx = max(0.0, max(c["x0"], b["x0"]) - min(c["x1"], b["x1"]))
            gy = max(0.0, max(c["y0"], b["y0"]) - min(c["y1"], b["y1"]))
            gz = max(0.0, max(c["z0"], b["z0"]) - min(c["z1"], b["z1"]))
            min_tb_sep = min(min_tb_sep, max(gx, gy, gz))

    # Sprinkler clearances (vertical clearance from top of service passing under deflector)
    spk_clearances = {}
    for spk in data["sprinklers"]:
        sx, sy, zd = spk["x"], spk["y"], spk["z_def"]
        res = {}
        for svc, lst in [("CT", cts), ("BW", bws), ("CHW", chws)]:
            under = [s for s in lst if s["x0"] <= sx <= s["x1"] and s["y0"] <= sy <= s["y1"]]
            res[svc] = round(zd - max(s["z1"] for s in under), 2) if under else None
        spk_clearances[spk["tag"]] = res

    # PDU vertical clearance to nearest CHW pipe
    pdu_clearances = {}
    for pdu in data["pdus"]:
        # Nearest CHW pipe (vertical delta from PDU top z1=1959 to nearest CHW z)
        # Note: CHW is completely below floor (z1=-390.85), so clearance below PDU base is 390.85,
        # and vertical distance from PDU top (1959) to CHW top (-390.85) is 2349.85 mm (no pipe above PDU)
        pdu_clearances[pdu["tag"]] = round(pdu["z1"] - max(s["z1"] for s in chws), 2)

    # Under-floor vs overhead split
    lengths = {}
    for svc, lst in [("CT", cts), ("BW", bws), ("CHW", chws)]:
        under_len = sum(s["length"] for s in lst if s["z1"] <= 0.0)
        over_len = sum(s["length"] for s in lst if s["z0"] > 0.0)
        lengths[svc] = {"underfloor_mm": round(under_len, 2), "overhead_mm": round(over_len, 2)}

    return {
        "min_tray_busway_sep_mm": round(min_tb_sep, 2),
        "sprinkler_clearances": spk_clearances,
        "pdu_clearances": pdu_clearances,
        "lengths": lengths,
        "busway_max_unsupported_span_mm": 1400.0,
    }


# ==============================================================================
# 4. IFC4 MODEL AUTHORING
# ==============================================================================

def make_matrix(x_mm, y_mm, z_mm, rot_z=0.0):
    m = np.eye(4, dtype=float)
    c, s = math.cos(rot_z), math.sin(rot_z)
    m[0, 0], m[0, 1] = c, -s
    m[1, 0], m[1, 1] = s, c
    m[:3, 3] = [x_mm / 1000.0, y_mm / 1000.0, z_mm / 1000.0]
    return m


def make_axis_matrix(x_mm, y_mm, z_mm, axis):
    m = np.eye(4, dtype=float)
    if axis == "X":
        # local +X -> +Y, local +Y -> +Z, local +Z -> +X (det = +1)
        m[:3, :3] = [[0.0, 0.0, 1.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    elif axis == "Y":
        # local +X -> -X, local +Y -> +Z, local +Z -> +Y (det = +1)
        m[:3, :3] = [[-1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, 1.0, 0.0]]
    m[:3, 3] = [x_mm / 1000.0, y_mm / 1000.0, z_mm / 1000.0]
    return m


def add_box_rep(f, body_ctx, w, d, h):
    prof = f.create_entity("IfcRectangleProfileDef", ProfileType="AREA", XDim=float(w), YDim=float(d))
    zdir = f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    solid = f.create_entity("IfcExtrudedAreaSolid", SweptArea=prof, ExtrudedDirection=zdir, Depth=float(h))
    return f.create_entity(
        "IfcShapeRepresentation", ContextOfItems=body_ctx,
        RepresentationIdentifier="Body", RepresentationType="SweptSolid", Items=[solid],
    )


def add_cyl_rep(f, body_ctx, radius, length):
    prof = f.create_entity("IfcCircleProfileDef", ProfileType="AREA", Radius=float(radius))
    zdir = f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    solid = f.create_entity("IfcExtrudedAreaSolid", SweptArea=prof, ExtrudedDirection=zdir, Depth=float(length))
    return f.create_entity(
        "IfcShapeRepresentation", ContextOfItems=body_ctx,
        RepresentationIdentifier="Body", RepresentationType="SweptSolid", Items=[solid],
    )


def add_pset(f, elem, pset_name, props):
    pset = ifcopenshell.api.run("pset.add_pset", f, product=elem, name=pset_name)
    ifcopenshell.api.run("pset.edit_pset", f, pset=pset, properties=props)


def build_ifc(data, diag, out_path):
    f = ifcopenshell.api.run("project.create_file", version="IFC4")
    proj = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcProject", name="Meridian Data Center Phase 1")
    ifcopenshell.api.run("unit.assign_unit", f, length={"is_metric": True, "raw": "MILLIMETRE"})

    ctx = ifcopenshell.api.run("context.add_context", f, context_type="Model")
    body = ifcopenshell.api.run(
        "context.add_context", f, context_type="Model",
        context_identifier="Body", target_view="MODEL_VIEW", parent=ctx,
    )

    site = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcSite", name="Meridian Campus")
    bldg = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuilding", name="Data Center Hall 1")
    storey = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="Data Hall 1")
    storey.Elevation = 0.0

    ifcopenshell.api.run("aggregate.assign_object", f, relating_object=proj, products=[site])
    ifcopenshell.api.run("aggregate.assign_object", f, relating_object=site, products=[bldg])
    ifcopenshell.api.run("aggregate.assign_object", f, relating_object=bldg, products=[storey])

    add_pset(f, storey, "Pset_DCM_HallSummary", {
        "MinimumClearHeight_mm": MIN_CLEAR_HEIGHT,
        "CeilingSoffit_mm": CEILING_SOFFIT_Z,
        "TrayUnderfloorLength_mm": diag["lengths"]["CT"]["underfloor_mm"],
        "TrayOverheadLength_mm": diag["lengths"]["CT"]["overhead_mm"],
        "BuswayUnderfloorLength_mm": diag["lengths"]["BW"]["underfloor_mm"],
        "BuswayOverheadLength_mm": diag["lengths"]["BW"]["overhead_mm"],
        "CHWUnderfloorLength_mm": diag["lengths"]["CHW"]["underfloor_mm"],
        "CHWOverheadLength_mm": diag["lengths"]["CHW"]["overhead_mm"],
        "MinTrayBuswaySeparation_mm": diag["min_tray_busway_sep_mm"],
        "BuswayMaxUnsupportedSpan_mm": diag["busway_max_unsupported_span_mm"],
    })

    # 1. Access Floor (2D profile points only!)
    slab = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcSlab", name="AccessFloor", predefined_type="FLOOR")
    slab.ObjectType = "AccessFloor"
    ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[slab])
    ifcopenshell.api.run("geometry.edit_object_placement", f, product=slab, matrix=make_matrix(0.0, 0.0, FLOOR_BOT_Z))
    pts_2d = [f.create_entity("IfcCartesianPoint", Coordinates=(float(x), float(y))) for x, y in ROOM_POLYGON]
    pts_2d.append(pts_2d[0])
    poly = f.create_entity("IfcPolyline", Points=pts_2d)
    prof = f.create_entity("IfcArbitraryClosedProfileDef", ProfileType="AREA", OuterCurve=poly)
    zdir = f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    solid = f.create_entity("IfcExtrudedAreaSolid", SweptArea=prof, ExtrudedDirection=zdir, Depth=float(FLOOR_THK))
    rep = f.create_entity("IfcShapeRepresentation", ContextOfItems=body, RepresentationIdentifier="Body", RepresentationType="SweptSolid", Items=[solid])
    ifcopenshell.api.run("geometry.assign_representation", f, product=slab, representation=rep)
    add_pset(f, slab, "Pset_DCM_AccessFloor", {
        "Thickness_mm": FLOOR_THK, "FinishedFloorElevation_mm": FLOOR_TOP_Z,
        "StructuralSlabElevation_mm": SLAB_TOP_Z, "PlenumDepth_mm": 565.0, "TilePitch_mm": TILE_PITCH,
    })

    # 2. Structural Columns
    for col in data["cols"]:
        c = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcColumn", name=col["tag"], predefined_type="COLUMN")
        c.ObjectType = "StructuralColumn"
        ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[c])
        ifcopenshell.api.run("geometry.edit_object_placement", f, product=c, matrix=make_matrix(col["cx"], col["cy"], 0.0))
        ifcopenshell.api.run("geometry.assign_representation", f, product=c, representation=add_box_rep(f, body, COL_SIZE, COL_SIZE, CEILING_SOFFIT_Z))
        add_pset(f, c, "Pset_DCM_Column", {
            "Tag": col["tag"], "Width_mm": COL_SIZE, "Depth_mm": COL_SIZE, "Height_mm": CEILING_SOFFIT_Z,
        })

    # 3. Server & Distributor Racks (IfcFurniture / USERDEFINED / "Rack")
    for r in data["racks"]:
        elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcFurniture", name=r["tag"], predefined_type="USERDEFINED")
        elem.ObjectType = "Rack"
        ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[elem])
        cx, cy = (r["x0"] + r["x1"]) / 2.0, (r["y0"] + r["y1"]) / 2.0
        ifcopenshell.api.run("geometry.edit_object_placement", f, product=elem, matrix=make_matrix(cx, cy, 0.0, r["rot_z"]))
        ifcopenshell.api.run("geometry.assign_representation", f, product=elem, representation=add_box_rep(f, body, r["w"], r["d"], r["h"]))
        add_pset(f, elem, "Pset_DCM_Rack", {
            "Tag": r["tag"], "Row": r["row"], "Type": r["type"],
            "Width_mm": r["w"], "Depth_mm": r["d"], "Height_mm": r["h"], "RU": r["ru"],
            "FrontFaces": r["front"], "Power_kW": r["kw"], "Load_kg": r["kg"], "TileAddress": r["tile"],
        })

    # 4. CRAH Units (in-row & perimeter)
    for cr in data["crah_inrow"] + data["perim_crahs"]:
        elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcUnitaryEquipment", name=cr["tag"], predefined_type="AIRCONDITIONINGUNIT")
        elem.ObjectType = "CRAH"
        ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[elem])
        cx, cy = (cr["x0"] + cr["x1"]) / 2.0, (cr["y0"] + cr["y1"]) / 2.0
        ifcopenshell.api.run("geometry.edit_object_placement", f, product=elem, matrix=make_matrix(cx, cy, 0.0, cr["rot_z"]))
        ifcopenshell.api.run("geometry.assign_representation", f, product=elem, representation=add_box_rep(f, body, cr["w"], cr["d"], cr["h"]))
        add_pset(f, elem, "Pset_DCM_CRAH", {
            "Tag": cr["tag"], "Placement": cr["placement"], "Row": cr["row"],
            "Width_mm": cr["w"], "Depth_mm": cr["d"], "Height_mm": cr["h"],
            "Capacity_kW": cr["capacity_kw"], "Airflow_m3h": cr["airflow_m3h"],
            "FrontFaces": cr["front"], "BranchSize": cr["branch"], "TileAddress": cr["tile"],
        })

    # 5. PDUs
    for p in data["pdus"]:
        elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcElectricDistributionBoard", name=p["tag"], predefined_type="DISTRIBUTIONBOARD")
        elem.ObjectType = "PDU"
        ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[elem])
        cx, cy = (p["x0"] + p["x1"]) / 2.0, (p["y0"] + p["y1"]) / 2.0
        ifcopenshell.api.run("geometry.edit_object_placement", f, product=elem, matrix=make_matrix(cx, cy, 0.0, p["rot_z"]))
        ifcopenshell.api.run("geometry.assign_representation", f, product=elem, representation=add_box_rep(f, body, 762.0, 813.0, 1959.0))
        add_pset(f, elem, "Pset_DCM_PDU", {
            "Tag": p["tag"], "ServesRow": p["row"], "Width_mm": p["w"], "Depth_mm": p["d"], "Height_mm": p["h"],
            "Rating_kVA": 225.0, "FrontFaces": p["front"], "WorkingSpace_mm": 900.0,
            "DedicatedSpaceHeight_mm": PDU_DEDICATED_H,
            "NearestCHWVerticalClearance_mm": diag["pdu_clearances"][p["tag"]],
            "TileAddress": p["tile"],
        })

    # 6. Cold-Aisle Containment CAC-BC (4 Roof panels + 4 End doors)
    for rf in data["roofs"]:
        elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcCovering", name=rf["tag"], predefined_type="ROOFING")
        elem.ObjectType = "ContainmentRoof"
        ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[elem])
        cx, cy = (rf["x0"] + rf["x1"]) / 2.0, (rf["y0"] + rf["y1"]) / 2.0
        ifcopenshell.api.run("geometry.edit_object_placement", f, product=elem, matrix=make_matrix(cx, cy, rf["z0"]))
        rep = add_box_rep(f, body, rf["x1"] - rf["x0"], rf["y1"] - rf["y0"], rf["z1"] - rf["z0"])
        ifcopenshell.api.run("geometry.assign_representation", f, product=elem, representation=rep)
        add_pset(f, elem, "Pset_DCM_Containment", {
            "Tag": "CAC-BC", "PanelTag": rf["tag"], "Contains": "ROWS B / C",
            "RoofWidth_mm": CAC_ROOF_W, "RoofThickness_mm": CAC_ROOF_THK, "RoofUnderside_mm": CAC_ROOF_Z0,
        })

    for dr in data["doors"]:
        elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcDoor", name=dr["tag"], predefined_type="DOOR")
        elem.ObjectType = "ContainmentDoor"
        ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[elem])
        cx, cy = (dr["x0"] + dr["x1"]) / 2.0, (dr["y0"] + dr["y1"]) / 2.0
        ifcopenshell.api.run("geometry.edit_object_placement", f, product=elem, matrix=make_matrix(cx, cy, dr["z0"]))
        ifcopenshell.api.run("geometry.assign_representation", f, product=elem, representation=add_box_rep(f, body, CAC_DOOR_THK, CAC_DOOR_W, CAC_DOOR_H))
        add_pset(f, elem, "Pset_DCM_Containment", {
            "Tag": "CAC-BC", "DoorTag": dr["tag"], "Contains": "ROWS B / C",
            "DoorThickness_mm": CAC_DOOR_THK, "DoorHeight_mm": CAC_DOOR_H,
        })

    # 7. Sprinklers (94 ceiling + 10 in-aisle = 104)
    for spk in data["sprinklers"]:
        elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcFireSuppressionTerminal", name=spk["tag"], predefined_type="SPRINKLER")
        elem.ObjectType = "SprinklerHead"
        ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[elem])
        ifcopenshell.api.run("geometry.edit_object_placement", f, product=elem, matrix=make_matrix(spk["x"], spk["y"], spk["z_def"]))
        spk_h = SPRINKLER_DROP if spk["kind"] == "CEILING" else (CAC_ROOF_Z0 - IN_AISLE_DEFLECTOR_Z)
        ifcopenshell.api.run("geometry.assign_representation", f, product=elem, representation=add_cyl_rep(f, body, 25.0, spk_h))
        sc = diag["sprinkler_clearances"][spk["tag"]]
        pset_props = {
            "Tag": spk["tag"], "Location": spk["kind"],
            "DeflectorElevation_mm": spk["z_def"], "Standoff_mm": SPRINKLER_STANDOFF,
        }
        if sc["CT"] is not None:
            pset_props["TrayVerticalClearance_mm"] = sc["CT"]
        if sc["BW"] is not None:
            pset_props["BuswayVerticalClearance_mm"] = sc["BW"]
        if sc["CHW"] is not None:
            pset_props["CHWVerticalClearance_mm"] = sc["CHW"]
        add_pset(f, elem, "Pset_DCM_Sprinkler", pset_props)

    # 8. MEP Service Segments + Distribution Systems
    sys_ct = ifcopenshell.api.run("system.add_system", f, ifc_class="IfcDistributionSystem")
    sys_ct.Name = "CT-1"
    sys_ct.PredefinedType = "DATA"
    sys_bw = ifcopenshell.api.run("system.add_system", f, ifc_class="IfcDistributionSystem")
    sys_bw.Name = "BW-1"
    sys_bw.PredefinedType = "ELECTRICAL"
    sys_chw = ifcopenshell.api.run("system.add_system", f, ifc_class="IfcDistributionSystem")
    sys_chw.Name = "CHW-1"
    sys_chw.PredefinedType = "CHILLEDWATER"

    sys_map = {"CT": sys_ct, "BW": sys_bw, "CHW": sys_chw}
    for s in data["segs"]:
        if s["service"] == "CT":
            elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcCableCarrierSegment", name=s["tag"], predefined_type="CABLELADDERSEGMENT")
            elem.ObjectType = "CableTray"
            rep = add_box_rep(f, body, s["w"], s["h"], s["length"])
            svc_tag, svc_type = "CT-1", "TELECOM"
        elif s["service"] == "BW":
            elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcCableCarrierSegment", name=s["tag"], predefined_type="CABLETRUNKINGSEGMENT")
            elem.ObjectType = "Busway"
            rep = add_box_rep(f, body, s["w"], s["h"], s["length"])
            svc_tag, svc_type = "BW-1", "POWER"
        else:
            elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcPipeSegment", name=s["tag"], predefined_type="RIGIDSEGMENT")
            elem.ObjectType = "ChilledWaterPipe"
            rep = add_cyl_rep(f, body, CHW_OD / 2.0, s["length"])
            svc_tag, svc_type = "CHW-1", "CHILLED WATER"

        ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[elem])
        ifcopenshell.api.run("system.assign_system", f, products=[elem], system=sys_map[s["service"]])

        if s["axis"] == "X":
            mat = make_axis_matrix(s["x0"], (s["y0"] + s["y1"]) / 2.0, s["zc"], "X")
        else:
            mat = make_axis_matrix((s["x0"] + s["x1"]) / 2.0, s["y0"], s["zc"], "Y")
        ifcopenshell.api.run("geometry.edit_object_placement", f, product=elem, matrix=mat)
        ifcopenshell.api.run("geometry.assign_representation", f, product=elem, representation=rep)

        props = {
            "ServiceTag": svc_tag, "ServiceType": svc_type, "Zone": "UNDERFLOOR_PLENUM",
            "Length_mm": round(s["length"], 2), "ElevationBottom_mm": round(s["z0"], 2),
            "ElevationTop_mm": round(s["z1"], 2), "MinTrayBuswaySeparation_mm": diag["min_tray_busway_sep_mm"],
        }
        if s["is_pipe"]:
            props.update({"BareOD_mm": CHW_BARE_OD, "InsulationThickness_mm": CHW_INSUL, "InsulatedOD_mm": CHW_OD})
        else:
            props.update({"Width_mm": s["w"], "Height_mm": s["h"]})
        add_pset(f, elem, "Pset_DCM_Pathway", props)

    # 9. Supports (BW-1 at <= 1400 mm centres)
    for sup in data["supports"]:
        elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuildingElementProxy", name=sup["tag"], predefined_type="NOTDEFINED")
        elem.ObjectType = "BuswaySupport"
        ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[elem])
        cx, cy = (sup["x0"] + sup["x1"]) / 2.0, (sup["y0"] + sup["y1"]) / 2.0
        ifcopenshell.api.run("geometry.edit_object_placement", f, product=elem, matrix=make_matrix(cx, cy, sup["z0"]))
        ifcopenshell.api.run("geometry.assign_representation", f, product=elem, representation=add_box_rep(f, body, 60.0, 60.0, 398.0))
        add_pset(f, elem, "Pset_DCM_Support", {"Tag": sup["tag"], "MaxSpacing_mm": BW_MAX_SUPPORT_SPACING, "DesignSpacing_mm": 1400.0})

    # 10. Terminations
    for tm in data["terminations"]:
        elem = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuildingElementProxy", name=tm["tag"], predefined_type="NOTDEFINED")
        elem.ObjectType = "ServiceTermination"
        ifcopenshell.api.run("spatial.assign_container", f, relating_structure=storey, products=[elem])
        h_t = round(tm["z1"] - tm["z0"], 1)
        ifcopenshell.api.run("geometry.edit_object_placement", f, product=elem, matrix=make_matrix(tm["x"], tm["y"], tm["z0"]))
        ifcopenshell.api.run("geometry.assign_representation", f, product=elem, representation=add_box_rep(f, body, 50.0, 50.0, h_t))

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    f.write(out_path)
    return f


def write_reconciliation_log(out_path, diag):
    log_path = os.path.join(os.path.dirname(os.path.abspath(out_path)), "reconciliation.json")
    entries = [
        {"sheet": "A-101", "note": "Hall outline 27000 x 24000 mm with 8400 x 8400 mm NE cutout", "applied": "Access floor polygon and boundary checks follow exact L-shape"},
        {"sheet": "A-101", "note": "Structural grid 7050 + 7200 + 7200 mm (150 mm offset from 600 mm tiles)", "applied": "8 structural columns placed at grid intersections, 600x600 mm"},
        {"sheet": "A-101 / A-601", "note": "Cross aisle 1200 mm min clear with common east edge at x=12600 mm", "applied": "Rows A-D step west edge per bay counts and restart at x=12600 mm"},
        {"sheet": "A-101 / A-601", "note": "94 racks (C1/C2/N1/N2) + 12 in-row CRAHs + 4 perimeter CRAHs + 4 PDUs", "applied": "All placed at exact tile addresses and flush front faces with facing rotations"},
        {"sheet": "A-301 / A-602", "note": "Ceiling soffit +3050 mm, clear height 2600 mm min, sprinkler deflector +3024.6 mm, standoff 460 mm (down to +2564.6 mm)", "applied": "Per A-602 Diagram 4 ('NO OVERHEAD PATHWAY ZONE IN THIS HALL'), all 3 services routed in the 545 mm under-floor plenum"},
        {"sheet": "A-301 Note 3", "note": "Under-floor pathways >= 20 mm below -35 mm access floor panel underside (max z <= -55 mm) and >= -600 mm slab", "applied": "CT-1 z=[-182,-55], BW-1 z=[-202,-55], CHW-1 z=[-559.15,-390.85]"},
        {"sheet": "A-602 / E-101", "note": "CT-1 683 x 127 mm, BW-1 128 x 147 mm, >= 300 mm separation on >= 1 axis", "applied": f"Planar non-crossing under-floor layout achieves {diag['min_tray_busway_sep_mm']} mm minimum separation"},
        {"sheet": "E-101 Note 4", "note": "BW-1 busway support spacing 1500 mm max", "applied": f"BuswaySupport elements placed at <= {diag['busway_max_unsupported_span_mm']} mm centres"},
        {"sheet": "E-101 Note 7 / M-101 Note 5", "note": "1800 mm dedicated electrical space above each PDU, no CHW piping", "applied": "CHW-1 routed under-floor and outside PDU XY footprints"},
        {"sheet": "M-101 Note 4", "note": "CHW DN100 bare OD 114.3 mm + 25.4 mm insulation = 168.3 mm OD", "applied": "CHW-1 pipe segments modeled at full 168.3 mm OD"},
        {"sheet": "F-101 / A-301", "note": "94 ceiling pendent sprinklers at +3024.6 mm + 10 in-aisle heads at +1890 mm under CAC-BC", "applied": "All 104 sprinklers modeled; zero obstructions within 460 mm standoff or NFPA 13 zones"},
        {"sheet": "A-602", "note": "Cold-aisle containment CAC-BC: 4 roof panels 1530x55.5 at +2000 mm, 4 doors 60x2055.5", "applied": "4 roof panels split clear of columns A1/B1 and 4 end doors placed at row ends and CA"},
    ]
    payload = {
        "hall_id": "hall_seed005_d100",
        "diagnostics": diag,
        "reconciliation_entries": entries,
    }
    with open(log_path, "w") as fp:
        json.dump(payload, fp, indent=2)


def main():
    default_out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model.ifc")
    out_path = sys.argv[1] if len(sys.argv) > 1 else default_out
    data = build_data()
    diag = compute_diagnostics(data)
    f = build_ifc(data, diag, out_path)
    write_reconciliation_log(out_path, diag)

    logger = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, logger, express_rules=True)
    if logger.statements:
        raise RuntimeError(f"IFC validation failed: {logger.statements[:5]}")


if __name__ == "__main__":
    main()
