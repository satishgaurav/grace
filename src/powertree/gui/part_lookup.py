"""Parts > Look up parts online: research a list of part numbers with Claude, review, save to a library."""
from __future__ import annotations

import html
from concurrent.futures import ThreadPoolExecutor

from ..part_agent import LookupResult, lookup_part, template_from_lookup
from .qt import QtCore, QtGui, QtWidgets, Signal

Qt = QtCore.Qt
PARALLEL = 3  # lookups in flight at once


class LookupWorker(QtCore.QThread):
    progress = Signal(int, str)  # row, status text
    finished_one = Signal(int, object)  # row, LookupResult

    def __init__(self, queries: list[str], parent=None):
        super().__init__(parent)
        self.queries = queries
        self.stop_requested = False

    def run(self) -> None:
        def one(row: int, q: str) -> None:
            if self.stop_requested:
                self.finished_one.emit(row, LookupResult(q, error="stopped"))
                return
            self.progress.emit(row, "starting")
            res = lookup_part(q, on_progress=lambda msg: self.progress.emit(row, msg))
            self.finished_one.emit(row, res)
        with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
            for row, q in enumerate(self.queries):
                pool.submit(one, row, q)


class PartLookupDialog(QtWidgets.QDialog):
    COLS = ["Save", "Query", "Status", "Part", "Kind", "Rails", "Reliability", "Checks", "Est. cost"]

    def __init__(self, store, categories: list[str], parent=None):
        """``store(template) -> bool`` saves one part (asking before replacing an existing one)."""
        super().__init__(parent)
        self.setWindowTitle("Look up parts online")
        self.resize(1100, 720)
        self.store = store
        self.results: dict[int, LookupResult] = {}
        self.worker: LookupWorker | None = None
        v = QtWidgets.QVBoxLayout(self)

        intro = QtWidgets.QLabel(
            "One part per line: a part number, a datasheet URL, or a part number followed by its datasheet URL. "
            "Claude searches the manufacturer's datasheet and reliability data and fills in rails, Iq, efficiency, "
            "θJA and MTBF/FIT with sources. <b>Check every value before using it</b> - nothing is saved until you "
            "choose to. Each part takes about 1-3 minutes and typically costs a few tens of cents (estimate shown).")
        intro.setWordWrap(True)
        v.addWidget(intro)
        self.input = QtWidgets.QPlainTextEdit()
        self.input.setPlaceholderText("LT3045\nTPS7H4003\nADM7150 https://www.analog.com/media/en/technical-documentation/"
                                      "data-sheets/ADM7150.pdf")
        self.input.setMaximumHeight(110)
        v.addWidget(self.input)

        row = QtWidgets.QHBoxLayout()
        self.rb_global = QtWidgets.QRadioButton("Global library")
        self.rb_project = QtWidgets.QRadioButton("Project library")
        self.rb_global.setChecked(True)
        self.category = QtWidgets.QComboBox()
        self.category.setEditable(True)
        self.category.addItems(list(dict.fromkeys(["Looked up"] + categories)))
        self.btn_run = QtWidgets.QPushButton("Look up")
        self.btn_stop = QtWidgets.QPushButton("Stop")
        self.btn_stop.setEnabled(False)
        for w in (QtWidgets.QLabel("Save to:"), self.rb_global, self.rb_project, QtWidgets.QLabel("  Category:"),
                  self.category):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.btn_run)
        row.addWidget(self.btn_stop)
        v.addLayout(row)

        split = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        self.table = QtWidgets.QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.details = QtWidgets.QTextBrowser()
        self.details.setOpenExternalLinks(True)
        split.addWidget(self.table)
        split.addWidget(self.details)
        split.setSizes([330, 260])
        v.addWidget(split, 1)

        bottom = QtWidgets.QHBoxLayout()
        self.total = QtWidgets.QLabel()
        self.btn_save = QtWidgets.QPushButton("Save selected to library")
        self.btn_save.setEnabled(False)
        close = QtWidgets.QPushButton("Close")
        bottom.addWidget(self.total, 1)
        bottom.addWidget(self.btn_save)
        bottom.addWidget(close)
        v.addLayout(bottom)

        self.btn_run.clicked.connect(self._run)
        self.btn_stop.clicked.connect(self._stop)
        self.btn_save.clicked.connect(self._save)
        close.clicked.connect(self.close)
        self.table.itemSelectionChanged.connect(self._show_details)

    # -- running ------------------------------------------------------------------------------------
    def _run(self) -> None:
        queries = [ln.strip() for ln in self.input.toPlainText().splitlines() if ln.strip()]
        queries = list(dict.fromkeys(queries))
        if not queries:
            return
        self.results.clear()
        self.table.setRowCount(len(queries))
        for r, q in enumerate(queries):
            save = QtWidgets.QTableWidgetItem()
            save.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(r, 0, save)
            self._set_row(r, [q, "queued", "", "", "", "", "", ""])
        self.btn_run.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.btn_save.setEnabled(False)
        self.worker = LookupWorker(queries, self)
        self.worker.progress.connect(lambda r, msg: self._set_cell(r, 2, msg + "..."))
        self.worker.finished_one.connect(self._done_one)
        self.worker.finished.connect(self._all_done)
        self.worker.start()

    def _stop(self) -> None:
        if self.worker:
            self.worker.stop_requested = True
            self.btn_stop.setEnabled(False)
            self.btn_stop.setText("Stopping (finishing lookups in progress)")

    def _all_done(self) -> None:
        self.btn_run.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.btn_stop.setText("Stop")
        self.btn_save.setEnabled(any(r.ok for r in self.results.values()))

    def _done_one(self, row: int, res: LookupResult) -> None:
        self.results[row] = res
        if res.ok:
            d = res.data
            rel = d.get("reliability") or {}
            rails = self._rails_text(d)
            relt = (f"{rel['value']:g} {rel.get('unit', '')} @ {rel.get('reference_temp_c') if rel.get('reference_temp_c') is not None else '?'} °C"
                    if rel.get("value") is not None else "not found")
            self._set_row(row, [res.query, "done", f"{d.get('manufacturer', '')} {d.get('part_number', '')}".strip(),
                                d.get("kind", ""), rails, relt, f"{len(res.warnings)} to check" if res.warnings else "ok",
                                f"${res.cost_usd:.2f}"])
            save = self.table.item(row, 0)
            save.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            save.setCheckState(Qt.CheckState.Checked)
        else:
            self._set_row(row, [res.query, "failed", "", "", "", "", res.error, f"${res.cost_usd:.2f}"])
            self.table.item(row, 2).setForeground(QtGui.QColor("#d92d20"))
        self.table.resizeColumnsToContents()
        cost = sum(r.cost_usd for r in self.results.values())
        n_ok = sum(1 for r in self.results.values() if r.ok)
        self.total.setText(f"{n_ok} of {self.table.rowCount()} found · estimated cost so far ${cost:.2f}")
        if self.table.currentRow() == row:
            self._show_details()

    # -- table helpers ------------------------------------------------------------------------------
    def _set_cell(self, row: int, col: int, text: str) -> None:
        it = self.table.item(row, col)
        if it is None:
            it = QtWidgets.QTableWidgetItem()
            self.table.setItem(row, col, it)
        it.setText(text)

    def _set_row(self, row: int, cells: list[str]) -> None:
        for c, text in enumerate(cells, start=1):
            self._set_cell(row, c, text)

    @staticmethod
    def _rails_text(d: dict) -> str:
        if d.get("kind") == "regulator":
            outs = (d.get("regulator") or {}).get("outputs") or []
            return ", ".join(f"{o.get('name')} {o['vout_v']:g} V" if o.get("vout_v") is not None
                             else f"{o.get('name')} adj." for o in outs)
        if d.get("kind") == "load":
            return ", ".join(f"{r.get('name')} {r.get('vnom_v')} V" for r in (d.get("load") or {}).get("rails") or [])
        return ""

    def _show_details(self) -> None:
        row = self.table.currentRow()
        res = self.results.get(row)
        if res is None:
            self.details.setHtml("<i>Select a finished row to see everything found, with sources.</i>")
            return
        if not res.ok:
            self.details.setHtml(f"<b>{html.escape(res.query)}</b>: {html.escape(res.error)}")
            return
        d, e = res.data, html.escape
        parts = [f"<h3>{e(d.get('manufacturer', ''))} {e(d.get('part_number', ''))} - {e(d.get('kind', ''))}</h3>",
                 f"<p>{e(d.get('description', ''))}<br>Datasheet: <a href='{e(d.get('datasheet_url', ''))}'>"
                 f"{e(d.get('datasheet_url', ''))}</a></p>"]
        if res.warnings:
            parts.append("<p style='color:#b45309'><b>Check:</b> " + "; ".join(e(w) for w in res.warnings) + "</p>")
        t = template_from_lookup(d)
        params = ", ".join(f"{e(k)} = {e(str(v))}" for k, v in t.params.items() if k != "failure_modes")
        parts.append(f"<p><b>Will be saved as:</b> {params}</p>")
        if t.ports:
            parts.append("<p><b>Ports:</b> " + "<br>".join(e(str(p)) for p in t.ports) + "</p>")
        if d.get("failure_modes"):
            parts.append("<p><b>Failure modes:</b> " + "; ".join(
                f"{e(m['mode'])} {m['share'] * 100:g}% ({e(m['effect'])}, {e(m['source'])})"
                for m in d["failure_modes"]) + "</p>")
        if d.get("notes"):
            parts.append(f"<p><b>Notes:</b> {e(d['notes'])}</p>")
        if d.get("sources"):
            parts.append("<p><b>Sources</b></p><ul>" + "".join(
                f"<li><b>{e(s['field'])}</b>: “{e(s['quote'])}” - <a href='{e(s['url'])}'>{e(s['url'])}</a></li>"
                for s in d["sources"]) + "</ul>")
        self.details.setHtml("".join(parts))

    # -- saving ---------------------------------------------------------------------------------------
    def _save(self) -> None:
        scope = "project" if self.rb_project.isChecked() else "global"
        saved = 0
        for row, res in sorted(self.results.items()):
            it = self.table.item(row, 0)
            if res.ok and it is not None and it.checkState() == Qt.CheckState.Checked:
                if self.store(template_from_lookup(res.data, self.category.currentText(), scope)):
                    saved += 1
                    it.setCheckState(Qt.CheckState.Unchecked)
                    self._set_cell(row, 2, "saved")
        self.total.setText(f"Saved {saved} part(s) to the {scope} library - they're in the Parts palette.")

    def closeEvent(self, event) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.stop_requested = True
            self.worker.wait()  # lookups already in flight finish first
        super().closeEvent(event)
