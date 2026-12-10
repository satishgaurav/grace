"""Grace web API: the engine over HTTP, for the web UI in web/.

The UI keeps the project (the JSON of model.Project) and sends it here to analyse; the server holds no
project state (apart from one-time hand-offs from `grace <file>`). Part libraries are files on the server
(see library.py), and the Anthropic credentials for part lookup stay on the server.

    grace-web                 # http://127.0.0.1:8765 - also serves the built UI (web/dist) if present
    grace-web --host 0.0.0.0 --port 8080

Environment: GRACE_LIBRARY_DIR (part library folder), GRACE_WEB_DIST (built UI folder),
GRACE_LOOKUP=0 (turn the paid online part lookup off), ANTHROPIC_API_KEY (for part lookup).
The API has no authentication of its own: put a hosted instance behind your platform's login or an
authenticating proxy.
"""
from __future__ import annotations

import argparse
import io
import os
import secrets
import tempfile
import zipfile

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import __version__, datacalc, datarate, export, system
from ..analysis import analyze as run_analysis
from ..example import build_data_example, build_example, build_smallsat_data_example
from ..example_large_eo import build_large_eo_example
from ..example_satellite import build_satellite_example
from ..library import TOOL_DIR, Template, delete_part, load_library, part_key, save_part
from ..model import Project
from ..reliability import compute
from . import serialize

WEB_DIST = os.environ.get("GRACE_WEB_DIST") or str(TOOL_DIR / "web" / "dist")
KICAD_SUFFIXES = (".kicad_pro", ".kicad_sch", ".net", ".xml")
# a public deployment can turn the (paid) online part lookup off: GRACE_LOOKUP=0
LOOKUP_ENABLED = os.environ.get("GRACE_LOOKUP", "1").strip().lower() not in ("0", "false", "no", "off")


class PartIn(BaseModel):
    label: str
    category: str = "My parts"
    kind: str
    name: str
    params: dict = {}
    ports: list = []
    scope: str = "global"  # global | project


class LookupIn(BaseModel):
    query: str


class HandoffIn(BaseModel):
    project: dict
    name: str = "project.json"
    note: str = ""


HANDOFF_KEEP = 20  # one-time hand-offs held at once (oldest dropped)


class SelectionIn(BaseModel):
    project: dict
    block_ids: list[str]


def _project(data: dict) -> Project:
    try:
        return Project.from_dict(data)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, f"not a valid project: {exc}") from exc


def create_app(web_dist: str | None = WEB_DIST, lookup_enabled: bool = LOOKUP_ENABLED) -> FastAPI:
    app = FastAPI(title="Grace", version=__version__)

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": __version__, "lookup": lookup_enabled}

    @app.get("/api/about")
    def about() -> dict:
        return serialize.about()

    @app.get("/api/schema")
    def schema() -> dict:
        return serialize.schema()

    @app.get("/api/example")
    def example(name: str = "power") -> dict:
        """An example project: ``power`` (the power tree), ``data`` (a push-broom imager's data path),
        ``smallsat`` (frame camera + SDR, eMMC storage and an X-band downlink), ``satellite`` (a whole
        Earth-observation spacecraft with its product tree and development models) or ``large-eo`` (a 2.4 m
        Earth-observation telescope after the Roman Space Telescope's architecture)."""
        builders = {"power": build_example, "data": build_data_example, "smallsat": build_smallsat_data_example,
                    "satellite": build_satellite_example, "large-eo": build_large_eo_example}
        if name not in builders:
            raise HTTPException(404, "no such example")
        return builders[name]().to_dict()

    @app.post("/api/analyze")
    def analyze(data: dict) -> dict:
        """Power/heat analysis, reliability at every success level, the FMECA and the data-rate budget."""
        project = _project(data)
        a = run_analysis(project)
        return {"analysis": serialize.analysis(a), "reliability": serialize.reliability(compute(project, a)),
                "data": serialize.data(datarate.compute(project)),
                "system": serialize.system_result(system.compute(project, a))}

    @app.post("/api/system/compare")
    def system_compare(data: dict) -> dict:
        """Two development models side by side: roll-ups and what changed (``{project, a, b}``, model ids)."""
        if not isinstance(data.get("project"), dict):
            raise HTTPException(422, "project missing")
        _project(data["project"])
        try:
            return system.compare(data["project"], str(data.get("a")), str(data.get("b")))
        except KeyError as exc:
            raise HTTPException(404, f"no model {exc}") from exc

    @app.post("/api/data/sheet")
    def data_sheet(data: dict) -> list[dict]:
        """The data-rate budget step by step, workbook style (see datacalc.py)."""
        project = _project(data)
        return datacalc.sheet(project, datarate.compute(project))

    @app.post("/api/export")
    def export_results(data: dict, format: str = "csv") -> Response:
        """The results tables (power, connections, reliability, FMECA, issues) as CSV or an Excel workbook."""
        project = _project(data)
        if format == "xlsx":
            return Response(export.to_xlsx(project), headers={"Content-Disposition": 'attachment; filename="results.xlsx"'},
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if format != "csv":
            raise HTTPException(422, "format must be csv or xlsx")
        return Response(export.to_csv(project), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="results.csv"'})

    # -- hand-off: `grace <file>` (and the KiCad launchers) give the browser a project to open ----
    handoffs: dict[str, dict] = {}

    @app.post("/api/handoff")
    def handoff(body: HandoffIn) -> dict:
        _project(body.project)  # reject what the web app couldn't open
        token = secrets.token_urlsafe(16)
        handoffs[token] = body.model_dump()
        while len(handoffs) > HANDOFF_KEEP:
            handoffs.pop(next(iter(handoffs)))
        return {"token": token}

    @app.get("/api/handoff/{token}")
    def take_handoff(token: str) -> dict:
        """The handed-off project, once (the link stops working after it is opened)."""
        if token not in handoffs:
            raise HTTPException(404, "this link was already opened, or the server restarted")
        return handoffs.pop(token)

    @app.post("/api/selection")
    def selection(body: SelectionIn) -> dict:
        """Power, heat, thermal margin and reliability of one section (a multi-block selection)."""
        project = _project(body.project)
        a = run_analysis(project)
        return serialize.selection(project, a, compute(project, a), set(body.block_ids))

    # -- part library (built-in, global, and the project's own) -------------------------------------
    @app.get("/api/library")
    def library(project_id: str | None = None) -> list[dict]:
        proj = None
        if project_id:
            proj = Project()
            proj.id = project_id
        return [serialize.template(t) for t in load_library(proj)]

    @app.post("/api/library")
    def add_part(part: PartIn, project_id: str | None = None) -> dict:
        if part.scope not in ("global", "project") or (part.scope == "project" and not project_id):
            raise HTTPException(422, "scope must be 'global', or 'project' with a project_id")
        proj = None
        if project_id:
            proj = Project()
            proj.id = project_id
        t = Template(part_key(part.label, part.scope), part.category, part.label, part.kind, part.name,
                     part.params, part.ports, part.scope)
        replaced = save_part(t, proj)
        return {"key": t.key, "replaced": replaced}

    @app.delete("/api/library/{key}")
    def remove_part(key: str, project_id: str | None = None) -> dict:
        proj = None
        if project_id:
            proj = Project()
            proj.id = project_id
        t = next((t for t in load_library(proj) if t.key == key and t.scope != "builtin"), None)
        if t is None:
            raise HTTPException(404, "no such saved part")
        delete_part(t, proj)
        return {"deleted": key}

    # -- KiCad import --------------------------------------------------------------------------------
    @app.post("/api/kicad/import")
    async def kicad_import(files: list[UploadFile] = File(...)) -> dict:
        """Upload a KiCad project's files (.kicad_pro + every .kicad_sch, or a .zip of the folder) or a
        netlist (.net / .xml): returns the imported project and the import report."""
        from ..kicad.importer import import_schematic
        with tempfile.TemporaryDirectory(prefix="grace-kicad-") as tmp:
            for f in files:
                data = await f.read()
                name = os.path.basename(f.filename or "upload")
                if name.lower().endswith(".zip"):
                    with zipfile.ZipFile(io.BytesIO(data)) as z:
                        for member in z.namelist():
                            base = os.path.basename(member)
                            if base.lower().endswith(KICAD_SUFFIXES) and not member.startswith(("__MACOSX", "/")):
                                with open(os.path.join(tmp, base), "wb") as out:
                                    out.write(z.read(member))
                elif name.lower().endswith(KICAD_SUFFIXES):
                    with open(os.path.join(tmp, name), "wb") as out:
                        out.write(data)
            root = _kicad_root(tmp)
            if root is None:
                raise HTTPException(422, "no KiCad project, schematic or netlist in the upload")
            try:
                proj, rep = import_schematic(root, load_library())
            except Exception as exc:  # noqa: BLE001 - report any parse problem to the user
                raise HTTPException(422, f"could not import {os.path.basename(root)}: {exc}") from exc
        return {"project": proj.to_dict(), "report": {
            "source": rep.source, "summary": rep.summary(), "warnings": rep.warnings, "regulators": rep.regulators,
            "switches": rep.switches, "loads": rep.loads, "sources": rep.sources, "merged": rep.merged,
            "from_library": rep.from_library, "lookup_candidates": rep.lookup_candidates,
            "link_suggestions": rep.link_suggestions}}

    # -- online part lookup (Claude) -------------------------------------------------------------------
    @app.post("/api/parts/lookup")
    def lookup(body: LookupIn) -> dict:
        if not lookup_enabled:
            raise HTTPException(403, "online part lookup is turned off on this server (GRACE_LOOKUP=0)")
        from ..part_agent import lookup_part, template_from_lookup
        res = lookup_part(body.query)
        out = {"query": res.query, "ok": res.ok, "error": res.error, "data": res.data, "warnings": res.warnings,
               "cost_usd": res.cost_usd}
        if res.ok:
            out["template"] = serialize.template(template_from_lookup(res.data))
        return out

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"], include_in_schema=False)
    def unknown_api(path: str):
        # without this an unknown POST falls through to the UI's GET route below: a puzzling 405
        raise HTTPException(404, f"this server has no /api/{path} - it may be older than the web app; "
                                 "restart it (grace-web) to pick up the new code")

    # -- the built UI -----------------------------------------------------------------------------------
    if web_dist and os.path.isfile(os.path.join(web_dist, "index.html")):
        app.mount("/assets", StaticFiles(directory=os.path.join(web_dist, "assets")), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            full = os.path.realpath(os.path.join(web_dist, path))
            if path and full.startswith(os.path.realpath(web_dist) + os.sep) and os.path.isfile(full):
                return FileResponse(full)
            return FileResponse(os.path.join(web_dist, "index.html"))
    return app


def _kicad_root(folder: str) -> str | None:
    """The .kicad_pro, else the schematic no other sheet includes, else a netlist."""
    names = os.listdir(folder)
    pro = [n for n in names if n.endswith(".kicad_pro")]
    if pro:
        return os.path.join(folder, pro[0])
    sch = [n for n in names if n.endswith(".kicad_sch")]
    if sch:
        referenced = set()
        for n in sch:
            with open(os.path.join(folder, n), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            referenced |= {s for s in sch if s != n and f'"{s}"' in text}
        roots = [s for s in sch if s not in referenced] or sch
        return os.path.join(folder, sorted(roots)[0])
    nets = [n for n in names if n.endswith((".net", ".xml"))]
    return os.path.join(folder, nets[0]) if nets else None


app = create_app()


def main(argv=None) -> int:
    import uvicorn
    ap = argparse.ArgumentParser(description="Grace web server (API + built UI).")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--reload", action="store_true", help="restart on code changes (development)")
    ns = ap.parse_args(argv)
    uvicorn.run("grace.server.app:app", host=ns.host, port=ns.port, reload=ns.reload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
