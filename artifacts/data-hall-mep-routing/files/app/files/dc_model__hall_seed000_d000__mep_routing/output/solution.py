"""Coordinated IFC4 BIM model generator for Data Hall 1 (MDC-2026-014).

Builds the architectural/structural coordination background and routes the
three MEP services (CT-1 telecom cable tray, BW-1 power busway, CHW-1 chilled
water pipe) clash-free and code-compliant.

Usage:
    python3 output/solution.py [out_path]
"""

import json
import math
import sys
from pathlib import Path

import numpy as np
import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.geometry
import ifcopenshell.api.project
import ifcopenshell.api.pset
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.unit

# ---------------------------------------------------------------------------
# Baked-in drawing parameters (reconciled from A-101, A-301, A-601, A-602,
# E-101, F-101, M-101)
# ---------------------------------------------------------------------------

HALL_X_MM = 27000.0
HALL_Y_MM = 21000.0
TILE_MM = 600.0

ACCESS_FLOOR_THK_MM = 35.0
STRUCTURAL_SLAB_Z_MM = -900.0
MIN_CLEAR_HEIGHT_MM = 2600.0
SOFFIT_Z_MM = 3600.0
CEILING_DEFLECTOR_Z_MM = 3574.6
SPRINKLER_STANDOFF_MM = 460.0

COLUMN_W_MM = 600.0
COLUMN_D_MM = 600.0
COLUMN_H_MM = 3600.0
COLUMNS = [
    ("COL-A1", 8400.0, 8400.0),
    ("COL-B1", 16800.0, 8400.0),
    ("COL-C1", 25200.0, 8400.0),
    ("COL-A2", 8400.0, 16800.0),
    ("COL-B2", 16800.0, 16800.0),
    ("COL-C2", 25200.0, 16800.0),
]

CABINET_TYPES = {
    "C1": {"width": 600.0, "depth": 1200.0, "height": 2000.0, "ru": 42, "kw": 8.0, "load_kg": 1363.0},
    "N1": {"width": 800.0, "depth": 1200.0, "height": 2000.0, "ru": 42, "kw": 8.0, "load_kg": 1363.0},
}

ROW_START_X_MM = 3 * 600.0      # Col D (tile 4 -> x=1800)
CA_EAST_X_MM = 11400.0          # Common east edge of cross aisle

ROW_SPECS = [
    {
        "row": "A", "y0": 4 * 600.0, "facing": "SOUTH",
        "west": [(4, "C1"), (1, "CU"), (3, "C1"), (1, "N1"), (3, "C1"), (1, "CU")],
        "east": [(6, "C1"), (1, "SP"), (1, "CU"), (5, "C1")],
    },
    {
        "row": "B", "y0": 9 * 600.0, "facing": "NORTH",
        "west": [(4, "C1"), (1, "CU"), (5, "C1"), (2, "N1"), (1, "CU")],
        "east": [(7, "C1"), (1, "SP"), (1, "CU"), (5, "C1")],
    },
    {
        "row": "C", "y0": 13 * 600.0, "facing": "SOUTH",
        "west": [(3, "C1"), (1, "CU"), (6, "C1"), (2, "OMIT600"), (1, "CU")],
        "east": [(1, "N1"), (4, "C1"), (1, "CU"), (1, "SP"), (1, "C1"), (2, "OMIT600"), (3, "C1")],
    },
    {
        "row": "D", "y0": 18 * 600.0, "facing": "NORTH",
        "west": [(4, "C1"), (1, "CU"), (3, "C1"), (2, "N1"), (2, "C1"), (1, "CU")],
        "east": [(7, "C1"), (1, "SP"), (1, "CU"), (5, "C1")],
    },
    {
        "row": "E", "y0": 22 * 600.0, "facing": "SOUTH",
        "west": [(4, "C1"), (1, "CU"), (5, "C1"), (1, "N1"), (1, "C1"), (1, "CU")],
        "east": [(6, "C1"), (1, "SP"), (1, "CU"), (5, "C1")],
    },
    {
        "row": "F", "y0": 27 * 600.0, "facing": "NORTH",
        "west": [(4, "C1"), (1, "CU"), (5, "C1"), (2, "OMIT600"), (1, "CU")],
        "east": [(2, "N1"), (5, "C1"), (1, "SP"), (1, "OMIT600"), (1, "CU"), (4, "C1")],
    },
]

PERIM_CRAHS = [
    ("CRAH-01", "B01", 1 * 600.0, 0.0, "NORTH"),
    ("CRAH-02", "P01", 15 * 600.0, 0.0, "NORTH"),
    ("CRAH-03", "AC01", 28 * 600.0, 0.0, "NORTH"),
    ("CRAH-04", "AQ01", 42 * 600.0, 0.0, "NORTH"),
]

PDUS = [
    ("PDU-01", "A", "AJ05", 35 * 600.0, 2400.0, "SOUTH"),
    ("PDU-02", "B", "AK10", 36 * 600.0, 6600.0 - 813.0, "NORTH"),
    ("PDU-03", "C", "AJ14", 35 * 600.0, 7800.0, "SOUTH"),
    ("PDU-04", "D", "AK19", 36 * 600.0, 12000.0 - 813.0, "NORTH"),
    ("PDU-05", "E", "AJ23", 35 * 600.0, 13200.0, "SOUTH"),
    ("PDU-06", "F", "AK28", 36 * 600.0, 17400.0 - 813.0, "NORTH"),
]

CAC_ROOF_W_MM = 1400.0
CAC_ROOF_THK_MM = 55.5
CAC_ROOF_Z0_MM = 2000.0
CAC_DOOR_THK_MM = 60.0
CAC_DOOR_W_MM = 1200.0
CAC_DOOR_H_MM = 2055.5
CAC_AISLES = [
    {
        "tag": "CAC-BC", "rows": "ROWS B / C", "y_center": 7200.0,
        "panels": [("CAC-BC-ROOF-W", 1800.0, 10200.0), ("CAC-BC-ROOF-E", 11400.0, 19800.0)],
        "doors": [("CAC-BC-DOOR-1", 1740.0, 1800.0), ("CAC-BC-DOOR-2", 10200.0, 10260.0),
                  ("CAC-BC-DOOR-3", 11340.0, 11400.0), ("CAC-BC-DOOR-4", 19800.0, 19860.0)],
    },
    {
        "tag": "CAC-DE", "rows": "ROWS D / E", "y_center": 12600.0,
        "panels": [("CAC-DE-ROOF-W", 1800.0, 10200.0), ("CAC-DE-ROOF-E", 11400.0, 19800.0)],
        "doors": [("CAC-DE-DOOR-1", 1740.0, 1800.0), ("CAC-DE-DOOR-2", 10200.0, 10260.0),
                  ("CAC-DE-DOOR-3", 11340.0, 11400.0), ("CAC-DE-DOOR-4", 19800.0, 19860.0)],
    },
]

SPRINKLER_R_MM = 40.0
CEILING_HEAD_RELOC = {
    (16500.0, 16500.0): (16425.0, 16500.0),
    (25500.0, 16500.0): (25500.0, 16425.0),
}
IN_AISLE_Z0_MM = 1890.0
IN_AISLE_XS = [
    2300.0, 2300.0 + 7400.0 / 3.0, 2300.0 + 14800.0 / 3.0, 9700.0,
    11900.0, 11900.0 + 7400.0 / 3.0, 11900.0 + 14800.0 / 3.0, 19300.0,
]

# MEP pathway sections (A-602, E-101, M-101)
CT_W_MM = 683.0
CT_H_MM = 127.0
BW_W_MM = 128.0
BW_H_MM = 147.0
CHW_BARE_OD_MM = 114.3
CHW_INSUL_THK_MM = 25.4
CHW_OD_MM = 168.3

# Coordinated elevations (centerlines in mm relative to FF = 0)
CT_Z_MM = -136.5          # Under-floor: [-200.0, -73.0], 38 mm clear under -35 panel
CHW_Z_MM = 2694.15        # Overhead Tier 1: [2610.0, 2778.3], >= 2600 clear height
BW_Z_MM = 2900.0          # Overhead Tier 2: [2826.5, 2973.5], 601.1 mm clear below 3574.6

ENTRY_X_MM = 0.0
ENTRY_Y_MM = 9900.0
TRUNK_X_MM = 1000.0
HOT_AISLE_YS = [4500.0, 9900.0, 15300.0]
HEADER_END_X_MM = 17600.0
PERIM_Y_MM = 450.0
PERIM_END_X_MM = 25800.0


# ---------------------------------------------------------------------------
# Geometry & IFC helpers
# ---------------------------------------------------------------------------

def col_letter(idx_1based: int) -> str:
    s = ""
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def tile_address(x_mm: float, y_mm: float) -> str:
    col = int(round(x_mm // TILE_MM)) + 1
    row = int(round(y_mm // TILE_MM)) + 1
    return f"{col_letter(col)}{row:02d}"


def facing_angle_rad(facing: str) -> float:
    # A-602 Detail 5: local -Y is the front rail at 0 rad (SOUTH = 0, NORTH = pi)
    return {
        "SOUTH": 0.0,
        "NORTH": math.pi,
        "EAST": math.pi / 2.0,
        "WEST": -math.pi / 2.0,
    }[facing]


def make_rect_solid(model, x_dim_mm: float, y_dim_mm: float, z_depth_mm: float):
    prof = model.create_entity(
        "IfcRectangleProfileDef",
        ProfileType="AREA",
        Position=model.create_entity(
            "IfcAxis2Placement2D",
            Location=model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0)),
        ),
        XDim=float(x_dim_mm),
        YDim=float(y_dim_mm),
    )
    return model.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=prof,
        Position=model.create_entity(
            "IfcAxis2Placement3D",
            Location=model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0)),
        ),
        ExtrudedDirection=model.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0)),
        Depth=float(z_depth_mm),
    )


def make_circle_solid(model, radius_mm: float, z_depth_mm: float):
    prof = model.create_entity(
        "IfcCircleProfileDef",
        ProfileType="AREA",
        Position=model.create_entity(
            "IfcAxis2Placement2D",
            Location=model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0)),
        ),
        Radius=float(radius_mm),
    )
    return model.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=prof,
        Position=model.create_entity(
            "IfcAxis2Placement3D",
            Location=model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0)),
        ),
        ExtrudedDirection=model.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0)),
        Depth=float(z_depth_mm),
    )


def assign_body_rep(model, body_ctx, product, solid):
    rep = model.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=body_ctx,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[solid],
    )
    ifcopenshell.api.geometry.assign_representation(model, product=product, representation=rep)


def set_placement(model, product, x_mm: float, y_mm: float, z_mm: float, rot_z: float = 0.0):
    M = np.eye(4, dtype=float)
    if rot_z != 0.0:
        c, s = math.cos(rot_z), math.sin(rot_z)
        M[0, 0], M[0, 1] = c, -s
        M[1, 0], M[1, 1] = s, c
    M[0, 3] = x_mm / 1000.0
    M[1, 3] = y_mm / 1000.0
    M[2, 3] = z_mm / 1000.0
    ifcopenshell.api.geometry.edit_object_placement(model, product=product, matrix=M)


def set_segment_placement(model, product, p0, p1):
    x0, y0, z0 = p0
    x1, y1, z1 = p1
    dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
    M = np.eye(4, dtype=float)
    if abs(dx) >= abs(dy) and abs(dx) >= abs(dz):
        # Run along +X or -X: local X -> +Y, local Y -> +Z, local Z -> sign(dx)*+X
        sx = 1.0 if dx >= 0 else -1.0
        M[:3, 0] = [0.0, sx, 0.0]
        M[:3, 1] = [0.0, 0.0, 1.0]
        M[:3, 2] = [sx, 0.0, 0.0]
        axis = "X"
        length = abs(dx)
    elif abs(dy) >= abs(dx) and abs(dy) >= abs(dz):
        # Run along +Y or -Y: local X -> -sign(dy)*X, local Y -> +Z, local Z -> sign(dy)*+Y
        sy = 1.0 if dy >= 0 else -1.0
        M[:3, 0] = [-sy, 0.0, 0.0]
        M[:3, 1] = [0.0, 0.0, 1.0]
        M[:3, 2] = [0.0, sy, 0.0]
        axis = "Y"
        length = abs(dy)
    else:
        sz = 1.0 if dz >= 0 else -1.0
        M[:3, 0] = [sz, 0.0, 0.0]
        M[:3, 1] = [0.0, 1.0, 0.0]
        M[:3, 2] = [0.0, 0.0, sz]
        axis = "Z"
        length = abs(dz)
    M[0, 3] = x0 / 1000.0
    M[1, 3] = y0 / 1000.0
    M[2, 3] = z0 / 1000.0
    ifcopenshell.api.geometry.edit_object_placement(model, product=product, matrix=M)
    return axis, length


def add_pset(model, product, name: str, props: dict):
    ps = ifcopenshell.api.pset.add_pset(model, product=product, name=name)
    ifcopenshell.api.pset.edit_pset(model, pset=ps, properties=props)


# ---------------------------------------------------------------------------
# Model Builder
# ---------------------------------------------------------------------------

def build_model(out_path: str):
    model = ifcopenshell.api.project.create_file(version="IFC4")
    project = ifcopenshell.api.root.create_entity(
        model, ifc_class="IfcProject", name="Meridian Data Center - Phase 1"
    )
    ifcopenshell.api.unit.assign_unit(model, length={"is_metric": True, "raw": "MILLIMETRE"})

    ctx_model = ifcopenshell.api.context.add_context(model, context_type="Model")
    body_ctx = ifcopenshell.api.context.add_context(
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=ctx_model,
    )

    site = ifcopenshell.api.root.create_entity(model, ifc_class="IfcSite", name="Meridian Site")
    building = ifcopenshell.api.root.create_entity(model, ifc_class="IfcBuilding", name="Meridian Data Center")
    storey = ifcopenshell.api.root.create_entity(model, ifc_class="IfcBuildingStorey", name="Data Hall 1")
    storey.Elevation = 0.0

    ifcopenshell.api.aggregate.assign_object(model, products=[site], relating_object=project)
    ifcopenshell.api.aggregate.assign_object(model, products=[building], relating_object=site)
    ifcopenshell.api.aggregate.assign_object(model, products=[storey], relating_object=building)

    # 1. Access Floor (27000 x 21000 x 35 at z = -35..0)
    slab = ifcopenshell.api.root.create_entity(
        model, ifc_class="IfcSlab", predefined_type="FLOOR", name="ACCESS-FLOOR"
    )
    slab.ObjectType = "AccessFloor"
    slab.Tag = "ACCESS-FLOOR"
    ifcopenshell.api.spatial.assign_container(model, products=[slab], relating_structure=storey)
    assign_body_rep(model, body_ctx, slab, make_rect_solid(model, HALL_X_MM, HALL_Y_MM, ACCESS_FLOOR_THK_MM))
    set_placement(model, slab, HALL_X_MM / 2.0, HALL_Y_MM / 2.0, -ACCESS_FLOOR_THK_MM)
    add_pset(model, slab, "Pset_DCM_AccessFloor", {
        "Elevation_mm": 0.0,
        "Thickness_mm": ACCESS_FLOOR_THK_MM,
        "PlenumClear_mm": 865.0,
        "SubSlabElevation_mm": STRUCTURAL_SLAB_Z_MM,
        "TileGrid_mm": TILE_MM,
    })

    # 2. Structural Columns (6 off, 600 x 600 x 3600, z = 0..3600)
    for tag, cx, cy in COLUMNS:
        col = ifcopenshell.api.root.create_entity(
            model, ifc_class="IfcColumn", predefined_type="COLUMN", name=tag
        )
        col.ObjectType = "StructuralColumn"
        col.Tag = tag
        ifcopenshell.api.spatial.assign_container(model, products=[col], relating_structure=storey)
        assign_body_rep(model, body_ctx, col, make_rect_solid(model, COLUMN_W_MM, COLUMN_D_MM, COLUMN_H_MM))
        set_placement(model, col, cx, cy, 0.0)
        add_pset(model, col, "Pset_DCM_Column", {
            "Tag": tag,
            "CenterX_mm": cx,
            "CenterY_mm": cy,
            "Width_mm": COLUMN_W_MM,
            "Depth_mm": COLUMN_D_MM,
            "Height_mm": COLUMN_H_MM,
        })

    # 3. Cabinet Rows (128 Racks) + In-Row CRAHs (18)
    for rspec in ROW_SPECS:
        row_id = rspec["row"]
        y0 = rspec["y0"]
        cy = y0 + 600.0
        facing = rspec["facing"]
        rot = facing_angle_rad(facing)

        rack_num = 1
        crah_num = 1

        def place_sequence(tokens, x_cursor):
            nonlocal rack_num, crah_num
            for count, kind in tokens:
                for _ in range(count):
                    if kind in ("C1", "N1"):
                        spec = CABINET_TYPES[kind]
                        w, d, h = spec["width"], spec["depth"], spec["height"]
                        tag = f"RACK-{row_id}{rack_num:02d}"
                        rack_num += 1
                        el = ifcopenshell.api.root.create_entity(
                            model, ifc_class="IfcFurniture", predefined_type="USERDEFINED", name=tag
                        )
                        el.ObjectType = "Rack"
                        el.Tag = tag
                        ifcopenshell.api.spatial.assign_container(model, products=[el], relating_structure=storey)
                        assign_body_rep(model, body_ctx, el, make_rect_solid(model, w, d, h))
                        set_placement(model, el, x_cursor + w / 2.0, cy, 0.0, rot)
                        add_pset(model, el, "Pset_DCM_Rack", {
                            "Tag": tag,
                            "Row": row_id,
                            "CabinetType": kind,
                            "TileAddress": tile_address(x_cursor, y0),
                            "Width_mm": w,
                            "Depth_mm": d,
                            "Height_mm": h,
                            "RU": spec["ru"],
                            "FrontFaces": facing,
                            "Power_kW": spec["kw"],
                            "Load_kg": spec["load_kg"],
                        })
                        x_cursor += w
                    elif kind == "CU":
                        w, d, h = 600.0, 1200.0, 2000.0
                        tag = f"CRAH-{row_id}{crah_num:02d}"
                        crah_num += 1
                        el = ifcopenshell.api.root.create_entity(
                            model, ifc_class="IfcUnitaryEquipment", predefined_type="AIRHANDLER", name=tag
                        )
                        el.ObjectType = "CRAH"
                        el.Tag = tag
                        ifcopenshell.api.spatial.assign_container(model, products=[el], relating_structure=storey)
                        assign_body_rep(model, body_ctx, el, make_rect_solid(model, w, d, h))
                        set_placement(model, el, x_cursor + w / 2.0, cy, 0.0, rot)
                        add_pset(model, el, "Pset_DCM_CRAH", {
                            "Tag": tag,
                            "Placement": "IN-ROW",
                            "Row": row_id,
                            "TileAddress": tile_address(x_cursor, y0),
                            "Width_mm": w,
                            "Depth_mm": d,
                            "Height_mm": h,
                            "FrontFaces": facing,
                            "Capacity_kW": 50.0,
                            "Airflow_m3h": 9000.0,
                            "Service": "CHILLED WATER, DN50",
                        })
                        x_cursor += w
                    elif kind in ("SP", "OMIT600"):
                        x_cursor += 600.0

        place_sequence(rspec["west"], ROW_START_X_MM)
        place_sequence(rspec["east"], CA_EAST_X_MM)

    # 4. Perimeter CRAHs (4 off)
    for tag, tile, x0, y0, facing in PERIM_CRAHS:
        w, d, h = 1200.0, 900.0, 2000.0
        el = ifcopenshell.api.root.create_entity(
            model, ifc_class="IfcUnitaryEquipment", predefined_type="AIRHANDLER", name=tag
        )
        el.ObjectType = "CRAH"
        el.Tag = tag
        ifcopenshell.api.spatial.assign_container(model, products=[el], relating_structure=storey)
        assign_body_rep(model, body_ctx, el, make_rect_solid(model, w, d, h))
        set_placement(model, el, x0 + w / 2.0, y0 + d / 2.0, 0.0, facing_angle_rad(facing))
        add_pset(model, el, "Pset_DCM_CRAH", {
            "Tag": tag,
            "Placement": "PERIMETER",
            "Row": "PERIMETER",
            "TileAddress": tile,
            "Width_mm": w,
            "Depth_mm": d,
            "Height_mm": h,
            "FrontFaces": facing,
            "Capacity_kW": 100.0,
            "Airflow_m3h": 20000.0,
            "Service": "CHILLED WATER, DN100",
        })

    # 5. PDUs (6 off)
    for tag, row_id, tile, x0, y0, facing in PDUS:
        w, d, h = 762.0, 813.0, 1959.0
        el = ifcopenshell.api.root.create_entity(
            model, ifc_class="IfcElectricDistributionBoard", predefined_type="DISTRIBUTIONBOARD", name=tag
        )
        el.ObjectType = "PDU"
        el.Tag = tag
        ifcopenshell.api.spatial.assign_container(model, products=[el], relating_structure=storey)
        assign_body_rep(model, body_ctx, el, make_rect_solid(model, w, d, h))
        set_placement(model, el, x0 + w / 2.0, y0 + d / 2.0, 0.0, facing_angle_rad(facing))
        add_pset(model, el, "Pset_DCM_PDU", {
            "Tag": tag,
            "ServesRow": row_id,
            "TileAddress": tile,
            "Width_mm": w,
            "Depth_mm": d,
            "Height_mm": h,
            "Rating_kVA": 225.0,
            "FrontFaces": facing,
            "WorkingSpace_mm": 900.0,
            "DedicatedSpaceAbove_mm": 1800.0,
        })

    # 6. Cold-Aisle Containment (2 aisles x (2 roof panels + 4 end doors))
    for cac in CAC_AISLES:
        yc = cac["y_center"]
        for ptag, x0, x1 in cac["panels"]:
            plen = x1 - x0
            roof = ifcopenshell.api.root.create_entity(
                model, ifc_class="IfcPlate", predefined_type="SHEET", name=ptag
            )
            roof.ObjectType = "ContainmentRoof"
            roof.Tag = ptag
            ifcopenshell.api.spatial.assign_container(model, products=[roof], relating_structure=storey)
            assign_body_rep(model, body_ctx, roof, make_rect_solid(model, plen, CAC_ROOF_W_MM, CAC_ROOF_THK_MM))
            set_placement(model, roof, (x0 + x1) / 2.0, yc, CAC_ROOF_Z0_MM)
            add_pset(model, roof, "Pset_DCM_Containment", {
                "Tag": cac["tag"],
                "PanelTag": ptag,
                "Contains": cac["rows"],
                "RoofWidth_mm": CAC_ROOF_W_MM,
                "RoofThickness_mm": CAC_ROOF_THK_MM,
                "RoofUnderside_mm": CAC_ROOF_Z0_MM,
            })
        for dtag, x0, x1 in cac["doors"]:
            dthk = x1 - x0
            door = ifcopenshell.api.root.create_entity(
                model, ifc_class="IfcDoor", predefined_type="DOOR", name=dtag
            )
            door.ObjectType = "ContainmentDoor"
            door.Tag = dtag
            ifcopenshell.api.spatial.assign_container(model, products=[door], relating_structure=storey)
            assign_body_rep(model, body_ctx, door, make_rect_solid(model, dthk, CAC_DOOR_W_MM, CAC_DOOR_H_MM))
            set_placement(model, door, (x0 + x1) / 2.0, yc, 0.0)
            add_pset(model, door, "Pset_DCM_Containment", {
                "Tag": cac["tag"],
                "DoorTag": dtag,
                "Contains": cac["rows"],
                "DoorThickness_mm": dthk,
                "DoorHeight_mm": CAC_DOOR_H_MM,
            })

    # 7. Sprinklers (63 ceiling + 16 in-aisle = 79 heads)
    spr_num = 1
    for j in range(7):
        yn = 1500.0 + 3000.0 * j
        for i in range(9):
            xn = 1500.0 + 3000.0 * i
            hx, hy = CEILING_HEAD_RELOC.get((xn, yn), (xn, yn))
            tag = f"SPR-C{spr_num:02d}"
            spr_num += 1
            sp = ifcopenshell.api.root.create_entity(
                model, ifc_class="IfcFireSuppressionTerminal", predefined_type="SPRINKLER", name=tag
            )
            sp.ObjectType = "SprinklerCeiling"
            sp.Tag = tag
            ifcopenshell.api.spatial.assign_container(model, products=[sp], relating_structure=storey)
            assign_body_rep(
                model, body_ctx, sp,
                make_circle_solid(model, SPRINKLER_R_MM, SOFFIT_Z_MM - CEILING_DEFLECTOR_Z_MM)
            )
            set_placement(model, sp, hx, hy, CEILING_DEFLECTOR_Z_MM)
            add_pset(model, sp, "Pset_DCM_Sprinkler", {
                "Tag": tag,
                "Zone": "CEILING",
                "DeflectorElevation_mm": CEILING_DEFLECTOR_Z_MM,
                "StandoffClear_mm": SPRINKLER_STANDOFF_MM,
            })

    aisle_num = 1
    for cac_tag, yc in [("CAC-BC", 7200.0), ("CAC-DE", 12600.0)]:
        for hx in IN_AISLE_XS:
            tag = f"SPR-A{aisle_num:02d}"
            aisle_num += 1
            sp = ifcopenshell.api.root.create_entity(
                model, ifc_class="IfcFireSuppressionTerminal", predefined_type="SPRINKLER", name=tag
            )
            sp.ObjectType = "SprinklerInAisle"
            sp.Tag = tag
            ifcopenshell.api.spatial.assign_container(model, products=[sp], relating_structure=storey)
            assign_body_rep(
                model, body_ctx, sp,
                make_circle_solid(model, SPRINKLER_R_MM, CAC_ROOF_Z0_MM - IN_AISLE_Z0_MM)
            )
            set_placement(model, sp, hx, yc, IN_AISLE_Z0_MM)
            add_pset(model, sp, "Pset_DCM_Sprinkler", {
                "Tag": tag,
                "Zone": f"IN_AISLE_{cac_tag}",
                "DeflectorElevation_mm": IN_AISLE_Z0_MM,
                "StandoffClear_mm": SPRINKLER_STANDOFF_MM,
            })

    # 8. MEP Routes (all trunks split at junction nodes for exact endpoint connectivity)
    def add_route_segment(ifc_class, predefined_type, obj_type, tag, service, pathway_tag,
                          zone, p0, p1, w_mm, h_mm, is_circle=False, extra_props=None):
        seg = ifcopenshell.api.root.create_entity(
            model, ifc_class=ifc_class, predefined_type=predefined_type, name=tag
        )
        seg.ObjectType = obj_type
        seg.Tag = tag
        ifcopenshell.api.spatial.assign_container(model, products=[seg], relating_structure=storey)
        length_mm = math.dist(p0, p1)
        if is_circle:
            solid = make_circle_solid(model, w_mm / 2.0, length_mm)
        else:
            solid = make_rect_solid(model, w_mm, h_mm, length_mm)
        assign_body_rep(model, body_ctx, seg, solid)
        axis, _ = set_segment_placement(model, seg, p0, p1)
        cz = (p0[2] + p1[2]) / 2.0
        props = {
            "Tag": tag,
            "Service": service,
            "PathwayTag": pathway_tag,
            "Zone": zone,
            "Axis": axis,
            "CenterlineElevation_mm": cz,
            "BottomElevation_mm": cz - h_mm / 2.0,
            "TopElevation_mm": cz + h_mm / 2.0,
            "Width_mm": w_mm,
            "Height_mm": h_mm,
            "Length_mm": length_mm,
        }
        if extra_props:
            props.update(extra_props)
        add_pset(model, seg, "Pset_DCM_MEP", props)

    # 8a. Telecom Cable Tray (CT-1) — Under-floor plenum (z_center = -136.5 mm)
    ct_segs = [
        ("CT-ENTRY", (ENTRY_X_MM, ENTRY_Y_MM, CT_Z_MM), (TRUNK_X_MM, ENTRY_Y_MM, CT_Z_MM)),
        ("CT-TRUNK-S", (TRUNK_X_MM, ENTRY_Y_MM, CT_Z_MM), (TRUNK_X_MM, HOT_AISLE_YS[0], CT_Z_MM)),
        ("CT-TRUNK-N", (TRUNK_X_MM, ENTRY_Y_MM, CT_Z_MM), (TRUNK_X_MM, HOT_AISLE_YS[2], CT_Z_MM)),
        ("CT-HDR-AB", (TRUNK_X_MM, HOT_AISLE_YS[0], CT_Z_MM), (HEADER_END_X_MM, HOT_AISLE_YS[0], CT_Z_MM)),
        ("CT-HDR-CD", (TRUNK_X_MM, HOT_AISLE_YS[1], CT_Z_MM), (HEADER_END_X_MM, HOT_AISLE_YS[1], CT_Z_MM)),
        ("CT-HDR-EF", (TRUNK_X_MM, HOT_AISLE_YS[2], CT_Z_MM), (HEADER_END_X_MM, HOT_AISLE_YS[2], CT_Z_MM)),
    ]
    for tag, p0, p1 in ct_segs:
        add_route_segment(
            "IfcCableCarrierSegment", "CABLETRAYSEGMENT", "CableTray",
            tag, "TELECOM", "CT-1", "UNDERFLOOR", p0, p1, CT_W_MM, CT_H_MM,
        )

    # 8b. Power Busway (BW-1) — Overhead Tier 2 (z_center = 2933.5 mm)
    bw_segs = [
        ("BW-ENTRY", (ENTRY_X_MM, ENTRY_Y_MM, BW_Z_MM), (TRUNK_X_MM, ENTRY_Y_MM, BW_Z_MM)),
        ("BW-TRUNK-S", (TRUNK_X_MM, ENTRY_Y_MM, BW_Z_MM), (TRUNK_X_MM, HOT_AISLE_YS[0], BW_Z_MM)),
        ("BW-TRUNK-N", (TRUNK_X_MM, ENTRY_Y_MM, BW_Z_MM), (TRUNK_X_MM, HOT_AISLE_YS[2], BW_Z_MM)),
        ("BW-HDR-AB", (TRUNK_X_MM, HOT_AISLE_YS[0], BW_Z_MM), (HEADER_END_X_MM, HOT_AISLE_YS[0], BW_Z_MM)),
        ("BW-HDR-CD", (TRUNK_X_MM, HOT_AISLE_YS[1], BW_Z_MM), (HEADER_END_X_MM, HOT_AISLE_YS[1], BW_Z_MM)),
        ("BW-HDR-EF", (TRUNK_X_MM, HOT_AISLE_YS[2], BW_Z_MM), (HEADER_END_X_MM, HOT_AISLE_YS[2], BW_Z_MM)),
    ]
    for tag, p0, p1 in bw_segs:
        add_route_segment(
            "IfcCableSegment", "BUSBARSEGMENT", "Busway",
            tag, "POWER", "BW-1", "OVERHEAD", p0, p1, BW_W_MM, BW_H_MM,
        )

    # 8c. Chilled Water Pipe (CHW-1) — Overhead Tier 1 (z_center = 2694.15 mm, insulated OD = 168.3 mm)
    chw_segs = [
        ("CHW-ENTRY", (ENTRY_X_MM, ENTRY_Y_MM, CHW_Z_MM), (TRUNK_X_MM, ENTRY_Y_MM, CHW_Z_MM)),
        ("CHW-TRUNK-S1", (TRUNK_X_MM, ENTRY_Y_MM, CHW_Z_MM), (TRUNK_X_MM, HOT_AISLE_YS[0], CHW_Z_MM)),
        ("CHW-TRUNK-S2", (TRUNK_X_MM, HOT_AISLE_YS[0], CHW_Z_MM), (TRUNK_X_MM, PERIM_Y_MM, CHW_Z_MM)),
        ("CHW-TRUNK-N", (TRUNK_X_MM, ENTRY_Y_MM, CHW_Z_MM), (TRUNK_X_MM, HOT_AISLE_YS[2], CHW_Z_MM)),
        ("CHW-HDR-PERIM", (TRUNK_X_MM, PERIM_Y_MM, CHW_Z_MM), (PERIM_END_X_MM, PERIM_Y_MM, CHW_Z_MM)),
        ("CHW-HDR-AB", (TRUNK_X_MM, HOT_AISLE_YS[0], CHW_Z_MM), (HEADER_END_X_MM, HOT_AISLE_YS[0], CHW_Z_MM)),
        ("CHW-HDR-CD", (TRUNK_X_MM, HOT_AISLE_YS[1], CHW_Z_MM), (HEADER_END_X_MM, HOT_AISLE_YS[1], CHW_Z_MM)),
        ("CHW-HDR-EF", (TRUNK_X_MM, HOT_AISLE_YS[2], CHW_Z_MM), (HEADER_END_X_MM, HOT_AISLE_YS[2], CHW_Z_MM)),
    ]
    for tag, p0, p1 in chw_segs:
        add_route_segment(
            "IfcPipeSegment", "RIGIDSEGMENT", "ChilledWaterPipe",
            tag, "CHILLED_WATER", "CHW-1", "OVERHEAD", p0, p1, CHW_OD_MM, CHW_OD_MM,
            is_circle=True,
            extra_props={
                "BareOD_mm": CHW_BARE_OD_MM,
                "InsulationThickness_mm": CHW_INSUL_THK_MM,
                "InsulatedOD_mm": CHW_OD_MM,
            },
        )

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    model.write(str(out_p))

    recon = {
        "project": "MDC-2026-014 Data Hall 1",
        "dimensions_mm": {"hall_x": HALL_X_MM, "hall_y": HALL_Y_MM, "tile": TILE_MM},
        "vertical_datums_mm": {
            "structural_slab_top": STRUCTURAL_SLAB_Z_MM,
            "underfloor_max_top": -55.0,
            "access_floor_thickness": ACCESS_FLOOR_THK_MM,
            "finished_floor": 0.0,
            "min_clear_height": MIN_CLEAR_HEIGHT_MM,
            "ceiling_deflector": CEILING_DEFLECTOR_Z_MM,
            "sprinkler_standoff": SPRINKLER_STANDOFF_MM,
            "overhead_max_top": 3114.6,
            "soffit": SOFFIT_Z_MM,
        },
        "pathways": {
            "CT-1": {"zone": "UNDERFLOOR", "section_mm": [CT_W_MM, CT_H_MM], "center_z_mm": CT_Z_MM,
                     "separation_from_bw_z_mm": (BW_Z_MM - BW_H_MM / 2.0) - (CT_Z_MM + CT_H_MM / 2.0)},
            "CHW-1": {"zone": "OVERHEAD", "bare_od_mm": CHW_BARE_OD_MM, "insulated_od_mm": CHW_OD_MM,
                      "center_z_mm": CHW_Z_MM},
            "BW-1": {"zone": "OVERHEAD", "section_mm": [BW_W_MM, BW_H_MM], "center_z_mm": BW_Z_MM,
                     "max_support_spacing_mm": 1500.0},
        },
        "counts": {
            "racks": 128, "inrow_crahs": 18, "perimeter_crahs": 4, "pdus": 6,
            "columns": 6, "containment_roofs": 4, "containment_doors": 8,
            "ceiling_sprinklers": 63, "in_aisle_sprinklers": 16,
        },
    }
    with open(out_p.with_name("reconciliation.json"), "w", encoding="utf-8") as f:
        json.dump(recon, f, indent=2)


if __name__ == "__main__":
    OUT_PATH = sys.argv[1] if len(sys.argv) > 1 else "output/model.ifc"
    build_model(OUT_PATH)
