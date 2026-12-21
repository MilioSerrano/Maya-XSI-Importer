# SPDX-License-Identifier: GPL-3.0-or-later
"""Maya scene builder for Softimage XSI (.emdl, .xsi, .scn) scenes.

Zero Softimage installation required. Uses Maya Python API 2.0 (`maya.api.OpenMaya` /
`maya.api.OpenMayaAnim`) and `maya.cmds` (Maya 2024–2027, Python 3.11+).
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import numpy as np
import maya.cmds as cmds
import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma

import xsi_core
from xsi_core import convert
from xsi_core.model import Material, Mesh, Scene, SceneObject, Transform


@dataclass
class ImportOptions:
    """Configuration for importing a Softimage file into Maya."""
    scale: float = 10.0                     # XSI decimeters -> Maya centimeters (use 1.0 for raw units)
    rig_mode: str = "shadow_only"           # "shadow_only" | "full" | "meshes_only"
    use_bind_pose: bool = True              # Place joints at StaticKineState / envelope bind pose
    import_skinning: bool = True            # Create Maya skinCluster + transfer exact weights
    auto_load_external_rig: bool = True     # Auto-find referenced rig .emdl (from ExternalConnections)
    rig_file: str | None = None             # Optional explicit rig .emdl/.xsi/.scn path
    import_uvs: bool = True
    import_materials: bool = True
    import_animation: bool = True
    search_textures: bool = True
    group_under_root: bool = True           # Put imported hierarchy under a clean top-level group
    joint_radius: float = 1.5               # Display radius for Maya joints (cm)


@dataclass
class ImportResult:
    """Summary of objects created during import."""
    source_path: str
    root_group: str | None = None
    meshes: list[str] = field(default_factory=list)
    joints: list[str] = field(default_factory=list)
    skin_clusters: list[str] = field(default_factory=list)
    materials: list[str] = field(default_factory=list)
    textures_linked: list[str] = field(default_factory=list)
    textures_missing: list[str] = field(default_factory=list)
    external_rigs_loaded: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _sanitize_maya_name(name: str, fallback: str = "xsi_node") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", name or "").strip("_")
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = "_" + cleaned
    return cleaned


def _local_matrix(tr: Transform) -> np.ndarray:
    loc = np.asarray(tr.position, dtype=np.float64)[None, :]
    scl = np.asarray(tr.scale, dtype=np.float64)[None, :]
    if tr.quaternion is not None:
        rot = convert.quaternion_matrices(np.asarray(tr.quaternion, dtype=np.float64)[None, :])
    else:
        rot = convert.euler_matrices(
            np.asarray(tr.rotation, dtype=np.float64)[None, :],
            order=tr.rotation_order or "XYZ",
        )
    return convert.compose(loc, rot, scl)[0]


def _compute_global_matrices(scene: Scene, use_bind_pose: bool) -> dict[int, np.ndarray]:
    """Compute column-vector 4x4 global matrices in XSI units for every SceneObject."""
    globals_map: dict[int, np.ndarray] = {}

    def visit(node: SceneObject, parent_g: np.ndarray) -> None:
        if use_bind_pose and "softimage_bind_matrix" in node.properties:
            g = np.asarray(node.properties["softimage_bind_matrix"], dtype=np.float64)
        elif use_bind_pose and node.base_pose is not None:
            g = parent_g @ _local_matrix(node.base_pose)
        else:
            g = parent_g @ _local_matrix(node.transform)
        globals_map[id(node)] = g
        for ch in node.children:
            visit(ch, g)

    eye = np.eye(4, dtype=np.float64)
    for root in scene.objects:
        visit(root, eye)
    return globals_map


def _is_shadow_or_deformer(node: SceneObject, all_deformer_names: set[str]) -> bool:
    low = node.name.casefold()
    if node.properties.get("softimage_shadow_bone"):
        return True
    if low.startswith("shadow_") and not low.endswith(("_offset", "_offsetparent", "_offsetcns", "_helper")):
        return True
    if node.bone_role == "DEFORMER":
        return True
    if low in all_deformer_names:
        return True
    return False


def _select_nodes(scene: Scene, rig_mode: str) -> tuple[set[int], set[int]]:
    """Return (keep_ids, joint_ids) for the requested rig_mode."""
    all_nodes = list(scene.walk())
    all_deformers = {
        d.casefold()
        for n in all_nodes
        if n.mesh is not None
        for d in n.mesh.envelope_weights
    }

    has_shadow_bones = any(
        n.kind != "MESH" and (n.properties.get("softimage_shadow_bone") or n.name.casefold().startswith("shadow_"))
        for n in all_nodes
    )

    joint_ids: set[int] = set()
    keep_ids: set[int] = set()

    if rig_mode == "meshes_only":
        for n in all_nodes:
            if n.mesh is not None:
                keep_ids.add(id(n))
        return keep_ids, joint_ids

    # Identify which non-mesh nodes should be created as Maya joints
    for n in all_nodes:
        if n.mesh is not None or n.properties.get("softimage_model"):
            continue
        if rig_mode == "shadow_only":
            if has_shadow_bones:
                if _is_shadow_or_deformer(n, all_deformers):
                    joint_ids.add(id(n))
            else:
                if n.kind == "BONE" or n.bone_role or _is_shadow_or_deformer(n, all_deformers):
                    joint_ids.add(id(n))
        else:
            # "full": shadow bones, deformers, and XSI IK chain roots/bones/effectors become joints
            if n.kind == "BONE" or n.bone_role or _is_shadow_or_deformer(n, all_deformers):
                joint_ids.add(id(n))

    if rig_mode == "full":
        keep_ids = {id(n) for n in all_nodes}
        return keep_ids, joint_ids

    # shadow_only: keep all meshes + all selected joints + any intermediate non-model parents linking joints
    # (Skip unrelated animator control rigs like Moto/SpineRig unless a shadow bone is parented under them)
    for n in all_nodes:
        if n.mesh is not None or id(n) in joint_ids:
            keep_ids.add(id(n))
            cur = n.parent
            while cur is not None:
                if cur.properties.get("softimage_model"):
                    break
                if id(cur) in joint_ids:
                    keep_ids.add(id(cur))
                elif cur.name.casefold().startswith("shadow_") and not cur.name.casefold().endswith(
                    ("_offset", "_offsetparent", "_offsetcns", "_helper")
                ):
                    keep_ids.add(id(cur))
                    joint_ids.add(id(cur))
                cur = cur.parent
    return keep_ids, joint_ids


def _find_external_rig_file(source_path: str, rig_model_name: str) -> str | None:
    """Search likely sibling / _Animation / parent directories for `<rig_model_name>.emdl`."""
    p = Path(source_path).resolve()
    parent = p.parent
    candidates = [
        parent / f"{rig_model_name}.emdl",
        parent / "_Animation" / f"{rig_model_name}.emdl",
        parent.parent / f"{rig_model_name}.emdl",
        parent.parent / "_Animation" / f"{rig_model_name}.emdl",
        parent.parent / "Rigs" / f"{rig_model_name}.emdl",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    # One-level recursive scan under parent and grandparent (fast, bounded)
    target_lower = f"{rig_model_name}.emdl".casefold()
    for base in (parent, parent.parent):
        if not base.is_dir():
            continue
        try:
            for root, dirs, files in os.walk(base):
                rel_depth = len(Path(root).relative_to(base).parts)
                if rel_depth > 2:
                    dirs[:] = []
                    continue
                for fn in files:
                    if fn.casefold() == target_lower:
                        return os.path.join(root, fn)
        except OSError:
            continue
    return None


def _decompose_maya_matrix(m_col: np.ndarray, scale_pos: float = 1.0):
    """Convert column-vector 4x4 numpy matrix to Maya (tx,ty,tz), (rx,ry,rz deg), (sx,sy,sz)."""
    m = m_col.copy()
    m[:3, 3] *= scale_pos
    mm = om.MMatrix(m.T.flatten().tolist())
    tm = om.MTransformationMatrix(mm)
    t = tm.translation(om.MSpace.kTransform)
    rot = tm.rotation(asQuaternion=False)
    s = tm.scale(om.MSpace.kTransform)
    return (
        (float(t.x), float(t.y), float(t.z)),
        (math.degrees(rot.x), math.degrees(rot.y), math.degrees(rot.z)),
        (float(s[0]), float(s[1]), float(s[2])),
    )


_ALT_IMAGE_EXTS = (".tga", ".jpg", ".jpeg", ".png", ".dds", ".tif", ".tiff", ".bmp")


def _try_file_with_alt_exts(candidate: Path) -> str | None:
    if candidate.is_file():
        return str(candidate)
    parent = candidate.parent
    if not parent.is_dir():
        return None
    stem = candidate.stem
    orig_ext = candidate.suffix.lower()
    for ext in _ALT_IMAGE_EXTS:
        if ext == orig_ext:
            continue
        alt = parent / (stem + ext)
        if alt.is_file():
            return str(alt)
    return None


def _find_texture_file(raw_path: str, source_path: str) -> str | None:
    """Resolve an embedded Softimage texture path against local disk.

    Handles relocated studio drives (e.g. `Z:\\Project\\Art\\...\\Pictures\\_SharedTextures\\foo.tga`)
    by matching trailing path suffixes against ancestor folders of `source_path`, and tries common
    alternate image extensions (`.tga` -> `.jpg`, `.png`, `.dds`, etc.).
    """
    if not raw_path:
        return None
    norm = raw_path.replace("\\", "/").strip()
    # 1. Direct path (and same folder with alternate extensions)
    direct = _try_file_with_alt_exts(Path(norm))
    if direct:
        return direct

    parts = [p for p in norm.split("/") if p and not (len(p) == 2 and p[1] == ":")]
    if not parts:
        return None

    # 2. Match trailing path suffixes against up to 7 ancestor directories of the imported file
    src_dir = Path(os.path.abspath(source_path)).parent
    ancestors = [src_dir]
    cur = src_dir
    for _ in range(7):
        if cur.parent == cur:
            break
        cur = cur.parent
        ancestors.append(cur)

    for anc in ancestors:
        for start in range(len(parts)):
            cand = anc.joinpath(*parts[start:])
            hit = _try_file_with_alt_exts(cand)
            if hit:
                return hit

    # 3. Fallback: check common texture subfolders under nearby ancestors by filename stem
    fname = parts[-1]
    for anc in ancestors[:5]:
        for sub in ("", "Pictures", "Pictures/_SharedTextures", "Textures", "sourceimages"):
            d = anc / sub if sub else anc
            hit = _try_file_with_alt_exts(d / fname)
            if hit:
                return hit
    return None


def _create_file_texture_node(name_prefix: str, tex_path: str, raw_colorspace: bool = False) -> str:
    file_node = cmds.shadingNode("file", asTexture=True, isColorManaged=True, name=f"{name_prefix}_tex")
    p2d = cmds.shadingNode("place2dTexture", asUtility=True, name=f"{name_prefix}_p2d")
    for attr in ("coverage", "translateFrame", "rotateFrame", "mirrorU", "mirrorV",
                 "stagger", "wrapU", "wrapV", "repeatUV", "offset", "rotateUV",
                 "noiseUV", "vertexUvOne", "vertexUvTwo", "vertexUvThree", "vertexCameraOne"):
        cmds.connectAttr(f"{p2d}.{attr}", f"{file_node}.{attr}", force=True)
    cmds.connectAttr(f"{p2d}.outUV", f"{file_node}.uvCoord", force=True)
    cmds.connectAttr(f"{p2d}.outUvFilterSize", f"{file_node}.uvFilterSize", force=True)
    cmds.setAttr(f"{file_node}.fileTextureName", tex_path.replace("\\", "/"), type="string")
    if raw_colorspace:
        try:
            cmds.setAttr(f"{file_node}.colorSpace", "Raw", type="string")
            cmds.setAttr(f"{file_node}.ignoreColorSpaceFileRules", True)
        except Exception:
            pass
    return file_node


def _create_maya_material(
    mat: Material,
    source_path: str,
    search_textures: bool,
    textures_linked: list[str] | None = None,
    textures_missing: list[str] | None = None,
) -> str:
    """Create a Maya lambert/phong/blinn shading group, wiring resolved textures and storing source paths."""
    safe = _sanitize_maya_name(mat.name, "xsi_mat")
    sh_low = (mat.shader or "").lower()
    shader_type = "blinn" if sh_low == "blinn" else ("phong" if sh_low in ("phong", "cooktorrance") else "lambert")
    shader = cmds.shadingNode(shader_type, asShader=True, name=f"{safe}_mat")
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=f"{shader}SG")
    cmds.connectAttr(f"{shader}.outColor", f"{sg}.surfaceShader", force=True)
    diff = mat.diffuse[:3]
    cmds.setAttr(f"{shader}.color", diff[0], diff[1], diff[2], type="double3")
    if mat.alpha < 0.999:
        tr = 1.0 - max(0.0, min(1.0, mat.alpha))
        cmds.setAttr(f"{shader}.transparency", tr, tr, tr, type="double3")
    if shader_type in ("phong", "blinn"):
        spec = mat.specular[:3]
        cmds.setAttr(f"{shader}.specularColor", spec[0], spec[1], spec[2], type="double3")

    # Collect ordered (role, raw_path) pairs from TextureLayers (or fallback to mat.image)
    tex_entries: list[tuple[str, str]] = []
    seen_paths: set[str] = set()
    for layer in mat.textures:
        if not layer.image:
            continue
        low_p = layer.image.casefold()
        if low_p in seen_paths:
            continue
        seen_paths.add(low_p)
        role = next(iter(layer.weights.keys()), "diffuse") if layer.weights else "diffuse"
        tex_entries.append((role, layer.image))
    if not tex_entries and mat.image:
        tex_entries.append(("diffuse", mat.image))

    # Always store original Softimage paths on the shader for inspection / relinking in Maya
    if tex_entries:
        try:
            cmds.addAttr(shader, longName="xsiSourceTextures", dataType="string")
            cmds.setAttr(
                f"{shader}.xsiSourceTextures",
                "\n".join(f"{role}: {p}" for role, p in tex_entries),
                type="string",
            )
        except Exception:
            pass

    if search_textures and tex_entries:
        connected_roles: set[str] = set()
        for role, raw_path in tex_entries:
            if role in connected_roles:
                continue
            resolved = _find_texture_file(raw_path, source_path)
            # Optional fallback: NORM_foo -> BUMP_foo when artist saved greyscale bump instead of normal
            if resolved is None and role == "normal":
                norm_p = raw_path.replace("\\", "/")
                base = os.path.basename(norm_p)
                if base.lower().startswith("norm_"):
                    alt_raw = norm_p[:-len(base)] + "BUMP_" + base[5:]
                    resolved = _find_texture_file(alt_raw, source_path)
                    if resolved is not None:
                        role = "bump"

            if resolved is None:
                if textures_missing is not None and raw_path not in textures_missing:
                    textures_missing.append(raw_path)
                continue

            if textures_linked is not None and resolved not in textures_linked:
                textures_linked.append(resolved)

            if role == "diffuse":
                fnode = _create_file_texture_node(f"{safe}_diff", resolved, raw_colorspace=False)
                cmds.connectAttr(f"{fnode}.outColor", f"{shader}.color", force=True)
                connected_roles.add("diffuse")
            elif role == "specular" and shader_type in ("phong", "blinn"):
                fnode = _create_file_texture_node(f"{safe}_spec", resolved, raw_colorspace=True)
                cmds.connectAttr(f"{fnode}.outColor", f"{shader}.specularColor", force=True)
                connected_roles.add("specular")
            elif role in ("normal", "bump") and "normal" not in connected_roles and "bump" not in connected_roles:
                fnode = _create_file_texture_node(f"{safe}_{role}", resolved, raw_colorspace=True)
                b2d = cmds.shadingNode("bump2d", asUtility=True, name=f"{safe}_bump2d")
                is_norm = role == "normal" and not Path(resolved).stem.lower().startswith("bump_")
                cmds.setAttr(f"{b2d}.bumpInterp", 1 if is_norm else 0)
                if not is_norm:
                    cmds.setAttr(f"{b2d}.bumpDepth", 0.35)
                cmds.connectAttr(f"{fnode}.outAlpha", f"{b2d}.bumpValue", force=True)
                cmds.connectAttr(f"{b2d}.outNormal", f"{shader}.normalCamera", force=True)
                connected_roles.add(role)
            elif role == "illumination":
                fnode = _create_file_texture_node(f"{safe}_ill", resolved, raw_colorspace=False)
                cmds.connectAttr(f"{fnode}.outColor", f"{shader}.incandescence", force=True)
                connected_roles.add("illumination")
            elif role == "alpha":
                fnode = _create_file_texture_node(f"{safe}_alpha", resolved, raw_colorspace=True)
                cmds.connectAttr(f"{fnode}.outColor", f"{shader}.transparency", force=True)
                connected_roles.add("alpha")
    return sg


def _create_maya_mesh(
    node: SceneObject,
    parent_dag: str | None,
    scale: float,
    options: ImportOptions,
    sg_by_key: dict[str, str],
) -> str:
    """Build a Maya polygon mesh with exact vertex order, UVs, normals, and materials."""
    mesh: Mesh = node.mesh
    name = _sanitize_maya_name(node.name, "xsi_mesh")

    if parent_dag:
        xform = cmds.createNode("transform", name=name, parent=parent_dag)
    else:
        xform = cmds.createNode("transform", name=name)

    sel = om.MSelectionList()
    sel.add(xform)
    parent_mobj = sel.getDependNode(0)

    pts = np.asarray(mesh.points, dtype=np.float64) * scale
    m_points = om.MPointArray([om.MPoint(p[0], p[1], p[2]) for p in pts.tolist()])
    poly_counts = om.MIntArray(mesh.polygon_sizes.astype(np.int32).tolist())
    poly_connects = om.MIntArray(mesh.corner_vertices.astype(np.int32).tolist())

    fn_mesh = om.MFnMesh()
    shape_mobj = fn_mesh.create(m_points, poly_counts, poly_connects, parent=parent_mobj)
    fn_mesh.setObject(shape_mobj)
    shape_name = om.MFnDagNode(shape_mobj).fullPathName()

    # UVs: skip completely empty (all-zero) extra projections when a real UV set exists,
    # and always leave the primary valid UV set active for Maya Viewport 2.0 / UV Editor.
    if options.import_uvs and mesh.uv_layers:
        valid_uv_items = [
            (uv_name, np.asarray(uv_arr, dtype=np.float32))
            for uv_name, uv_arr in mesh.uv_layers.items()
            if len(uv_arr) == len(mesh.corner_vertices)
        ]
        non_empty = [(n, a) for n, a in valid_uv_items if np.any(np.abs(a) > 1e-6)]
        if non_empty:
            valid_uv_items = non_empty

        primary_uv_set = None
        for uv_name, uv_f32 in valid_uv_items:
            uv_clean = _sanitize_maya_name(uv_name, "UVMap")
            uniq, inv_idx = np.unique(uv_f32, axis=0, return_inverse=True)
            u_arr = om.MFloatArray(uniq[:, 0].tolist())
            v_arr = om.MFloatArray(uniq[:, 1].tolist())
            uv_ids = om.MIntArray(inv_idx.astype(np.int32).tolist())

            if primary_uv_set is None:
                uv_set = fn_mesh.currentUVSetName()
                if uv_clean and uv_clean != uv_set:
                    try:
                        fn_mesh.renameUVSet(uv_set, uv_clean)
                        uv_set = uv_clean
                    except RuntimeError:
                        pass
                primary_uv_set = uv_set
            else:
                uv_set = fn_mesh.createUVSet(uv_clean)
            fn_mesh.setUVs(u_arr, v_arr, uv_set)
            fn_mesh.assignUVs(poly_counts, uv_ids, uv_set)

        if primary_uv_set is not None:
            try:
                fn_mesh.setCurrentUVSetName(primary_uv_set)
            except RuntimeError:
                pass

    # Corner normals (when explicitly provided, e.g. dotXSI)
    if mesh.corner_normals is not None and len(mesh.corner_normals) == len(mesh.corner_vertices):
        try:
            n_arr = np.asarray(mesh.corner_normals, dtype=np.float64)
            norms = om.MVectorArray([om.MVector(v[0], v[1], v[2]) for v in n_arr.tolist()])
            face_ids = om.MIntArray()
            vert_ids = om.MIntArray()
            cursor = 0
            corners_list = mesh.corner_vertices.tolist()
            for f_idx, f_size in enumerate(mesh.polygon_sizes.tolist()):
                for k in range(f_size):
                    face_ids.append(f_idx)
                    vert_ids.append(corners_list[cursor + k])
                cursor += f_size
            fn_mesh.setFaceVertexNormals(norms, face_ids, vert_ids)
        except RuntimeError:
            pass

    fn_mesh.updateSurface()

    # Materials & per-face polygon clusters
    if options.import_materials and mesh.material_names:
        if mesh.face_material_index is not None and len(mesh.material_names) > 1:
            # Assign default/slot 0 to whole mesh first, then override cluster faces
            sg0 = sg_by_key.get(mesh.material_names[0])
            if sg0:
                cmds.sets(shape_name, edit=True, forceElement=sg0)
            fmi = np.asarray(mesh.face_material_index, dtype=np.int32)
            for slot, mat_key in enumerate(mesh.material_names[1:], start=1):
                sg = sg_by_key.get(mat_key)
                if not sg:
                    continue
                faces = np.flatnonzero(fmi == slot)
                if len(faces):
                    # Compress contiguous face ranges for fast Maya sets assignment
                    comp_list = _compress_face_ranges(shape_name, faces)
                    cmds.sets(comp_list, edit=True, forceElement=sg)
        else:
            sg0 = sg_by_key.get(mesh.material_names[0])
            if sg0:
                cmds.sets(shape_name, edit=True, forceElement=sg0)
    else:
        cmds.sets(shape_name, edit=True, forceElement="initialShadingGroup")

    return xform


def _compress_face_ranges(shape_name: str, indices: np.ndarray) -> list[str]:
    if len(indices) == 0:
        return []
    out = []
    start = prev = int(indices[0])
    for idx in indices[1:].tolist():
        if idx == prev + 1:
            prev = idx
        else:
            out.append(f"{shape_name}.f[{start}:{prev}]" if prev > start else f"{shape_name}.f[{start}]")
            start = prev = idx
    out.append(f"{shape_name}.f[{start}:{prev}]" if prev > start else f"{shape_name}.f[{start}]")
    return out


def _collect_existing_joints() -> dict[str, str]:
    """Map casefolded short joint name -> full DAG path for all joints in current Maya scene."""
    out: dict[str, str] = {}
    for j in cmds.ls(type="joint", long=True) or []:
        short = j.rsplit("|", 1)[-1].rsplit(":", 1)[-1]
        out.setdefault(short.casefold(), j)
    return out


def _bind_skin_cluster(
    mesh_xform: str,
    mesh: Mesh,
    joint_lookup: dict[str, str],
    warnings: list[str],
) -> str | None:
    """Create a Maya skinCluster and apply exact weights in one MFnSkinCluster.setWeights call."""
    if not mesh.envelope_weights:
        return None

    matched: list[tuple[str, str, tuple[np.ndarray, np.ndarray]]] = []
    missing: list[str] = []
    for deformer_name, vw in mesh.envelope_weights.items():
        jpath = joint_lookup.get(deformer_name.casefold())
        if jpath is None:
            jpath = joint_lookup.get(_sanitize_maya_name(deformer_name).casefold())
        if jpath is not None and cmds.objExists(jpath):
            matched.append((deformer_name, jpath, vw))
        else:
            missing.append(deformer_name)

    if not matched:
        warnings.append(
            f"{mesh_xform}: skipped skinning — none of the {len(mesh.envelope_weights)} deformer joints "
            f"(e.g. {', '.join(missing[:5])}) exist in the Maya scene."
        )
        return None
    if missing:
        warnings.append(
            f"{mesh_xform}: {len(missing)} deformer(s) not found in Maya scene ({', '.join(missing[:5])}); "
            f"bound to {len(matched)} matched joint(s) and renormalized."
        )

    joint_paths = [m[1] for m in matched]
    sc_name = cmds.skinCluster(
        joint_paths,
        mesh_xform,
        toSelectedBones=True,
        bindMethod=0,
        skinMethod=0,
        normalizeWeights=1,
        weightDistribution=0,
        maximumInfluences=8,
        obeyMaxInfluences=False,
        removeUnusedInfluence=False,
        name=f"{_sanitize_maya_name(mesh_xform.rsplit('|', 1)[-1])}_skinCluster",
    )[0]

    # Resolve MFnSkinCluster and influence ordering
    sel = om.MSelectionList()
    sel.add(sc_name)
    sel.add(mesh_xform)
    sc_mobj = sel.getDependNode(0)
    mesh_dag = sel.getDagPath(1)
    mesh_dag.extendToShape()

    fn_skin = oma.MFnSkinCluster(sc_mobj)
    inf_dags = fn_skin.influenceObjects()
    inf_count = len(inf_dags)

    # Map full DAG path -> logical influence index in skinCluster
    dag_to_slot: dict[str, int] = {}
    for slot in range(inf_count):
        full = inf_dags[slot].fullPathName()
        dag_to_slot[full] = slot
        # Also short-name fallback
        dag_to_slot.setdefault(full.rsplit("|", 1)[-1].casefold(), slot)

    n_verts = len(mesh.points)
    weights = np.zeros((n_verts, inf_count), dtype=np.float64)
    for _dname, jpath, (verts, wvals) in matched:
        slot = dag_to_slot.get(jpath)
        if slot is None:
            slot = dag_to_slot.get(jpath.rsplit("|", 1)[-1].casefold())
        if slot is None:
            continue
        v_arr = np.asarray(verts, dtype=np.int64)
        w_arr = np.asarray(wvals, dtype=np.float64)
        valid = (v_arr >= 0) & (v_arr < n_verts)
        np.add.at(weights[:, slot], v_arr[valid], w_arr[valid])

    # Normalize every vertex row that has weights
    row_sums = weights.sum(axis=1)
    nz = row_sums > 1e-8
    weights[nz] /= row_sums[nz, None]
    # For any completely unweighted vertex, bind 100% to influence 0 so Maya doesn't leave garbage weights
    if not np.all(nz):
        weights[~nz, 0] = 1.0

    # Build complete vertex component & influence index array
    fn_comp = om.MFnSingleIndexedComponent()
    vtx_comp = fn_comp.create(om.MFn.kMeshVertComponent)
    fn_comp.setCompleteData(n_verts)

    inf_indices = om.MIntArray(list(range(inf_count)))
    flat_weights = om.MDoubleArray(weights.ravel().tolist())

    fn_skin.setWeights(mesh_dag, vtx_comp, inf_indices, flat_weights, True)
    return sc_name


def _apply_animation(scene: Scene, node_to_dag: dict[int, str], scale: float) -> None:
    """Write Softimage F-curves onto Maya transform/joint channels."""
    prop_map = {
        ("location", 0): ("translateX", scale),
        ("location", 1): ("translateY", scale),
        ("location", 2): ("translateZ", scale),
        ("rotation", 0): ("rotateX", 1.0),
        ("rotation", 1): ("rotateY", 1.0),
        ("rotation", 2): ("rotateZ", 1.0),
        ("scale", 0): ("scaleX", 1.0),
        ("scale", 1): ("scaleY", 1.0),
        ("scale", 2): ("scaleZ", 1.0),
        ("visibility", 0): ("visibility", 1.0),
    }
    any_keys = False
    for node in scene.walk():
        if not node.animation or id(node) not in node_to_dag:
            continue
        dag = node_to_dag[id(node)]
        for curve in node.animation:
            if curve.prop is None or len(curve.frames) == 0:
                continue
            target = prop_map.get((curve.prop, curve.index))
            if target is None:
                continue
            attr, mult = target
            plug = f"{dag}.{attr}"
            if not cmds.objExists(plug):
                continue
            itt = {"CONSTANT": "step", "LINEAR": "linear"}.get(curve.interpolation, "auto")
            ott = {"CONSTANT": "step", "LINEAR": "linear"}.get(curve.interpolation, "auto")
            for f, v in zip(curve.frames.tolist(), curve.values.tolist()):
                cmds.setKeyframe(dag, attribute=attr, time=float(f), value=float(v) * mult, inTangentType=itt, outTangentType=ott)
                any_keys = True
    if any_keys and scene.frame_end > scene.frame_start:
        cmds.playbackOptions(minTime=scene.frame_start, maxTime=scene.frame_end,
                             animationStartTime=scene.frame_start, animationEndTime=scene.frame_end)


def import_xsi(
    path: str,
    options: ImportOptions | None = None,
    _loaded_rigs: set[str] | None = None,
) -> ImportResult:
    """Import a Softimage .emdl, .xsi, or .scn file into the current Maya scene."""
    if options is None:
        options = ImportOptions()
    if _loaded_rigs is None:
        _loaded_rigs = set()

    abs_path = str(Path(path).resolve())
    scene = xsi_core.load_scene(abs_path)
    result = ImportResult(source_path=abs_path, warnings=list(scene.warnings))

    # 1. If user specified an explicit rig_file, import it first (once)
    if options.rig_file and str(Path(options.rig_file).resolve()) not in _loaded_rigs:
        rig_abs = str(Path(options.rig_file).resolve())
        if rig_abs != abs_path and os.path.isfile(rig_abs):
            _loaded_rigs.add(rig_abs)
            rig_opts = ImportOptions(
                scale=options.scale,
                rig_mode="shadow_only" if options.rig_mode == "meshes_only" else options.rig_mode,
                use_bind_pose=options.use_bind_pose,
                import_skinning=False,
                auto_load_external_rig=False,
                import_uvs=False,
                import_materials=False,
                import_animation=False,
                group_under_root=options.group_under_root,
                joint_radius=options.joint_radius,
            )
            rig_res = import_xsi(rig_abs, rig_opts, _loaded_rigs=_loaded_rigs)
            result.joints.extend(rig_res.joints)
            result.external_rigs_loaded.append(rig_abs)
            result.warnings.extend(rig_res.warnings)

    # 2. Auto-load referenced external rig .emdl if mesh envelopes reference bones not yet in Maya
    existing_joints = _collect_existing_joints()
    if options.import_skinning and options.auto_load_external_rig:
        ext_rigs = scene.metadata.get("external_rig_models") or []
        needed_deformers = {
            d.casefold()
            for n in scene.walk()
            if n.mesh is not None
            for d in n.mesh.envelope_weights
        }
        missing_in_scene = [d for d in needed_deformers if d not in existing_joints]
        if missing_in_scene and ext_rigs:
            for rig_model_name in ext_rigs:
                found_rig = _find_external_rig_file(abs_path, rig_model_name)
                if found_rig and found_rig not in _loaded_rigs:
                    _loaded_rigs.add(found_rig)
                    rig_opts = ImportOptions(
                        scale=options.scale,
                        rig_mode="shadow_only" if options.rig_mode != "full" else "full",
                        use_bind_pose=options.use_bind_pose,
                        import_skinning=False,
                        auto_load_external_rig=False,
                        import_uvs=False,
                        import_materials=False,
                        import_animation=False,
                        group_under_root=options.group_under_root,
                        joint_radius=options.joint_radius,
                    )
                    rig_res = import_xsi(found_rig, rig_opts, _loaded_rigs=_loaded_rigs)
                    result.joints.extend(rig_res.joints)
                    result.external_rigs_loaded.append(found_rig)
                    result.warnings.extend(rig_res.warnings)
            existing_joints = _collect_existing_joints()

    # 3. Materials & Textures
    sg_by_key: dict[str, str] = {}
    if options.import_materials:
        for mat_key, mat in scene.materials.items():
            sg = _create_maya_material(
                mat, abs_path, options.search_textures,
                textures_linked=result.textures_linked,
                textures_missing=result.textures_missing,
            )
            sg_by_key[mat_key] = sg
            sg_by_key.setdefault(mat.name, sg)
            result.materials.append(sg)
        # Ensure every material name referenced by a mesh has a shadingGroup (even if shader defs were absent)
        for n in scene.walk():
            if n.mesh is not None:
                for mname in n.mesh.material_names:
                    if mname not in sg_by_key:
                        short = mname.rsplit(".", 1)[-1]
                        if short in sg_by_key:
                            sg_by_key[mname] = sg_by_key[short]
                        else:
                            sg = _create_maya_material(Material(name=short), abs_path, False)
                            sg_by_key[mname] = sg
                            sg_by_key[short] = sg
                            result.materials.append(sg)

    # 4. Select nodes & compute global matrices
    keep_ids, joint_ids = _select_nodes(scene, options.rig_mode)
    globals_map = _compute_global_matrices(scene, use_bind_pose=options.use_bind_pose)

    # Root container group
    root_group = None
    if options.group_under_root and keep_ids:
        root_group = cmds.createNode("transform", name=_sanitize_maya_name(scene.name or Path(abs_path).stem, "xsi_root"))
        result.root_group = root_group

    node_to_dag: dict[int, str] = {}
    dag_global: dict[str, np.ndarray] = {}
    if root_group:
        dag_global[root_group] = np.eye(4, dtype=np.float64)

    created_meshes: list[tuple[SceneObject, str]] = []

    def build_node(node: SceneObject, maya_parent: str | None) -> None:
        nid = id(node)
        current_parent = maya_parent

        if nid in keep_ids:
            g_mat = globals_map[nid]
            parent_g = dag_global.get(maya_parent, np.eye(4, dtype=np.float64)) if maya_parent else np.eye(4, dtype=np.float64)
            try:
                local_m = np.linalg.solve(parent_g, g_mat)
            except np.linalg.LinAlgError:
                local_m = g_mat
            pos, rot_deg, scl = _decompose_maya_matrix(local_m, scale_pos=options.scale)

            if node.mesh is not None:
                mesh_dag = _create_maya_mesh(node, maya_parent, options.scale, options, sg_by_key)
                # Apply transform in world/parent space
                cmds.setAttr(f"{mesh_dag}.translate", pos[0], pos[1], pos[2])
                cmds.setAttr(f"{mesh_dag}.rotate", rot_deg[0], rot_deg[1], rot_deg[2])
                cmds.setAttr(f"{mesh_dag}.scale", scl[0], scl[1], scl[2])
                if not node.visible:
                    cmds.setAttr(f"{mesh_dag}.visibility", False)
                full_dag = cmds.ls(mesh_dag, long=True)[0]
                node_to_dag[nid] = full_dag
                dag_global[full_dag] = g_mat
                result.meshes.append(full_dag)
                created_meshes.append((node, full_dag))
                current_parent = full_dag

            elif nid in joint_ids:
                jname = _sanitize_maya_name(node.name, "xsi_joint")
                cmds.select(clear=True)
                if maya_parent:
                    jnt = cmds.createNode("joint", name=jname, parent=maya_parent)
                else:
                    jnt = cmds.createNode("joint", name=jname)
                cmds.setAttr(f"{jnt}.translate", pos[0], pos[1], pos[2])
                # Put bind rotation cleanly into jointOrient (with rotate=0) for standard Maya/FBX rigs
                cmds.setAttr(f"{jnt}.jointOrient", rot_deg[0], rot_deg[1], rot_deg[2])
                cmds.setAttr(f"{jnt}.rotate", 0.0, 0.0, 0.0)
                cmds.setAttr(f"{jnt}.scale", scl[0], scl[1], scl[2])
                cmds.setAttr(f"{jnt}.radius", options.joint_radius)
                # Disable segmentScaleCompensate so XSI non-uniform parent scales match 1:1
                cmds.setAttr(f"{jnt}.segmentScaleCompensate", False)
                # Highlight shadow bones in cyan wireframe for easy identification in Maya
                if node.properties.get("softimage_shadow_bone") or node.name.casefold().startswith("shadow_"):
                    cmds.setAttr(f"{jnt}.overrideEnabled", True)
                    cmds.setAttr(f"{jnt}.overrideColor", 18)
                full_dag = cmds.ls(jnt, long=True)[0]
                node_to_dag[nid] = full_dag
                dag_global[full_dag] = g_mat
                result.joints.append(full_dag)
                existing_joints[node.name.casefold()] = full_dag
                existing_joints[jname.casefold()] = full_dag
                current_parent = full_dag

            else:
                if not node.properties.get("softimage_model"):
                    tname = _sanitize_maya_name(node.name, "xsi_null")
                    if maya_parent:
                        tr = cmds.createNode("transform", name=tname, parent=maya_parent)
                    else:
                        tr = cmds.createNode("transform", name=tname)
                    cmds.setAttr(f"{tr}.translate", pos[0], pos[1], pos[2])
                    cmds.setAttr(f"{tr}.rotate", rot_deg[0], rot_deg[1], rot_deg[2])
                    cmds.setAttr(f"{tr}.scale", scl[0], scl[1], scl[2])
                    if not node.visible:
                        cmds.setAttr(f"{tr}.visibility", False)
                    full_dag = cmds.ls(tr, long=True)[0]
                    node_to_dag[nid] = full_dag
                    dag_global[full_dag] = g_mat
                    current_parent = full_dag

        for ch in node.children:
            build_node(ch, current_parent)

    for root in scene.objects:
        build_node(root, root_group)

    # 5. Skinning (envelopes -> Maya skinCluster)
    if options.import_skinning and created_meshes:
        for node, mesh_dag in created_meshes:
            if node.mesh and node.mesh.envelope_weights:
                sc = _bind_skin_cluster(mesh_dag, node.mesh, existing_joints, result.warnings)
                if sc:
                    result.skin_clusters.append(sc)

    # 6. Animation
    if options.import_animation:
        _apply_animation(scene, node_to_dag, options.scale)

    cmds.select(clear=True)
    return result
