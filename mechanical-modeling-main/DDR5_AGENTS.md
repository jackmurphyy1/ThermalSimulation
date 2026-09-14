# DDR5 RDIMM PCB Population Agent Instructions

## Purpose

Create a visually realistic DDR5 ECC Registered DIMM (RDIMM) using the supplied DXF board outline. The goal is an accurate-looking mechanical/visual representation, not a manufacturable electrical PCB layout. The populated board should resemble a Samsung-style DDR5 server RDIMM, including the PCB, gold edge fingers, DRAM packages, RCD, PMIC, SPD hub, thermal sensors, dense passive components, label, tooling holes, and silkscreen details.

The supplied DXF outline represents the DDR5 base RDIMM mechanical envelope and should be used as the authoritative PCB boundary.

---

## Coordinate System and Units

Use millimeters for all geometry.

Set the coordinate origin at the lower-left corner of the PCB outline.

Nominal board dimensions:

```text
PCB width X: 133.35 mm
PCB height Y: 31.25 mm
PCB thickness: approximately 1.27 mm
Maximum assembled module thickness: approximately 5.57 mm
```

The bottom edge is the connector edge. The gold fingers are along this bottom edge. The central key notch is near the bottom center. The top edge has rounded corners. The left and right sides include retention notches.

---

## Visual Style Target

The finished board should look like a real DDR5 ECC Registered server memory module:

```text
Green solder-mask PCB
Metallic gold edge contacts
Black DRAM ICs with gray markings
Large white product label on the front
Central register/clock driver IC
Upper-center power-management region
Dense tan MLCC capacitors and small black resistors
Round tooling/test holes near lower corners
White silkscreen reference designators
Subtle copper/via/trace texture
```

Do not make it look like a consumer UDIMM or gaming DIMM. It should look like a server RDIMM.

---

## High-Level Placement Zones

Divide the front side into these horizontal bands:

```text
Y = 0.0 to 4.0 mm      Gold edge connector fingers
Y = 4.0 to 7.0 mm      Dense passive / decoupling strip
Y = 7.0 to 18.0 mm     Lower DRAM row, label, central ICs
Y = 18.0 to 29.5 mm    Upper DRAM row, PMIC/SPD/power region
Y = 29.5 to 31.25 mm   Top margin and rounded PCB edge
```

Divide the X direction into these functional zones:

```text
X = 0 to 63 mm          Left memory array half
X = 63 to 70 mm         Center key / register / PMIC zone
X = 70 to 133.35 mm     Right memory array half
```

The layout should be approximately symmetric left-to-right around the central region, but the white label and detailed support components should break perfect symmetry.

---

## PCB Body

Create a green FR-4 PCB following the supplied DXF outline.

Requirements:

```text
Color: medium/dark solder-mask green
Thickness: 1.27 mm nominal
Use the exact supplied DXF perimeter when possible
Preserve rounded top corners
Preserve central connector key notch
Preserve side retention notches
```

Add subtle detail:

```text
Fine darker-green traces around DRAM packages
Small circular vias near memory ICs and center ICs
Slightly lighter exposed FR-4 edge color on board edges and notches
Do not overpopulate traces; they should read as texture, not a full electrical design
```

---

## Gold Edge Connector Fingers

DDR5 RDIMM uses a dense edge connector. For this visual model, create gold fingers along the bottom edge, split by the central key notch.

The mechanical drawing gives approximate connector-bank lengths:

```text
Left contact bank length: approximately 62.90 mm
Right contact bank length: approximately 57.80 mm
Central key/separation region: approximately X = 64 to 70 mm
```

Placement instruction:

```text
Left bank:  X ≈ 4.0 to 63.0 mm
Right bank: X ≈ 70.0 to 128.5 mm
Finger height: 3.1 to 3.5 mm
Finger width: 0.45 to 0.60 mm
Visual pitch: approximately 0.85 mm
Color: metallic gold
```

Each finger should be a narrow gold rectangle with a darker bevel/outline. Add a slightly darker chamfered or shadowed region near the key notch, especially on the right side of the key, to match the appearance of real DDR5 modules.

---

## DRAM Memory Packages

### Package Appearance

Each DRAM package should be a black rectangular IC.

Approximate dimensions:

```text
Width: 7.5 to 8.5 mm
Height: 10.0 to 11.0 mm
Thickness above PCB: 0.7 to 1.0 mm for normal packages
Color: matte black or charcoal
```

Visual details:

```text
Small silver/gray dots or lead impressions along left and right vertical edges
Light gray laser markings on top surface
Optional small QR/DataMatrix-like square on selected packages
Subtle bevel around package perimeter
```

Use plausible Samsung-like markings such as:

```text
SEC 325
K4RAH04
5YB8BCK
```

Exact markings are not required. The purpose is visual realism.

---

## 64GB 2Rx4 RDIMM DRAM Population

For the 64GB version, create a realistic 2Rx4 DDR5 ECC RDIMM visual population.

Use:

```text
Visible front-side DRAM ICs: 20
Upper row: 10 ICs
Lower row: 10 ICs
Left half: 10 ICs total
Right half: 10 ICs total
Assume another 20 mirrored DRAMs on the back side for a full 3D model
```

### Suggested Front-Side DRAM Coordinates

Use package size approximately:

```text
8.0 mm wide x 10.2 mm high
```

Upper-left row:

```text
Y: 19.0 to 29.0 mm
X centers: 7.5, 18.0, 28.5, 39.0, 49.5 mm
```

Lower-left row:

```text
Y: 8.0 to 18.0 mm
X centers: 7.5, 18.0, 28.5, 39.0, 49.5 mm
```

Upper-right row:

```text
Y: 19.0 to 29.0 mm
X centers: 80.0, 90.5, 101.0, 111.5, 122.0 mm
```

Lower-right row:

```text
Y: 8.0 to 18.0 mm
X centers: 80.0, 90.5, 101.0, 111.5, 122.0 mm
```

Leave the central region mostly open for support ICs:

```text
Central gap: approximately X = 58 to 76 mm
```

A large white label may cover much of the lower-left DRAM row. If creating a front visual like the reference photo, place the lower-left DRAMs but allow the label to cover them partially or fully.

---

## 128GB RDIMM DRAM Population

Create one of two 128GB variants depending on requested style.

### Variant A: Samsung-Style 128GB 4Rx4 / 2S2Rx4 Visual Variant

Use this as the default 128GB variant for a Samsung-photo-inspired model.

Instructions:

```text
Use the same 20 visible front-side DRAM package locations as the 64GB version
Use another 20 mirrored DRAM packages on the back side for a full 3D model
Make the DRAM packages appear slightly thicker or stacked
Package thickness: 1.1 to 1.4 mm
Add subtle second-layer shadow, double bevel, or stacked-package seam
Use denser small-passive population than the 64GB version
Label the module as 128GB 4Rx4 or 128GB 4Rx4 / 2S2Rx4
```

### Variant B: Newer 128GB 2Rx4 Monolithic-DRAM Visual Variant

Use this only if specifically requested.

Instructions:

```text
Use the same 20 visible front-side DRAM package locations
Use another 20 mirrored DRAM packages on the back side for a full 3D model
Do not make DRAMs visibly stacked
Use normal DRAM package thickness, 0.7 to 1.0 mm
Label the module as 128GB 2Rx4 DDR5 ECC RDIMM
Use newer-looking high-density DRAM markings
```

---

## Center Control and Power Components

### Registering Clock Driver / RCD

Place one central Registering Clock Driver IC. This is one of the most important visible RDIMM-specific components.

Approximate placement:

```text
Component: RCD / Registering Clock Driver
Package type: black rectangular IC
Size: 6.0 mm wide x 9.0 mm high
Location: X = 66.5 to 73.0 mm, Y = 9.0 to 18.0 mm
Orientation: vertical rectangle
Color: black/dark gray
Marking: “RCD”, “DDR5 RCD”, or plausible vendor-like text
```

Add fine-pitch lead dots or BGA-like perimeter detail. This component should sit just above the connector key area and slightly right of center, similar to the reference image.

---

### PMIC / Power Management IC

Place the PMIC in the upper-center area, above or slightly left of the RCD.

Approximate placement:

```text
Component: PMIC
Package type: small square or rectangular black IC
Size: 4.0 x 4.0 mm to 4.5 x 5.0 mm
Location: X = 63.5 to 68.5 mm, Y = 22.0 to 27.0 mm
Color: black/dark gray
Marking: “PMIC”
```

Surround it with larger capacitors, small resistors, and possible ferrites/inductors.

---

### SPD Hub

Place a small SPD Hub IC in the upper-center region near the PMIC.

Approximate placement:

```text
Component: SPD Hub
Package type: small black square or rectangle
Size: 3.0 x 3.0 mm to 3.5 x 4.0 mm
Location: X = 70.0 to 74.5 mm, Y = 22.0 to 26.5 mm
Color: black
Marking: “SPD”
```

The SPD Hub should be visually smaller than the PMIC and much smaller than the RCD.

---

### Discrete Temperature Sensors

Place two small external temperature-sensor ICs, one near each DRAM array.

Approximate placements:

```text
Left temperature sensor:
  Size: 2.0 x 2.0 mm
  Location: X ≈ 24 to 30 mm, Y ≈ 17.5 to 20.0 mm
  Marking: “TS”

Right temperature sensor:
  Size: 2.0 x 2.0 mm
  Location: X ≈ 103 to 109 mm, Y ≈ 17.5 to 20.0 mm
  Marking: “TS”
```

These should be subtle and should not visually dominate the board.

---

## Passive Components and Power Network

### DRAM Decoupling Capacitors

Place many small tan/cream MLCC capacitors around the DRAM packages and along the lower passive strip.

Visual style:

```text
Package size: 0.6 x 0.3 mm to 1.2 x 0.6 mm
Color: tan/cream body with silver end caps
Orientation: mix of horizontal and vertical
Density: high
```

Locations:

```text
Dense strip along Y = 5.0 to 7.0 mm across most of the module, except at the key notch
Between upper and lower DRAM rows around Y = 17.5 to 19.0 mm
Around the left and right margins near side notches
Around PMIC, SPD Hub, and RCD in the central region
Near each DRAM package edge
```

The bottom passive strip just above the gold fingers is a major visual feature and should be clearly represented.

---

### Resistors and Small Black Passives

Mix small black resistors among the MLCCs.

Visual style:

```text
Package size: 0.6 x 0.3 mm to 1.0 x 0.5 mm
Color: black/dark charcoal
Quantity: fewer than tan capacitors
```

Locations:

```text
Intermixed with the lower passive strip
Near RCD and PMIC
Between DRAM packages
Near side notches and small ICs
```

---

### Larger PMIC Power Components

The upper-center area should look like a power-management cluster.

Add:

```text
4 to 8 larger MLCC capacitors:
  Size: 1.6 x 0.8 mm to 2.0 x 1.2 mm
  Color: tan/cream
  Location: X = 61 to 76 mm, Y = 22 to 29 mm

2 to 4 ferrites or inductors:
  Size: 2.0 x 1.5 mm to 3.0 x 2.0 mm
  Color: dark gray or metallic gray
  Location: near PMIC in the upper-center region
```

Keep all power components within the maximum assembled module thickness envelope.

---

## Product Label

Place one large white product label on the front side, covering much of the lower-left center area.

Approximate geometry:

```text
Size: approximately 50 mm wide x 10 mm high
Location: X = 11 mm to 62 mm, Y = 11.0 mm to 20.5 mm
Corner radius: approximately 1.0 mm
Color: white or slightly off-white
```

### 64GB Label Text

Use text similar to:

```text
SAMSUNG
DDR5 ECC RDIMM
64GB 2Rx4 PC5-4800B
M321R8GA0BB0-CQKZJ
1.1V
```

### 128GB Samsung-Style Label Text

Use text similar to:

```text
SAMSUNG
DDR5 ECC RDIMM
128GB 4Rx4 PC5-4800B
M321RAGA0B20-CWK
1.1V
```

### Label Graphics

Add the following visual elements:

```text
Barcode on left-lower portion of label
QR/DataMatrix block on right side of label
CE-like and UKCA-like regulatory marks near center-right
Small circular certification mark
Tiny serial number and manufacturing text
```

The text does not need to be readable at all zoom levels, but it should look plausibly printed.

---

## Silkscreen and Board Markings

Add subtle white silkscreen markings:

```text
Reference designators: C101, C102, R42, U1, U2, U3, TS1, TS2
Small pin-1 dots near ICs
Tiny component outlines for small ICs and passives
Optional “DDR5 RDIMM” or board revision text near the central region
Small polarity marks where appropriate
```

Do not make silkscreen oversized. It should be present but secondary.

---

## Mechanical and Edge Features

### Tooling / Test Holes

Place two small round holes near the lower-left and lower-right corners.

Approximate placements:

```text
Left hole:
  Center: X ≈ 2.8 to 3.5 mm, Y ≈ 4.0 to 5.0 mm
  Diameter: 1.4 to 1.8 mm
  Use dark center with pale/gold annular ring

Right hole:
  Center: X ≈ 130.0 to 131.0 mm, Y ≈ 4.0 to 5.0 mm
  Diameter: 1.4 to 1.8 mm
  Use dark center with pale/gold annular ring
```

### Side Retention Notches

Preserve the left and right side retention notches from the DXF. Add nearby small passives and exposed edge color to make them visually consistent with a real module.

---

## Back-Side Population

If creating a full 3D model, populate the back side.

### 64GB 2Rx4

```text
Back side DRAMs: 20 packages mirrored from front
Back side passives: medium density
Back side label: optional smaller serial/regulatory label
RCD/PMIC/SPD: generally keep primary visual placement on front side unless exact two-sided modeling is desired
```

### 128GB 4Rx4 / 2S2Rx4

```text
Back side DRAMs: 20 packages mirrored from front
DRAMs should appear slightly thicker or stacked, matching front-side visual treatment
Back side passives: high density
Back side label: optional smaller serial/regulatory label
```

### 128GB Monolithic 2Rx4

```text
Back side DRAMs: 20 normal packages mirrored from front
Normal package thickness
Back side passives: medium to high density
Back side label: optional smaller serial/regulatory label
```

---

## Approximate Component Summary

| Component | Qty, front side | Approximate size | Approximate location |
|---|---:|---:|---|
| PCB body | 1 | 133.35 x 31.25 x 1.27 mm | Full DXF outline |
| Gold fingers | Dense row, split by key | 0.5 x 3.3 mm each | Bottom edge |
| DRAM packages, 64GB | 20 front, 20 back | 8.0 x 10.2 x 0.7-1.0 mm | Two rows, left and right |
| DRAM packages, 128GB 4Rx4 | 20 front, 20 back | 8.0 x 10.2 x 1.1-1.4 mm | Same DRAM locations |
| RCD | 1 | 6 x 9 mm | X ≈ 66.5-73, Y ≈ 9-18 |
| PMIC | 1 | 4.0-4.5 mm square | X ≈ 63.5-68.5, Y ≈ 22-27 |
| SPD Hub | 1 | 3.0-3.5 mm square | X ≈ 70-74.5, Y ≈ 22-26.5 |
| Temperature sensors | 2 | 2 x 2 mm | Left/right thermal zones |
| Large PMIC passives | 8-14 | 1.6-3.0 mm | Around PMIC |
| MLCC capacitors | 80-150 | 0.6-1.2 mm | Bottom strip, DRAMs, center |
| Resistors | 30-80 | 0.6-1.0 mm | Mixed with capacitors |
| White product label | 1 | 50 x 10 mm | X ≈ 11-62, Y ≈ 11-20.5 |
| Tooling/test holes | 2 | Ø1.4-1.8 mm | Lower left and lower right corners |

---

## Implementation Priorities

If time or modeling resolution is limited, prioritize the following in order:

1. Accurate DXF board outline and central key notch.
2. Dense gold connector fingers split by the key notch.
3. Two-row DRAM population on the left and right halves.
4. Large white Samsung-style product label.
5. Central RCD and upper-center PMIC/SPD/power cluster.
6. Dense lower passive strip above the gold fingers.
7. Tooling holes and side notches.
8. Fine silkscreen, trace, via, and package-marking details.

---

## Final Output Expectations

The agent should generate a realistic populated DDR5 ECC RDIMM visual model using the supplied DXF outline.

For the 64GB version, the module should be labeled:

```text
64GB 2Rx4 DDR5 ECC RDIMM
```

For the 128GB Samsung-style version, the module should be labeled:

```text
128GB 4Rx4 / 2S2Rx4 DDR5 ECC RDIMM
```

The 128GB 4Rx4 version should use the same general component placement as the 64GB version, but should appear slightly denser and more complex, with thicker or subtly stacked DRAM packages and somewhat denser passive population.

This document is intended as an instruction file for an AI/CAD/3D-modeling agent. It is not a JEDEC-complete mechanical drawing, not a PCB layout file, and not a verified manufacturing specification.
