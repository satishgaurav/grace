"""Regenerates examples/example_project.json from powertree.example."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from powertree.example import build_example  # noqa: E402

out = os.path.join(os.path.dirname(__file__), "example_project.json")
build_example().save(out)
print("wrote", out)
