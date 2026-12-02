"""Start PowerTree in the browser:  powertree [project.json | KiCad .kicad_pro/.kicad_sch/.net/.xml]

Uses the PowerTree server already running on the port, or starts one in the background, then opens the web app.
A project or KiCad schematic given on the command line (as the KiCad launchers do) is opened in it.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

from .kicad.importer import import_schematic
from .library import load_library
from .model import Project

KICAD_SUFFIXES = (".kicad_pro", ".kicad_sch", ".net", ".xml")


def _get(url: str, timeout: float = 1.0) -> bytes | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 - a local http URL
            return r.read()
    except (urllib.error.URLError, OSError):
        return None


def server_running(base: str) -> bool:
    body = _get(base + "/api/health")
    try:
        return bool(body) and json.loads(body).get("ok") is True
    except ValueError:
        return False


def start_server(host: str, port: int, base: str) -> bool:
    """Start ``powertree-web`` detached (it outlives this command) and wait until it answers."""
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen([sys.executable, "-m", "powertree.server.app", "--host", host, "--port", str(port)], **kw)
    for _ in range(100):
        if server_running(base):
            return True
        time.sleep(0.1)
    return False


def load(path: str) -> tuple[dict, str, str]:
    """(project, file name, note) for a project file or a KiCad schematic / netlist."""
    name = os.path.basename(path)
    if path.lower().endswith(KICAD_SUFFIXES):
        proj, rep = import_schematic(path, load_library())
        return proj.to_dict(), os.path.splitext(name)[0] + ".json", f"Imported {name}: {rep.summary()}"
    return Project.load(path).to_dict(), name, f"Opened {name}"


def hand_off(base: str, project: dict, name: str, note: str) -> str:
    """Give the server the project to open; returns the one-time token for the web app's ?open= link."""
    req = urllib.request.Request(base + "/api/handoff", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"project": project, "name": name, "note": note}).encode())
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 - a local http URL
        return json.loads(r.read())["token"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("file", nargs="?", help="a PowerTree project (.json) or KiCad project/schematic/netlist")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="print the link instead of opening it")
    ns = ap.parse_args(argv)
    base = f"http://{ns.host}:{ns.port}"
    url = base + "/"
    if ns.file:
        try:
            project, name, note = load(os.path.abspath(ns.file))
        except Exception as exc:  # noqa: BLE001 - report any read / parse problem
            print(f"error: cannot open {ns.file}: {exc}", file=sys.stderr)
            return 1
    if not server_running(base) and not start_server(ns.host, ns.port, base):
        print(f"error: the PowerTree server did not start on {base} (is the port taken?)", file=sys.stderr)
        return 1
    if b"<html" not in (_get(url, 5) or b"").lower():
        print(f"warning: {base} serves no web UI - build it first:  cd web && vp build", file=sys.stderr)
    if ns.file:
        url += "?open=" + hand_off(base, project, name, note)
        print(note)
    print(f"PowerTree: {url}")
    if not ns.no_browser:
        webbrowser.open(url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
