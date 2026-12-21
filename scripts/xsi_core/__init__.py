# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-Python Softimage XSI (.emdl, .scn, .xsi) reader.

Zero Softimage installation required. Produces a DCC-independent `xsi_core.model.Scene`
with meshes, UVs, materials, hierarchies, shadow bones, bind matrices, envelopes, and animation.
"""
from __future__ import annotations

from pathlib import Path

from . import dotxsi, dotxsi_parser, native_import
from .model import Scene
from .native_scn import cfb, scene as native_scene

OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def is_native_container(path: str | Path) -> bool:
    with open(path, "rb") as f:
        return f.read(8) == OLE2_MAGIC


def load_scene(path: str | Path) -> Scene:
    """Load any Softimage .emdl, .scn, or ASCII dotXSI (.xsi) file into `model.Scene`."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Softimage file not found: {p}")
    if is_native_container(p):
        sc = native_scene.read(str(p))
        return native_import.to_model(sc)
    doc = dotxsi_parser.parse_file(str(p))
    return dotxsi.convert_document(doc, str(p))
