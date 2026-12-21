# SPDX-License-Identifier: GPL-3.0-or-later
"""Drag-and-drop Maya Installer for Softimage XSI Importer (.emdl / .xsi / .scn).

Drag this `install.py` file directly into Autodesk Maya's 3D viewport (Maya 2024-2027)
to open the splash installer dialog, register the Maya module, load the File > Import
plugin (`xsi_translator.py`), and add a shelf button—no restart required.
"""
from __future__ import annotations

import inspect
import os
import sys
from pathlib import Path

import maya.cmds as cmds
import maya.mel as mel

MODULE_NAME = "maya_xsi_importer"
MODULE_VERSION = "1.0.0"
PLUGIN_NAME = "xsi_translator.py"
DIALOG_OBJECT_NAME = "mayaXsiInstallerDialog"
SHELF_LABEL = "XSI"
SHELF_ANNOTATION = "Softimage XSI Importer (.emdl / .xsi / .scn)"
SHELF_COMMAND = "import maya_xsi\nmaya_xsi.show_ui()\n"

_INSTALLER_REF = None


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


def _resolve_package_root() -> Path:
    try:
        return Path(os.path.abspath(__file__)).parent
    except NameError:
        return Path(os.path.abspath(inspect.getfile(inspect.currentframe()))).parent


def _maya_modules_dir() -> Path:
    user_app_dir = Path(cmds.internalVar(userAppDir=True))
    return user_app_dir / "modules"


def _module_file_path() -> Path:
    return _maya_modules_dir() / f"{MODULE_NAME}.mod"


def _get_active_shelf() -> str | None:
    try:
        top_shelf = mel.eval("$tmpVar = $gShelfTopLevel")
        if top_shelf and cmds.tabLayout(top_shelf, exists=True):
            return cmds.tabLayout(top_shelf, query=True, selectTab=True)
    except Exception:
        pass
    return None


def _add_shelf_button(root: Path) -> str | None:
    shelf = _get_active_shelf()
    if not shelf:
        return None
    icon_path = root / "icons" / "xsi_shelf.png"
    icon_str = str(icon_path).replace("\\", "/") if icon_path.is_file() else "polyCube.png"

    existing = cmds.shelfLayout(shelf, query=True, childArray=True) or []
    for btn in existing:
        if cmds.objectTypeUI(btn) == "shelfButton":
            if cmds.shelfButton(btn, query=True, annotation=True) == SHELF_ANNOTATION:
                cmds.deleteUI(btn)

    cmds.shelfButton(
        parent=shelf,
        label=SHELF_LABEL,
        imageOverlayLabel="" if icon_path.is_file() else SHELF_LABEL,
        image=icon_str,
        image1=icon_str,
        annotation=SHELF_ANNOTATION,
        command=SHELF_COMMAND,
        sourceType="python",
        style="iconOnly",
    )
    return shelf


def _remove_shelf_buttons() -> int:
    removed = 0
    try:
        top_shelf = mel.eval("$tmpVar = $gShelfTopLevel")
        if not top_shelf or not cmds.tabLayout(top_shelf, exists=True):
            return 0
        shelves = cmds.tabLayout(top_shelf, query=True, childArray=True) or []
        for shelf in shelves:
            children = cmds.shelfLayout(shelf, query=True, childArray=True) or []
            for btn in children:
                if cmds.objectTypeUI(btn) == "shelfButton":
                    if cmds.shelfButton(btn, query=True, annotation=True) == SHELF_ANNOTATION:
                        cmds.deleteUI(btn)
                        removed += 1
    except Exception:
        pass
    return removed


def perform_install(
    root: Path,
    write_mod: bool = True,
    load_plugin: bool = True,
    add_shelf: bool = True,
) -> dict[str, object]:
    """Install module, activate paths in current session, load plugin, and add shelf button."""
    summary: dict[str, object] = {
        "mod_file": None,
        "plugin_loaded": False,
        "shelf": None,
    }
    root_abs = os.path.abspath(str(root))
    root_posix = root_abs.replace("\\", "/")
    scripts_dir = os.path.join(root_abs, "scripts")
    plugins_dir = os.path.join(root_abs, "plug-ins")
    icons_dir = os.path.join(root_abs, "icons")

    if write_mod:
        mod_dir = _maya_modules_dir()
        mod_dir.mkdir(parents=True, exist_ok=True)
        mod_file = _module_file_path()
        mod_content = (
            f"+ {MODULE_NAME} {MODULE_VERSION} {root_posix}\n"
            f"plug-ins: plug-ins\n"
            f"scripts: scripts\n"
            f"icons: icons\n"
        )
        mod_file.write_text(mod_content, encoding="ascii")
        summary["mod_file"] = str(mod_file)

    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    for env_var, extra_dir in (("MAYA_PLUG_IN_PATH", plugins_dir), ("XBMLANGPATH", icons_dir)):
        cur = os.environ.get(env_var, "")
        parts = [p for p in cur.split(os.pathsep) if p]
        if extra_dir not in parts:
            parts.insert(0, extra_dir)
            os.environ[env_var] = os.pathsep.join(parts)

    if load_plugin:
        plugin_path = os.path.join(plugins_dir, PLUGIN_NAME)
        if not cmds.pluginInfo(plugin_path, query=True, loaded=True):
            cmds.loadPlugin(plugin_path)
        cmds.pluginInfo(plugin_path, edit=True, autoload=True)
        summary["plugin_loaded"] = bool(cmds.pluginInfo(plugin_path, query=True, loaded=True))

    if add_shelf and not cmds.about(batch=True):
        summary["shelf"] = _add_shelf_button(root)

    return summary


def perform_uninstall(root: Path) -> dict[str, object]:
    """Unload plugin, remove .mod file, and remove shelf buttons."""
    summary: dict[str, object] = {
        "mod_removed": False,
        "plugin_unloaded": False,
        "shelf_buttons_removed": 0,
    }
    plugin_path = os.path.join(os.path.abspath(str(root)), "plug-ins", PLUGIN_NAME)
    for ident in (PLUGIN_NAME, plugin_path):
        try:
            if cmds.pluginInfo(ident, query=True, loaded=True):
                cmds.pluginInfo(ident, edit=True, autoload=False)
                cmds.unloadPlugin(ident, force=True)
                summary["plugin_unloaded"] = True
        except Exception:
            pass

    mod_file = _module_file_path()
    if mod_file.is_file():
        mod_file.unlink()
        summary["mod_removed"] = True

    if not cmds.about(batch=True):
        summary["shelf_buttons_removed"] = _remove_shelf_buttons()
    return summary


_STYLESHEET = """
QDialog#mayaXsiInstallerDialog {
    background-color: #2b2d30;
    color: #e2e6ea;
    font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
    font-size: 12px;
}
QFrame#infoCard, QFrame#optionsCard {
    background-color: #34373b;
    border: 1px solid #43474d;
    border-radius: 6px;
}
QLabel#fieldKey {
    color: #9aa3ad;
    font-weight: 600;
    font-size: 11px;
}
QLabel#fieldVal {
    color: #dfe4e8;
    font-size: 11px;
}
QLabel#sectionTitle {
    color: #b8c2cc;
    font-weight: 600;
    font-size: 11px;
    letter-spacing: 0.4px;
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
    padding: 8px 14px;
    min-height: 18px;
}
QPushButton:hover {
    background-color: #4d5259;
    border-color: #68707a;
}
QPushButton:pressed {
    background-color: #363a3f;
}
QPushButton:disabled {
    background-color: #34373b;
    border-color: #3e4247;
    color: #707780;
}
QPushButton#primaryBtn {
    background-color: #aaa8a6;
    border: 1px solid #bfbdbb;
    color: #1e2022;
}
QPushButton#primaryBtn:hover {
    background-color: #bab8b6;
    border-color: #d0cecc;
}
QPushButton#primaryBtn:pressed {
    background-color: #949290;
}
QPushButton#dangerBtn {
    background-color: #3a3d42;
    border: 1px solid #50545b;
    color: #cfd5dc;
}
QPushButton#dangerBtn:hover {
    background-color: #5c3337;
    border-color: #8f474d;
    color: #ffffff;
}
"""


def show_installer(root: Path | None = None) -> None:
    """Display the splash installer dialog inside Maya."""
    global _INSTALLER_REF
    root = root or _resolve_package_root()
    if cmds.about(batch=True):
        res = perform_install(root, write_mod=True, load_plugin=True, add_shelf=False)
        print(f"[{MODULE_NAME}] Batch install completed: {res}")
        return

    QtCore, QtGui, QtWidgets, wrapInstance = _import_qt()
    parent = _maya_main_window(QtWidgets, wrapInstance)

    # Close any existing instance cleanly
    for w in QtWidgets.QApplication.topLevelWidgets():
        if w.objectName() == DIALOG_OBJECT_NAME:
            w.close()
            w.deleteLater()

    dlg = QtWidgets.QDialog(parent)
    dlg.setObjectName(DIALOG_OBJECT_NAME)
    dlg.setWindowTitle(f"Softimage XSI Importer {MODULE_VERSION} — Installer")
    dlg.setStyleSheet(_STYLESHEET)

    dialog_width = 560
    dlg.setFixedWidth(dialog_width)

    outer = QtWidgets.QVBoxLayout(dlg)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)

    # 1. Dynamic-aspect splash banner (fits any custom splash.png flush with zero dead gap)
    splash_path = root / "icons" / "splash.png"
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

    # 2. Padded content container
    body = QtWidgets.QWidget()
    body_lay = QtWidgets.QVBoxLayout(body)
    body_lay.setContentsMargins(16, 14, 16, 16)
    body_lay.setSpacing(12)
    outer.addWidget(body)

    # Info card
    info_card = QtWidgets.QFrame()
    info_card.setObjectName("infoCard")
    info_grid = QtWidgets.QGridLayout(info_card)
    info_grid.setContentsMargins(12, 10, 12, 10)
    info_grid.setHorizontalSpacing(12)
    info_grid.setVerticalSpacing(5)
    info_grid.setColumnStretch(1, 1)

    maya_ver = cmds.about(version=True)
    mod_target = _module_file_path()
    active_shelf = _get_active_shelf() or "(none)"

    def _add_info_row(row: int, key: str, val: str):
        k_lbl = QtWidgets.QLabel(key)
        k_lbl.setObjectName("fieldKey")
        v_lbl = QtWidgets.QLabel(val)
        v_lbl.setObjectName("fieldVal")
        v_lbl.setToolTip(val)
        v_lbl.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        v_lbl.setWordWrap(True)
        info_grid.addWidget(k_lbl, row, 0, QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)
        info_grid.addWidget(v_lbl, row, 1, QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)

    _add_info_row(0, "Maya", f"Autodesk Maya {maya_ver}   (Active Shelf: {active_shelf})")
    _add_info_row(1, "Package", str(root))
    _add_info_row(2, "Module", str(mod_target))
    body_lay.addWidget(info_card)

    # Options card
    opt_card = QtWidgets.QFrame()
    opt_card.setObjectName("optionsCard")
    opt_lay = QtWidgets.QVBoxLayout(opt_card)
    opt_lay.setContentsMargins(12, 10, 12, 10)
    opt_lay.setSpacing(6)

    opt_title = QtWidgets.QLabel("INSTALL OPTIONS")
    opt_title.setObjectName("sectionTitle")
    opt_lay.addWidget(opt_title)

    cb_mod = QtWidgets.QCheckBox("Register Maya Module (.mod) for Maya 2024–2027")
    cb_mod.setChecked(True)
    opt_lay.addWidget(cb_mod)

    cb_plugin = QtWidgets.QCheckBox("Load && Auto-Load File > Import Plugin (xsi_translator.py)")
    cb_plugin.setChecked(True)
    opt_lay.addWidget(cb_plugin)

    shelf_row = QtWidgets.QHBoxLayout()
    shelf_row.setContentsMargins(0, 0, 0, 0)
    shelf_row.setSpacing(8)
    cb_shelf = QtWidgets.QCheckBox(f"Add 'XSI' Button to Current Maya Shelf ({active_shelf})")
    cb_shelf.setChecked(True)
    shelf_row.addWidget(cb_shelf)
    shelf_row.addStretch(1)

    icon_path = root / "icons" / "xsi_shelf.png"
    if icon_path.is_file():
        icon_pix = QtGui.QPixmap(str(icon_path))
        if not icon_pix.isNull():
            icon_lbl = QtWidgets.QLabel()
            icon_lbl.setPixmap(icon_pix.scaled(24, 24, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
            icon_lbl.setFixedSize(24, 24)
            icon_lbl.setToolTip("Shelf icon preview (icons/xsi_shelf.png)")
            shelf_row.addWidget(icon_lbl)
    opt_lay.addLayout(shelf_row)
    body_lay.addWidget(opt_card)

    # Status bar
    installed_now = mod_target.is_file()
    status_lbl = QtWidgets.QLabel(
        "Installed — ready to update or open importer." if installed_now else "Ready to install."
    )
    status_lbl.setObjectName("statusBar")
    status_lbl.setWordWrap(True)
    if installed_now:
        status_lbl.setProperty("state", "ok")
    body_lay.addWidget(status_lbl)

    def _set_status(text: str, state: str = ""):
        status_lbl.setText(text)
        status_lbl.setProperty("state", state)
        status_lbl.style().unpolish(status_lbl)
        status_lbl.style().polish(status_lbl)

    # Action buttons
    btn_row = QtWidgets.QHBoxLayout()
    btn_row.setContentsMargins(0, 2, 0, 0)
    btn_row.setSpacing(10)

    install_btn = QtWidgets.QPushButton("Install Now")
    install_btn.setObjectName("primaryBtn")
    install_btn.setCursor(QtCore.Qt.PointingHandCursor)

    open_btn = QtWidgets.QPushButton("Open XSI Importer")
    open_btn.setEnabled(installed_now)
    open_btn.setCursor(QtCore.Qt.PointingHandCursor)

    uninstall_btn = QtWidgets.QPushButton("Uninstall")
    uninstall_btn.setObjectName("dangerBtn")
    uninstall_btn.setCursor(QtCore.Qt.PointingHandCursor)

    btn_row.addWidget(install_btn, 3)
    btn_row.addWidget(open_btn, 2)
    btn_row.addWidget(uninstall_btn, 1)
    body_lay.addLayout(btn_row)

    def on_install():
        try:
            res = perform_install(
                root,
                write_mod=cb_mod.isChecked(),
                load_plugin=cb_plugin.isChecked(),
                add_shelf=cb_shelf.isChecked(),
            )
            parts = []
            if res["mod_file"]:
                parts.append("Module registered")
            if res["plugin_loaded"]:
                parts.append("File > Import enabled")
            if res["shelf"]:
                parts.append(f"Shelf button added to '{res['shelf']}'")
            msg = "Installed! " + "  •  ".join(parts) + "  (no restart needed)"
            _set_status(msg, "ok")
            open_btn.setEnabled(True)
            print(f"[{MODULE_NAME}] {msg}")
        except Exception as exc:
            _set_status(f"Install failed: {exc}", "err")
            raise

    def on_open():
        scripts_dir = os.path.join(os.path.abspath(str(root)), "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import maya_xsi
        dlg.close()
        maya_xsi.show_ui()

    def on_uninstall():
        res = perform_uninstall(root)
        msg = (
            f"Uninstalled  •  module removed: {res['mod_removed']}, "
            f"plugin unloaded: {res['plugin_unloaded']}, "
            f"shelf buttons removed: {res['shelf_buttons_removed']}."
        )
        _set_status(msg, "")
        open_btn.setEnabled(False)
        print(f"[{MODULE_NAME}] {msg}")

    install_btn.clicked.connect(on_install)
    open_btn.clicked.connect(on_open)
    uninstall_btn.clicked.connect(on_uninstall)

    dlg.adjustSize()
    dlg.setFixedSize(dialog_width, dlg.sizeHint().height())
    _INSTALLER_REF = dlg
    dlg.show()


def onMayaDroppedPythonFile(*args) -> None:
    """Entry point invoked automatically by Maya when this file is dragged into the viewport."""
    show_installer(_resolve_package_root())


if __name__ == "__main__":
    show_installer(_resolve_package_root())
