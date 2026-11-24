# CAD Design Documentation: Mounting_Bracket_v4
* **Exported:** 2026-11-09 16:05:00
* **Active Units:** mm
* **Components:** 1 | **Bodies:** 1

---

## 1. User Parameters

| Name | Expression | Evaluated Value | Unit | Comment |
| :--- | :--- | :--- | :--- | :--- |
| `base_width` | `80 mm` | `80.00` | mm | Overall mounting footprint width |
| `base_depth` | `50 mm` | `50.00` | mm | Overall mounting footprint depth |
| `wall_thick` | `4.5 mm` | `4.50` | mm | Standard structural wall thickness |
| `hole_dia` | `6.5 mm` | `6.50` | mm | Clearance for M6 mounting bolts |
| `fillet_rad` | `wall_thick * 0.5` | `2.25` | mm | Half wall thickness for uniform stress |

## 2. Referenced Model Parameters

| Parameter | Parent Feature | Expression | Evaluated Value | Unit |
| :--- | :--- | :--- | :--- | :--- |
| `d14` | `Extrude_Vertical_Flange` | `45 mm` | `45.00` | mm |
| `d22` | `Hole_Center_Bore` | `12.0 mm` | `12.00` | mm |

---

## 3. Parametric Timeline

### Step 1: Sketch — `Base_Plate_Profile`
* **Status:** Active
* **Reference Plane:** `XY Construction Plane`
* **Geometry Summary:** 1 closed profile, 4 corner points, 0 text entities
* **Driving Dimensions:**
  * `d1` (Linear): `base_width` → **80.00 mm**
  * `d2` (Linear): `base_depth` → **50.00 mm**

![Base_Plate_Profile](images/step_01_Base_Plate_Profile.png)

---

### Step 2: Extrude — `Extrude_Base`
* **Status:** Active
* **Operation:** `NewBodyFeatureOperation` (New Body)
* **Profiles Selected:** 1
* **Extent Type:** One-Sided Distance
* **Distance:** `wall_thick` → **4.50 mm**
* **Taper Angle:** `0.0 deg`

---

### Step 3: Hole — `Mounting_Holes`
* **Status:** Active
* **Hole Type:** Counterbore
* **Diameter (`hole_dia`):** `6.50 mm`
* **Counterbore Diameter:** `11.00 mm` | **Counterbore Depth:** `3.00 mm`
* **Extent:** Through All
* **Tapped:** No

---

### Step 4: Fillet — `Corner_Fillets`
* **Status:** Active
* **Edge Sets:** 1 (4 edges total)
* **Radius:** `fillet_rad` → **2.25 mm**
* **Tangent Chain:** Enabled
