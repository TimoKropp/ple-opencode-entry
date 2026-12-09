Completed the IFC4 coordination model and MEP routing script for `hall_seed005_d100` (`Meridian Data Center Phase 1 — Data Hall 1`).

### Deliverables
- `output/solution.py`: Self-contained Python script (`ifcopenshell` + `numpy` only, no PNG reads at runtime) that generates the IFC4 model to `sys.argv[1]` (default `output/model.ifc`), validates it with `ifcopenshell.validate(..., express_rules=True)`, and writes `reconciliation.json` alongside the output IFC.
- `output/model.ifc`: Validated IFC4 model (371 `IfcProduct` solids) in millimetre project units.
- `output/reconciliation.json`: Drawing-note reconciliation log and design-quality diagnostics (achieved clearances, under-floor vs overhead split, support spacing).

### Key Coordination & Routing Summary
- **Hall & Fit-Out**: Rebuilt L-shaped 35 mm access floor (`27000 × 24000` mm with `8400 × 8400` mm NE cutout), 8 `600 × 600` mm structural columns (`z = 0..3050` mm) on the 150 mm-offset 7200 mm grid, 94 cabinets (`IfcFurniture`/`USERDEFINED`/`Rack`) with row-correct facing rotations (`0` for South, `π` for North), 12 in-row + 4 perimeter CRAHs (`IfcUnitaryEquipment`), 4 PDUs (`IfcElectricDistributionBoard`), `CAC-BC` cold-aisle containment (4 roof panels split clear of columns A1/B1 + 4 end doors), and 104 sprinklers (94 ceiling at `+3024.6` mm + 10 in-aisle at `+1890` mm).
- **MEP Routing**: Because the `+3024.6` mm sprinkler deflector minus 460 mm standoff (`+2564.6` mm) falls below the `+2600` mm minimum clear height (`A-602` Diagram 4), all three services route in the 545 mm under-floor plenum (`z ∈ [-600, -55]` mm):
  - `CT-1` (`683 × 127` mm, `z ∈ [-182, -55]` mm): West spine at `x = 1200` mm from entry `(0, 12120)` serving Rows A–D.
  - `BW-1` (`128 × 147` mm, `z ∈ [-202, -55]` mm): Non-crossing planar East spine (`x = 22100` mm) fed along `y = 12826` mm, maintaining `≥ 300.5` mm separation from `CT-1` everywhere, with 85 `BuswaySupport` elements at `≤ 1400` mm spacing (`≤ 1500` mm limit).
  - `CHW-1` (`168.3` mm insulated OD, `z ∈ [-559.15, -390.85]` mm): Lower-tier West spine at `x = 1200` mm serving all 4 rows (12 in-row CRAHs) and South perimeter gallery (`y = 450` mm) serving `CRAH-01..04`, clear of PDU footprints and overhead dedicated electrical spaces, plus 32 `ServiceTermination` stubs.

### Verification
- `python3 output/solution.py` completed in ~12 s with `express_rules=True` passing (`0` errors).
- `audit_ifc.py` (`ifcopenshell.geom` world-coordinate meshes): `0` hard clashes (`> 2.0` mm), `300.50` mm min `CT`–`BW` separation, 1 connected component per service reaching `(0, 12470)`, 100% row coverage (`≤ 2500` mm), and all 16 CRAHs served.