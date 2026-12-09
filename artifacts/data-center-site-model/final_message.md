The IFC4 BIM deliverable has been generated and verified at `/app/files/frontier__DCBim__p6_002/submission/model.ifc` (`10,540` bytes, `166` STEP entities).

### Layout & Phasing Summary
- **Phase 1 buildings**:
  - `DH_P1` (`data_hall`, `90 × 51 m = 4,590 m²`, aspect `1.765`, height `9.0 m`, 2 storeys at `0.0, 4.5 m`, `GFA = 9,180 m²`) at `[90, 180] × [24, 75]` in the southern developable area.
  - `SUB` (`substation`, `40 × 26 m = 1,040 m²`, height `8.0 m`, 1 storey at `0.0 m`) at `[202, 242] × [172, 198]` north of `WET2`, shielding `CTP` toward `R2`.
  - `GEN` (`generator_yard`, `25 × 22 m = 550 m²`, height `2.5 m`, 1 storey at `0.0 m`) at `[275, 300] × [232, 254]` (`≥ 29 m` from occupied structures).
  - `CTP` (`cooling_plant`, `30 × 27 m = 810 m²`, height `3.0 m`, 1 storey at `0.0 m`) at `[204, 234] × [235, 262]`.
  - `BRM` (`berm`, `54 × 7 m = 378 m²`, height `10.0 m`, 1 storey at `0.0 m`) centered at `(271.5, 221.0)` rotated `-44°`, blocking 3D lines of sight from `GEN` to both `R1` and `R2`.
  - `RET` (`stormwater_retention`, `80 × 30 m = 2,400 m²`, extruded `[-0.3, 0.0]` so `HeightM = 0.0 m`, 1 storey at `0.0 m`) at `[210, 290] × [10, 40]`.
- **Phase 2 building**:
  - `DH_P2` (`data_hall`, `90 × 51 m = 4,590 m²`, aspect `1.765`, height `9.0 m`, 2 storeys at `0.0, 4.5 m`, `GFA = 9,180 m²`) at `[65, 155] × [195, 246]` in the northern developable area.
- **Networks & Graph (`DCD_Networks`)**:
  - `ROAD_P1` (`width_m = 6.0`, `phase = 1`): continuous route from the single south-frontage entrance `(186, 0)` through the central upland corridor (`≥ 11 m` pavement clearance from `WET1` and `WET2`) serving `DH_P1` (`6.0 m`), `SUB` (`10.0 m`), `CTP` (`6.0 m`), and `GEN` (`13.0 m`).
  - `ROAD_P2` (`width_m = 6.0`, `phase = 2`): connects at `(186, 208)` to serve `DH_P2` (`15.0 m`).
  - `MV_UTIL` (`phase = 1`), `MV_P1` (`phase = 1`), `MV_P2` (`phase = 2`): meet at `(243, 173)` (`1.0 m` outside `SUB`), avoiding all other-phase building footprints (`Clause 7.5`), with `UTILITY -> SUB -> {DH_P1, DH_P2}` typed graph edges.

### Independent Verification (`verify_ifc.py`)
All STEP/IFC4 schema, GUID, unit, solid-extrusion, storey-elevation, `DCD_Layout` / `DCD_Networks` pset checks, and all 17 binding requirements passed for both `docs/example.ifc` and the extracted `submission/model.ifc` (Phase 1 standalone and full build-out):
- **Phase 1 weighted cost**: `306.693` (cap `314.0`)
- **Total weighted cost**: `424.891` (cap `473.0`, reference `454.7`)
- **Noise at receptors**: Phase 1 `R1 = 41.64 dB(A)`, `R2 = 38.45 dB(A)`; Full build-out `R1 = 37.23 dB(A)`, `R2 = 38.47 dB(A)` (limit `42.35 dB(A)`)
- **Lot coverage**: `11,580.0 m²` (`12.92%` ≤ `15.1%`); **Retention**: `2,400.0 m²` (`≥ 1,681.5 m²`)