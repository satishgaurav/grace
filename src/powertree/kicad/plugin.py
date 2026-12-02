"""Install the "Open in PowerTree" button into KiCad's PCB editor (action plugin, KiCad 6-10).

    powertree-kicad install            # every KiCad version folder found, e.g. ~/Documents/KiCad/9.0
    powertree-kicad install --dir D    # a specific scripting/plugins folder
    powertree-kicad uninstall
    powertree-kicad bom                # how to add the schematic editor's Generate BOM entry

The button opens the board's project in PowerTree, which imports its schematic. KiCad's schematic editor has
no plugin buttons before KiCad 11; there, kicad_plugin/powertree_bom.py hooks into Tools > Generate BOM.
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import sys

PLUGIN_DIR_NAME = "powertree_launcher"
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
ICON = os.path.join(REPO, "kicad_plugin", "powertree.png")
BOM_SCRIPT = os.path.join(REPO, "kicad_plugin", "powertree_bom.py")

PLUGIN_TEMPLATE = '''"""PowerTree launcher for KiCad's PCB editor - written by `powertree-kicad install`."""
import os
import subprocess

import pcbnew

POWERTREE_CMD = {cmd!r}


def _env():
    env = dict(os.environ)
    for key in ("PYTHONHOME", "PYTHONPATH", "PYTHONEXECUTABLE", "__PYVENV_LAUNCHER__", "VIRTUAL_ENV"):
        env.pop(key, None)  # KiCad's Python settings must not leak into PowerTree's interpreter
    return env


def project_for(board_file):
    base = os.path.splitext(board_file)[0]
    for path in (base + ".kicad_pro", base + ".kicad_sch"):
        if os.path.exists(path):
            return path
    return None


class OpenInPowerTree(pcbnew.ActionPlugin):
    def defaults(self):
        self.name = "Open in PowerTree"
        self.category = "Power and reliability"
        self.description = "Build this design's power tree, heat and reliability model (FMECA) in PowerTree"
        self.show_toolbar_button = True
        self.icon_file_name = os.path.join(os.path.dirname(os.path.abspath(__file__)), "powertree.png")

    def Run(self):
        target = project_for(pcbnew.GetBoard().GetFileName())
        if target is None:
            import wx
            wx.MessageBox("Save the board (and its schematic) first.", "PowerTree")
            return
        kw = {{"env": _env(), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}}
        if os.name == "nt":
            kw["creationflags"] = 0x00000008 | 0x00000200
        else:
            kw["start_new_session"] = True
        subprocess.Popen(POWERTREE_CMD + [target], **kw)


OpenInPowerTree().register()
'''


def powertree_command() -> list[str]:
    """How KiCad should start PowerTree: this interpreter (the project's .venv) running the launcher, which
    imports the schematic and opens it in the web app (starting the server if needed)."""
    return [os.path.abspath(sys.executable), "-m", "powertree"]


def plugin_source(cmd: list[str] | None = None) -> str:
    return PLUGIN_TEMPLATE.format(cmd=cmd or powertree_command())


def kicad_plugin_dirs() -> list[str]:
    """scripting/plugins folders of every KiCad version found in the user's KiCad documents folder."""
    home = os.path.expanduser("~")
    if sys.platform.startswith("linux"):
        bases = [os.path.join(home, ".local", "share", "kicad")]
    else:
        bases = [os.path.join(home, "Documents", "KiCad")]
    out = []
    for base in bases:
        for ver in sorted(glob.glob(os.path.join(base, "[0-9]*.[0-9]*"))):
            try:
                major = int(os.path.basename(ver).split(".")[0])
            except ValueError:
                continue
            if 6 <= major <= 10:  # the action-plugin (SWIG) API is gone from KiCad 11
                out.append(os.path.join(ver, "scripting", "plugins"))
    return out


def install(dirs: list[str]) -> list[str]:
    done = []
    for d in dirs:
        target = os.path.join(d, PLUGIN_DIR_NAME)
        os.makedirs(target, exist_ok=True)
        with open(os.path.join(target, "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write(plugin_source())
        if os.path.exists(ICON):
            shutil.copyfile(ICON, os.path.join(target, "powertree.png"))
        done.append(target)
    return done


def uninstall(dirs: list[str]) -> list[str]:
    done = []
    for d in dirs:
        target = os.path.join(d, PLUGIN_DIR_NAME)
        if os.path.isdir(target):
            shutil.rmtree(target)
            done.append(target)
    return done


def bom_instructions() -> str:
    return (f"Schematic editor > Tools > Generate BOM (KiCad 8-10: Generate Legacy BOM...) > '+' > pick\n"
            f"    {BOM_SCRIPT}\n"
            f"and name it PowerTree. Running it opens the schematic in PowerTree.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="KiCad integration for PowerTree.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("install", "uninstall"):
        sp = sub.add_parser(name)
        sp.add_argument("--dir", action="append", help="KiCad scripting/plugins folder (repeatable)")
    sub.add_parser("bom")
    ns = ap.parse_args(argv)
    if ns.cmd == "bom":
        print(bom_instructions())
        return 0
    dirs = ns.dir or kicad_plugin_dirs()
    if not dirs:
        print("No KiCad 6-10 user folder found - pass --dir <KiCad>/<version>/scripting/plugins")
        return 1
    for path in (install if ns.cmd == "install" else uninstall)(dirs):
        print(f"{ns.cmd}ed: {path}")
    if ns.cmd == "install":
        print("Restart KiCad's PCB editor (or Tools > External Plugins > Refresh Plugins): the PowerTree button "
              "appears in the top toolbar.\n" + bom_instructions())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
