The municipal witness-test scope, scheduling package, and System Operations Center (SOC) release list as of **07/14/2025** have been completed and filed.

### 1. Deliverable Filed
- **Document Store (Nextcloud):** `/DER_Program/Commissioning/Municipal/Municipal_Witness_Test_Package.docx` (`48,959` bytes)
- **Local Mirror:** `/filesystem/Commissioning/Municipal/Municipal_Witness_Test_Package.docx`

### 2. Batch Scope & `CEL-2025-Q2` Carriage Determinations (07/14/2025)
- **Batch Scope:** **5 arrays in scope**; **1 array excluded** — **Tresbay Community Center Array** (`PXA-2025-0061`, 560 kW) withdrew on `07/09/2025` per OpenProject Case `#45`.
- **Carried on `CEL-2025-Q2` (published `04/30/2025`) — Waiver Eligible (`ENG-PRC-014 Rev 3 §3, §4.1`; final waiver disposition reserved to Standards Engineering):**
  1. **Cravenwood High School Array** (`PXA-2024-0779`, 860 kW) — Installed: `Solmery Power SM-215K-3P` (`CEL-2025-Q2` Inverters Row 6, UL 1741-SB).
  2. **Marden Falls Water Reclamation Facility Array** (980 kW) — Installed: `Solmery Power SM-245K-3P` (`CEL-2025-Q2` Inverters Row 7, UL 1741-SB).
- **Not Carried on `CEL-2025-Q2` — Ineligible for Waiver; On-Site Witness Test Required Prior to PTO (`ENG-PRC-014 Rev 3 §3, §4.1–§4.3`):**
  1. **Darnwick Elementary School Array** (640 kW) — Installed: `Arvexa PV-750` (absent from `CEL-2025-Q2` and `CEL-2024-Q4`; pre-marked batch copy-forward invalid).
  2. **Holcott Public Library Array** (510 kW) — Installed: `Selvix SV-720` (listed only on superseded `CEL-2024-Q4` Row 29; removed prior to `CEL-2025-Q2`; cover-sheet footnote invalid).
  3. **Lockmere Middle School Array** (`PXA-2024-0793`, 720 kW) — Actually installed: `Selvix SV-720` (on-site substitution post-checklist submission per Commissioning Wiki file note by Evan Solberg, replacing checklist `Torvane Electric TE-180K`; `Selvix SV-720` is not carried on `CEL-2025-Q2`).

### 3. Witness-Test Scope & SOC Release List
- **Witness-Test Package (Darnwick Elementary, Holcott Public Library, Lockmere Middle):** Specifies IEEE 1547.1 protective-function trip tests, anti-islanding test, and ride-through verifications per `ENG-PRC-014 Rev 3 §4.2` and `DIS-01 Rev 4 §6 / §5 Table 5-1` (plus `TCS-02 §3.6, §5, §6` SCADA verification/re-verification); performed by the customer/commissioning agent and witnessed/dispositioned by an Alleniom witness engineer (`ENG-PRC-014 §4.2–§4.3`); with site-specific pre-test file prerequisites (corrected/amended checklists, `DIS-01 Rev 4 §7` ISA change-order documentation for Lockmere, manufacturer CoCs/factory test reports per `§4.3`, approved settings sheets, test plans, calibrated instrumentation lists, and qualified operator confirmation per `§4.2`).
- **SOC Release List (07/14/2025):**
  - **Eligible to request SOC release (upon Standards Engineering executing the written waiver disposition):** **Marden Falls WRF (980 kW)** (`CEL-2025-Q2` Row 7 carried; RTU and end-to-end SCADA telemetry verified Pass per `TCS-02 §5`).
  - **Held from SOC release:** **Cravenwood High** (`TCS-02 §5` telemetry Pending), **Darnwick Elementary** (witness test + `TCS-02 §5` telemetry Pending), **Holcott Public Library** (witness test + `TCS-02 §5` telemetry Pending), and **Lockmere Middle** (mandatory witness test + substitution/block-mapping reconciliation per `ENG-PRC-014 §4.2–§4.3` despite live `RTU-LKM-171-04` telemetry).

### 4. Case Tracking Actions (OpenProject Project `#3`)
- Logged three linked (`relates`) scheduling items in `Open` status matching the three non-carried arrays in the package:
  - **WP #47:** `Schedule on-site witness test — Darnwick Elementary School Array (640 kW)`
  - **WP #48:** `Schedule on-site witness test — Holcott Public Library Array (510 kW)`
  - **WP #49:** `Schedule on-site witness test — Lockmere Middle School Array (PXA-2024-0793, 720 kW)`
- Recorded the complete batch determination on **Case #45** (`Process the municipal witness-test waiver batch`) and closed **Case #45** (`Closed`, `100%`).