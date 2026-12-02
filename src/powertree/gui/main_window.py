"""Main window: palette | canvas | properties, results docked below."""
from __future__ import annotations

import csv
import os
import sys

from openpyxl import Workbook

from .. import __version__
from ..analysis import analyze
from ..example import build_example
from ..library import (by_key, copy_to_scope, delete_part, load_library, part_key, save_part,
                       template_from_block)
from ..model import Project
from ..reliability import HOURS_PER_YEAR, compute

FMECA_HEADER = ["item", "failure_mode", "share", "effect", "mode_fit", "end_effect", "severity", "p_mission",
                "pn", "sn", "cn", "critical_item", "propagates", "detection_provisions"]


def fmeca_row(m) -> list:
    return [m.block_name, m.mode, m.share, m.effect, m.fit, m.end_effect, m.severity_label, m.probability,
            m.pn, m.sn, m.cn, m.critical_item, m.propagates, m.detection]
from .canvas import CanvasView, PowerScene
from .panels import PalettePanel, PropertiesPanel, ResultsPanel
from .qt import QtCore, QtGui, QtSvg, QtWidgets

Qt = QtCore.Qt


class ManageSystemStatesDialog(QtWidgets.QDialog):
    """Add/rename/remove the project's user-defined system states (operating modes)."""

    def __init__(self, project: Project, parent=None):
        super().__init__(parent)
        self.project = project
        self.setWindowTitle("Manage system states")
        self.resize(320, 320)
        lay = QtWidgets.QVBoxLayout(self)
        hint = QtWidgets.QLabel("Each system state lets a block's State (On/Idle/Off) be "
                                "overridden for that operating mode - e.g. a camera Off in "
                                "STANDBY but On in IMAGING.")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.list = QtWidgets.QListWidget()
        self.list.addItems(project.system_states)
        lay.addWidget(self.list)
        row = QtWidgets.QHBoxLayout()
        for text, slot in [("+ Add", self._add), ("Rename…", self._rename), ("− Remove", self._remove)]:
            btn = QtWidgets.QPushButton(text)
            btn.clicked.connect(slot)
            row.addWidget(btn)
        lay.addLayout(row)
        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(self.accept)
        btns.accepted.connect(self.accept)
        lay.addWidget(btns)

    def _add(self):
        name, ok = QtWidgets.QInputDialog.getText(self, "Add system state", "Name:")
        if not ok or not name.strip():
            return
        try:
            added = self.project.add_system_state(name)
            self.list.addItem(added)
        except ValueError as ex:
            QtWidgets.QMessageBox.warning(self, "Cannot add", str(ex))

    def _rename(self):
        item = self.list.currentItem()
        if item is None:
            return
        old = item.text()
        new, ok = QtWidgets.QInputDialog.getText(self, "Rename system state", "New name:", text=old)
        if not ok:
            return
        try:
            item.setText(self.project.rename_system_state(old, new))
        except ValueError as ex:
            QtWidgets.QMessageBox.warning(self, "Cannot rename", str(ex))

    def _remove(self):
        item = self.list.currentItem()
        if item is None:
            return
        name = item.text()
        if QtWidgets.QMessageBox.question(
                self, "Remove system state",
                f"Remove '{name}'? This clears any per-block overrides defined for it."
        ) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.project.remove_system_state(name)
        self.list.takeItem(self.list.row(item))


class KiCadImportDialog(QtWidgets.QDialog):
    """What the KiCad import found, and what needs checking, before it replaces the current project."""

    def __init__(self, rep, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Import {rep.source}")
        self.resize(780, 560)
        v = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QLabel(f"<b>{rep.summary()}</b>")
        head.setWordWrap(True)
        v.addWidget(head)
        tree = QtWidgets.QTreeWidget()
        tree.setHeaderHidden(True)
        for title, items in ((f"Check ({len(rep.warnings)})", rep.warnings),
                             (f"Regulators ({len(rep.regulators)})", rep.regulators),
                             (f"Switches / diodes ({len(rep.switches)})", rep.switches),
                             (f"Loads ({len(rep.loads)})", rep.loads),
                             (f"Sources ({len(rep.sources)})", rep.sources),
                             (f"Passed through - inductors, ferrites, shunts, 0R links ({len(rep.merged)})", rep.merged),
                             (f"Filled from your part library ({len(rep.from_library)})", rep.from_library)):
            if not items:
                continue
            top = QtWidgets.QTreeWidgetItem([title])
            for it in items:
                child = QtWidgets.QTreeWidgetItem([it])
                child.setToolTip(0, it)
                top.addChild(child)
            tree.addTopLevelItem(top)
            top.setExpanded(title.startswith("Check"))
        v.addWidget(tree, 1)
        note = QtWidgets.QLabel("Currents, efficiencies, θJA and MTBF/FIT aren't in a schematic: they start at the tool's "
                                "defaults unless a part with the same part number is in your library.")
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        v.addWidget(note)
        self.lookup = QtWidgets.QCheckBox(f"Then look up the {len(rep.lookup_candidates)} part number(s) without library "
                                          "data online")
        self.lookup.setVisible(bool(rep.lookup_candidates))
        self.lookup.setToolTip(", ".join(rep.lookup_candidates))
        v.addWidget(self.lookup)
        bb = QtWidgets.QDialogButtonBox()
        bb.addButton("Open as new project", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, path: str | None = None):
        super().__init__()
        self.resize(1500, 920)
        self.project = Project()
        self.path: str | None = None
        self.dirty = False
        self.last_analysis = None
        self.last_rel = None
        self._selected_ids: set | None = None

        self.templates = load_library()
        self.lib = by_key(self.templates)

        self.scene = PowerScene(self.project, self.lib)
        self.view = CanvasView(self.scene)
        self.setCentralWidget(self.view)

        self.palette_panel = PalettePanel(self.templates)
        self.dock_parts = self._dock("Parts", self.palette_panel, Qt.DockWidgetArea.LeftDockWidgetArea, 230)
        self.props = PropertiesPanel()
        self.dock_props = self._dock("Properties", self.props, Qt.DockWidgetArea.RightDockWidgetArea, 380)
        self.results = ResultsPanel()
        self.dock_results = self._dock("Results", self.results, Qt.DockWidgetArea.BottomDockWidgetArea, 300)

        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.run_analysis)

        self._build_actions()
        self._build_toolbar()

        self.scene.modelChanged.connect(self._model_changed)
        self.scene.moved.connect(self._mark_dirty)
        self.scene.blockSelected.connect(self._block_selected)
        self.scene.wireSelected.connect(self._wire_selected)
        self.scene.selectionSummary.connect(self._selection_summary)
        self.scene.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        self.props.changed.connect(self._model_changed)
        self.props.portsChanged.connect(self._ports_changed)
        self.props.renamed.connect(self._renamed)
        self.props.connChanged.connect(self._conn_changed)
        self.palette_panel.addRequested.connect(self._add_at_center)
        self.palette_panel.deleteRequested.connect(self._delete_library_part)
        self.palette_panel.copyRequested.connect(self._copy_library_part)
        self.results.blockActivated.connect(self.scene.select_block)

        if path:
            self.open_path(path)
        else:
            self._set_project(Project())
        self._update_title()

    # ------------------------------------------------------------------ setup
    def _dock(self, title, widget, area, size):
        d = QtWidgets.QDockWidget(title, self)
        d.setWidget(widget)
        d.setObjectName(title)
        self.addDockWidget(area, d)
        if area == Qt.DockWidgetArea.LeftDockWidgetArea:
            self.resizeDocks([d], [size], Qt.Orientation.Horizontal)
        elif area == Qt.DockWidgetArea.RightDockWidgetArea:
            self.resizeDocks([d], [size], Qt.Orientation.Horizontal)
        else:
            self.resizeDocks([d], [size], Qt.Orientation.Vertical)
        return d

    def _act(self, text, slot, shortcut=None):
        a = QtGui.QAction(text, self)
        a.triggered.connect(lambda _checked=False: slot())
        if shortcut:
            a.setShortcut(QtGui.QKeySequence(shortcut))
        return a

    def _build_actions(self):
        mb = self.menuBar()
        mb.setNativeMenuBar(False)  # keep the menu bar inside the window (some window managers /
                                    # fullscreen-only setups don't reliably surface the native one)
        f = mb.addMenu("&File")
        for text, slot, sc in [
            ("&New", self.new_project, "Ctrl+N"), ("&Open…", self.open_dialog, "Ctrl+O"),
            ("Load &example", self.load_example, None),
            ("&Import KiCad schematic…", self.import_kicad, "Ctrl+I"), (None, None, None),
            ("&Save", self.save, "Ctrl+S"), ("Save &as…", self.save_as, "Ctrl+Shift+S"), (None, None, None),
            ("Export results (&CSV)…", self.export_csv, None),
            ("Export results (&Excel)…", self.export_excel, None), (None, None, None),
            ("Export canvas (&PNG)…", self.export_png, None), ("Export canvas (S&VG)…", self.export_svg, None),
            ("Export canvas (PDF)…", self.export_pdf, None), (None, None, None),
            ("Export reliability c&hart…", self.export_chart, None),
            (None, None, None), ("&Quit", self.close, "Ctrl+Q"),
        ]:
            if text is None:
                f.addSeparator()
            else:
                f.addAction(self._act(text, slot, sc))
        e = mb.addMenu("&Edit")
        e.addAction(self._act("&Copy (Ctrl+C)", self.scene.copy_selected, None))
        e.addAction(self._act("&Paste (Ctrl+V)", self.scene.paste, None))
        e.addAction(self._act("Delete selected", self.scene.delete_selected, None))
        e.addSeparator()
        e.addAction(self._act("Copy &properties", self._copy_block_properties, None))
        e.addAction(self._act("Paste p&roperties", self._paste_block_properties, None))
        e.addSeparator()
        e.addAction(self._act("Reset block si&ze", self.scene.reset_block_size, None))
        e.addSeparator()
        e.addAction(self._act("Save block as &library part…", self._save_library_part, None))
        pm = mb.addMenu("Pa&rts")
        pm.addAction(self._act("&Look up parts online…", self._lookup_parts, None))
        pm.addAction(self._act("Save block as &library part…", self._save_library_part, None))
        a = mb.addMenu("&Analysis")
        a.addAction(self._act("&Run now", self.run_analysis, "F5"))
        v = mb.addMenu("&View")
        v.addAction(self._act("Fit all", self.view.fit_all, "Ctrl+0"))
        v.addAction(self._act("Zoom to selection", self.view.zoom_to_selection, "Ctrl+9"))
        v.addAction(self._act("Zoom in", lambda: self.view._zoom_by(1.2), "Ctrl+="))
        v.addAction(self._act("Zoom out", lambda: self.view._zoom_by(1 / 1.2), "Ctrl+-"))
        v.addSeparator()
        self.act_show_mpn = QtGui.QAction("Show part numbers on blocks", self, checkable=True)
        self.act_show_mpn.toggled.connect(self._toggle_show_mpn)
        v.addAction(self.act_show_mpn)
        v.addSeparator()
        for d in (self.dock_parts, self.dock_props, self.dock_results):
            v.addAction(d.toggleViewAction())
        h = mb.addMenu("&Help")
        h.addAction(self._act("About", self._about))

    def _build_toolbar(self):
        tb = self.addToolBar("Settings")
        tb.setObjectName("Settings")
        tb.setMovable(False)
        tb.addWidget(QtWidgets.QLabel(" Load scenario "))
        self.cb_scn = QtWidgets.QComboBox()
        self.cb_scn.addItems(["Typical", "Maximum"])
        tb.addWidget(self.cb_scn)
        tb.addWidget(QtWidgets.QLabel("   Source voltage "))
        self.cb_src = QtWidgets.QComboBox()
        self.cb_src.addItems(["Min", "Typical", "Max"])
        self.cb_src.setToolTip("Which corner an uncontrolled/unregulated source outputs "
                               "(e.g. a 22-38 V bus). Controlled sources are unaffected.")
        tb.addWidget(self.cb_src)
        tb.addWidget(QtWidgets.QLabel("   System state "))
        self.cb_sys = QtWidgets.QComboBox()
        self.cb_sys.setToolTip("Active system state (operating mode) - which block State "
                               "overrides apply. 'Base' uses every block's own State field.")
        tb.addWidget(self.cb_sys)
        manage_states = QtWidgets.QPushButton("Manage states…")
        manage_states.clicked.connect(self._manage_system_states)
        tb.addWidget(manage_states)
        tb.addWidget(QtWidgets.QLabel("   Ambient "))
        self.sp_amb = QtWidgets.QDoubleSpinBox()
        self.sp_amb.setRange(-55, 200)
        self.sp_amb.setSuffix(" °C")
        self.sp_amb.setDecimals(1)
        self.sp_amb.setKeyboardTracking(False)
        tb.addWidget(self.sp_amb)
        tb.addWidget(QtWidgets.QLabel("   Mission "))
        self.sp_mis = QtWidgets.QDoubleSpinBox()
        self.sp_mis.setKeyboardTracking(False)
        tb.addWidget(self.sp_mis)
        self.cb_mis_unit = QtWidgets.QComboBox()
        self.cb_mis_unit.addItems(["hours", "years"])
        self.cb_mis_unit.setToolTip("Unit for the mission time (1 year = 8760 h). Switching converts the value.")
        tb.addWidget(self.cb_mis_unit)
        self._show_mission(8760.0, "h")
        tb.addWidget(QtWidgets.QLabel("   "))
        self.ck_der = QtWidgets.QCheckBox("Thermal derating of MTBF (Arrhenius)")
        tb.addWidget(self.ck_der)
        tb.addSeparator()
        run = QtWidgets.QPushButton("Analyse (F5)")
        run.clicked.connect(lambda: self.run_analysis())
        tb.addWidget(run)
        for w in (self.cb_scn, self.cb_src, self.cb_sys):
            w.currentIndexChanged.connect(self._settings_changed)
        self.sp_amb.valueChanged.connect(self._settings_changed)
        self.sp_mis.valueChanged.connect(self._settings_changed)
        self.ck_der.toggled.connect(self._settings_changed)
        self.cb_mis_unit.currentIndexChanged.connect(self._mission_unit_changed)

    # ---------------------------------------------------------------- project
    def _set_project(self, project: Project, path: str | None = None):
        self.project = project
        self.path = path
        self._reload_library()  # palette: built-in + global + this project's local parts
        self.scene.set_project(project)
        self.props.show_block(project, None)
        self._load_settings_widgets()
        self.dirty = False
        self.view.fit_all()
        self.run_analysis()
        self._update_title()

    def _load_settings_widgets(self):
        s = self.project.settings
        for w in (self.cb_scn, self.cb_src, self.sp_amb, self.sp_mis, self.ck_der):
            w.blockSignals(True)
        self.cb_scn.setCurrentIndex(1 if s.get("scenario") == "max" else 0)
        self.cb_src.setCurrentIndex({"min": 0, "typ": 1, "max": 2}.get(s.get("source_corner"), 1))
        self.sp_amb.setValue(float(s.get("ambient_c", 25.0)))
        self._show_mission(float(s.get("mission_h", 8760.0)), str(s.get("mission_unit", "h")))
        self.ck_der.setChecked(bool(s.get("thermal_derating", True)))
        for w in (self.cb_scn, self.cb_src, self.sp_amb, self.sp_mis, self.ck_der):
            w.blockSignals(False)
        self.act_show_mpn.blockSignals(True)
        self.act_show_mpn.setChecked(bool(s.get("show_mpn", True)))
        self.act_show_mpn.blockSignals(False)
        self._reload_system_state_combo()

    def _show_mission(self, hours: float, unit: str):
        """Put the mission time (hours) into the toolbar spin box in the given unit, without emitting."""
        per = HOURS_PER_YEAR if unit == "y" else 1.0
        for w in (self.sp_mis, self.cb_mis_unit):
            w.blockSignals(True)
        self.cb_mis_unit.setCurrentIndex(1 if unit == "y" else 0)
        self.sp_mis.setDecimals(2 if unit == "y" else 0)
        self.sp_mis.setRange(1.0 / per if unit == "h" else 0.01, 1e7 / per)
        self.sp_mis.setSuffix(" y" if unit == "y" else " h")
        self.sp_mis.setValue(hours / per)
        for w in (self.sp_mis, self.cb_mis_unit):
            w.blockSignals(False)

    def _mission_unit_changed(self, idx: int):
        s = self.project.settings
        s["mission_unit"] = "y" if idx == 1 else "h"
        self._show_mission(float(s.get("mission_h", 8760.0)), s["mission_unit"])  # same duration, new unit
        self._model_changed()

    def _toggle_show_mpn(self, on: bool):
        self.project.settings["show_mpn"] = bool(on)
        self.scene.update()
        self._mark_dirty()

    def _reload_system_state_combo(self):
        self.cb_sys.blockSignals(True)
        self.cb_sys.clear()
        self.cb_sys.addItem("Base")
        self.cb_sys.addItems(self.project.system_states)
        active = self.project.settings.get("active_system_state")
        idx = self.project.system_states.index(active) + 1 if active in self.project.system_states else 0
        self.cb_sys.setCurrentIndex(idx)
        self.cb_sys.blockSignals(False)

    def _manage_system_states(self):
        ManageSystemStatesDialog(self.project, self).exec()
        self._reload_system_state_combo()
        self.props.show_block(self.project, self.props.bid)
        self._model_changed()

    def _settings_changed(self, *_):
        s = self.project.settings
        s["scenario"] = "max" if self.cb_scn.currentIndex() == 1 else "typ"
        s["source_corner"] = ("min", "typ", "max")[self.cb_src.currentIndex()]
        idx = self.cb_sys.currentIndex()
        s["active_system_state"] = self.project.system_states[idx - 1] if idx > 0 else None
        s["ambient_c"] = self.sp_amb.value()
        s["mission_h"] = self.sp_mis.value() * (HOURS_PER_YEAR if s.get("mission_unit") == "y" else 1.0)
        s["thermal_derating"] = self.ck_der.isChecked()
        self._model_changed()

    def _confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        r = QtWidgets.QMessageBox.question(
            self, "Unsaved changes", "Save changes to the current project first?",
            QtWidgets.QMessageBox.StandardButton.Save | QtWidgets.QMessageBox.StandardButton.Discard
            | QtWidgets.QMessageBox.StandardButton.Cancel)
        B = QtWidgets.QMessageBox.StandardButton
        if r == B.Cancel:
            return False
        if r == B.Save:
            return self.save()
        return True

    def new_project(self):
        if self._confirm_discard():
            self._set_project(Project())

    def import_kicad(self, path: str | None = None):
        """Build a new project from a KiCad schematic (File > Import KiCad schematic, or --kicad on start)."""
        if not self._confirm_discard():
            return
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Import KiCad schematic", "",
                "KiCad project, schematic or netlist (*.kicad_pro *.kicad_sch *.net *.xml)")
            if not path:
                return
        from ..kicad.importer import import_schematic
        try:
            proj, rep = import_schematic(path, load_library())
        except Exception as ex:  # noqa: BLE001 - show any parse problem to the user
            QtWidgets.QMessageBox.critical(self, "Cannot import", f"{path}\n\n{type(ex).__name__}: {ex}")
            return
        dlg = KiCadImportDialog(rep, self)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        self._set_project(proj, None)
        self.dirty = True
        self._update_title()
        self.statusBar().showMessage(f"Imported {os.path.basename(path)}: {rep.summary()}", 8000)
        if dlg.lookup.isChecked() and rep.lookup_candidates:
            self._lookup_parts("\n".join(rep.lookup_candidates), apply_to_project=True)

    def load_example(self):
        if self._confirm_discard():
            self._set_project(build_example())
            self.dirty = True
            self._update_title()

    def open_dialog(self):
        if not self._confirm_discard():
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open project", "", "PowerTree project (*.json)")
        if path:
            self.open_path(path)

    def open_path(self, path: str):
        try:
            prj = Project.load(path)
        except Exception as ex:  # noqa: BLE001 - show any parse/validation problem to the user
            QtWidgets.QMessageBox.critical(self, "Cannot open project", f"{path}\n\n{ex}")
            return
        self._set_project(prj, path)

    def save(self) -> bool:
        if not self.path:
            return self.save_as()
        return self._write(self.path)

    def save_as(self) -> bool:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save project", self.path or "project.json",
                                                        "PowerTree project (*.json)")
        if not path:
            return False
        if not path.lower().endswith(".json"):
            path += ".json"
        return self._write(path)

    def _write(self, path: str) -> bool:
        try:
            self.project.save(path)
        except OSError as ex:
            QtWidgets.QMessageBox.critical(self, "Cannot save", str(ex))
            return False
        self.path, self.dirty = path, False
        self._update_title()
        self.statusBar().showMessage(f"Saved {path}", 4000)
        return True

    def closeEvent(self, e):
        if self._confirm_discard():
            e.accept()
        else:
            e.ignore()

    # --------------------------------------------------------------- reactions
    def _update_title(self):
        name = os.path.basename(self.path) if self.path else "untitled"
        self.setWindowTitle(f"{name}{' *' if self.dirty else ''} – PowerTree {__version__}")

    def _mark_dirty(self):
        if not self.dirty:
            self.dirty = True
            self._update_title()

    def _model_changed(self):
        self._mark_dirty()
        self._timer.start()

    def _ports_changed(self, bid: str):
        self.scene.refresh_block(bid)
        self._model_changed()

    def _renamed(self, bid: str):
        self.scene.refresh_block(bid)
        self._model_changed()

    def _conn_changed(self):
        self.scene.sync()  # the edited connection is a new object (frozen dataclass) - rebuild its wire item
        self._model_changed()

    def _block_selected(self, bid):
        self.props.show_block(self.project, bid)

    def _wire_selected(self, conn):
        self.props.show_connection(self.project, conn)

    def _selection_summary(self, ids):
        self._selected_ids = ids
        self._refresh_selection_panel()

    def _refresh_selection_panel(self):
        if self._selected_ids:
            self.props.show_selection(self.project, self.last_analysis, self._selected_ids)

    def _copy_block_properties(self):
        self.scene.copy_block_properties()

    def _paste_block_properties(self):
        self.scene.paste_block_properties()
        if self.props.bid in self.project.blocks:
            self.props.show_block(self.project, self.props.bid)  # refresh if showing a pasted-onto block

    # ---------------------------------------------------------------- part library
    def _reload_library(self):
        self.templates = load_library(self.project)
        self.lib.clear()
        self.lib.update(by_key(self.templates))  # same dict object the scene uses for drops
        self.palette_panel.set_library(self.templates)

    def _store_part(self, t, verb: str = "Saved") -> bool:
        """Write ``t`` to its library, asking before replacing a same-named part there."""
        where = "project library" if t.scope == "project" else "global library"
        if t.key in self.lib and QtWidgets.QMessageBox.question(
                self, "Save part", f"'{self.lib[t.key].label}' already exists in the {where}. Replace it?") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return False
        try:
            save_part(t, self.project)
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Save part", f"Could not write the part library:\n{exc}")
            return False
        if t.scope == "project" and self.project.id_unsaved:
            self._mark_dirty()  # the project file must record its id to find these parts again
        self._reload_library()
        self.statusBar().showMessage(f"{verb} '{t.label}' to the {where}.", 5000)
        return True

    def _lookup_parts(self, parts: str = "", apply_to_project: bool = False):
        from .part_lookup import PartLookupDialog  # imports the Anthropic SDK only when used
        cats = [t.category for t in self.templates if t.scope != "builtin"]
        dlg = PartLookupDialog(lambda t: self._store_part(t, "Saved"), cats, self)
        if parts:
            dlg.input.setPlainText(parts)
        dlg.exec()
        if apply_to_project:  # fill the imported blocks from the parts just saved
            from ..kicad.importer import apply_library
            done = apply_library(self.project, self.templates)
            if done:
                self.scene.sync()
                self.props.show_block(self.project, self.props.bid)
                self._model_changed()
                self.statusBar().showMessage(f"Filled {len(done)} block(s) from the part library.", 8000)

    def _save_library_part(self):
        blocks = [i.block for i in self.scene.selectedItems() if hasattr(i, "block")]
        if len(blocks) != 1:
            QtWidgets.QMessageBox.information(self, "Save part", "Select exactly one block to save as a part.")
            return
        b = blocks[0]
        mpn = str(b.get("mpn", "")).strip()
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Save block as library part")
        form = QtWidgets.QFormLayout(dlg)
        label = QtWidgets.QLineEdit(mpn or b.name)
        cat = QtWidgets.QComboBox()
        cat.setEditable(True)
        cat.addItems(list(dict.fromkeys(["My parts"] + [t.category for t in self.templates if t.scope != "builtin"])))
        rb_global = QtWidgets.QRadioButton("Global library - available in all your projects")
        rb_local = QtWidgets.QRadioButton("Project library - only shown while this project is open")
        rb_global.setChecked(True)
        scope_box = QtWidgets.QVBoxLayout()
        scope_box.addWidget(rb_global)
        scope_box.addWidget(rb_local)
        form.addRow("Part name in palette", label)
        form.addRow("Category", cat)
        form.addRow("Save to", scope_box)
        note = QtWidgets.QLabel("Saves the component, electrical/thermal, reliability settings and ports/rails. "
                                "State, system-state overrides, position and wiring are not saved.")
        note.setWordWrap(True)
        form.addRow(note)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted or not label.text().strip():
            return
        scope = "project" if rb_local.isChecked() else "global"
        self._store_part(template_from_block(b, label.text(), cat.currentText(), scope))

    def _copy_library_part(self, key: str, scope: str):
        t = self.lib.get(key)
        if t is not None and t.scope != "builtin":
            self._store_part(copy_to_scope(t, scope), "Copied")

    def _delete_library_part(self, key: str):
        t = self.lib.get(key)
        if t is None or t.scope == "builtin":
            return
        where = "this project's library" if t.scope == "project" else "your global library"
        if QtWidgets.QMessageBox.question(
                self, "Delete part", f"Delete '{t.label}' from {where}? Blocks already placed are not "
                "affected.") != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        try:
            delete_part(t, self.project)
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Delete part", f"Could not write the part library:\n{exc}")
            return
        self._reload_library()

    def _add_at_center(self, key: str):
        t = self.lib.get(key)
        if t:
            c = self.view.mapToScene(self.view.viewport().rect().center())
            self.scene.add_from_template(t, c)

    # ---------------------------------------------------------------- analysis
    def run_analysis(self):
        self._timer.stop()
        try:
            a = analyze(self.project)
            rel = compute(self.project, a)
        except Exception as ex:  # noqa: BLE001
            self.statusBar().showMessage(f"Analysis failed: {ex}", 8000)
            return
        self.last_analysis, self.last_rel = a, rel
        self.scene.apply_results(a)
        self.results.update_results(a, rel, float(self.project.settings.get("mission_h", 8760)))
        self._refresh_selection_panel()
        n_err = sum(1 for i in a.issues if i.severity == "error")
        self.statusBar().showMessage(
            f"Source {a.summary.p_source:.3f} W · heat in converters {a.summary.p_conv_loss:.3f} W · "
            f"{n_err} error(s)", 5000)

    # ----------------------------------------------------------------- exports
    def export_csv(self):
        if not self.last_analysis:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export results", "results.csv", "CSV (*.csv)")
        if not path:
            return
        a, rel = self.last_analysis, self.last_rel
        try:
            with open(path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["# Power"])
                w.writerow(["block", "kind", "vin_V", "iin_A", "pin_W", "pout_W", "heat_W", "iq_loss_W",
                            "efficiency", "tj_C", "status"])
                for bid in a.order:
                    r = a.blocks[bid]
                    w.writerow([r.name, r.kind, r.vin, r.iin, r.pin, r.pout, r.pdiss, r.p_iq, r.eff,
                                r.tj if r.kind != "source" else "", r.severity])
                w.writerow([])
                w.writerow(["# Connections"])
                w.writerow(["from", "to", "v_V", "i_A", "p_W"])
                for e in a.edges:
                    s, d = self.project.blocks[e.conn.src], self.project.blocks[e.conn.dst]
                    w.writerow([f"{s.name}.{s.out_label(e.conn.src_port)}", f"{d.name}.{d.in_label(e.conn.dst_port)}",
                                e.v, e.i, e.p])
                w.writerow([])
                w.writerow(["# Reliability"])
                w.writerow(["block", "included", "severity", "critical_item", "fit", "mtbf_h", "tj_C", "accel_factor", "share", "note"])
                for b in rel.blocks:
                    w.writerow([b.name, b.included, b.severity_label, b.critical_item, b.fit if b.included else "", b.mtbf or "",
                                b.tj if b.included else "", b.af if b.included else "",
                                b.share if b.included else "", b.note])
                for name, sev, r in (("LOSS_OF_MISSION", "1-2", rel), ("NO_MAJOR_DEGRADATION", "1-3", rel.no_major),
                                     ("FULL_CAPABILITY", "1-4", rel.full)):
                    if r is not None:
                        w.writerow([name, "", sev, "", r.fit, r.mtbf or "", "", "", "",
                                    f"R({rel.mission_h:g}h)={r.r_mission}"])
                w.writerow([])
                w.writerow(["# FMECA"])
                w.writerow(FMECA_HEADER)
                for m in rel.fmeca:
                    w.writerow(fmeca_row(m))
                w.writerow([])
                w.writerow(["# Issues"])
                for i in a.issues:
                    w.writerow([i.severity, i.message])
        except OSError as ex:
            QtWidgets.QMessageBox.critical(self, "Cannot export", str(ex))

    def export_excel(self):
        if not self.last_analysis:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export results", "results.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        a, rel = self.last_analysis, self.last_rel
        try:
            wb = Workbook()
            pw = wb.active
            pw.title = "Power"
            pw.append(["block", "kind", "vin_V", "iin_A", "pin_W", "pout_W", "heat_W", "iq_loss_W",
                      "efficiency", "tj_C", "status"])
            for bid in a.order:
                r = a.blocks[bid]
                pw.append([r.name, r.kind, r.vin, r.iin, r.pin, r.pout, r.pdiss, r.p_iq, r.eff,
                          r.tj if r.kind != "source" else None, r.severity])

            cw = wb.create_sheet("Connections")
            cw.append(["from", "to", "v_V", "i_A", "p_W"])
            for e in a.edges:
                s, d = self.project.blocks[e.conn.src], self.project.blocks[e.conn.dst]
                cw.append([f"{s.name}.{s.out_label(e.conn.src_port)}", f"{d.name}.{d.in_label(e.conn.dst_port)}",
                          e.v, e.i, e.p])

            rw = wb.create_sheet("Reliability")
            rw.append(["block", "included", "severity", "critical_item", "fit", "mtbf_h", "tj_C", "accel_factor", "share", "note"])
            for b in rel.blocks:
                rw.append([b.name, b.included, b.severity_label, b.critical_item, b.fit if b.included else None, b.mtbf,
                          b.tj if b.included else None, b.af if b.included else None,
                          b.share if b.included else None, b.note])
            for name, sev, r in (("LOSS_OF_MISSION", "1-2", rel), ("NO_MAJOR_DEGRADATION", "1-3", rel.no_major),
                                 ("FULL_CAPABILITY", "1-4", rel.full)):
                if r is not None:
                    rw.append([name, None, sev, None, r.fit, r.mtbf, None, None, None,
                              f"R({rel.mission_h:g}h)={r.r_mission}"])

            fw = wb.create_sheet("FMECA")
            fw.append(FMECA_HEADER)
            for m in rel.fmeca:
                fw.append(fmeca_row(m))
            iw = wb.create_sheet("Issues")
            iw.append(["severity", "message"])
            for i in a.issues:
                iw.append([i.severity, i.message])

            for sheet in wb.worksheets:
                for col in sheet.columns:
                    width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
                    sheet.column_dimensions[col[0].column_letter].width = min(width + 2, 60)
            wb.save(path)
        except OSError as ex:
            QtWidgets.QMessageBox.critical(self, "Cannot export", str(ex))

    def _canvas_rect(self):
        self.scene.clearSelection()
        return self.scene.itemsBoundingRect().adjusted(-30, -30, 30, 30)

    def export_png(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export canvas", "power_tree.png", "PNG (*.png)")
        if not path:
            return
        rect = self._canvas_rect()
        img = QtGui.QImage(int(rect.width() * 2), int(rect.height() * 2), QtGui.QImage.Format.Format_ARGB32)
        img.fill(QtGui.QColor("#f6f7f9"))
        p = QtGui.QPainter(img)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        self.scene.render(p, QtCore.QRectF(img.rect()), rect)
        p.end()
        img.save(path)

    def export_svg(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export canvas", "power_tree.svg", "SVG (*.svg)")
        if not path:
            return
        rect = self._canvas_rect()
        gen = QtSvg.QSvgGenerator()
        gen.setFileName(path)
        gen.setSize(QtCore.QSize(max(int(rect.width()), 1), max(int(rect.height()), 1)))
        gen.setViewBox(QtCore.QRectF(0, 0, rect.width(), rect.height()))
        gen.setTitle(os.path.basename(self.path) if self.path else "PowerTree canvas")
        p = QtGui.QPainter(gen)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        self.scene.render(p, QtCore.QRectF(0, 0, rect.width(), rect.height()), rect)
        p.end()

    def export_pdf(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export canvas", "power_tree.pdf", "PDF (*.pdf)")
        if not path:
            return
        rect = self._canvas_rect()
        dpi = 150
        writer = QtGui.QPdfWriter(path)
        writer.setResolution(dpi)
        mm = QtCore.QSizeF(rect.width() / dpi * 25.4, rect.height() / dpi * 25.4)
        writer.setPageSize(QtGui.QPageSize(mm, QtGui.QPageSize.Unit.Millimeter))
        writer.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0))
        p = QtGui.QPainter(writer)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        target = QtCore.QRectF(0, 0, p.device().width(), p.device().height())
        self.scene.render(p, target, rect)
        p.end()

    def export_chart(self):
        if not self.last_rel or not self.last_rel.mtbf:
            QtWidgets.QMessageBox.information(self, "Export reliability chart",
                                              "Run the analysis first - no reliability curve to export yet.")
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export reliability chart", "reliability.png",
            "PNG (*.png);;PDF (*.pdf);;SVG (*.svg)")
        if not path:
            return
        try:
            self.results.plot.fig.savefig(path, dpi=200, facecolor="white")
        except (OSError, ValueError) as ex:
            QtWidgets.QMessageBox.critical(self, "Cannot export", str(ex))

    def _about(self):
        QtWidgets.QMessageBox.about(
            self, "PowerTree",
            f"PowerTree {__version__}\n\nPower/heat estimation and MTBF reliability for electronics "
            "architectures.\n\nBuilt-in part values are illustrative placeholders - replace them with "
            "datasheet data.")


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    app = QtWidgets.QApplication(argv)
    app.setApplicationName("PowerTree")
    path = argv[1] if len(argv) > 1 else None
    kicad = path if path and path.lower().endswith((".kicad_pro", ".kicad_sch", ".net", ".xml")) else None
    win = MainWindow(None if kicad else path)
    win.show()
    if kicad:  # e.g. launched from the KiCad plugin: import that schematic straight away
        QtCore.QTimer.singleShot(0, lambda: win.import_kicad(kicad))
    return app.exec()
