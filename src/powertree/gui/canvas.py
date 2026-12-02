"""Graphics canvas: draggable blocks, port-to-port wires, drop target for the palette."""
from __future__ import annotations

import copy
import math

from ..library import Template, instantiate
from ..model import STATE_FIELDS, Connection, Project
from .qt import QtCore, QtGui, QtWidgets, Signal

Qt = QtCore.Qt
MIME = "application/x-powertree-template"

W, HEADER, ROW, FOOT = 196, 26, 20, 38
PORT_R = 5.0
GRID = 20
ZOOM_MIN, ZOOM_MAX = 0.2, 3.0  # view zoom range (ZOOM_MIN drops further for very large projects)
SCENE_MARGIN = 2000  # scene-unit padding kept around every block, so pan/zoom never clips content

# kind -> (body, header)
COLORS = {
    "source": ("#e3f1ff", "#8ec1f2"),
    "regulator": ("#fff1d6", "#f2c46d"),
    "switch": ("#ece7fa", "#b5a5e8"),
    "load": ("#e1f5e5", "#86cf97"),
}
SEV_BORDER = {"ok": "#6b7280", "warn": "#e08a00", "error": "#d92d20"}
INK = QtGui.QColor("#1f2937")
INK_DIM = QtGui.QColor("#4b5563")


def _unique_name(base: str, existing: set[str]) -> str:
    name, n = base, 1
    while name in existing:
        n += 1
        name = f"{base}_{n}"
    return name


def _align(*flags):
    out = flags[0]
    for f in flags[1:]:
        out = out | f
    return out


AL = Qt.AlignmentFlag
LEFT = _align(AL.AlignLeft, AL.AlignVCenter)
RIGHT = _align(AL.AlignRight, AL.AlignVCenter)
CENTER = _align(AL.AlignHCenter, AL.AlignVCenter)


SCALE_MIN, SCALE_MAX = 0.6, 3.0
HANDLE = 9.0  # resize-handle square, screen px (constant regardless of block scale)
WIRE_ENDPOINT_T = (0.06, 0.94)  # path percentage of each draggable wire-endpoint handle
SNAP_RADIUS = 26.0  # magnet radius (scene units) for completing a wire drag onto a port
AUTOSCROLL_MARGIN = 60  # viewport px from the edge that triggers auto-scroll during a drag
AUTOSCROLL_SPEED = 16  # px per timer tick at full margin penetration


class BlockItem(QtWidgets.QGraphicsItem):
    def __init__(self, block):
        super().__init__()
        self.block = block
        self.result = None
        self.ambient = 25.0
        self.wires: list[WireItem] = []
        self.setPos(block.x, block.y)
        GIF = QtWidgets.QGraphicsItem.GraphicsItemFlag
        self.setFlag(GIF.ItemIsMovable, True)
        self.setFlag(GIF.ItemIsSelectable, True)
        self.setFlag(GIF.ItemSendsGeometryChanges, True)
        self.setZValue(1)
        self._resizing = False
        self._resize_origin = None
        self._resize_scale0 = 1.0
        self._apply_scale()

    # geometry --------------------------------------------------------------
    def _rows(self) -> int:
        return max(self.block.n_in(), self.block.n_out(), 1)

    def _apply_scale(self) -> None:
        s = max(SCALE_MIN, min(SCALE_MAX, float(getattr(self.block, "scale", 1.0))))
        self.w, self.header, self.row, self.foot = W * s, HEADER * s, ROW * s, FOOT * s
        self.port_r, self.font_scale = PORT_R * s, s
        self._h = self.header + self._rows() * self.row + self.foot + 6

    def refresh(self) -> None:
        self.prepareGeometryChange()
        self._apply_scale()
        self.update()
        for w in self.wires:
            w.update_path()

    def boundingRect(self):
        return QtCore.QRectF(-self.port_r - 2, -2, self.w + 2 * self.port_r + 4, self._h + 4)

    def port_pos(self, side: str, idx: int):
        return self.mapToScene(QtCore.QPointF(0.0 if side == "in" else self.w, self.header + self.row * (idx + 0.5)))

    def hit_port(self, scene_pt, radius: float | None = None):
        radius = 10.0 * self.font_scale if radius is None else radius
        best, best_d = None, radius
        for side, n in (("in", self.block.n_in()), ("out", self.block.n_out())):
            for i in range(n):
                p = self.port_pos(side, i)
                d = math.hypot(p.x() - scene_pt.x(), p.y() - scene_pt.y())
                if d <= best_d:
                    best, best_d = (side, i), d
        return best

    def _handle_rect(self):
        return QtCore.QRectF(self.w - HANDLE, self._h - HANDLE, HANDLE, HANDLE)

    def hit_resize_handle(self, scene_pt) -> bool:
        return self.isSelected() and self._handle_rect().contains(self.mapFromScene(scene_pt))

    def begin_resize(self, scene_pt) -> None:
        self._resizing = True
        self._resize_origin = scene_pt
        self._resize_scale0 = float(getattr(self.block, "scale", 1.0))

    def continue_resize(self, scene_pt) -> None:
        dx = scene_pt.x() - self._resize_origin.x()
        self.block.scale = round(max(SCALE_MIN, min(SCALE_MAX, self._resize_scale0 + dx / W)), 3)
        self.refresh()
        sc = self.scene()
        if sc is not None and hasattr(sc, "moved"):
            sc.moved.emit()

    def end_resize(self) -> None:
        self._resizing = False

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self.block.x, self.block.y = self.pos().x(), self.pos().y()
            for w in self.wires:
                w.update_path()
            sc = self.scene()
            if sc is not None and hasattr(sc, "moved"):
                sc.moved.emit()
        return super().itemChange(change, value)

    # mouse (resize handle takes priority over the base class's drag-to-move) ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.hit_resize_handle(e.scenePos()):
            self.begin_resize(e.scenePos())
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._resizing:
            self.continue_resize(e.scenePos())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._resizing:
            self.end_resize()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    # results ---------------------------------------------------------------
    def set_result(self, res, ambient: float) -> None:
        self.result, self.ambient = res, ambient
        state = res.state if res is not None else self.block.get("state", "on")
        self.setOpacity({"off": 0.35, "idle": 0.75}.get(state, 1.0))
        self.update()

    def _heat_ratio(self):
        r = self.result
        if r is None or r.tj is None or self.block.kind == "source":
            return None
        tjmax = float(self.block.get("tj_max") or 0)
        span = max(tjmax - self.ambient, 1.0)
        return max(0.0, (r.tj - self.ambient) / span)

    # painting --------------------------------------------------------------
    def paint(self, p, option, widget=None):
        b, r, s = self.block, self.result, self.font_scale
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        base, head = COLORS[b.kind]
        sev = r.severity if r else "ok"
        sel = self.isSelected()
        pen = QtGui.QPen(QtGui.QColor("#1a73e8" if sel else SEV_BORDER[sev]), 2.6 if sel or sev != "ok" else 1.2)
        body = QtCore.QRectF(0, 0, self.w, self._h)

        p.setPen(pen)
        p.setBrush(QtGui.QColor(base))
        p.drawRoundedRect(body, 7, 7)

        p.save()
        clip = QtGui.QPainterPath()
        clip.addRoundedRect(body, 7, 7)
        p.setClipPath(clip)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(head))
        p.drawRect(QtCore.QRectF(0, 0, self.w, self.header))
        p.restore()

        # header: name on the left; on the right the part number (if shown and set) or the kind
        sc = self.scene()
        show_mpn = bool(sc.project.settings.get("show_mpn", True)) if hasattr(sc, "project") else True
        tag = (str(b.get("mpn", "")).strip() if show_mpn else "") or b.kind.upper()
        f = p.font()
        f.setBold(False)
        f.setPointSizeF(7.5 * s)
        fm = QtGui.QFontMetricsF(f)
        tag_w = min(fm.horizontalAdvance(tag) + 2, self.w * 0.55)
        tag = fm.elidedText(tag, Qt.TextElideMode.ElideRight, tag_w)
        p.setFont(f)
        p.setPen(INK_DIM)
        p.drawText(QtCore.QRectF(self.w - 8 - tag_w, 0, tag_w, self.header), RIGHT, tag)
        f.setPointSizeF(9.5 * s)
        f.setBold(True)
        name_w = self.w - 22 - tag_w
        p.setFont(f)
        p.setPen(INK)
        p.drawText(QtCore.QRectF(8, 0, name_w, self.header), LEFT,
                   QtGui.QFontMetricsF(f).elidedText(b.name, Qt.TextElideMode.ElideRight, name_w))
        f.setBold(False)

        # ports
        f.setPointSizeF(8 * s)
        p.setFont(f)
        for side, n in (("in", b.n_in()), ("out", b.n_out())):
            for i in range(n):
                y = self.header + self.row * (i + 0.5)
                cx = 0.0 if side == "in" else self.w
                label = b.in_label(i) if side == "in" else b.out_label(i)
                v = None
                if r:
                    lst = r.inputs if side == "in" else r.outputs
                    v = lst[i].v if i < len(lst) else None
                if v is not None:
                    label += f"  {v:.3g} V"
                p.setPen(QtGui.QPen(QtGui.QColor("#374151"), 1))
                p.setBrush(QtGui.QColor("#ffffff"))
                p.drawEllipse(QtCore.QPointF(cx, y), self.port_r, self.port_r)
                p.setPen(INK)
                if side == "in":
                    p.drawText(QtCore.QRectF(self.port_r + 4, y - self.row / 2, self.w / 2 + 20 * s, self.row),
                              LEFT, label)
                else:
                    p.drawText(QtCore.QRectF(self.w / 2 - 20 * s, y - self.row / 2,
                                             self.w / 2 - self.port_r - 4, self.row), RIGHT, label)

        # footer: heat vs passed
        y0 = self.header + self._rows() * self.row + 4
        p.setPen(INK)
        if r:
            if b.kind == "source":
                l1 = f"Delivers {r.pout:.3g} W"
                l2 = ""
            elif b.kind == "load":
                l1 = f"Heat {r.pdiss:.3g} W  (all of Pin)"
                l2 = f"Tj {r.tj:.1f} °C" if r.tj is not None else ""
            else:
                l1 = f"Heat {r.pdiss:.3g} W   Pass {r.pout:.3g} W"
                eff = f"η {r.eff * 100:.1f}%   " if r.eff is not None else ""
                l2 = f"{eff}Tj {r.tj:.1f} °C" if r.tj is not None else eff
            p.drawText(QtCore.QRectF(8, y0, self.w - 16, 16 * s), LEFT, l1)
            p.setPen(INK_DIM)
            p.drawText(QtCore.QRectF(8, y0 + 15 * s, self.w - 16, 14 * s), LEFT, l2)
            ratio = self._heat_ratio()
            if ratio is not None:
                col = "#2e9e5b" if ratio < 0.5 else ("#e08a00" if ratio < 0.8 else "#d92d20")
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QtGui.QColor("#d1d5db"))
                p.drawRect(QtCore.QRectF(8, self._h - 9, self.w - 16, 4))
                p.setBrush(QtGui.QColor(col))
                p.drawRect(QtCore.QRectF(8, self._h - 9, (self.w - 16) * min(ratio, 1.0), 4))
        else:
            p.setPen(INK_DIM)
            p.drawText(QtCore.QRectF(8, y0, self.w - 16, 16 * s), LEFT, "not analysed")

        if sel:
            p.setPen(QtGui.QPen(QtGui.QColor("#1a73e8"), 1))
            p.setBrush(QtGui.QColor("#1a73e8"))
            p.drawRect(self._handle_rect())


class WireItem(QtWidgets.QGraphicsPathItem):
    def __init__(self, conn: Connection, src: BlockItem, dst: BlockItem):
        super().__init__()
        self.conn, self.src, self.dst = conn, src, dst
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setZValue(0)
        self._width, self._powered = 2.0, True
        self.label = QtWidgets.QGraphicsSimpleTextItem("", self)
        f = self.label.font()
        f.setPointSizeF(7.5)
        self.label.setFont(f)
        self.label.setBrush(QtGui.QColor("#374151"))
        self.update_path()

    def update_path(self) -> None:
        a = self.src.port_pos("out", self.conn.src_port)
        b = self.dst.port_pos("in", self.conn.dst_port)
        dx = max(40.0, abs(b.x() - a.x()) * 0.5)
        path = QtGui.QPainterPath(a)
        path.cubicTo(a.x() + dx, a.y(), b.x() - dx, b.y(), b.x(), b.y())
        self.prepareGeometryChange()
        self.setPath(path)
        mid = path.pointAtPercent(0.5)
        self.label.setPos(mid.x() - self.label.boundingRect().width() / 2, mid.y() - 17)

    def set_result(self, e, project: Project | None = None) -> None:
        if e is None or e.v is None:
            self._powered, self._width = False, 1.5
            self.label.setText("")
        else:
            self._powered = True
            self._width = 1.6 + min(4.0, e.i * 1.2)
            text = f"{e.v:.3g} V · {e.i:.3g} A · {e.p:.3g} W"
            if project is not None:
                mode = project.port_redundancy(self.conn.dst, self.conn.dst_port)
                if mode in ("hot_standby", "cold_standby"):
                    text += "  ·  primary (active)" if e.i > 0 else f"  ·  standby (p{self.conn.priority})"
                elif mode == "hot_shared":
                    text += f"  ·  share {self.conn.share:g}"
            self.label.setText(text)
        self.update_path()
        self.update()

    def shape(self):
        st = QtGui.QPainterPathStroker()
        st.setWidth(max(self._width, 10.0))
        return st.createStroke(self.path())

    def endpoint_at(self, t: float) -> QtCore.QPointF:
        return self.path().pointAtPercent(t)

    def paint(self, p, option, widget=None):
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        if self.isSelected():
            pen = QtGui.QPen(QtGui.QColor("#1a73e8"), self._width + 1)
        elif not self._powered:
            pen = QtGui.QPen(QtGui.QColor("#9ca3af"), self._width, Qt.PenStyle.DashLine)
        else:
            pen = QtGui.QPen(QtGui.QColor("#4b5563"), self._width)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(self.path())
        if self.isSelected():
            p.setPen(QtGui.QPen(QtGui.QColor("#1a73e8"), 1))
            p.setBrush(QtGui.QColor("#ffffff"))
            for t in WIRE_ENDPOINT_T:
                pt = self.endpoint_at(t)
                p.drawRect(QtCore.QRectF(pt.x() - 4, pt.y() - 4, 8, 8))


class PowerScene(QtWidgets.QGraphicsScene):
    modelChanged = Signal()  # structure or parameters changed -> re-analyse
    moved = Signal()  # block moved -> document is dirty
    blockSelected = Signal(object)  # block id or None
    wireSelected = Signal(object)  # Connection or None
    selectionSummary = Signal(object)  # set of 2+ selected block ids, or None
    message = Signal(str)

    def __init__(self, project: Project, lib: dict[str, Template]):
        super().__init__()
        self.project, self.lib = project, lib
        self.block_items: dict[str, BlockItem] = {}
        self.wires: list[WireItem] = []
        self._drag = None
        self._temp = None
        self._loading = False
        self._clipboard: dict | None = None
        self._paste_count = 0
        self._clip_props: dict | None = None  # {"kind": str, "params": dict} - see copy/paste_properties
        self.setSceneRect(-2000, -1500, 5000, 3500)
        self.selectionChanged.connect(self._on_selection)
        self.moved.connect(self._grow_scene_rect)

    # -- project <-> items ---------------------------------------------------
    def set_project(self, project: Project) -> None:
        self._loading = True
        self.clear()
        self.block_items.clear()
        self.wires.clear()
        self._drag = self._temp = None
        self.project = project
        self._loading = False
        self.sync()
        self.blockSelected.emit(None)

    def sync(self) -> None:
        """Make the items match the model (add/remove blocks and wires, re-index ports)."""
        prj = self.project
        for bid in list(self.block_items):
            if bid not in prj.blocks:
                self.removeItem(self.block_items.pop(bid))
        for bid, b in prj.blocks.items():
            if bid not in self.block_items:
                it = BlockItem(b)
                self.addItem(it)
                self.block_items[bid] = it
            else:
                self.block_items[bid].refresh()
        have = {w.conn: w for w in self.wires}
        for c, w in list(have.items()):
            if c not in prj.connections:
                self.removeItem(w)
                self.wires.remove(w)
        have = {w.conn for w in self.wires}
        for c in prj.connections:
            if c not in have:
                w = WireItem(c, self.block_items[c.src], self.block_items[c.dst])
                self.addItem(w)
                self.wires.append(w)
        for it in self.block_items.values():
            it.wires = []
        for w in self.wires:
            w.src.wires.append(w)
            w.dst.wires.append(w)
            w.update_path()
        self._grow_scene_rect()

    def _grow_scene_rect(self) -> None:
        """Keep the scene rect big enough to contain every block (with margin), so panning/
        zooming is never clipped as the project grows or a block is dragged far from the
        origin - the rect only ever grows, it never shrinks back."""
        items_rect = self.itemsBoundingRect()
        if items_rect.isEmpty():
            return
        padded = items_rect.adjusted(-SCENE_MARGIN, -SCENE_MARGIN, SCENE_MARGIN, SCENE_MARGIN)
        if not self.sceneRect().contains(padded):
            self.setSceneRect(self.sceneRect().united(padded))

    def refresh_block(self, bid: str) -> None:
        self.sync()
        if bid in self.block_items:
            self.block_items[bid].update()

    def apply_results(self, analysis) -> None:
        amb = float(self.project.settings.get("ambient_c", 25.0))
        emap = {e.conn: e for e in analysis.edges} if analysis else {}
        for bid, it in self.block_items.items():
            it.set_result(analysis.blocks.get(bid) if analysis else None, amb)
        for w in self.wires:
            w.set_result(emap.get(w.conn), self.project)

    # -- editing ---------------------------------------------------------------
    def add_from_template(self, t: Template, pos) -> None:
        x = round(pos.x() / GRID) * GRID
        y = round(pos.y() / GRID) * GRID
        b = instantiate(self.project, t, x, y)
        self.sync()
        self.clearSelection()
        self.block_items[b.id].setSelected(True)
        self.modelChanged.emit()

    def delete_selected(self) -> None:
        sel = self.selectedItems()
        for w in [i for i in sel if isinstance(i, WireItem)]:
            if w.conn in self.project.connections:
                self.project.disconnect(w.conn)
        for it in [i for i in sel if isinstance(i, BlockItem)]:
            if it.block.id in self.project.blocks:
                self.project.remove_block(it.block.id)
        self.sync()
        self.modelChanged.emit()

    def copy_selected(self) -> None:
        """Snapshot the selected blocks (and wires between them) to an internal clipboard."""
        blocks = [i.block for i in self.selectedItems() if isinstance(i, BlockItem)]
        if not blocks:
            return
        ids = {b.id for b in blocks}
        self._clipboard = {
            "blocks": [b.to_dict() for b in blocks],
            "connections": [c.to_dict() for c in self.project.connections if c.src in ids and c.dst in ids],
        }
        self._paste_count = 0

    def can_paste(self) -> bool:
        return bool(self._clipboard and self._clipboard["blocks"])

    def paste(self) -> None:
        """Add fresh copies of the clipboard blocks (new ids, unique names), offset on the canvas."""
        if not self.can_paste():
            return
        self._paste_count += 1
        off = GRID * 2 * self._paste_count
        existing_names = {b.name for b in self.project.blocks.values()}
        id_map: dict[str, str] = {}
        new_ids = []
        for bd in self._clipboard["blocks"]:
            name = _unique_name(bd.get("name", bd["kind"]), existing_names)
            existing_names.add(name)
            b = self.project.add_block(bd["kind"], name, copy.deepcopy(bd.get("params", {})),
                                       copy.deepcopy(bd.get("ports")), bd.get("x", 0.0) + off,
                                       bd.get("y", 0.0) + off, bd.get("scale", 1.0),
                                       copy.deepcopy(bd.get("state_overrides", {})))
            id_map[bd["id"]] = b.id
            new_ids.append(b.id)
        for cd in self._clipboard["connections"]:
            try:
                self.project.connect(id_map[cd["src"]], cd["src_port"], id_map[cd["dst"]], cd["dst_port"])
            except (ValueError, KeyError):
                pass  # a port vanished or the link no longer applies - skip it rather than fail the paste
        self.sync()
        self.clearSelection()
        for bid in new_ids:
            self.block_items[bid].setSelected(True)
        self.modelChanged.emit()

    def reset_block_size(self) -> None:
        """Undo drag-resizing on the selected blocks: back to scale 1, so each is sized just by its ports."""
        items = [i for i in self.selectedItems() if isinstance(i, BlockItem)]
        if not items:
            self.message.emit("Select one or more blocks to reset their size.")
            return
        changed = [i for i in items if float(getattr(i.block, "scale", 1.0)) != 1.0]
        for it in changed:
            it.block.scale = 1.0
            it.refresh()
        if changed:
            self._grow_scene_rect()
            self.modelChanged.emit()
        self.message.emit(f"Reset size of {len(changed)} block(s)." if changed
                          else "Selected block(s) are already at their default size.")

    def copy_block_properties(self) -> None:
        """Snapshot the (single) selected block's component/electrical/reliability settings -
        everything except its State and its ports/rails - for pasting onto other blocks of the
        same kind that use the same physical part."""
        blocks = [i.block for i in self.selectedItems() if isinstance(i, BlockItem)]
        if len(blocks) != 1:
            self.message.emit("Select exactly one block to copy its properties from.")
            return
        b = blocks[0]
        state_keys = {f.key for f in STATE_FIELDS}
        self._clip_props = {"kind": b.kind, "params": {k: v for k, v in b.params.items() if k not in state_keys}}
        self.message.emit(f"Copied {b.name}'s properties - select target block(s) and Paste properties.")

    def can_paste_properties(self) -> bool:
        return bool(self._clip_props)

    def paste_block_properties(self) -> None:
        """Apply the copied component/electrical/reliability settings onto every selected block
        of the same kind (each block's own name, position, ports/rails, State and wiring are
        left untouched)."""
        if not self.can_paste_properties():
            return
        targets = [i.block for i in self.selectedItems() if isinstance(i, BlockItem)]
        if not targets:
            return
        kind, params = self._clip_props["kind"], self._clip_props["params"]
        applied = 0
        for b in targets:
            if b.kind != kind:
                continue
            b.params.update(copy.deepcopy(params))
            applied += 1
        if applied:
            self.sync()
            self.modelChanged.emit()
        skipped = len(targets) - applied
        if skipped:
            self.message.emit(f"Pasted properties onto {applied} block(s); skipped {skipped} of a different kind.")
        else:
            self.message.emit(f"Pasted properties onto {applied} block(s).")

    def _on_selection(self) -> None:
        if self._loading:
            return
        try:
            sel = self.selectedItems()
        except RuntimeError:  # items already deleted
            return
        blocks = [i for i in sel if isinstance(i, BlockItem)]
        wires = [i for i in sel if isinstance(i, WireItem)]
        self.blockSelected.emit(blocks[0].block.id if len(blocks) == 1 and not wires else None)
        self.wireSelected.emit(wires[0].conn if len(wires) == 1 and not blocks else None)
        self.selectionSummary.emit({b.block.id for b in blocks} if len(blocks) >= 2 else None)

    def select_block(self, bid: str) -> None:
        it = self.block_items.get(bid)
        if it:
            self.clearSelection()
            it.setSelected(True)

    # -- drag & drop from the palette -----------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        md = e.mimeData()
        if not md.hasFormat(MIME):
            e.ignore()
            return
        key = bytes(md.data(MIME)).decode("utf-8")
        t = self.lib.get(key)
        if t is not None:
            self.add_from_template(t, e.scenePos())
            e.acceptProposedAction()

    # -- wiring ------------------------------------------------------------------
    def _port_at(self, pt, radius: float | None = None):
        m = radius if radius is not None else 14.0
        rect = QtCore.QRectF(pt.x() - m, pt.y() - m, 2 * m, 2 * m)
        for it in self.items(rect):
            if isinstance(it, BlockItem):
                hit = it.hit_port(pt, radius)
                if hit:
                    return it, hit[0], hit[1]
        return None

    def _wire_handle_at(self, pt, radius: float = 10.0):
        """A draggable endpoint handle on an already-selected wire, for reconnecting it."""
        for w in self.wires:
            if not w.isSelected():
                continue
            for t, end in zip(WIRE_ENDPOINT_T, ("src", "dst")):
                hp = w.endpoint_at(t)
                if math.hypot(hp.x() - pt.x(), hp.y() - pt.y()) <= radius:
                    return w, end
        return None

    def _start_drag(self, item, side: int, idx: int, replacing: Connection | None) -> None:
        self._drag = (item, side, idx, replacing)
        self._temp = QtWidgets.QGraphicsPathItem()
        self._temp.setPen(QtGui.QPen(QtGui.QColor("#1a73e8"), 2, Qt.PenStyle.DashLine))
        self._temp.setZValue(5)
        self.addItem(self._temp)

    def _update_temp(self, pt) -> None:
        item, side, idx, _ = self._drag
        a = item.port_pos(side, idx)
        target = self._port_at(pt, radius=SNAP_RADIUS)
        snapped = bool(target) and target[1] != side and target[0] is not item
        end = target[0].port_pos(target[1], target[2]) if snapped else pt
        path = QtGui.QPainterPath(a)
        dx = 40.0 if side == "out" else -40.0
        path.cubicTo(a.x() + dx, a.y(), end.x() - dx, end.y(), end.x(), end.y())
        self._temp.setPath(path)
        self._temp.setPen(QtGui.QPen(QtGui.QColor("#1a9c4a" if snapped else "#1a73e8"), 2.4 if snapped else 2,
                                     Qt.PenStyle.DashLine))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            wh = self._wire_handle_at(e.scenePos())
            if wh:
                wire, end = wh
                if end == "dst":  # grabbed the arrival end -> fixed anchor is the wire's source port
                    anchor = (wire.src, "out", wire.conn.src_port)
                else:  # grabbed the departure end -> fixed anchor is the wire's destination port
                    anchor = (wire.dst, "in", wire.conn.dst_port)
                self._start_drag(*anchor, wire.conn)
                self._update_temp(e.scenePos())
                e.accept()
                return
            hit = self._port_at(e.scenePos())
            if hit:
                self._start_drag(*hit, None)
                self._update_temp(e.scenePos())
                e.accept()
                return
        super().mousePressEvent(e)

    def _autoscroll_view(self):
        """The view displaying this scene, if any - used to auto-scroll while dragging a wire."""
        views = self.views()
        return views[0] if views else None

    def mouseMoveEvent(self, e):
        if self._drag:
            self._update_temp(e.scenePos())
            view = self._autoscroll_view()
            if view is not None:
                view.set_autoscroll_from_viewport_pos(view.mapFromScene(e.scenePos()))
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._drag:
            item, side, idx, replacing = self._drag
            self._drag = None
            if self._temp is not None:
                self.removeItem(self._temp)
                self._temp = None
            view = self._autoscroll_view()
            if view is not None:
                view.stop_autoscroll()
            hit = self._port_at(e.scenePos(), radius=SNAP_RADIUS)
            if hit and hit[1] != side and hit[0] is not item:
                # dropped back exactly where a reconnected wire already was: a no-op cancel
                unchanged = replacing is not None and (
                    (side == "out" and hit[0].block.id == replacing.dst and hit[2] == replacing.dst_port) or
                    (side == "in" and hit[0].block.id == replacing.src and hit[2] == replacing.src_port))
                if not unchanged:
                    # lift the old wire out of the way first (e.g. re-sourcing a single-mode port needs its
                    # one slot free), but keep it so a failed reconnect can be rolled back cleanly
                    old_index = None
                    if replacing is not None and replacing in self.project.connections:
                        old_index = self.project.connections.index(replacing)
                        self.project.connections.pop(old_index)
                    try:
                        pr = replacing.priority if replacing else 0
                        sh = replacing.share if replacing else 1.0
                        if side == "out":
                            self.project.connect(item.block.id, idx, hit[0].block.id, hit[2], pr, sh)
                        else:
                            self.project.connect(hit[0].block.id, hit[2], item.block.id, idx, pr, sh)
                        self.sync()
                        self.modelChanged.emit()
                    except ValueError as ex:
                        if old_index is not None:
                            self.project.connections.insert(old_index, replacing)
                        self.message.emit(f"Cannot connect: {ex}")
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
            e.accept()
            return
        if e.matches(QtGui.QKeySequence.StandardKey.Copy):
            self.copy_selected()
            e.accept()
            return
        if e.matches(QtGui.QKeySequence.StandardKey.Paste):
            self.paste()
            e.accept()
            return
        super().keyPressEvent(e)

    # -- look --------------------------------------------------------------------
    def drawBackground(self, p, rect):
        p.fillRect(rect, QtGui.QColor("#f6f7f9"))
        p.setPen(QtGui.QPen(QtGui.QColor("#e3e6ea"), 1))
        x = math.floor(rect.left() / GRID) * GRID
        while x < rect.right():
            p.drawLine(QtCore.QPointF(x, rect.top()), QtCore.QPointF(x, rect.bottom()))
            x += GRID
        y = math.floor(rect.top() / GRID) * GRID
        while y < rect.bottom():
            p.drawLine(QtCore.QPointF(rect.left(), y), QtCore.QPointF(rect.right(), y))
            y += GRID


class CanvasView(QtWidgets.QGraphicsView):
    def __init__(self, scene: PowerScene):
        super().__init__(scene)
        self.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        self.setDragMode(QtWidgets.QGraphicsView.DragMode.RubberBandDrag)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setAcceptDrops(True)
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self._autoscroll_dx = 0.0
        self._autoscroll_dy = 0.0
        self._autoscroll_timer = QtCore.QTimer(self)
        self._autoscroll_timer.setInterval(16)
        self._autoscroll_timer.timeout.connect(self._autoscroll_tick)

    # -- auto-scroll while dragging a wire near the viewport edge ------------------
    def set_autoscroll_from_viewport_pos(self, vp_pos) -> None:
        rect = self.viewport().rect()
        m = AUTOSCROLL_MARGIN

        def axis(pos, size):
            if pos < m:
                return -min(1.0, (m - pos) / m)
            if pos > size - m:
                return min(1.0, (pos - (size - m)) / m)
            return 0.0
        self._autoscroll_dx = axis(vp_pos.x(), rect.width())
        self._autoscroll_dy = axis(vp_pos.y(), rect.height())
        if self._autoscroll_dx or self._autoscroll_dy:
            if not self._autoscroll_timer.isActive():
                self._autoscroll_timer.start()
        else:
            self._autoscroll_timer.stop()

    def stop_autoscroll(self) -> None:
        self._autoscroll_timer.stop()
        self._autoscroll_dx = self._autoscroll_dy = 0.0

    def _autoscroll_tick(self) -> None:
        hbar, vbar = self.horizontalScrollBar(), self.verticalScrollBar()
        if self._autoscroll_dx:
            hbar.setValue(int(hbar.value() + self._autoscroll_dx * AUTOSCROLL_SPEED))
        if self._autoscroll_dy:
            vbar.setValue(int(vbar.value() + self._autoscroll_dy * AUTOSCROLL_SPEED))
        scene = self.scene()
        if getattr(scene, "_drag", None) is not None:
            scene._update_temp(self.mapToScene(self.mapFromGlobal(QtGui.QCursor.pos())))

    def _min_zoom(self) -> float:
        """Zoom-out limit: 0.2, or lower for a project too big to fit on screen at that scale (so the
        fit-all view a large project opens at is always inside the range and pinch works from it)."""
        r = self.scene().itemsBoundingRect()
        vp = self.viewport().rect()
        if r.isEmpty() or vp.isEmpty():
            return ZOOM_MIN
        fit = min(vp.width() / (r.width() + 80), vp.height() / (r.height() + 80))
        return min(ZOOM_MIN, 0.5 * fit)

    def _zoom_by(self, factor: float) -> None:
        cur = self.transform().m11()
        target = max(self._min_zoom(), min(ZOOM_MAX, cur * factor))
        if cur > 0 and abs(target - cur) > 1e-9:
            self.scale(target / cur, target / cur)

    def viewportEvent(self, event):
        # trackpad pinch (macOS/Linux native gesture) - anchored under the cursor via
        # AnchorUnderMouse, same as Ctrl+wheel zoom below
        if event.type() == QtCore.QEvent.Type.NativeGesture:
            gesture = event.gestureType()
            if gesture == Qt.NativeGestureType.ZoomNativeGesture:
                self._zoom_by(1.0 + event.value())
                return True
            if gesture == Qt.NativeGestureType.SmartZoomNativeGesture:
                self.fit_all()  # two-finger double-tap - jump to an overview, like "fit all"
                return True
        return super().viewportEvent(event)

    def wheelEvent(self, e):
        if bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self._zoom_by(1.15 ** (e.angleDelta().y() / 120.0))
            e.accept()
            return
        px = e.pixelDelta()
        if not px.isNull():
            # trackpad two-finger pan: exact per-pixel scroll on both axes at once
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - px.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - px.y())
            e.accept()
            return
        super().wheelEvent(e)

    def fit_all(self) -> None:
        scene = self.scene()
        scene._grow_scene_rect()  # make sure pan/zoom range covers every block before fitting
        r = scene.itemsBoundingRect()
        if not r.isEmpty():
            self.fitInView(r.adjusted(-40, -40, 40, 40), Qt.AspectRatioMode.KeepAspectRatio)
            if self.transform().m11() > 1.2:
                self.resetTransform()
                self.centerOn(r.center())

    def zoom_to_selection(self) -> None:
        """Frame just the selected blocks/wires - for jumping into one section of a large tree."""
        items = self.scene().selectedItems()
        if not items:
            return
        r = items[0].sceneBoundingRect()
        for it in items[1:]:
            r = r.united(it.sceneBoundingRect())
        self.fitInView(r.adjusted(-40, -40, 40, 40), Qt.AspectRatioMode.KeepAspectRatio)
