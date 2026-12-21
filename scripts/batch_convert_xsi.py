# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless batch converter for Softimage XSI (.emdl, .xsi, .scn) -> Maya (.ma/.mb) and FBX (.fbx).

Run with Autodesk Maya's `mayapy.exe` (Maya 2024–2027). Zero Softimage installation required.

Examples:
    mayapy.exe batch_convert_xsi.py "J:\\path\\to\\Assets" --out "D:\\exports" --format fbx ma
    mayapy.exe batch_convert_xsi.py "hero_mesh.emdl" --rig "hero_rig.emdl" --out "D:\\exports" --format fbx
    mayapy.exe batch_convert_xsi.py "Assets" --recursive --rig-mode shadow_only --scale 10.0 --out "D:\\exports"
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

SUPPORTED_EXTS = {".emdl", ".xsi", ".scn"}


def _collect_inputs(input_path: Path, recursive: bool) -> list[Path]:
    if input_path.is_file():
        return [input_path]
    if not input_path.is_dir():
        raise FileNotFoundError(f"Input path does not exist: {input_path}")
    it = input_path.rglob("*") if recursive else input_path.iterdir()
    files = [p for p in it if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS]
    return sorted(files)


def _configure_fbx(cmds, mel) -> None:
    if not cmds.pluginInfo("fbxmaya", query=True, loaded=True):
        cmds.loadPlugin("fbxmaya")
    # Standard Maya FBX export settings preserving skeletons, skinning, smoothing groups, and UVs
    mel.eval("FBXResetExport;")
    mel.eval("FBXExportSkins -v true;")
    mel.eval("FBXExportShapes -v true;")
    mel.eval("FBXExportSmoothingGroups -v true;")
    mel.eval("FBXExportSmoothMesh -v false;")
    mel.eval("FBXExportInputConnections -v true;")
    mel.eval("FBXExportInAscii -v false;")
    mel.eval("FBXExportUpAxis y;")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Batch-convert Softimage XSI (.emdl, .xsi, .scn) files to FBX / Maya (.ma / .mb) via mayapy."
    )
    parser.add_argument("input", help="Input .emdl/.xsi/.scn file or directory")
    parser.add_argument("--out", "-o", required=True, help="Output directory")
    parser.add_argument(
        "--format", "-f",
        nargs="+",
        choices=["fbx", "ma", "mb"],
        default=["fbx"],
        help="Output format(s) (default: fbx)",
    )
    parser.add_argument("--recursive", "-r", action="store_true", help="Recursively scan input directory")
    parser.add_argument("--rig", default=None, help="Optional explicit rig .emdl/.xsi/.scn to load before each asset")
    parser.add_argument(
        "--rig-mode",
        choices=["shadow_only", "full", "meshes_only"],
        default="shadow_only",
        help="Which skeleton nodes to keep (default: shadow_only)",
    )
    parser.add_argument("--scale", type=float, default=10.0, help="Scale factor (default: 10.0 = XSI dm -> Maya cm)")
    parser.add_argument("--joint-radius", type=float, default=1.5, help="Maya joint display radius in cm (default: 1.5)")
    parser.add_argument("--no-bind-pose", action="store_true", help="Use current local pose instead of StaticKineState bind pose")
    parser.add_argument("--no-skinning", action="store_true", help="Skip creating Maya skinClusters")
    parser.add_argument("--no-auto-rig", action="store_true", help="Disable auto-loading referenced external rig .emdl")
    parser.add_argument("--no-uvs", action="store_true", help="Skip UV import")
    parser.add_argument("--no-materials", action="store_true", help="Skip material import")
    parser.add_argument("--no-animation", action="store_true", help="Skip F-curve animation import")
    args = parser.parse_args(argv)

    input_path = Path(args.input).resolve()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    files = _collect_inputs(input_path, args.recursive)
    if not files:
        print(f"[batch_convert_xsi] No .emdl/.xsi/.scn files found in {input_path}")
        return 1

    print(f"[batch_convert_xsi] Initializing Maya standalone for {len(files)} file(s)...")
    import maya.standalone
    maya.standalone.initialize(name="python")
    import maya.cmds as cmds
    import maya.mel as mel
    from maya_xsi.builder import ImportOptions, import_xsi

    want_fbx = "fbx" in args.format
    if want_fbx:
        _configure_fbx(cmds, mel)

    opts = ImportOptions(
        scale=args.scale,
        rig_mode=args.rig_mode,
        use_bind_pose=not args.no_bind_pose,
        import_skinning=not args.no_skinning,
        auto_load_external_rig=not args.no_auto_rig,
        rig_file=args.rig,
        import_uvs=not args.no_uvs,
        import_materials=not args.no_materials,
        import_animation=not args.no_animation,
        joint_radius=args.joint_radius,
    )

    ok_count = 0
    fail_count = 0
    base_dir = input_path if input_path.is_dir() else input_path.parent

    try:
        for idx, fpath in enumerate(files, start=1):
            rel = fpath.relative_to(base_dir)
            dest_stem = (out_dir / rel).with_suffix("")
            dest_stem.parent.mkdir(parents=True, exist_ok=True)
            print(f"[{idx}/{len(files)}] {rel} ...")
            try:
                cmds.file(new=True, force=True)
                res = import_xsi(str(fpath), opts)
                print(
                    f"    imported: meshes={len(res.meshes)}, joints={len(res.joints)}, "
                    f"skinClusters={len(res.skin_clusters)}, materials={len(res.materials)}"
                    + (f", auto_rig={[Path(r).name for r in res.external_rigs_loaded]}" if res.external_rigs_loaded else "")
                )
                for w in res.warnings:
                    print(f"    WARN: {w}")

                if "ma" in args.format:
                    out_ma = str(dest_stem.with_suffix(".ma"))
                    cmds.file(rename=out_ma)
                    cmds.file(save=True, type="mayaAscii", force=True)
                    print(f"    saved: {out_ma}")
                if "mb" in args.format:
                    out_mb = str(dest_stem.with_suffix(".mb"))
                    cmds.file(rename=out_mb)
                    cmds.file(save=True, type="mayaBinary", force=True)
                    print(f"    saved: {out_mb}")
                if want_fbx:
                    out_fbx = str(dest_stem.with_suffix(".fbx")).replace("\\", "/")
                    mel.eval(f'FBXExport -f "{out_fbx}";')
                    print(f"    saved: {out_fbx}")
                ok_count += 1
            except Exception:
                fail_count += 1
                print(f"    ERROR converting {fpath}:")
                traceback.print_exc()
    finally:
        try:
            maya.standalone.uninitialize()
        except Exception:
            pass

    print(f"[batch_convert_xsi] Done: {ok_count} succeeded, {fail_count} failed.")
    return 0 if fail_count == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
