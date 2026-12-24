"""A material view can replay heterogeneous printers without selecting a physical spool."""

import json
from dataclasses import replace
from unittest.mock import Mock

import pytest

from printstash_core.printers.creality_cfs import cfs_slots
from printstash_core.printers.models import PrinterSnapshot
from printstash_core.printers.qidi_box import qidi_box_material_slots
from printstash_core_testkit.material_routing import Inventory

from ..paths import FIXTURES_DIR

DATA = json.loads((FIXTURES_DIR / "material-routing-v1.json").read_text())
SLOTS = cfs_slots(DATA["cfs"]["boxsInfo"], complete=True)
assert SLOTS is not None
CFS = PrinterSnapshot(material_slots=SLOTS)
KEY = DATA["cfs"]["chosen"]


@pytest.fixture
def inventory():
    view = Inventory("P", Mock(return_value=10))
    view.observe(CFS, session=0, tick=10)
    return view


class TestInventory:
    def test_missing_unit(self, inventory):
        inventory.clock.return_value = 11
        inventory.observe(
            PrinterSnapshot(material_slots=CFS.material_slots[4:]), session=0, tick=11
        )
        assert inventory.binding("a", 1, KEY) is None

    def test_out_of_order(self, inventory):
        inventory.observe(PrinterSnapshot(), session=0, tick=9)
        assert inventory.choices()[2] == (KEY, "1C", "available")

    @pytest.mark.parametrize(
        "now,status", [(9, "stale"), (14, "available"), (15, "stale")]
    )
    def test_freshness_boundary(self, inventory, now, status):
        inventory.clock.return_value = now
        assert inventory.choices()[2][2] == status

    def test_reconnect(self, inventory):
        previous = inventory.binding("a", 1, KEY)
        inventory.reconnect()
        inventory.observe(CFS, session=0, tick=10)
        assert inventory.binding("a", 1, KEY) is None
        inventory.observe(CFS, session=1, tick=10)
        current = inventory.binding("a", 1, KEY)
        assert current is not None and previous != current

    @pytest.mark.parametrize("case", DATA["views"], ids=lambda case: case["name"])
    def test_same_view(self, case):
        view = Inventory("P", lambda: 1)
        view.observe(
            PrinterSnapshot.from_legacy_payload(case["input"]), session=0, tick=1
        )
        assert view.choices() == [tuple(row) for row in case["expected"]]

    def test_unverified_spool(self):
        slots = qidi_box_material_slots(
            {
                "multi_color_controller": {
                    "box_count": 1,
                    "box": {"box0_is_online": 1, "box0_box_inserted_0": 1},
                },
                "save_variables": {"variables": {"spool_slot0": 7}},
            }
        )
        report = PrinterSnapshot.from_legacy_payload({"material_slots": slots})
        view = Inventory("P", lambda: 1)
        view.observe(report, session=0, tick=1)
        assert report.material_slots[0].external_spool_id == 7
        assert view.choices()[0][2] == "unverified"
        assert view.binding("a", 1, "qidi_box:0:1") is None

    def test_unreachable_head(self):
        view = Inventory("P", lambda: 1)
        view.observe(
            PrinterSnapshot.from_legacy_payload(DATA["views"][2]["input"]),
            session=0,
            tick=1,
        )
        assert view.choices(head="H2")[0][2] == "unreachable"

    def test_selection_scope(self, inventory):
        chosen = inventory.binding("a", 1, KEY)
        other = Inventory("Q", lambda: 10)
        other.observe(CFS, session=0, tick=10)
        assert chosen is not None
        assert chosen not in (
            other.binding("a", 1, KEY),
            inventory.binding("b", 1, KEY),
            inventory.binding("a", 2, KEY),
            inventory.binding("a", 1, "cfs:1:0"),
        )
        changed = tuple(
            replace(s, material_type="PETG") if s.slot_key == KEY else s
            for s in CFS.material_slots
        )
        inventory.clock.return_value = 11
        inventory.observe(PrinterSnapshot(material_slots=changed), session=0, tick=11)
        assert inventory.binding("a", 1, KEY) is None

    def test_revision_survives_refresh(self, inventory):
        chosen = inventory.binding("a", 1, KEY)
        inventory.clock.return_value = 11
        inventory.observe(
            replace(CFS, material_slots=CFS.material_slots[::-1]), session=0, tick=11
        )
        assert chosen == inventory.binding("a", 1, KEY)

    def test_refill(self):
        view = Inventory("P", lambda: 1)
        report = PrinterSnapshot.from_legacy_payload(DATA["views"][3]["input"])
        view.observe(report, session=0, tick=1)
        attempt = view.binding("a", 1, "gate:0")
        assert attempt is not None
        view.report_feed("gate:0")
        view.report_feed("gate:1")
        assert view.observed == ["gate:0", "gate:1"]
        assert attempt.source == "gate:0"

    def test_no_mutation(self):
        from fastapi.testclient import TestClient

        from printstash_core_testkit.mock_printer import create_app

        app, state = create_app(controls=True)
        with TestClient(app) as client:
            view = Inventory("P", lambda: 1)
            view.observe(
                PrinterSnapshot.from_legacy_payload(
                    client.get("/printer/objects/query").json()
                ),
                session=0,
                tick=0,
            )
            view.observe(CFS, session=0, tick=1)
            assert view.binding("a", 1, KEY) is not None
            assert client.get("/emulator/seen").json()["received"] == []
            assert state.spoolman_use_count == 0

    def test_same_color_sources(self, inventory, tmp_path):
        from hashlib import sha256

        from printstash_core.gcode import parse

        corpus = json.loads((FIXTURES_DIR / "material-artifacts-v1.json").read_text())
        plate = next(row for row in corpus["artifacts"] if row["project"] == "single")
        path = tmp_path / "single.gcode"
        path.write_bytes(plate["content"].encode(corpus["encoding"]))
        (requirement,) = parse(path).material_requirements
        assert (requirement.tool_index, requirement.material_type) == (0, "PLA")
        left = inventory.binding(plate["sha256"], plate["plate"], "cfs:1:0")
        right = inventory.binding(plate["sha256"], plate["plate"], KEY)
        assert left is not None
        assert right == replace(left, source=KEY)
        assert sha256(path.read_bytes()).hexdigest() == plate["sha256"]

    def test_rejects_future_observation(self, inventory):
        inventory.observe(PrinterSnapshot(), session=0, tick=100)
        assert inventory.binding("a", 1, KEY) is not None

    def test_missing_ams_unit(self):
        report = PrinterSnapshot.from_legacy_payload(DATA["views"][1]["input"])
        view = Inventory("P", lambda: 2)
        view.observe(report, session=0, tick=1)
        assert view.binding("a", 1, "ams:1:0") is not None
        holder = replace(report.material_slots[-1], state="loaded", material_type="PLA")
        view.observe(
            PrinterSnapshot(material_slots=(report.material_slots[0], holder)),
            session=0,
            tick=2,
        )
        assert view.binding("a", 1, "ams:1:0") is None

    def test_duplicate_observation_invalidates_binding(self, inventory):
        first = inventory.binding("a", 1, KEY)
        inventory.clock.return_value = 12
        inventory.observe(
            replace(CFS, material_slots=(*CFS.material_slots, CFS.material_slots[2])),
            session=0,
            tick=11,
        )
        assert inventory.binding("a", 1, KEY) is None
        inventory.observe(CFS, session=0, tick=12)
        assert first != inventory.binding("a", 1, KEY)

    def test_binding_checks_requested_head(self):
        view = Inventory("P", lambda: 2)
        report = PrinterSnapshot.from_legacy_payload(DATA["views"][2]["input"])
        view.observe(report, session=0, tick=1)
        assert view.binding("a", 1, "left", head="H2") is None
        assert view.binding("a", 1, "right", head="H2") is None
        valid = view.binding("a", 1, "left", head="H1")
        assert valid is not None and valid.head == "H1"
        duplicate = replace(report, material_tools=report.material_tools * 2)
        view.observe(duplicate, session=0, tick=2)
        assert view.binding("a", 1, "left", head="H1") is None

    def test_recovery_preserves_facts(self, inventory):
        before = inventory.binding("a", 1, KEY)
        revision = inventory.revision
        inventory.clock.return_value = 15
        inventory.observe(CFS, session=0, tick=15)
        after = inventory.binding("a", 1, KEY)
        assert inventory.revision == revision
        assert after is not None and before != after

    def test_source_isolation(self):
        view = Inventory("P", lambda: 2, origin="cfs")
        view.observe(CFS, session=0, tick=1, origin="cfs")
        view.observe(PrinterSnapshot(), session=0, tick=2, origin="manual")
        selected = view.binding("a", 1, KEY)
        assert selected is not None and selected.origin == "cfs"
        assert view.snapshot == CFS

    def test_incomplete_inventory(self):
        clock = Mock(return_value=10)
        view = Inventory("P", clock, origin="cfs")
        full = DATA["cfs"]["boxsInfo"]
        view.observe_cfs(full, session=0, tick=5, complete=True)
        view.observe_cfs({}, session=0, tick=8, complete=True)
        assert view.choices()[2][2] == "stale"
        view.observe_cfs(full, session=0, tick=10, complete=True)
        before = view.binding("a", 1, KEY)
        assert before is not None
        clock.return_value = 14
        view.observe_cfs({"materialBoxs": []}, session=0, tick=12, complete=False)
        view.observe_cfs(full, session=0, tick=11, complete=True)
        assert view.snapshot == CFS
        assert view.choices()[2][2] == "stale"
        view.observe_cfs(full, session=0, tick=13, complete=True)
        after = view.binding("a", 1, KEY)
        assert after is not None and before != after
        view.observe_cfs({"materialBoxs": []}, session=0, tick=14, complete=True)
        assert view.choices() == []

    def test_delayed_refresh_after_expiry(self, inventory):
        old = inventory.binding("a", 1, KEY)
        inventory.clock.return_value = 15
        assert inventory.binding("a", 1, KEY) is None
        inventory.observe(CFS, session=0, tick=14)
        new = inventory.binding("a", 1, KEY)
        assert new is not None and new != old

    def test_malformed_after_reconnect(self):
        view = Inventory("P", lambda: 4, origin="cfs")
        full = DATA["cfs"]["boxsInfo"]
        view.observe_cfs(full, session=0, tick=1, complete=True)
        view.reconnect()
        view.observe_cfs(full, session=1, tick=2, complete=True)
        view.observe_cfs({"materialBoxs": None}, session=0, tick=3, complete=True)
        assert view.binding("a", 1, KEY) is not None
        view.observe_cfs({"materialBoxs": None}, session=1, tick=4, complete=True)
        assert view.snapshot == CFS
        assert view.binding("a", 1, KEY) is None
