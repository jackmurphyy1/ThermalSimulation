# DDR5 RDIMM — Component Placement Instructions for an AI Build Agent

**Target board:** the PCB outline previously generated in `DDR5_RDIMM_32GB_2Rx8.dxf`
**Reference part (photo):** Samsung `M321R8GA0BBD-CQKZJ` — 64 GB, 2Rx4, PC5-4800B ECC RDIMM, with a Rambus `DDR5RCD1-G1E1` registering clock driver.
**Goal:** populate the board with every component a JEDEC-style DDR5 x4 RDIMM needs, approximating each part's type, size, look, side, and location.

This document is written so a placement agent can act on it directly: it uses the DXF coordinate frame, gives a master placement table with explicit (X, Y) centres, and then explains each part.

---

## 1. Coordinate system and ground rules

- **Units:** millimetres, matching the DXF.
- **Origin:** bottom-left corner of the PCB. **X** runs right, 0 → 133.35. **Y** runs up, 0 → 31.25.
- **Board centre line:** X = 66.675. The key (notch) slot is centred at X = 69.225.
- **Two-sided assembly.** "Front" = the labelled face in the photo. "Back" mirrors it. Back-side parts keep the *same X,Y* in board coordinates (they sit directly behind the front part at that location).
- All coordinates below are the **geometric centre** of the part's body unless stated otherwise.

---

## 2. What this module is (architecture in one paragraph)

A DDR5 RDIMM carries the DRAM plus **four logic chips that did not all exist on DDR4**: a Registering Clock Driver (RCD), a Power Management IC (PMIC), an SPD Hub (SPD EEPROM + sideband hub with an integrated temperature sensor), and **two** stand-alone Temperature Sensors (TS). Power management moved onto the module: the PMIC takes **12 V VIN_BULK** (plus 3.3 V VIN_MGMT) from the edge connector and generates VDD/VDDQ (~1.1 V) and VPP (1.8 V) locally. The RCD re-drives clock, command and address to the DRAM in a fly-by topology, which is why it sits dead-centre between the two DRAM groups.

This board is an **x4 RDIMM**. The same physical placement serves **64 GB, 96 GB and 128 GB** — only the DRAM die inside the package changes (see §6). So the agent can place one layout and reuse it across the family.

---

## 3. The component set (counts and why)

| Block | Qty | Side split | Reason / bit math |
|---|---|---|---|
| DRAM (x4 FBGA) | 20 packages | 10 front + 10 back | DDR5 bus = 2 sub-channels × (32 data + 8 ECC) = 80 bits. x4 → 20 devices per rank. For **2 ranks** the two ranks are stacked as dual-die packages, so still 20 *package sites*. |
| RCD (register clock driver) | 1 | front, centre | One per module, drives both halves fly-by. |
| PMIC | 1 | back, centre | On-DIMM 12 V→rail conversion. Placed behind the RCD. |
| SPD Hub (+ temp sensor) | 1 | front, centre-low | Sideband hub, holds SPD data, talks to BMC over I3C. |
| Temperature sensors (TS) | 2 | front (1 per thermal zone) | Gradient monitoring across the module. |
| PMIC power inductors | 2–3 | back, by PMIC | One per buck rail (VDD, VDDQ, …). |
| Bulk / input caps | ~6–10 | back, by PMIC | VIN_BULK hold-up + rail output bulk. |
| Decoupling MLCCs | ~150–300 | both | Dense around RCD and one cluster per DRAM. |
| Series / termination resistors | many | both, near RCD & DRAM | CA/CK fly-by termination, sideband pull-ups. |
| Product label + silkscreen | 1 | front | SPD-matching human-readable label. |
| Tooling fiducials | 2 | front (already in DXF) | Pick-and-place reference. |

---

## 4. Global keep-outs (do not place parts here)

- **Y < 4 mm:** the gold-finger field and insertion lead-in (the DXF `CONTACTS` layer). Components and silkscreen stay above this.
- **Key slot:** the rounded slot centred at X = 69.225 (full height 3.85 mm) — keep clear.
- **Side retention notches:** both side edges, Y ≈ 6.7–17.6 mm — keep clear.
- **Board edge:** 1 mm clearance from the outline all the way around.
- **Top edge:** Y > 29.8 mm — leave a silkscreen/handling margin.
- A heat-spreader clip line runs along the top edge on server modules; if a spreader is intended, keep tall parts ≤ the DRAM body height.

Usable component band is therefore roughly **Y = 4 mm to 29 mm**, full width minus the notches.

---

## 5. Master placement table

X-centres for the DRAM are taken from the reference photo (scaled to the 133.35 mm board); everything else follows the standard centre cluster.

### Front side

| Ref | Component | Pkg / size (mm, W×H) | X centre | Y centre | Orient. | Notes |
|---|---|---|---|---|---|---|
| U1 | DRAM | x4 FBGA, 10.7 × 12 | 8.7 | 22.0 | portrait | rank-0 die (+ rank-1 die stacked) |
| U2 | DRAM | 10.7 × 12 | 19.7 | 22.0 | portrait | |
| U3 | DRAM | 10.7 × 12 | 30.9 | 22.0 | portrait | |
| U4 | DRAM | 10.7 × 12 | 41.8 | 22.0 | portrait | |
| U5 | DRAM | 10.7 × 12 | 52.9 | 22.0 | portrait | last device before centre gap |
| U6 | DRAM | 10.7 × 12 | 80.5 | 22.0 | portrait | first device after centre gap |
| U7 | DRAM | 10.7 × 12 | 91.4 | 22.0 | portrait | |
| U8 | DRAM | 10.7 × 12 | 102.5 | 22.0 | portrait | |
| U9 | DRAM | 10.7 × 12 | 113.4 | 22.0 | portrait | |
| U10 | DRAM | 10.7 × 12 | 124.7 | 22.0 | portrait | |
| U-RCD | Registering Clock Driver | flip-chip BGA, ~13 × 13 | 66.5 | 19.5 | square | dead-centre, in the DRAM gap |
| U-SPD | SPD Hub (+TS) | QFN/BGA, ~3 × 3 | 76.5 | 7.0 | — | near sideband edge pins |
| TS0 | Temperature sensor | WLCSP, ~1.6 × 2.0 | 40.0 | 6.0 | — | left thermal zone |
| TS1 | Temperature sensor | WLCSP, ~1.6 × 2.0 | 93.0 | 6.0 | — | right thermal zone (symmetric about centre) |
| — | Decoupling MLCCs | 0402/0201/01005 | clustered | 5–13 & under each DRAM | — | see §7 |
| LBL | Product label/silkscreen | sticker ~40 × 16 | 35 | 9 | — | may overlap centre logic; keep off fingers |

### Back side

| Ref | Component | Pkg / size (mm, W×H) | X centre | Y centre | Orient. | Notes |
|---|---|---|---|---|---|---|
| U11–U20 | DRAM | 10.7 × 12 | same X as U1–U10 | 22.0 | portrait | mirror of the front DRAM row |
| U-PMIC | Power Management IC | BGA/QFN, ~6.5 × 6.5 | 66.5 | 19.5 | square | directly behind the RCD |
| L1–L3 | Buck inductors | molded, ~3.6 × 3.0 | 60.5 / 66.5 / 72.5 | 10.5 | — | one per PMIC switching rail |
| — | Bulk / input caps | larger MLCC / polymer | 58–75 | 14–15 | — | VIN_BULK hold-up + rail bulk |
| — | Decoupling MLCCs | 0402/0201 | clustered | mirror front | — | |

---

## 6. Capacity variants (same placement, different DRAM die)

The agent places **one** layout; capacity is set by the DRAM die chosen for the 20 package sites.

| Capacity | Organisation | DRAM die | Package style | Notes |
|---|---|---|---|---|
| 32 GB | 1Rx4 | 16 Gb | single-die (SDP) | 20 sites, single rank |
| 64 GB | 2Rx4 | 16 Gb | dual-die (DDP / 2H) | the photographed module |
| 96 GB | 2Rx4 | 24 Gb | DDP / monolithic | "non-binary" density die |
| 128 GB | 2Rx4 | 32 Gb (or 16 Gb 3DS-4H) | monolithic or 3DS-TSV | highest single-die or stacked |
| 256 GB | 4Rx4 | 16 Gb | 3DS 4H TSV | taller stacks, same footprint |

x8 variants (e.g. 16 GB 1Rx8, 32 GB 2Rx8) use the same outline but fewer/x8 DRAM packages; the logic cluster is unchanged. The package body for higher densities/3DS gets slightly thicker (taller in Z), not wider — keep the same X,Y footprint.

---

## 7. Per-component appearance and placement detail

**DRAM (U1–U20).** Tall, near-black epoxy FBGA packages with a laser-etched vendor marking (the photo reads `SEC 325 / K4RAH08…` for Samsung). Body ≈ 10.7 mm wide, ≈ 12 mm tall, **portrait** (long axis vertical), 0.75–0.80 mm ball pitch (FBGA-96 for x4). They form two even rows of five, pitch ≈ 11 mm, filling the upper field on both faces. Leave the centre gap (X ≈ 58–75) for the RCD. Place a small cluster of decoupling caps in the strip just below each DRAM (Y ≈ 5–13).

**RCD (U-RCD).** The largest logic chip, a square flip-chip BGA ≈ 13 × 13 mm, matte black. It must sit on the board centre line between the two DRAM groups (X ≈ 64–67) so its fly-by CA/CK traces reach both halves with matched length. In the photo its `Rambus DDR5RCD1-G1E1` marking peeks out from under the label.

**PMIC (U-PMIC).** A ~6–7 mm square BGA/QFN (e.g. Rambus PMIC5000/5010, Renesas P8911, MPS, Richtek RTQ5119). It converts the 12 V VIN_BULK rail. Place it **back-centre, directly behind the RCD**, so its switching rails feed the central power planes with the shortest path. Surround it with its inductors and bulk caps.

**SPD Hub (U-SPD).** Small (~3 mm) QFN/BGA, e.g. SPD5118-class, with an integrated temperature sensor and I3C sideband. Place it in the lower-centre band near the sideband edge pins (X ≈ 75–78, Y ≈ 6–8).

**Temperature sensors (TS0/TS1).** Tiny WLCSP, ~1.6 × 2.0 mm, two of them, placed roughly symmetric about the centre (here X ≈ 40 and X ≈ 93) so each reads one thermal half of the module. Keep them in the open lower band, away from the hottest DRAM cores but representative of them.

**Power inductors (L1–L3).** Molded metal-alloy chokes, ~3–4 mm square, low and shiny. One per PMIC buck output (VDD, VDDQ, and the third rail). Group them tight against the PMIC on the back.

**Bulk / input capacitors.** A handful of larger MLCC (0805/1206) or polymer caps next to the PMIC for VIN_BULK hold-up and per-rail output bulk.

**Decoupling MLCCs.** The dominant passive by count — small tan/grey blocks (0402, 0201, often 01005). Densest in a grid **around the RCD** (the cap array clearly visible in the photo centre) and in a small cluster beneath every DRAM. Budget ~150–300 across both faces. These require fine-pitch SMT placement.

**Series / termination resistors.** 0201 networks on the RCD's CA/CK outputs (fly-by termination, DDR5 uses on-die termination at the DRAM) and pull-ups on the sideband (HSCL/HSDA). Place along the RCD-to-DRAM routing channels.

**Label and silkscreen.** A white rectangular sticker (~40 × 16 mm) in the lower-centre/left carrying vendor, capacity/organisation, speed bin, and part/serial barcodes that must match the SPD contents. It can overlap centre logic but must stay clear of the gold fingers (Y > 4 mm). Add reference designators, a pin-1/orientation mark, and the JEDEC raw-card ID in silkscreen.

**Fiducials.** Two are already in the DXF near the bottom corners; treat them as global pick-and-place references and do not cover them.

---

## 8. Connectivity hints (so parts are placed by function, not just by coordinate)

- **RCD** central → matched-length fly-by CA/CK to U1–U5 (left) and U6–U10 (right) and their back-side mirrors.
- **PMIC** behind RCD → VIN_BULK comes from the 12 V edge pins; route its VDD/VDDQ outputs into the central power planes feeding all DRAM and the RCD.
- **SPD hub + TS + PMIC** all share the **I3C sideband**; keep them on a short common bus toward the sideband edge pins.
- **DRAM** data/strobe (DQ/DQS) route straight down to the nearest finger group; the two 40-bit sub-channels split left/right of the key.

---

### Quick-reference summary

20 DRAM (10/side, portrait, upper field) · 1 RCD (front centre) · 1 PMIC (back centre, behind RCD) · 1 SPD hub + 2 temp sensors (front, lower band) · 2–3 inductors + bulk caps (back, by PMIC) · dense decoupling everywhere · label + silkscreen lower-centre · gold fingers and notches kept clear. Swap the DRAM die (16/24/32 Gb, mono/DDP/3DS) to move between 64, 96 and 128 GB without changing placement.
