"""Regenerates examples/example_project.json from powertree.example."""

import os

from powertree.example import build_example

out = os.path.join(os.path.dirname(__file__), "example_project.json")
build_example().save(out)
print("wrote", out)
