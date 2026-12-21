![Softimage XSI Importer for Maya](icons/splash.png)

# Softimage XSI Importer for Autodesk Maya (`.emdl`, `.xsi`, `.scn`)

Zero-Softimage-install importer and headless `mayapy` batch converter for **Autodesk Maya 2024–2027 (Python 3.11)**.

Built on the Blender-independent core parser from [Tzeentchnet/Blender_XSI](https://github.com/Tzeentchnet/Blender_XSI) (GPL-3.0-or-later), extended with full **Softimage|XSI 5.x `.emdl`** support:

* Inline-GUID `Contents` binary object streams (`LDME` / `SD3B` / `DREF` / `cnum32` compact GUIDs)
* `HSMB1010` / `HSMC7010` polygon mesh topology & vertices
* `RPVU9010` / `CCLP3010` per-corner UV projections
* `StaticKineState` (`FSRT1010` / `ATOR`) exact bind-pose transforms
* Clean **Shadow Bone** skeleton detection (`Shadow_*` / `Layers.Shadow_Bones`, filtering out animator control rigs & `_OffsetParent` / `_OffsetCns` helper nulls in `shadow_only` mode)
* Exact `Envelope_Weights` transfer into Maya `skinCluster` (including automatic cross-model `ExternalConnections` rig discovery!)
* ASCII `dotXSI` (`.xsi`) and native `.scn` support

---

## Installation (Maya 2024–2027)

### Drag-and-Drop Installer (Recommended)
1. Clone or download this repository anywhere on disk.
2. Open **Autodesk Maya** (2024–2027).
3. Drag and drop **`install.py`** directly into Maya's 3D viewport.
4. Click **Install Now** on the splash installer window:
   * Registers `%USERPROFILE%\Documents\maya\modules\maya_xsi_importer.mod`
   * Loads & auto-loads `xsi_translator.py` (adds **Softimage XSI** to `File > Import...`)
   * Adds an **XSI** button to your currently active Maya shelf
   * Activates immediately — no Maya restart required.

---

## Usage Inside Maya GUI

### Option A: Shelf Button / Importer Dialog
Click the **XSI** shelf button or run in Maya's **Python** Script Editor:

```python
import maya_xsi
maya_xsi.show_ui()
```

### Option B: Native `File > Import...`
1. Ensure `xsi_translator.py` is loaded in **Windows > Settings/Preferences > Plug-in Manager** (done automatically by `install.py`).
2. Use **File > Import...** and choose any `.emdl`, `.xsi`, or `.scn` file.
   * If a mesh `.emdl` references an external rig `.emdl` via `ExternalConnections`, the importer automatically searches sibling / `_Animation` folders, imports the **Shadow Bones**, and binds the Maya `skinCluster` with exact vertex weights.

### Option C: Python API
```python
import maya_xsi

opts = maya_xsi.ImportOptions(
    scale=10.0,                 # 10.0 = XSI decimeters -> Maya cm; 1.0 = raw XSI units
    rig_mode="shadow_only",     # "shadow_only" | "full" | "meshes_only"
    use_bind_pose=True,         # Use StaticKineState bind transforms
    import_skinning=True,       # Create skinCluster + transfer exact weights
    auto_load_external_rig=True,
    rig_file=None,              # Optional explicit rig .emdl path
)
res = maya_xsi.import_xsi(r"C:\path\to\character_mesh.emdl", opts)
```

---

## Headless Batch Conversion (`mayapy.exe`)

Convert a single file or a whole directory to `.fbx`, `.ma`, and/or `.mb` without opening Maya's UI:

```powershell
# Convert a folder of .emdl/.xsi/.scn assets to FBX + Maya ASCII
& "C:\Program Files\Autodesk\Maya2026\bin\mayapy.exe" `
    "path\to\maya_xsi_importer\scripts\batch_convert_xsi.py" `
    "path\to\Assets" `
    --out "path\to\Exports" `
    --format fbx ma `
    --rig-mode shadow_only `
    --scale 10.0

# Explicit rig + mesh pair
& "C:\Program Files\Autodesk\Maya2026\bin\mayapy.exe" `
    "path\to\maya_xsi_importer\scripts\batch_convert_xsi.py" `
    "path\to\character_mesh.emdl" `
    --rig "path\to\character_rig.emdl" `
    --out "path\to\Exports" `
    --format fbx
```

---

## License & Attribution

Licensed under **GPL-3.0-or-later** (see [LICENSE](LICENSE) and [NOTICE](NOTICE)).
Core `.xsi` and `.scn` binary parsing is adapted from [Tzeentchnet/Blender_XSI](https://github.com/Tzeentchnet/Blender_XSI) and Alex Doss's `native_scn` reader (Silica).
