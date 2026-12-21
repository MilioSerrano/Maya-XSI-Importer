# SPDX-License-Identifier: GPL-3.0-or-later
"""Native Maya File Translator plugin for Softimage XSI (.emdl, .xsi, .scn).

Once loaded via Maya's Plug-in Manager (`xsi_translator.py`), you can import Softimage
assets directly from `File > Import...` with zero Softimage installation required.

Note: Maya's `MPxFileTranslator` lives in Python API 1.0 (`maya.OpenMayaMPx`), while the
underlying `maya_xsi.builder` uses API 2.0 (`maya.api.OpenMaya`) for fast mesh/skinning creation.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import maya.OpenMaya as om1
import maya.OpenMayaMPx as ompx

TRANSLATOR_NAME = "Softimage XSI"
SUPPORTED_EXTS = (".emdl", ".xsi", ".scn")


def _ensure_scripts_on_path(plugin_load_path: str | None = None) -> None:
    if plugin_load_path:
        scripts_dir = str(Path(plugin_load_path).resolve().parent / "scripts")
        if os.path.isdir(scripts_dir) and scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)


def _parse_options_string(options_str: str):
    from maya_xsi.builder import ImportOptions
    opts = ImportOptions()
    if not options_str:
        return opts
    for token in options_str.split(";"):
        token = token.strip()
        if "=" not in token:
            continue
        k, v = token.split("=", 1)
        k, v = k.strip(), v.strip()
        if k == "scale":
            opts.scale = float(v)
        elif k == "rigMode":
            opts.rig_mode = v
        elif k == "useBindPose":
            opts.use_bind_pose = v.lower() in ("1", "true", "yes")
        elif k == "importSkinning":
            opts.import_skinning = v.lower() in ("1", "true", "yes")
        elif k == "autoLoadExternalRig":
            opts.auto_load_external_rig = v.lower() in ("1", "true", "yes")
        elif k == "rigFile":
            opts.rig_file = v or None
        elif k == "importUVs":
            opts.import_uvs = v.lower() in ("1", "true", "yes")
        elif k == "importMaterials":
            opts.import_materials = v.lower() in ("1", "true", "yes")
        elif k == "importAnimation":
            opts.import_animation = v.lower() in ("1", "true", "yes")
    return opts


class SoftimageXSITranslator(ompx.MPxFileTranslator):
    def __init__(self):
        super().__init__()

    def haveReadMethod(self):
        return True

    def haveWriteMethod(self):
        return False

    def haveNamespaceSupport(self):
        return True

    def defaultExtension(self):
        return "emdl"

    def filter(self):
        return "*.emdl;*.xsi;*.scn"

    def identifyFile(self, file_obj, buffer, size):
        ext = os.path.splitext(file_obj.resolvedName())[1].lower()
        if ext in SUPPORTED_EXTS:
            return ompx.MPxFileTranslator.kIsMyFileType
        return ompx.MPxFileTranslator.kNotMyFileType

    def reader(self, file_obj, options_string, access_mode):
        from maya_xsi.builder import import_xsi
        path = file_obj.resolvedFullName()
        opts = _parse_options_string(options_string)
        res = import_xsi(path, opts)
        print(
            f"[Softimage XSI] Imported {os.path.basename(path)}: "
            f"{len(res.meshes)} mesh(es), {len(res.joints)} joint(s), "
            f"{len(res.skin_clusters)} skinCluster(s), {len(res.materials)} material(s), "
            f"{len(res.textures_linked)} texture(s)."
        )
        for w in res.warnings:
            om1.MGlobal.displayWarning(f"[Softimage XSI] {w}")


def _creator():
    return ompx.asMPxPtr(SoftimageXSITranslator())


def initializePlugin(mobj):
    fn = ompx.MFnPlugin(mobj, "maya_xsi_importer", "1.0.0", "Any")
    _ensure_scripts_on_path(fn.loadPath())
    fn.registerFileTranslator(
        TRANSLATOR_NAME,
        None,
        _creator,
        None,
        "scale=10.0;rigMode=shadow_only;useBindPose=1;importSkinning=1;autoLoadExternalRig=1;importUVs=1;importMaterials=1;importAnimation=1",
        True,
    )


def uninitializePlugin(mobj):
    fn = ompx.MFnPlugin(mobj)
    fn.deregisterFileTranslator(TRANSLATOR_NAME)
