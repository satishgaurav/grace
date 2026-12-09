"""Regenerates the example projects in examples/ from powertree.example."""

import os

from powertree.example import build_data_example, build_example, build_smallsat_data_example

here = os.path.dirname(__file__)
for name, build in (("example_project.json", build_example), ("example_datarate.json", build_data_example),
                     ("example_smallsat_data.json", build_smallsat_data_example)):
    out = os.path.join(here, name)
    build().save(out)
    print("wrote", out)
