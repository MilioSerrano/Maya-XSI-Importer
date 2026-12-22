# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive Maya UI for importing Softimage XSI (.emdl, .xsi, .scn) assets."""
from __future__ import annotations

import os
from pathlib import Path

import maya.cmds as cmds

from .builder import ImportOptions, import_xsi

DIALOG_OBJECT_NAME = "mayaXsiImporterDialog"
_UI_REF = None


def _import_qt():
    try:
        from PySide6 import QtCore, QtGui, QtWidgets
        from shiboken6 import wrapInstance
        return QtCore, QtGui, QtWidgets, wrapInstance
    except ImportError:
        from PySide2 import QtCore, QtGui, QtWidgets
        from shiboken2 import wrapInstance
        return QtCore, QtGui, QtWidgets, wrapInstance


def _maya_main_window(QtWidgets, wrapInstance):
    try:
        import maya.OpenMayaUI as omui
        ptr = omui.MQtUtil.mainWindow()
        if ptr is not None:
            return wrapInstance(int(ptr), QtWidgets.QWidget)
    except Exception:
        pass
    return None


_STYLESHEET = """
QDialog#mayaXsiImporterDialog {
    background-color: #2b2d30;
    color: #e2e6ea;
    font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
    font-size: 12px;
}
QFrame#card {
    background-color: #34373b;
    border: 1px solid #43474d;
    border-radius: 6px;
}
QLabel#sectionTitle {
    color: #b8c2cc;
    font-weight: 600;
    font-size: 11px;
    letter-spacing: 0.4px;
}
QLabel#fieldLabel {
    color: #c5cdd6;
    font-size: 12px;
}
QLineEdit, QComboBox, QDoubleSpinBox {
    background-color: #24272a;
    border: 1px solid #4b5058;
    border-radius: 4px;
    color: #eceff2;
    padding: 5px 8px;
    min-height: 18px;
}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {
    border-color: #aaa8a6;
}
QCheckBox {
    spacing: 8px;
    color: #e6eaee;
    font-size: 12px;
    padding: 2px 0px;
}
QLabel#statusBar {
    background-color: #232629;
    border: 1px solid #3c4046;
    border-radius: 4px;
    padding: 7px 10px;
    color: #b9c3cd;
    font-size: 11px;
}
QLabel#statusBar[state="ok"] {
    background-color: #1f3338;
    border: 1px solid #2f7e8f;
    color: #a8ecf7;
}
QLabel#statusBar[state="err"] {
    background-color: #3a2325;
    border: 1px solid #9c3b42;
    color: #ffb8bd;
}
QPushButton {
    background-color: #42464c;
    border: 1px solid #545a61;
    border-radius: 5px;
    color: #eceff2;
    font-weight: 600;
    font-size: 12px;
    padding: 6px 12px;
}
QPushButton:hover {
    background-color: #4d5259;
    border-color: #68707a;
}
QPushButton#primaryBtn {
    background-color: #aaa8a6;
    border: 1px solid #bfbdbb;
    color: #1e2022;
    padding: 9px 16px;
}
QPushButton#primaryBtn:hover {
    background-color: #bab8b6;
    border-color: #d0cecc;
}
QPushButton#primaryBtn:pressed {
    background-color: #949290;
}
"""


_HELP_HTML = """
<div style="font-family: 'Segoe UI', Arial, sans-serif; font-size: 12px; color: #dfe4e8; line-height: 1.45;">
  <h3 style="color: #ffffff; margin: 0 0 8px 0;">Softimage XSI Importer — Options Guide</h3>
  <p style="color: #b8c2cc; margin: 0 0 12px 0;">
    <b>Tip:</b> You can also drag &amp; drop any <code>.emdl</code>, <code>.xsi</code>, or <code>.scn</code> file
    straight into Maya's 3D viewport to import immediately with default settings (no UI needed).
  </p>

  <h4 style="color: #aaa8a6; margin: 10px 0 4px 0;">SOURCE FILES</h4>
  <ul style="margin: 0 0 10px 16px; padding: 0;">
    <li><b>XSI File:</b> Softimage <code>.emdl</code>, ASCII dotXSI <code>.xsi</code>, or <code>.scn</code> asset to import.</li>
    <li><b>Rig File (optional):</b> Explicit external rig file to load before skinning. Leave blank to auto-detect the referenced rig via <code>ExternalConnections</code> (or bind to matching joints already in your Maya scene).</li>
  </ul>

  <h4 style="color: #aaa8a6; margin: 10px 0 4px 0;">SKELETON &amp; SCALE</h4>
  <ul style="margin: 0 0 10px 16px; padding: 0;">
    <li><b>Skeleton Mode:</b>
      <ul>
        <li><b>Shadow Bones Only (Recommended):</b> Imports meshes plus the clean deforming shadow skeleton (e.g. <code>Shadow_Hip</code> hierarchy), filtering out XSI animator control rigs and <code>_OffsetParent</code>/<code>_OffsetCns</code> helper nulls. Falls back to standard bone/deformer chains if no shadow rig is present.</li>
        <li><b>Full Rig + Shadow Bones:</b> Imports the entire Softimage hierarchy (bones/shadow bones as Maya joints, control nulls and helpers as transforms).</li>
        <li><b>Meshes Only (No Skeleton):</b> Imports geometry only without creating joints.</li>
      </ul>
    </li>
    <li><b>Scale Factor:</b> Uniform scale multiplier. Default <code>10.0</code> converts Softimage decimeters (1 unit = 10 cm) to Maya centimeters; use <code>1.0</code> for raw XSI units.</li>
    <li><b>Joint Radius (cm):</b> Display size of Maya joints in the viewport (visual only).</li>
  </ul>

  <h4 style="color: #aaa8a6; margin: 10px 0 4px 0;">IMPORT OPTIONS</h4>
  <ul style="margin: 0 0 10px 16px; padding: 0;">
    <li><b>Import Skinning (skinCluster):</b> Transfers Softimage <code>Envelope_Weights</code> onto a Maya <code>skinCluster</code> bound to matching joints.</li>
    <li><b>Use StaticKineState / Bind Pose:</b> Places joints at their Softimage envelope bind-pose transforms (storing bind rotation cleanly in <code>jointOrient</code> with zeroed <code>rotate</code>). Uncheck to use current local transforms instead.</li>
    <li><b>Auto-Load External Rig .emdl:</b> If a mesh references deformers from a separate rig model that aren't in the Maya scene yet, automatically searches sibling / <code>_Animation</code> / parent folders for that rig <code>.emdl</code> and loads it first.</li>
    <li><b>Import UVs:</b> Reconstructs per-corner UV projections, skips empty all-zero UV sets, and activates the primary UV set in Maya.</li>
    <li><b>Import Materials &amp; Textures:</b> Builds Maya shaders (<code>phong</code>/<code>blinn</code>/<code>lambert</code>), assigns per-cluster polygon materials, and resolves embedded texture paths via relative folder matching and alternate extensions (<code>.tga</code>, <code>.jpg</code>, <code>.png</code>, <code>.dds</code>) for Diffuse, Specular, Normal/Bump, and Illumination maps. Original paths are saved in each shader's <code>xsiSourceTextures</code> attribute.</li>
    <li><b>Import F-Curve Animation:</b> Converts Softimage transform F-curves (translate, rotate, scale, visibility) into Maya keyframes and sets the playback range.</li>
  </ul>
</div>
"""


def _show_help_dialog(parent, QtCore, QtWidgets) -> None:
    help_name = "mayaXsiImporterHelpDialog"
    for w in QtWidgets.QApplication.topLevelWidgets():
        if w.objectName() == help_name:
            w.raise_()
            w.activateWindow()
            return

    hdlg = QtWidgets.QDialog(parent)
    hdlg.setObjectName(help_name)
    hdlg.setWindowTitle("Softimage XSI Importer — Help")
    hdlg.setStyleSheet(_STYLESHEET)
    hdlg.resize(540, 520)

    lay = QtWidgets.QVBoxLayout(hdlg)
    lay.setContentsMargins(14, 14, 14, 14)
    lay.setSpacing(10)

    browser = QtWidgets.QTextBrowser()
    browser.setReadOnly(True)
    browser.setOpenExternalLinks(True)
    browser.setStyleSheet(
        "QTextBrowser { background-color: #24272a; border: 1px solid #43474d; "
        "border-radius: 6px; padding: 10px; color: #dfe4e8; }"
    )
    browser.setHtml(_HELP_HTML)
    lay.addWidget(browser, 1)

    close_btn = QtWidgets.QPushButton("Close")
    close_btn.setObjectName("primaryBtn")
    close_btn.setCursor(QtCore.Qt.PointingHandCursor)
    close_btn.clicked.connect(hdlg.close)
    lay.addWidget(close_btn)

    hdlg.show()


def show_ui() -> None:
    """Open the Softimage XSI Importer dialog inside Maya."""
    global _UI_REF
    QtCore, QtGui, QtWidgets, wrapInstance = _import_qt()
    parent = _maya_main_window(QtWidgets, wrapInstance)

    for w in QtWidgets.QApplication.topLevelWidgets():
        if w.objectName() == DIALOG_OBJECT_NAME:
            w.close()
            w.deleteLater()

    dlg = QtWidgets.QDialog(parent)
    dlg.setObjectName(DIALOG_OBJECT_NAME)
    dlg.setWindowTitle("Softimage XSI Importer (.emdl / .xsi / .scn)")
    dlg.setStyleSheet(_STYLESHEET)

    dialog_width = 560
    dlg.setFixedWidth(dialog_width)

    outer = QtWidgets.QVBoxLayout(dlg)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)

    # Dynamic-aspect splash banner (zero dead space for any custom splash dimensions)
    icons_dir = Path(os.path.abspath(__file__)).parent.parent.parent / "icons"
    splash_path = icons_dir / "splash_header.png"
    if not splash_path.is_file():
        splash_path = icons_dir / "splash.png"
    if splash_path.is_file():
        pix = QtGui.QPixmap(str(splash_path))
        if not pix.isNull():
            scaled = pix.scaledToWidth(dialog_width, QtCore.Qt.SmoothTransformation)
            banner = QtWidgets.QLabel()
            banner.setPixmap(scaled)
            banner.setFixedSize(scaled.width(), scaled.height())
            banner.setAlignment(QtCore.Qt.AlignCenter)
            outer.addWidget(banner)
            sep = QtWidgets.QFrame()
            sep.setFrameShape(QtWidgets.QFrame.HLine)
            sep.setStyleSheet("background-color: #1c1e21; max-height: 1px; border: none;")
            outer.addWidget(sep)

    body = QtWidgets.QWidget()
    body_lay = QtWidgets.QVBoxLayout(body)
    body_lay.setContentsMargins(16, 14, 16, 16)
    body_lay.setSpacing(12)
    outer.addWidget(body)

    # 1. Files Card
    files_card = QtWidgets.QFrame()
    files_card.setObjectName("card")
    files_lay = QtWidgets.QGridLayout(files_card)
    files_lay.setContentsMargins(12, 10, 12, 12)
    files_lay.setHorizontalSpacing(8)
    files_lay.setVerticalSpacing(8)
    files_lay.setColumnStretch(1, 1)

    ftitle = QtWidgets.QLabel("SOURCE FILES")
    ftitle.setObjectName("sectionTitle")
    files_lay.addWidget(ftitle, 0, 0, 1, 3)

    lbl_asset = QtWidgets.QLabel("XSI File:")
    lbl_asset.setObjectName("fieldLabel")
    file_edit = QtWidgets.QLineEdit()
    file_edit.setPlaceholderText("Select .emdl, .xsi, or .scn file...")
    file_edit.setToolTip("Softimage .emdl, ASCII dotXSI .xsi, or .scn file to import.")
    btn_asset = QtWidgets.QPushButton("Browse...")
    btn_asset.setCursor(QtCore.Qt.PointingHandCursor)
    files_lay.addWidget(lbl_asset, 1, 0)
    files_lay.addWidget(file_edit, 1, 1)
    files_lay.addWidget(btn_asset, 1, 2)

    lbl_rig = QtWidgets.QLabel("Rig File:")
    lbl_rig.setObjectName("fieldLabel")
    rig_edit = QtWidgets.QLineEdit()
    rig_edit.setPlaceholderText("Optional — auto-detected from ExternalConnections if blank")
    rig_edit.setToolTip("Optional external rig .emdl/.xsi/.scn to load before skinning. Leave blank to auto-detect.")
    btn_rig = QtWidgets.QPushButton("Browse...")
    btn_rig.setCursor(QtCore.Qt.PointingHandCursor)
    files_lay.addWidget(lbl_rig, 2, 0)
    files_lay.addWidget(rig_edit, 2, 1)
    files_lay.addWidget(btn_rig, 2, 2)
    body_lay.addWidget(files_card)

    def _browse(target_edit, title, filt, fallback_edit=None):
        kwargs = {
            "fileMode": 1,
            "caption": title,
            "fileFilter": filt,
        }
        # Respect Maya's Settings/Preferences > Files/Projects > File Dialog preference
        # (1 = OS Native, 2 = Maya Default) instead of hardcoding dialogStyle=2.
        if cmds.optionVar(exists="FileDialogStyle"):
            style = int(cmds.optionVar(query="FileDialogStyle"))
            if style in (1, 2):
                kwargs["dialogStyle"] = style
        cur_path = target_edit.text().strip() or (fallback_edit.text().strip() if fallback_edit else "")
        if cur_path:
            start_dir = cur_path if os.path.isdir(cur_path) else os.path.dirname(cur_path)
            if os.path.isdir(start_dir):
                kwargs["startingDirectory"] = start_dir
        chosen = cmds.fileDialog2(**kwargs)
        if chosen:
            target_edit.setText(chosen[0])

    btn_asset.clicked.connect(lambda: _browse(file_edit, "Select Softimage XSI File", "Softimage XSI (*.emdl *.xsi *.scn)"))
    btn_rig.clicked.connect(lambda: _browse(rig_edit, "Select External Rig File", "Softimage Rig (*.emdl *.xsi *.scn)", fallback_edit=file_edit))

    # 2. Skeleton & Scale Card
    rig_card = QtWidgets.QFrame()
    rig_card.setObjectName("card")
    rig_lay = QtWidgets.QGridLayout(rig_card)
    rig_lay.setContentsMargins(12, 10, 12, 12)
    rig_lay.setHorizontalSpacing(12)
    rig_lay.setVerticalSpacing(8)
    rig_lay.setColumnStretch(1, 1)
    rig_lay.setColumnStretch(3, 1)

    rtitle = QtWidgets.QLabel("SKELETON & SCALE")
    rtitle.setObjectName("sectionTitle")
    rig_lay.addWidget(rtitle, 0, 0, 1, 4)

    lbl_mode = QtWidgets.QLabel("Skeleton Mode:")
    lbl_mode.setObjectName("fieldLabel")
    mode_combo = QtWidgets.QComboBox()
    mode_combo.addItem("Shadow Bones Only (Recommended)", "shadow_only")
    mode_combo.addItem("Full Rig + Shadow Bones", "full")
    mode_combo.addItem("Meshes Only (No Skeleton)", "meshes_only")
    mode_combo.setToolTip(
        "Shadow Bones Only: clean deforming shadow skeleton without control-rig clutter.\n"
        "Full Rig + Shadow Bones: complete hierarchy (bones + control nulls/helpers).\n"
        "Meshes Only: static geometry only, no skeleton."
    )
    rig_lay.addWidget(lbl_mode, 1, 0)
    rig_lay.addWidget(mode_combo, 1, 1, 1, 3)

    lbl_scale = QtWidgets.QLabel("Scale Factor:")
    lbl_scale.setObjectName("fieldLabel")
    scale_spin = QtWidgets.QDoubleSpinBox()
    scale_spin.setRange(0.001, 1000.0)
    scale_spin.setDecimals(3)
    scale_spin.setSingleStep(1.0)
    scale_spin.setValue(10.0)
    scale_spin.setToolTip("10.0 converts XSI decimeters to Maya centimeters; 1.0 keeps raw XSI units.")

    lbl_jrad = QtWidgets.QLabel("Joint Radius (cm):")
    lbl_jrad.setObjectName("fieldLabel")
    jrad_spin = QtWidgets.QDoubleSpinBox()
    jrad_spin.setRange(0.05, 100.0)
    jrad_spin.setDecimals(2)
    jrad_spin.setSingleStep(0.5)
    jrad_spin.setValue(1.5)
    jrad_spin.setToolTip("Viewport display radius of created Maya joints (visual only).")

    rig_lay.addWidget(lbl_scale, 2, 0)
    rig_lay.addWidget(scale_spin, 2, 1)
    rig_lay.addWidget(lbl_jrad, 2, 2)
    rig_lay.addWidget(jrad_spin, 2, 3)
    body_lay.addWidget(rig_card)

    # 3. Import Options Card (clean 2-column grid)
    opt_card = QtWidgets.QFrame()
    opt_card.setObjectName("card")
    opt_lay = QtWidgets.QGridLayout(opt_card)
    opt_lay.setContentsMargins(12, 10, 12, 12)
    opt_lay.setHorizontalSpacing(16)
    opt_lay.setVerticalSpacing(6)

    otitle = QtWidgets.QLabel("IMPORT OPTIONS")
    otitle.setObjectName("sectionTitle")
    opt_lay.addWidget(otitle, 0, 0, 1, 2)

    cb_bind = QtWidgets.QCheckBox("Use StaticKineState / Bind Pose")
    cb_bind.setToolTip("Place joints at their Softimage envelope bind-pose transforms (written into jointOrient).")
    cb_skin = QtWidgets.QCheckBox("Import Skinning (skinCluster)")
    cb_skin.setToolTip("Transfer Softimage Envelope_Weights onto a Maya skinCluster bound to matching joints.")
    cb_auto_rig = QtWidgets.QCheckBox("Auto-Load External Rig .emdl")
    cb_auto_rig.setToolTip("Automatically search nearby folders for referenced rig .emdl files from ExternalConnections.")
    cb_uvs = QtWidgets.QCheckBox("Import UVs")
    cb_uvs.setToolTip("Reconstruct per-corner UV projections, skipping empty all-zero UV sets.")
    cb_mats = QtWidgets.QCheckBox("Import Materials && Textures")
    cb_mats.setToolTip("Create Maya shaders, assign per-cluster materials, and auto-resolve Diffuse/Spec/Normal/Bump/Illumination maps.")
    cb_anim = QtWidgets.QCheckBox("Import F-Curve Animation")
    cb_anim.setToolTip("Import Softimage transform F-curves (translate, rotate, scale, visibility) as Maya keyframes.")
    for cb in (cb_bind, cb_skin, cb_auto_rig, cb_uvs, cb_mats, cb_anim):
        cb.setChecked(True)

    opt_lay.addWidget(cb_skin, 1, 0)
    opt_lay.addWidget(cb_uvs, 1, 1)
    opt_lay.addWidget(cb_bind, 2, 0)
    opt_lay.addWidget(cb_mats, 2, 1)
    opt_lay.addWidget(cb_auto_rig, 3, 0)
    opt_lay.addWidget(cb_anim, 3, 1)
    body_lay.addWidget(opt_card)

    # 4. Status Bar
    status_lbl = QtWidgets.QLabel("Ready.")
    status_lbl.setObjectName("statusBar")
    status_lbl.setWordWrap(True)
    body_lay.addWidget(status_lbl)

    def _set_status(text: str, state: str = ""):
        status_lbl.setText(text)
        status_lbl.setProperty("state", state)
        status_lbl.style().unpolish(status_lbl)
        status_lbl.style().polish(status_lbl)

    # 5. Action Buttons (Import + Help)
    btn_row = QtWidgets.QHBoxLayout()
    btn_row.setContentsMargins(0, 0, 0, 0)
    btn_row.setSpacing(8)

    import_btn = QtWidgets.QPushButton("Import into Current Scene")
    import_btn.setObjectName("primaryBtn")
    import_btn.setCursor(QtCore.Qt.PointingHandCursor)

    help_btn = QtWidgets.QPushButton("Help")
    help_btn.setToolTip("Explain every importer option")
    help_btn.setCursor(QtCore.Qt.PointingHandCursor)
    help_btn.setMinimumHeight(34)
    help_btn.clicked.connect(lambda: _show_help_dialog(dlg, QtCore, QtWidgets))

    btn_row.addWidget(import_btn, 4)
    btn_row.addWidget(help_btn, 1)
    body_lay.addLayout(btn_row)

    def on_import():
        fpath = file_edit.text().strip()
        if not fpath or not os.path.isfile(fpath):
            _set_status("Error: please choose a valid .emdl, .xsi, or .scn file.", "err")
            cmds.warning("[maya_xsi] Please choose a valid .emdl, .xsi, or .scn file.")
            return
        rpath = rig_edit.text().strip() or None
        opts = ImportOptions(
            scale=float(scale_spin.value()),
            rig_mode=str(mode_combo.currentData()),
            use_bind_pose=cb_bind.isChecked(),
            import_skinning=cb_skin.isChecked(),
            auto_load_external_rig=cb_auto_rig.isChecked(),
            rig_file=rpath,
            import_uvs=cb_uvs.isChecked(),
            import_materials=cb_mats.isChecked(),
            import_animation=cb_anim.isChecked(),
            joint_radius=float(jrad_spin.value()),
        )
        _set_status(f"Importing {Path(fpath).name}...", "")
        QtWidgets.QApplication.processEvents()
        try:
            res = import_xsi(fpath, opts)
            summary = (
                f"Imported {Path(fpath).name}: "
                f"{len(res.meshes)} mesh(es), {len(res.joints)} joint(s), "
                f"{len(res.skin_clusters)} skinCluster(s), {len(res.materials)} material(s), "
                f"{len(res.textures_linked)} texture(s)."
            )
            if res.external_rigs_loaded:
                summary += f"  (Auto-loaded rig: {Path(res.external_rigs_loaded[0]).name})"
            _set_status(summary, "ok")
            print("[maya_xsi]", summary)
            for w in res.warnings:
                cmds.warning(f"[maya_xsi] {w}")
        except Exception as exc:
            _set_status(f"Import failed: {exc}", "err")
            raise

    import_btn.clicked.connect(on_import)

    dlg.adjustSize()
    dlg.setFixedSize(dialog_width, dlg.sizeHint().height())
    _UI_REF = dlg
    dlg.show()
