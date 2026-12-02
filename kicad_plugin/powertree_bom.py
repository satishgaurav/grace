"""Open the current KiCad schematic in PowerTree - from the schematic editor's Tools > Generate BOM dialog.

Setup (once): in the schematic editor open Tools > Generate BOM (KiCad 8-10: "Generate Legacy BOM..."),
click "+", pick this file and name it "PowerTree". KiCad then runs, with its own Python:
    python "<this file>" "%I" "%O"
where %I is KiCad's XML netlist of the schematic. This script starts PowerTree on that netlist and returns
straight away, so the BOM dialog doesn't wait. Standard library only (it runs in KiCad's Python).

PowerTree is found as <repo>/.venv (this file's folder's parent), or set POWERTREE_CMD to the command.
"""
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def powertree_command():
    env_cmd = os.environ.get("POWERTREE_CMD")
    if env_cmd:
        return shlex.split(env_cmd)
    repo = os.path.dirname(HERE)
    for py in (os.path.join(repo, ".venv", "bin", "python"), os.path.join(repo, ".venv", "Scripts", "python.exe")):
        if os.path.exists(py):
            return [py, "-m", "powertree"]
    return ["powertree"]


def clean_env():
    """KiCad's Python settings must not leak into PowerTree's own interpreter."""
    env = dict(os.environ)
    for key in ("PYTHONHOME", "PYTHONPATH", "PYTHONEXECUTABLE", "__PYVENV_LAUNCHER__", "VIRTUAL_ENV"):
        env.pop(key, None)
    return env


def launch(cmd):
    kw = {"env": clean_env(), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(cmd, **kw)


def main(argv):
    if len(argv) < 2 or not os.path.exists(argv[1]):
        print("usage: powertree_bom.py <kicad netlist .xml> [output]  (run from KiCad's Generate BOM dialog)")
        return 2
    cmd = powertree_command() + [os.path.abspath(argv[1])]
    launch(cmd)
    print("Opening the schematic in PowerTree: " + " ".join(cmd))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
