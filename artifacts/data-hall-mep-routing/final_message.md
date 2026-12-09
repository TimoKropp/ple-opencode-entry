Delivered the self-contained IFC4 BIM model generator at `output/solution.py` (along with generated `output/model.ifc` and `output/reconciliation.json`).

### Model & Routing Summary
- **Background fit-out (`output/solution.py`)**: Rebuilt the 27000 × 21000 mm Data Hall 1 in IFC4 with millimetre project units (`unit_scale = 0.001`), metre-scaled `ObjectPlacement` matrices, 2D profile points, and `Pset_DCM_*` property sets:
  - `IfcSlab` (`FLOOR`): 1 access floor (`27000 × 21000 × 35` mm at `z = -35..0` mm).
  - `IfcColumn` (`COLUMN`): 6 columns (`600 × 600 × 3600` mm on grid `A/B/C` × `1/2`).
  - `IfcFurniture` (`USERDEFINED`/`"Rack"`): 128 server/distributor cabinets (`C1` `600×1200`, `N1` `800×1200`, height `2000` mm) across Rows A–F (`D05..AF05`, `D10..AG10`, `D14..AF14`, `D19..AG19`, `D23..AF23`, `D28..AG28`) with facing rotations (`SOUTH = 0`, `NORTH = π`).
  - `IfcUnitaryEquipment` (`AIRHANDLER`): 18 in-row CRAHs (`600×1200×2000` mm) + 4 perimeter CRAHs (`CRAH-01..04`, `1200×900×2000` mm at `B01, P01, AC01, AQ01`).
  - `IfcElectricDistributionBoard` (`DISTRIBUTIONBOARD`): 6 PDUs (`762×813×1959` mm at `AJ05, AK10, AJ14, AK19, AJ23, AK28`, flush with row fronts).
  - `IfcPlate` (`SHEET`) & `IfcDoor` (`DOOR`): 4 containment roof panels (`1400 × 55.5` mm, underside `+2000` mm) and 8 end doors (`60 × 1200 × 2055.5` mm) for `CAC-BC` and `CAC-DE`.
  - `IfcFireSuppressionTerminal` (`SPRINKLER`): 63 ceiling heads (deflector `+3574.6` mm, with `COL-B2`/`COL-C2` relocations) + 16 in-aisle heads (`+1890` mm).
- **MEP routing (all trunks split at junction nodes for exact endpoint connectivity, total length `213.65 m`)**:
  - **Telecom Cable Tray (`CT-1`, `683 × 127` mm, `IfcCableCarrierSegment`/`CABLETRAYSEGMENT`)**: Under-floor plenum at `z_center = -136.5` mm (`[-200.0, -73.0]` mm, `38` mm clear below `-35` mm floor panel), trunk at `x = 1000` mm from `(0, 9900)` with 3 hot-aisle headers at `y = 4500, 9900, 15300` mm to `x = 17600` mm (`61.60 m`, 6 segments).
  - **Chilled Water Pipe (`CHW-1`, `OD 168.3` mm over insulation, `IfcPipeSegment`/`RIGIDSEGMENT`)**: Overhead Tier 1 at `z_center = 2694.15` mm (`[2610.0, 2778.3]` mm), trunk at `x = 1000` mm with 3 hot-aisle headers (`y = 4500, 9900, 15300` mm to `x = 17600` mm) and perimeter CRAH header (`y = 450` mm to `x = 25800` mm) (`90.45 m`, 8 segments).
  - **Power Busway (`BW-1`, `128 × 147` mm, `IfcCableSegment`/`BUSBARSEGMENT`)**: Overhead Tier 2 at `z_center = 2900.0` mm (`[2826.5, 2973.5]` mm), trunk at `x = 1000` mm with 3 hot-aisle headers (`y = 4500, 9900, 15300` mm to `x = 17600` mm) (`61.60 m`, 6 segments).

### Verification Results (`/tmp/project/verify_model.py` & `output/solution.py`)
- Runtime: `3.62 s` (default output `output/model.ifc`; CLI argument `sys.argv[1]` also verified).
- `ifcopenshell.validate.validate(..., express_rules=True)`: `0` issues; 2D profile points check passed.
- Hard clashes (`> 2 mm`): `0` (MEP vs background, inter-service, background vs background, and non-adjacent same-service).
- Connectivity: `1` connected component per service reaching `(0, 9900)` entry; `97–100%` row coverage in 2D (`>= 85.0%` 3D rack-centroid coverage); max CRAH 3D distance `1653.1 mm` (`<= 2500 mm`).
- Code compliance: min Tray–Busway separation `2899.5 mm` (`>= 300 mm`), min ceiling sprinkler clearance `601.1 mm` (`>= 460 mm`), `0` CHW pipes above PDUs, `>= 2600 mm` overhead clear height.