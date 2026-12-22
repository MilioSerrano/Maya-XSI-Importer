![Softimage XSI Importer for Maya](icons/splash.png)

# Softimage XSI Importer for Autodesk Maya (`.emdl`, `.xsi`, `.scn`)

Zero-Softimage-install importer and headless `mayapy` batch converter for **Autodesk Maya 2024–2027 (Python 3.11)**.

Built on the Blender-independent core parser from [Tzeentchnet/Blender_XSI](https://github.com/Tzeentchnet/Blender_XSI) (GPL-3.0-or-later), extended with full **Softimage|XSI 5.x–6.x `.emdl`** support:

* Inline-GUID `Contents` binary object streams (`LDME` / `SD3B` / `DREF` / `cnum32` compact GUIDs)
* `HSMB1010` / `HSMC7010` polygon mesh topology & vertices
* `RPVU9010` / `CCLP3010` per-corner UV projections (preserving chained polygon node-slot order)
* `StaticKineState` (`FSRT1010` / `ATOR`) exact bind-pose transforms
* Clean **Shadow Bone** skeleton detection (`Shadow_*` / `Layers.Shadow_Bones`, filtering out animator control rigs & `_OffsetParent` / `_OffsetCns` helper nulls in `shadow_only` mode)
* Exact `Envelope_Weights` transfer into Maya `skinCluster` (including automatic cross-model `ExternalConnections` rig discovery!)
* Multi-material polygon cluster assignments & automatic texture path retrieval (remaps relocated studio drive paths via relative ancestor matching + alternate extension fallback `.tga` → `.jpg`/`.png`/`.dds`, wiring Diffuse, Specular, Normal/Bump, and Illumination maps in Maya and storing original paths on `xsiSourceTextures`)
* ASCII `dotXSI` (`.xsi`) and native `.scn` support

---

## Example Import in Maya

![Softimage XSI .emdl imported into Maya with auto-loaded rig, skinCluster, clean UVs, and auto-linked textures](icons/mayacapturedXSI_uvs.png)

---

## Installation (Maya 2024–2027)

### Drag-and-Drop Installer (Recommended)
1. Clone or download this repository anywhere on disk.
2. Open **Autodesk Maya** (2024–2027).
3. Drag and drop **`install.py`** directly into Maya's 3D viewport.
4. Click **Install Now** on the splash installer window:
   * Registers `%USERPROFILE%\Documents\maya\modules\maya_xsi_importer.mod`
   * Loads & auto-loads `xsi_translator.py` (enables **drag-and-drop import** into the Maya viewport and adds **Softimage XSI** to `File > Import...`)
   * Adds an **XSI** button to your currently active Maya shelf
   * Activates immediately — no Maya restart required.

---

## Usage Inside Maya GUI

### Option A: Drag & Drop Directly into the Maya Viewport (Fastest — No UI Needed)
Once installed (`xsi_translator.py` loaded), simply **drag and drop any `.emdl`, `.xsi`, or `.scn` file from Explorer directly into Maya's 3D viewport**.
* No need to open the importer UI or `File > Import...`
* Uses the default settings (`scale=10.0`, `shadow_only` skeleton, bind pose, UVs, materials, and skinning)
* If a mesh `.emdl` references an external rig `.emdl` via `ExternalConnections`, it automatically searches sibling / `_Animation` folders, imports the **Shadow Bones**, and binds the Maya `skinCluster` with exact vertex weights.

### Option B: Native `File > Import...`
1. Ensure `xsi_translator.py` is loaded in **Windows > Settings/Preferences > Plug-in Manager** (done automatically by `install.py`).
2. Use **File > Import...** and choose any `.emdl`, `.xsi`, or `.scn` file.

![Maya Plug-in Manager showing xsi_translator.py loaded and set to Auto load](docs/plugin_manager.png)

### Option C: Shelf Button / Importer Dialog (Custom Options)
When you want to customize scale, rig mode (`Shadow Bones Only`, `Full Rig`, `Meshes Only`), or pick an explicit external rig file, click the **XSI** shelf button or run in Maya's **Python** Script Editor (click **Help** inside the dialog anytime for an inline reference):

```python
import maya_xsi
maya_xsi.show_ui()
```

#### GUI Options Reference

| Section | Option | Default | Description |
| --- | --- | --- | --- |
| **Source Files** | **XSI File** | — | The Softimage `.emdl`, ASCII dotXSI `.xsi`, or `.scn` file to import. |
| **Source Files** | **Rig File** *(optional)* | *(blank)* | Explicit external rig file to load before skinning. Leave blank to auto-detect the referenced rig from `ExternalConnections` (or bind to matching joints already in the Maya scene). |
| **Skeleton & Scale** | **Skeleton Mode** | `Shadow Bones Only` | **Shadow Bones Only:** imports meshes + only the clean deforming shadow skeleton (filtering out XSI animator control rigs and `_OffsetParent`/`_OffsetCns` helper nulls; falls back to standard bones/deformers if no shadow rig is present).<br>**Full Rig + Shadow Bones:** imports the full Softimage hierarchy (bones as joints, control nulls/helpers as transforms).<br>**Meshes Only:** imports static geometry only, no joints. |
| **Skeleton & Scale** | **Scale Factor** | `10.0` | Uniform position multiplier. `10.0` converts Softimage decimeters (`1 unit = 10 cm`) to Maya centimeters; set `1.0` to keep raw XSI units. |
| **Skeleton & Scale** | **Joint Radius (cm)** | `1.50` | Viewport display radius of created Maya joints (visual only; does not affect skinning or transforms). |
| **Import Options** | **Import Skinning (skinCluster)** | On | Transfers Softimage `Envelope_Weights` onto a Maya `skinCluster` bound to matching joints. |
| **Import Options** | **Use StaticKineState / Bind Pose** | On | Places joints at their Softimage `StaticKineState` / envelope bind-pose transforms (writing bind rotation into `jointOrient` with zeroed `rotate`). Uncheck to use current local transforms instead. |
| **Import Options** | **Auto-Load External Rig .emdl** | On | If a mesh `.emdl` references deformer bones from a separate rig model that aren't in the Maya scene yet, automatically searches sibling / `_Animation` / parent folders for that rig `.emdl` and imports its skeleton first. |
| **Import Options** | **Import UVs** | On | Reconstructs per-corner UV projections (preserving chained polygon node-slot order), skips empty all-zero UV sets, and activates the primary UV set. |
| **Import Options** | **Import Materials & Textures** | On | Builds Maya shaders (`phong`/`blinn`/`lambert`), assigns per-cluster polygon materials, and auto-resolves embedded texture paths via relative ancestor matching + alternate extensions (`.tga`, `.jpg`, `.png`, `.dds`) for Diffuse, Specular, Normal/Bump, and Illumination maps. Stores original paths on each shader's `xsiSourceTextures` attribute. |
| **Import Options** | **Import F-Curve Animation** | On | Imports Softimage transform F-curves (translate, rotate, scale, visibility) as Maya keyframes and sets the playback range. |

### Option D: Python API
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
