"""Side panels: part palette, property editor, results tables."""
from __future__ import annotations

from collections import Counter

from ..analysis import AnalysisResult, status_label, subset_summary
from ..library import Template
from ..model import (BLOCK_FIELDS, COMPONENT_FIELDS, FAILURE_EFFECTS, PART_REL_KEYS, PORT_FIELDS, RELIABILITY_FIELDS,
                     SEVERITY_CHOICES, STATE_FIELDS, Connection, FieldSpec, Project, parse_curve)
from ..reliability import compute as compute_reliability, fmt_fit
from .canvas import MIME
from .qt import QtCore, QtGui, QtWidgets, Signal  # noqa: F401 - imported first so matplotlib picks the same Qt binding

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

Qt = QtCore.Qt


# ============================================================================
# Palette
# ============================================================================
class PalettePanel(QtWidgets.QTreeWidget):
    addRequested = Signal(str)  # double-click: add at view centre
    deleteRequested = Signal(str)  # context menu on a saved (project/global) part
    copyRequested = Signal(str, str)  # (key, target scope) - copy a saved part to the other library

    SCOPE_TITLES = {"project": "Project library (this project)", "global": "Global library (all projects)"}

    def __init__(self, lib: list[Template]):
        super().__init__()
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragOnly)
        self.setToolTip("Drag a part onto the canvas (or double-click to add it). "
                        "Right-click a saved part to copy it to the other library or delete it.")
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.itemDoubleClicked.connect(self._dbl)
        self.set_library(lib)

    def set_library(self, lib: list[Template]) -> None:
        """Saved parts first (project, then global, each under its own heading with categories inside),
        then the built-in categories as before."""
        self.clear()
        heads: dict[str, QtWidgets.QTreeWidgetItem] = {}
        cats: dict[tuple, QtWidgets.QTreeWidgetItem] = {}

        def folder(text, parent=None):
            c = QtWidgets.QTreeWidgetItem([text])
            c.setFlags(Qt.ItemFlag.ItemIsEnabled)
            if parent is None:
                self.addTopLevelItem(c)
            else:
                parent.addChild(c)
            return c
        order = {"project": 0, "global": 1, "builtin": 2}
        for t in sorted(lib, key=lambda t: order.get(t.scope, 2)):  # stable: keeps each library's own order
            if t.scope in self.SCOPE_TITLES:
                if t.scope not in heads:
                    heads[t.scope] = folder(self.SCOPE_TITLES[t.scope])
                    f = heads[t.scope].font(0)
                    f.setBold(True)
                    heads[t.scope].setFont(0, f)
                parent_key, parent = (t.scope, t.category), heads[t.scope]
            else:
                parent_key, parent = ("builtin", t.category), None
            if parent_key not in cats:
                cats[parent_key] = folder(t.category, parent)
            it = QtWidgets.QTreeWidgetItem([t.label])
            it.setData(0, Qt.ItemDataRole.UserRole, t.key)
            it.setData(0, Qt.ItemDataRole.UserRole + 1, t.scope)
            mpn = str(t.params.get("mpn", "")).strip()
            it.setToolTip(0, f"{t.kind} - {mpn}" if mpn else t.kind)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled)
            cats[parent_key].addChild(it)
        self.expandAll()

    def _context_menu(self, pos) -> None:
        it = self.itemAt(pos)
        scope = it.data(0, Qt.ItemDataRole.UserRole + 1) if it is not None else None
        if scope not in self.SCOPE_TITLES:
            return
        key = it.data(0, Qt.ItemDataRole.UserRole)
        other = "global" if scope == "project" else "project"
        menu = QtWidgets.QMenu(self)
        copy_act = menu.addAction(f"Copy to {'global' if other == 'global' else 'project'} library")
        del_act = menu.addAction(f"Delete '{it.text(0)}' from {scope} library")
        chosen = menu.exec(self.viewport().mapToGlobal(pos))
        if chosen is copy_act:
            self.copyRequested.emit(key, other)
        elif chosen is del_act:
            self.deleteRequested.emit(key)

    def _dbl(self, item, _col):
        key = item.data(0, Qt.ItemDataRole.UserRole)
        if key:
            self.addRequested.emit(key)

    def startDrag(self, supported_actions):
        it = self.currentItem()
        key = it.data(0, Qt.ItemDataRole.UserRole) if it else None
        if not key:
            return
        drag = QtGui.QDrag(self)
        md = QtCore.QMimeData()
        md.setData(MIME, key.encode("utf-8"))
        drag.setMimeData(md)
        drag.exec(Qt.DropAction.CopyAction)


# ============================================================================
# Properties
# ============================================================================
def _label(spec: FieldSpec) -> str:
    return f"{spec.label} [{spec.unit}]" if spec.unit else spec.label


def _group_numbers(ports: list[dict]) -> list[str]:
    """One running number per rail, except rails sharing a (non-empty) Group with the rail right
    above them, which repeat that same number - a grouped block of rails counts as one item.
    Shown as its own "Grp #" column, separate from the table's plain row serial number."""
    nums: list[str] = []
    n = 0
    prev_group = None
    for p in ports:
        g = str(p.get("group", "")).strip()
        if not (g and g == prev_group):
            n += 1
        nums.append(str(n))
        prev_group = g
    return nums


class PropertiesPanel(QtWidgets.QScrollArea):
    changed = Signal()  # a parameter changed
    portsChanged = Signal(str)  # ports edited / added / removed (block id)
    renamed = Signal(str)
    connChanged = Signal()  # a connection's priority/share changed

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.project: Project | None = None
        self.bid: str | None = None
        self._building = False
        self._table = None
        self.show_block(None, None)

    # -- helpers -----------------------------------------------------------------
    def _editor(self, spec: FieldSpec, value, setter):
        if spec.type == "bool":
            w = QtWidgets.QCheckBox()
            w.setChecked(bool(value))
            w.toggled.connect(lambda c: setter(bool(c)))
        elif spec.type == "choice":
            w = QtWidgets.QComboBox()
            w.addItems(list(spec.choices))
            w.setCurrentText(str(value))
            w.currentTextChanged.connect(setter)
        elif spec.type == "str":
            w = QtWidgets.QLineEdit(str(value))
            w.editingFinished.connect(lambda: setter(w.text()))
        elif spec.type == "int":
            w = QtWidgets.QSpinBox()
            w.setRange(int(spec.lo), int(min(spec.hi, 2 ** 31 - 1)))
            w.setValue(int(value))
            w.setKeyboardTracking(False)
            w.valueChanged.connect(lambda v: setter(int(v)))
        else:
            w = QtWidgets.QDoubleSpinBox()
            w.setDecimals(spec.decimals)
            w.setRange(spec.lo / spec.scale, spec.hi / spec.scale)
            w.setValue(float(value) / spec.scale)
            w.setKeyboardTracking(False)
            w.setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
            w.valueChanged.connect(lambda v: setter(round(float(v) * spec.scale, 12)))
        if spec.tip:
            w.setToolTip(spec.tip)
        return w

    def _group(self, title: str, specs, store: dict, after=None) -> QtWidgets.QGroupBox:
        box = QtWidgets.QGroupBox(title)
        form = QtWidgets.QFormLayout(box)
        for spec in specs:
            def setter(v, key=spec.key):
                if self._building:
                    return
                store[key] = v
                if after is not None:
                    after(key)
                self.changed.emit()
            form.addRow(_label(spec), self._editor(spec, store.get(spec.key, spec.default), setter))
        return box

    # -- build ---------------------------------------------------------------------
    def show_block(self, project: Project | None, bid: str | None) -> None:
        self.project, self.bid = project, bid
        self._table = None
        old = self.takeWidget()  # deleteLater: this may run inside a signal of a widget being replaced
        if old is not None:
            old.deleteLater()
        host = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(host)
        self.setWidget(host)
        if project is None or bid is None or bid not in project.blocks:
            msg = QtWidgets.QLabel("Select a block to edit its parameters.\n\n"
                                   "• Drag parts from the palette onto the canvas\n"
                                   "• Drag from a round port to another port to wire them\n"
                                   "• Select + Delete removes blocks / wires")
            msg.setWordWrap(True)
            msg.setAlignment(Qt.AlignmentFlag.AlignTop)
            lay.addWidget(msg)
            lay.addStretch(1)
            return
        b = project.blocks[bid]
        self._building = True

        top = QtWidgets.QGroupBox(f"{b.kind.title()}")
        f = QtWidgets.QFormLayout(top)
        name = QtWidgets.QLineEdit(b.name)

        def rename():
            n = name.text().strip()
            if n and n != b.name:
                b.name = n
                self.renamed.emit(bid)
        name.editingFinished.connect(rename)
        f.addRow("Name", name)

        for spec in STATE_FIELDS:
            def setter(v, key=spec.key):
                if self._building:
                    return
                b.params[key] = v
                self.changed.emit()
            f.addRow(_label(spec), self._editor(spec, b.params.get(spec.key, spec.default), setter))
        lay.addWidget(top)

        if project.system_states:
            lay.addWidget(self._state_overrides_box(project, b))

        lay.addWidget(self._component_box(b))

        specs = BLOCK_FIELDS[b.kind]
        if specs:
            lay.addWidget(self._group("Electrical / thermal", specs, b.params))
        if PORT_FIELDS[b.kind]:
            lay.addWidget(self._ports_box(b))
        lay.addWidget(self._reliability_box(project, b))
        lay.addStretch(1)
        self._building = False

    def _refresh_later(self) -> None:
        """Rebuild the panel for the current block once the signal that asked for it has returned."""
        project, bid = self.project, self.bid
        QtCore.QTimer.singleShot(0, lambda: self.show_block(project, bid) if self.bid == bid else None)

    def _reliability_box(self, project: Project, b) -> QtWidgets.QGroupBox:
        def after(key):
            if key in PART_REL_KEYS:
                project.push_part_reliability(b.id)  # same part number = same datasheet figures
            elif key == "rel_own":
                project.link_part_reliability(b.id)
                self._refresh_later()
        box = self._group("Reliability", RELIABILITY_FIELDS, b.params, after)
        mpn = str(b.get("mpn", "")).strip()
        if mpn:
            n = len(project.part_peers(b.id))
            if b.get("rel_own", False):
                text = f"Own reliability data - not shared with other {mpn} blocks."
            elif n:
                text = f"MTBF/FIT data is shared with {n} other {mpn} block(s) - edits here update them too."
            else:
                text = ""
            if text:
                hint = QtWidgets.QLabel(text)
                hint.setWordWrap(True)
                hint.setStyleSheet("color: gray;")
                box.layout().insertRow(0, hint)
        box.layout().addRow(self._failure_modes_box(project, b))
        return box

    MODE_COLS = ["Failure mode", "Share [%]", "Effect", "Severity (degraded only)",
                 "Detection / compensating provisions"]

    def _failure_modes_box(self, project: Project, b) -> QtWidgets.QGroupBox:
        """FMEA failure modes of this part: name, share of its failure rate, effect, provisions."""
        box = QtWidgets.QGroupBox("Failure modes (FMEA)")
        v = QtWidgets.QVBoxLayout(box)
        tip = QtWidgets.QLabel("Split the failure rate over the part's failure modes (e.g. from FMD-2016 or the "
                               "manufacturer). Shorts and overvoltage take out other blocks through the wiring and "
                               "defeat redundancy. Any share left below 100 % counts as loss of output.")
        tip.setWordWrap(True)
        tip.setStyleSheet("color: gray;")
        v.addWidget(tip)
        tbl = QtWidgets.QTableWidget(0, len(self.MODE_COLS))
        tbl.setHorizontalHeaderLabels(self.MODE_COLS)
        tbl.horizontalHeader().setStretchLastSection(True)
        tbl.setMinimumHeight(110)
        v.addWidget(tbl)
        total = QtWidgets.QLabel()
        v.addWidget(total)
        sev_choices = list(SEVERITY_CHOICES[1:])

        def combo(choices, current):
            cb = QtWidgets.QComboBox()
            cb.addItems(choices)
            cb.setCurrentText(current if current in choices else choices[-1])
            cb.currentTextChanged.connect(lambda _t: save())
            return cb

        def add_row(m: dict) -> None:
            r = tbl.rowCount()
            tbl.insertRow(r)
            tbl.setItem(r, 0, QtWidgets.QTableWidgetItem(str(m.get("mode", ""))))
            tbl.setItem(r, 1, QtWidgets.QTableWidgetItem(f"{float(m.get('share', 0.0)) * 100:g}"))
            tbl.setCellWidget(r, 2, combo(list(FAILURE_EFFECTS), str(m.get("effect", FAILURE_EFFECTS[0]))))
            tbl.setCellWidget(r, 3, combo(sev_choices, str(m.get("severity", sev_choices[-1]))))
            tbl.setItem(r, 4, QtWidgets.QTableWidgetItem(str(m.get("detection", ""))))

        def rows() -> list[dict]:
            out = []
            for r in range(tbl.rowCount()):
                try:
                    share = float((tbl.item(r, 1).text() if tbl.item(r, 1) else "0").strip() or 0) / 100.0
                except ValueError:
                    share = 0.0
                out.append({"mode": tbl.item(r, 0).text().strip() if tbl.item(r, 0) else "",
                            "share": max(0.0, share), "effect": tbl.cellWidget(r, 2).currentText(),
                            "severity": tbl.cellWidget(r, 3).currentText(),
                            "detection": tbl.item(r, 4).text() if tbl.item(r, 4) else ""})
            return out

        def show_total(modes: list[dict]) -> None:
            s = sum(m["share"] for m in modes) * 100
            if not modes:
                total.setText("No modes: every failure is loss of output.")
            elif s > 100.0 + 1e-6:
                total.setText(f"<span style='color:#d92d20'>Shares sum to {s:g} % - scaled down to 100 %.</span>")
            else:
                total.setText(f"Shares sum to {s:g} %" + (f"; remaining {100 - s:g} % = loss of output." if s < 100 - 1e-6
                                                         else "."))

        def save() -> None:
            if self._building:
                return
            modes = rows()
            b.params["failure_modes"] = modes
            show_total(modes)
            project.push_part_reliability(b.id)  # failure-mode distribution is part data
            self.changed.emit()

        building = self._building
        self._building = True
        for m in b.get("failure_modes") or []:
            add_row(m)
        self._building = building
        show_total(rows())
        tbl.itemChanged.connect(lambda _it: save())
        tbl.resizeColumnsToContents()

        btns = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("+ Add mode")
        rem = QtWidgets.QPushButton("– Remove selected")

        def on_add():
            self._building = True
            add_row({"mode": "", "share": 0.0, "effect": FAILURE_EFFECTS[0]})
            self._building = False
            save()

        def on_remove():
            for r in sorted({i.row() for i in tbl.selectedIndexes()}, reverse=True):
                tbl.removeRow(r)
            save()
        add.clicked.connect(on_add)
        rem.clicked.connect(on_remove)
        btns.addWidget(add)
        btns.addWidget(rem)
        v.addLayout(btns)
        return box

    def show_connection(self, project: Project | None, conn: Connection | None) -> None:
        # no-op when nothing is selected: the sibling blockSelected(None) emitted alongside this
        # already resets the panel to its placeholder, or a block selection is about to replace it
        if project is None or conn is None:
            return
        self.project, self.bid = project, None
        self._table = None
        old = self.takeWidget()
        if old is not None:
            old.deleteLater()
        host = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(host)
        self.setWidget(host)
        self._building = True

        src, dst = project.blocks[conn.src], project.blocks[conn.dst]
        src_label = src.out_label(conn.src_port)
        dst_label = dst.in_label(conn.dst_port) if dst.kind == "load" else "VIN"
        mode = project.port_redundancy(conn.dst, conn.dst_port)

        box = QtWidgets.QGroupBox("Connection")
        f = QtWidgets.QFormLayout(box)
        f.addRow("From", QtWidgets.QLabel(f"{src.name} / {src_label}"))
        f.addRow("To", QtWidgets.QLabel(f"{dst.name} / {dst_label}"))
        f.addRow("Redundancy mode", QtWidgets.QLabel(mode.replace("_", " ")))

        if mode == "single":
            note = QtWidgets.QLabel("Single input - connect another source to this rail/VIN and set a "
                                    "redundancy mode on the destination (block or port) to edit priority/share.")
            note.setWordWrap(True)
            f.addRow(note)
        else:
            conn_ref = [conn]  # rebound after each edit so later edits target the live Connection

            pr = QtWidgets.QSpinBox()
            pr.setRange(0, 99)
            pr.setValue(conn.priority)
            pr.setToolTip("Lower wins in hot/cold standby mode (0 = primary); ignored in hot-shared mode.")

            def set_priority(v):
                if self._building:
                    return
                conn_ref[0] = self.project.set_connection_meta(conn_ref[0], priority=int(v))
                self.connChanged.emit()
            pr.valueChanged.connect(set_priority)
            f.addRow("Priority (standby)", pr)

            sh = QtWidgets.QDoubleSpinBox()
            sh.setRange(0.0, 1000.0)
            sh.setDecimals(3)
            sh.setValue(conn.share)
            sh.setToolTip("Relative weight for current sharing in hot-shared mode (equal by default).")

            def set_share(v):
                if self._building:
                    return
                conn_ref[0] = self.project.set_connection_meta(conn_ref[0], share=float(v))
                self.connChanged.emit()
            sh.valueChanged.connect(set_share)
            f.addRow("Share (shared)", sh)

        lay.addWidget(box)
        lay.addStretch(1)
        self._building = False

    def show_selection(self, project: Project | None, analysis: AnalysisResult | None,
                       block_ids: set | None) -> None:
        """Power/reliability for an arbitrary multi-block selection (e.g. one branch of a large tree)."""
        # no-op when there isn't a multi-selection: the sibling blockSelected/wireSelected(None) emitted
        # alongside this already resets the panel, or a single-item selection is about to replace it
        if project is None or not block_ids:
            return
        self.project, self.bid = project, None
        self._table = None
        old = self.takeWidget()
        if old is not None:
            old.deleteLater()
        host = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(host)
        self.setWidget(host)

        lay.addWidget(self._selection_state_box(project, block_ids))

        box = QtWidgets.QGroupBox(f"Selection ({len(block_ids)} blocks)")
        v = QtWidgets.QVBoxLayout(box)
        if analysis is None:
            msg = QtWidgets.QLabel("Run the analysis (F5) to see power/reliability for this selection.")
            msg.setWordWrap(True)
            v.addWidget(msg)
        else:
            s = subset_summary(analysis, project, block_ids)
            lines = []
            if s.p_in_external:
                lines.append(f"<b>Power in</b> (from outside the selection) {s.p_in_external:.3f} W")
            if s.p_in_internal:
                lines.append(f"<b>Power in</b> (sources inside the selection) {s.p_in_internal:.3f} W")
            lines.append(f"<b>Heat dissipated inside</b> {s.p_heat:.3f} W")
            if s.p_out_external:
                lines.append(f"<b>Power passed to outside</b> {s.p_out_external:.3f} W")
            if s.p_load:
                lines.append(f"<b>Load power inside</b> {s.p_load:.3f} W")
            if s.eff is not None:
                lines.append(f"<b>Section efficiency</b> {s.eff * 100:.1f} %")
            lbl = QtWidgets.QLabel("<br>".join(lines))
            lbl.setTextFormat(Qt.TextFormat.RichText)
            lbl.setWordWrap(True)
            v.addWidget(lbl)

            rel = compute_reliability(project, analysis, block_ids=block_ids)
            mt = "n/a" if rel.mtbf is None else f"{rel.mtbf:,.0f} h ({rel.mtbf / 8760:.1f} y)"
            rm = "n/a" if rel.r_mission is None else f"{rel.r_mission * 100:.3f} %"
            rel_lbl = QtWidgets.QLabel(f"<b>Subset FIT</b> {fmt_fit(rel.fit)} &nbsp; <b>MTBF</b> {mt} &nbsp; "
                                       f"<b>R({rel.mission_label})</b> {rm}")
            rel_lbl.setTextFormat(Qt.TextFormat.RichText)
            rel_lbl.setWordWrap(True)
            v.addWidget(rel_lbl)

            rows = [r for r in rel.blocks if r.included]
            tbl = QtWidgets.QTableWidget(len(rows), 3)
            tbl.setHorizontalHeaderLabels(["Block", "Heat [W]", "FIT"])
            tbl.verticalHeader().setVisible(False)
            tbl.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
            for i, r in enumerate(rows):
                br = analysis.blocks.get(r.block_id)
                tbl.setItem(i, 0, _ro(r.name, align_right=False))
                tbl.setItem(i, 1, _ro(f"{br.pdiss:.3f}" if br else "-"))
                tbl.setItem(i, 2, _ro(fmt_fit(r.fit)))
            tbl.resizeColumnsToContents()
            v.addWidget(tbl)
        lay.addWidget(box)
        lay.addStretch(1)

    def _selection_state_box(self, project: Project, block_ids: set) -> QtWidgets.QGroupBox:
        """Set State (base, and per system state) on every selected block at once."""
        box = QtWidgets.QGroupBox(f"Set for all {len(block_ids)} selected blocks")
        f = QtWidgets.QFormLayout(box)
        blocks = [project.blocks[bid] for bid in block_ids if bid in project.blocks]
        rows = [(None, "State", ["on", "idle", "off"], [str(b.get("state", "on")) for b in blocks])]
        rows += [(name, name, ["base", "on", "idle", "off"], [b.state_overrides.get(name, "base") for b in blocks])
                 for name in project.system_states]
        rows.append(("severity", "Failure severity", list(SEVERITY_CHOICES),
                     [str(b.get("severity", "auto")) for b in blocks]))
        for system_state, label, choices, current in rows:
            cb = QtWidgets.QComboBox()
            mixed = len(set(current)) > 1
            if mixed:
                cb.addItem("(mixed)")
            cb.addItems(choices)
            cb.setCurrentText("(mixed)" if mixed else current[0])
            cb.setToolTip("Applies to every selected block. " + (
                "ECSS-Q-ST-30 severity of losing the block - see the Reliability field's tooltip."
                if system_state == "severity" else
                "'base' = no override - the block's own State is used in this system state."
                if system_state else "The blocks' base State (used when no system-state override applies)."))

            def apply(text, system_state=system_state, cb=cb):
                if text == "(mixed)":
                    return
                if system_state == "severity":
                    n = sum(1 for b in blocks if b.get("severity", "auto") != text)
                    for b in blocks:
                        b.params["severity"] = text
                else:
                    n = project.set_block_states([b.id for b in blocks], text, system_state)
                if n:
                    i = cb.findText("(mixed)")
                    if i >= 0:
                        cb.blockSignals(True)
                        cb.removeItem(i)
                        cb.blockSignals(False)
                    self.changed.emit()
            cb.currentTextChanged.connect(apply)
            f.addRow(label, cb)
        return box

    def _state_overrides_box(self, project: Project, b) -> QtWidgets.QGroupBox:
        box = QtWidgets.QGroupBox("Per-state overrides")
        f = QtWidgets.QFormLayout(box)
        for name in project.system_states:
            cb = QtWidgets.QComboBox()
            cb.addItems(["base", "on", "idle", "off"])
            cb.setCurrentText(b.state_overrides.get(name, "base"))
            cb.setToolTip("'base' = no override - this system state uses the block's own State "
                         "field above.")

            def set_override(text, name=name):
                if self._building:
                    return
                if text == "base":
                    b.state_overrides.pop(name, None)
                else:
                    b.state_overrides[name] = text
                self.changed.emit()
            cb.currentTextChanged.connect(set_override)
            f.addRow(name, cb)
        return box

    def _component_box(self, b) -> QtWidgets.QGroupBox:
        box = QtWidgets.QGroupBox("Component")
        form = QtWidgets.QFormLayout(box)
        for spec in COMPONENT_FIELDS:
            def setter(v, key=spec.key):
                if self._building or b.params.get(key) == v:
                    return
                b.params[key] = v
                if key == "mpn" and self.project is not None:
                    self.project.link_part_reliability(b.id)  # pick up (or share) the part's MTBF/FIT data
                    self._refresh_later()
                self.changed.emit()
            editor = self._editor(spec, b.params.get(spec.key, spec.default), setter)
            if spec.key == "datasheet_url":
                row = QtWidgets.QHBoxLayout()
                row.addWidget(editor)
                open_btn = QtWidgets.QPushButton("Open")
                open_btn.setToolTip("Open the datasheet URL in your browser.")

                def open_url(url_edit=editor):
                    url = url_edit.text().strip()
                    if url:
                        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
                open_btn.clicked.connect(open_url)
                row.addWidget(open_btn)
                form.addRow(_label(spec), row)
            else:
                form.addRow(_label(spec), editor)
        return box

    def _ports_box(self, b) -> QtWidgets.QGroupBox:
        title = {"source": "Output rails", "regulator": "Outputs", "load": "Input rails"}[b.kind]
        box = QtWidgets.QGroupBox(title)
        v = QtWidgets.QVBoxLayout(box)
        specs = PORT_FIELDS[b.kind]
        tbl = QtWidgets.QTableWidget(len(b.ports), len(specs) + 1)  # +1 for the leading "Grp #" column
        self._table = tbl
        tbl.setHorizontalHeaderLabels(["Grp #"] + [_label(s) for s in specs])
        tbl.verticalHeader().setVisible(True)  # plain serial number - always one per row
        tbl.setMinimumHeight(130)
        tbl.horizontalHeader().setStretchLastSection(True)
        grp_nums = _group_numbers(b.ports)
        for r, port in enumerate(b.ports):
            tbl.setItem(r, 0, _ro(grp_nums[r], align_right=False))
            for c, spec in enumerate(specs):
                self._cell(tbl, r, c + 1, spec, port)
        tbl.resizeColumnsToContents()
        tbl.itemChanged.connect(lambda item: self._cell_edited(b, specs, item))
        v.addWidget(tbl)

        groups = Counter(str(p.get("group", "")).strip() for p in b.ports if str(p.get("group", "")).strip())
        if groups:
            text = ", ".join(f"{name} ({n} rail{'s' if n != 1 else ''})" for name, n in groups.items())
            summary = QtWidgets.QLabel(f"Groups: {text}  (rails sharing a group share one Grp # - each "
                                       "row still keeps its own plain serial number on the left)")
            summary.setWordWrap(True)
            summary.setStyleSheet("color: #4b5563;")
            v.addWidget(summary)

        row1 = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("+ Add")
        rem = QtWidgets.QPushButton("− Remove selected")
        add.clicked.connect(lambda: self._add_port(b))
        rem.clicked.connect(lambda: self._remove_port(b))
        row1.addWidget(add)
        row1.addWidget(rem)
        v.addLayout(row1)

        row2 = QtWidgets.QHBoxLayout()
        up = QtWidgets.QPushButton("↑ Move up")
        down = QtWidgets.QPushButton("↓ Move down")
        up.setToolTip("Reorder this rail - wiring follows it, nothing is rewired.")
        down.setToolTip("Reorder this rail - wiring follows it, nothing is rewired.")
        up.clicked.connect(lambda: self._move_port(b, -1))
        down.clicked.connect(lambda: self._move_port(b, 1))
        row2.addWidget(up)
        row2.addWidget(down)
        v.addLayout(row2)

        row3 = QtWidgets.QHBoxLayout()
        grp = QtWidgets.QPushButton("Group selected")
        ungrp = QtWidgets.QPushButton("Ungroup selected")
        grp.setToolTip("Select 2+ adjacent rails fed from the same source and group them - they'll "
                       "share one serial number above.")
        grp.clicked.connect(lambda: self._group_selected(b))
        ungrp.clicked.connect(lambda: self._ungroup_selected(b))
        row3.addWidget(grp)
        row3.addWidget(ungrp)
        v.addLayout(row3)
        return box

    @staticmethod
    def _fmt(spec: FieldSpec, value) -> str:
        if spec.type == "str":
            return str(value)
        if spec.type == "int":
            return str(int(value))
        return f"{float(value) / spec.scale:.6g}"

    def _cell(self, tbl, r, c, spec, port) -> None:
        if spec.type == "choice":
            cb = QtWidgets.QComboBox()
            cb.addItems(list(spec.choices))
            cb.setCurrentText(str(port.get(spec.key, spec.default)))

            def picked(text, port=port, key=spec.key):
                if self._building:
                    return
                port[key] = text
                self.portsChanged.emit(self.bid)
            cb.currentTextChanged.connect(picked)
            tbl.setCellWidget(r, c, cb)
        else:
            it = QtWidgets.QTableWidgetItem(self._fmt(spec, port.get(spec.key, spec.default)))
            if spec.tip:
                it.setToolTip(spec.tip)
            tbl.setItem(r, c, it)

    def _cell_edited(self, b, specs, item) -> None:
        if self._building:
            return
        r, c = item.row(), item.column() - 1  # column 0 is the read-only "Grp #" column
        if c < 0:
            return
        spec, port = specs[c], b.ports[r]
        text = item.text().strip()
        try:
            if spec.type == "str":
                if spec.key == "eta_curve" and text:
                    parse_curve(text)
                val = text
            elif spec.type == "int":
                val = int(text)
            else:
                val = float(text) * spec.scale
                if not (spec.lo - 1e-12 <= val <= spec.hi):
                    raise ValueError("out of range")
        except ValueError:
            self._building = True
            item.setText(self._fmt(spec, port.get(spec.key, spec.default)))
            self._building = False
            QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), f"Invalid value for '{spec.label}'")
            return
        port[spec.key] = round(val, 12) if isinstance(val, float) else val
        self.portsChanged.emit(self.bid)

    def _add_port(self, b) -> None:
        specs = PORT_FIELDS[b.kind]
        new = dict(b.ports[-1]) if b.ports else {s.key: s.default for s in specs}
        base = str(new.get("name", "P")).rstrip("0123456789") or "P"
        names = {str(p.get("name")) for p in b.ports}
        n = len(b.ports) + 1
        while f"{base}{n}" in names:
            n += 1
        new["name"] = f"{base}{n}"
        b.ports.append(new)
        self.project.set_ports(b.id, b.ports)
        self.portsChanged.emit(b.id)
        self.show_block(self.project, b.id)

    def _move_port(self, b, delta: int) -> None:
        if self._table is None:
            return
        rows = sorted({i.row() for i in self._table.selectedIndexes()})
        idx = rows[0] if len(rows) == 1 else self._table.currentRow()
        if idx < 0:
            return
        self.project.move_port(b.id, idx, delta)
        self.portsChanged.emit(b.id)
        self.show_block(self.project, b.id)
        new_row = max(0, min(len(b.ports) - 1, idx + delta))
        if self._table is not None:
            self._table.selectRow(new_row)

    def _group_selected(self, b) -> None:
        if self._table is None:
            return
        rows = sorted({i.row() for i in self._table.selectedIndexes()})
        if len(rows) < 2:
            QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), "Select 2+ rails to group them")
            return
        existing = next((b.ports[r].get("group", "").strip() for r in rows if b.ports[r].get("group", "").strip()),
                        "")
        name, ok = QtWidgets.QInputDialog.getText(self, "Group rails", "Group name:", text=existing)
        name = name.strip()
        if not ok or not name:
            return
        for r in rows:
            b.ports[r]["group"] = name
        self.portsChanged.emit(b.id)
        self.show_block(self.project, b.id)

    def _ungroup_selected(self, b) -> None:
        if self._table is None:
            return
        rows = sorted({i.row() for i in self._table.selectedIndexes()})
        if not rows:
            return
        for r in rows:
            b.ports[r]["group"] = ""
        self.portsChanged.emit(b.id)
        self.show_block(self.project, b.id)

    def _remove_port(self, b) -> None:
        if self._table is None:
            return
        rows = sorted({i.row() for i in self._table.selectedIndexes()}, reverse=True)
        if not rows:
            rows = [self._table.currentRow()] if self._table.currentRow() >= 0 else []
        removed = False
        for r in rows:
            try:
                self.project.remove_port(b.id, r)
                removed = True
            except ValueError:
                QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), "A block needs at least one port")
                break
        if removed:
            self.portsChanged.emit(b.id)
            self.show_block(self.project, b.id)


# ============================================================================
# Results
# ============================================================================
class ReliabilityPlot(FigureCanvasQTAgg):
    """R(t) reliability curve, rendered with matplotlib (real ticks/gridlines; exportable as-is)."""

    def __init__(self):
        self.fig = Figure(figsize=(4.0, 2.6), tight_layout=True)
        super().__init__(self.fig)
        self.ax = self.fig.add_subplot(111)
        self.setMinimumHeight(150)
        self.rel = None
        self._draw_empty()

    def _draw_empty(self) -> None:
        self.ax.clear()
        self.ax.set_axis_off()
        self.ax.text(0.5, 0.5, "no reliability data", ha="center", va="center", transform=self.ax.transAxes)
        self.draw_idle()

    def set_result(self, rel) -> None:
        self.rel = rel
        if rel is None or not rel.mtbf:
            self._draw_empty()
            return
        pts = rel.curve(200)
        xs = [t for t, _ in pts]
        ys = [r * 100.0 for _, r in pts]
        tmax = xs[-1] or 1.0

        self.ax.clear()
        self.ax.set_axis_on()
        self.ax.plot(xs, ys, color="#1a73e8", linewidth=1.8)
        self.ax.set_xlabel("Time [h]", fontsize=8)
        self.ax.set_ylabel("Reliability R(t) [%]", fontsize=8)
        self.ax.set_xlim(0, tmax)
        self.ax.set_ylim(0, 100)
        self.ax.grid(True, linewidth=0.5, alpha=0.4)
        self.ax.tick_params(labelsize=7)
        if rel.mission_h <= tmax:
            self.ax.axvline(rel.mission_h, color="#4b5563", linestyle=":", linewidth=1)
            rm = f"\nR = {rel.r_mission * 100:.2f} %" if rel.r_mission is not None else ""
            self.ax.annotate(f"mission {rel.mission_label}{rm}", xy=(rel.mission_h, 100),
                             xytext=(4, -2), textcoords="offset points", fontsize=7, va="top")
        self.ax.set_title(f"MTBF {rel.mtbf:,.0f} h ({rel.mtbf / 8760:.1f} y)", fontsize=9)
        self.fig.tight_layout()
        self.draw_idle()


def _ro(text: str, align_right: bool = True) -> QtWidgets.QTableWidgetItem:
    it = QtWidgets.QTableWidgetItem(text)
    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    if align_right:
        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return it


SEV_COLOR = {"error": "#d92d20", "warn": "#e08a00", "info": "#1a73e8"}


class ResultsPanel(QtWidgets.QTabWidget):
    blockActivated = Signal(str)

    POWER_COLS = ["Block", "Kind", "Vin [V]", "Iin [A]", "Pin [W]", "Passed on [W]", "Heat [W]",
                  "…of which Iq [mW]", "Efficiency", "Tj [°C]", "Status"]
    REL_COLS = ["Block", "Severity", "FIT (at Tj)", "MTBF [h]", "Tj [°C]", "Accel. factor",
                "Share of mission losses", "Note"]
    FMECA_COLS = ["Item", "Failure mode", "Share", "Mode FIT", "End effect", "Severity", "P(mission)", "PN",
                  "CN", "Critical item", "Detection / compensating provisions"]

    def __init__(self):
        super().__init__()
        # power tab
        pw = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(pw)
        self.p_sum = QtWidgets.QLabel()
        self.p_sum.setTextFormat(Qt.TextFormat.RichText)
        self.p_tbl = self._table(self.POWER_COLS)
        v.addWidget(self.p_sum)
        v.addWidget(self.p_tbl)
        self.addTab(pw, "Power && heat")
        # reliability tab
        rw = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(rw)
        left = QtWidgets.QVBoxLayout()
        self.r_sum = QtWidgets.QLabel()
        self.r_sum.setTextFormat(Qt.TextFormat.RichText)
        self.r_tbl = self._table(self.REL_COLS)
        left.addWidget(self.r_sum)
        left.addWidget(self.r_tbl)
        self.plot = ReliabilityPlot()
        h.addLayout(left, 3)
        h.addWidget(self.plot, 2)
        self.addTab(rw, "Reliability")
        # FMECA
        fw = QtWidgets.QWidget()
        fv = QtWidgets.QVBoxLayout(fw)
        self.f_sum = QtWidgets.QLabel()
        self.f_sum.setTextFormat(Qt.TextFormat.RichText)
        self.f_sum.setWordWrap(True)
        self.f_tbl = self._table(self.FMECA_COLS)
        self.f_tbl.itemDoubleClicked.connect(self._fmeca_clicked)
        fv.addWidget(self.f_sum)
        fv.addWidget(self.f_tbl)
        self.addTab(fw, "FMECA")
        # issues
        self.issues = QtWidgets.QListWidget()
        self.addTab(self.issues, "Issues")
        self.issues.itemActivated.connect(self._issue_clicked)
        self.issues.itemClicked.connect(self._issue_clicked)
        self._ids: list[str] = []

    @staticmethod
    def _table(cols):
        t = QtWidgets.QTableWidget(0, len(cols))
        t.setHorizontalHeaderLabels(cols)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        t.horizontalHeader().setStretchLastSection(True)
        return t

    def _fmeca_clicked(self, item) -> None:
        bid = self.f_tbl.item(item.row(), 0).data(Qt.ItemDataRole.UserRole)
        if bid:
            self.blockActivated.emit(bid)

    def _update_fmeca(self, rel) -> None:
        modes = rel.fmeca
        n_items = sum(1 for m in modes if m.critical_item)
        n_prop = sum(1 for m in modes if m.propagates)
        self.f_sum.setText(
            f"<b>{len(modes)} failure modes</b> over {sum(1 for b in rel.blocks if b.included)} items &nbsp;|&nbsp; "
            f"<b>{n_items} critical</b> (ECSS-Q-ST-30C 6.5a: severity 1, single point with severity 1-3, "
            f"CN &ge; 6, or failure propagation) &nbsp;|&nbsp; <b>{n_prop}</b> propagate beyond their item."
            f"<br><span style='color:gray'>CN = SN &times; PN (ECSS-Q-ST-30-02): SN 4..1 for severity 1..4; PN from "
            f"the mode's probability over the {rel.mission_label} mission - 4 &gt; 1e-1, 3 &gt; 1e-3, 2 &gt; 1e-5, "
            f"1 below. Double-click a row to select the block.</span>")
        t = self.f_tbl
        t.setRowCount(len(modes))
        for row, m in enumerate(modes):
            cells = [m.block_name, m.mode, f"{m.share * 100:.3g} %", fmt_fit(m.fit), m.end_effect, m.severity_label,
                     f"{m.probability:.2e}", f"{m.pn} ({m.pn_name})", str(m.cn), "yes" if m.critical_item else "",
                     m.detection]
            for c, text in enumerate(cells):
                it = _ro(text, align_right=c in (2, 3, 6, 8))
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, m.block_id)
                if m.critical_item and c in (5, 9):
                    it.setForeground(QtGui.QColor("#d92d20"))
                t.setItem(row, c, it)
        t.resizeColumnsToContents()

    def _issue_clicked(self, item) -> None:
        bid = item.data(Qt.ItemDataRole.UserRole)
        if bid:
            self.blockActivated.emit(bid)

    def update_results(self, a, rel, mission_h: float) -> None:
        s = a.summary
        eff = "–" if s.eff is None else f"{s.eff * 100:.1f} %"
        self.p_sum.setText(
            f"<b>Source power</b> {s.p_source:.3f} W &nbsp;|&nbsp; <b>Load power</b> {s.p_load:.3f} W &nbsp;|&nbsp; "
            f"<b>Converter + switch loss</b> {s.p_conv_loss:.3f} W "
            f"(quiescent part {s.p_iq * 1e3:.2f} mW) &nbsp;|&nbsp; <b>System efficiency</b> {eff}")
        t = self.p_tbl
        t.setRowCount(len(a.order))
        self._ids = list(a.order)
        for row, bid in enumerate(a.order):
            r = a.blocks[bid]
            vin = "–" if r.vin is None else f"{r.vin:.3f}"
            if r.kind == "load" and len(r.inputs) > 1:
                vin = "multi"
            heat_active = r.kind != "source"
            cells = [r.name, r.kind, vin if r.kind != "source" else "–",
                     f"{r.iin:.4f}" if r.kind != "source" else "–",
                     f"{r.pin:.4f}", f"{r.pout:.4f}" if r.kind != "load" else "–",
                     f"{r.pdiss:.4f}" if heat_active else "–",
                     f"{r.p_iq * 1e3:.3f}" if r.kind in ("regulator", "switch") else "–",
                     "–" if r.eff is None else f"{r.eff * 100:.1f} %",
                     f"{r.tj:.1f}" if heat_active and r.tj is not None else "–",
                     status_label(r)]
            for c, text in enumerate(cells):
                it = _ro(text, align_right=c >= 2)
                if c == len(cells) - 1 and r.severity != "ok":
                    it.setForeground(QtGui.QColor(SEV_COLOR[r.severity]))
                t.setItem(row, c, it)
        t.resizeColumnsToContents()

        # reliability
        mt = "n/a" if rel.mtbf is None else f"{rel.mtbf:,.0f} h ({rel.mtbf / 8760:.1f} years)"
        rm = "n/a" if rel.r_mission is None else f"{rel.r_mission * 100:.3f} %"
        text = (f"<b>Loss of mission</b> (severity 1-2) &nbsp; <b>MTBF</b> {mt} &nbsp;|&nbsp; "
                f"<b>{fmt_fit(rel.fit)} FIT</b> &nbsp;|&nbsp; <b>R({rel.mission_label})</b> = {rm}")

        def level_line(name, r):
            m = "n/a" if r.mtbf is None else f"{r.mtbf:,.0f} h ({r.mtbf / 8760:.1f} years)"
            q = "n/a" if r.r_mission is None else f"{r.r_mission * 100:.3f} %"
            return f"<br><span style='color:gray'>{name}: MTBF {m}, {fmt_fit(r.fit)} FIT, R({rel.mission_label}) = {q}</span>"
        if rel.no_major is not None:
            text += level_line("No major degradation (severity 1-3)", rel.no_major)
        if rel.full is not None:
            text += level_line("Full capability (all blocks)", rel.full)
        items = [b.name for b in rel.blocks if b.critical_item]
        if items:
            text += (f"<br><b>{len(items)} dependability critical item(s)</b> (single point, severity 1-3, "
                     f"ECSS-Q-ST-30C 6.5a)")
        self.r_sum.setText(text)
        rows = sorted(rel.blocks, key=lambda x: (not x.included, x.worst_level, -x.share, -x.lam_eq))
        t = self.r_tbl
        t.setRowCount(len(rows))
        for row, b in enumerate(rows):
            sev = b.severity_label + (f", mode {b.worst_level}" if b.worst_level < b.severity else "") \
                + (" ⚠" if b.critical_item else "")
            if b.included:
                cells = [b.name, sev, fmt_fit(b.fit), f"{b.mtbf:,.0f}", f"{b.tj:.1f}", f"{b.af:.2f}",
                         f"{b.share * 100:.1f} %" if b.share > 0 else "–", b.note]
            else:
                cells = [b.name, str(b.severity), "–", "–", "–", "–", "–", b.note]
            for c, text in enumerate(cells):
                it = _ro(text, align_right=1 < c < 7)
                if c == 1:
                    it.setToolTip("ECSS-Q-ST-30C severity of losing the block: 1 failure propagation, 2 loss of "
                                  "mission, 3 major / 4 minor degradation; SP = single point, R = redundant; "
                                  "'mode N' = a failure mode (e.g. a short) is worse; ⚠ = critical item")
                    if b.worst_level > 2:
                        it.setForeground(QtGui.QColor("#6b7280"))
                t.setItem(row, c, it)
        t.resizeColumnsToContents()
        self.plot.set_result(rel)
        self._update_fmeca(rel)

        # issues
        self.issues.clear()
        for i in a.issues:
            it = QtWidgets.QListWidgetItem(f"[{i.severity.upper()}]  {i.message}")
            it.setForeground(QtGui.QColor(SEV_COLOR.get(i.severity, "#000000")))
            it.setData(Qt.ItemDataRole.UserRole, i.block_id)
            self.issues.addItem(it)
        for n in rel.notes:
            it = QtWidgets.QListWidgetItem(f"[NOTE]  {n}")
            it.setForeground(QtGui.QColor(SEV_COLOR["info"]))
            self.issues.addItem(it)
        n_err = sum(1 for i in a.issues if i.severity == "error")
        n_all = self.issues.count()
        self.setTabText(2, f"Issues ({n_all})" + (f" – {n_err} error(s)" if n_err else ""))
