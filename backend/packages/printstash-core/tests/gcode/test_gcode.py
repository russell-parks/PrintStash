"""Plate metadata describes requirements even when single-roll accounting is unsafe.

Each synthetic G-code member represents one extracted plate. Only the selected
member contributes tools. The corpus carries independent expected hashes.
"""

import json
from hashlib import sha256

import pytest

from printstash_core.gcode import parse
from printstash_core.gcode.print_demand import read_print_demand

from ..paths import FIXTURES_DIR

CORPUS = json.loads((FIXTURES_DIR / "material-artifacts-v1.json").read_text())
CASES = {(a["project"], a["plate"]): a for a in CORPUS["artifacts"]}


@pytest.fixture(params=CASES, ids=lambda key: f"{key[0]}-{key[1]}")
def plate(request, tmp_path):
    assert CORPUS["version"] == 1
    assert len(CASES) == len(CORPUS["artifacts"])
    case = CASES[request.param]
    path = tmp_path / f"plate_{case['plate']}.{case['format']}"
    path.write_bytes(case["content"].encode(CORPUS["encoding"]))
    return path, case


class TestMaterialRouting:
    def test_selected_plate(self, plate):
        path, case = plate
        metadata = parse(path)
        assert [row.tool_index for row in metadata.material_requirements or ()] == case[
            "inputs"
        ]

    def test_uncertain_job(self, plate):
        path, case = plate
        demand = read_print_demand(path, source_sha256=case["sha256"])
        if case["reject"] is not None:
            assert demand is None, case["reject"]
        else:
            assert demand is not None
            assert [demand.tool_index] == case["inputs"]

    def test_immutable_source(self, plate):
        path, case = plate
        assert sha256(path.read_bytes()).hexdigest() == case["sha256"]
        parse(path)
        read_print_demand(path, source_sha256=case["sha256"])
        assert sha256(path.read_bytes()).hexdigest() == case["sha256"]
