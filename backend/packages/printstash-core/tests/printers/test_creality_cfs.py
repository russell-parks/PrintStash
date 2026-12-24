"""A CFS slot keeps its physical identity when telemetry changes order."""

import json

import pytest

from printstash_core.printers.creality_cfs import cfs_slots
from printstash_core.printers.models import PrinterSnapshot

from ..paths import FIXTURES_DIR


@pytest.fixture
def cfs():
    data = json.loads((FIXTURES_DIR / "material-routing-v1.json").read_text())
    assert data["version"] == 1
    return data["cfs"]


def _read(report):
    slots = cfs_slots(report, complete=True)
    assert slots is not None
    return PrinterSnapshot(material_slots=slots).material_slots


class TestCfsInventory:
    def test_box_order_preserves_choice(self, cfs):
        report = cfs["boxsInfo"]
        before = _read(report)
        report["materialBoxs"].reverse()
        after = _read(report)

        for slots in (before, after):
            assert [
                (s.label, s.material_type) for s in slots if s.slot_key == cfs["chosen"]
            ] == [("1C", "PLA")]

    def test_four_slot_inventory(self, cfs):
        report = cfs["boxsInfo"]
        report["materialBoxs"].pop()
        report["materialBoxs"][0]["materials"].reverse()
        assert [
            [s.slot_key, s.label, s.material_type, s.color_hex] for s in _read(report)
        ] == cfs["expected"]

    @pytest.mark.parametrize("bad", ["#0FF11", "#0gggggg", "#01234567", 123, None])
    def test_untrusted_color(self, cfs, bad):
        cfs["boxsInfo"]["materialBoxs"][0]["materials"][0]["color"] = bad
        assert _read(cfs["boxsInfo"])[0].color_hex is None

    @pytest.mark.parametrize(
        "field,bad",
        [
            ("box", 2),
            ("box", 0),
            ("box", True),
            ("slot", 1),
            ("slot", 4),
            ("slot", -1),
            ("slot", False),
        ],
    )
    def test_invalid_identity(self, cfs, field, bad):
        first = cfs["boxsInfo"]["materialBoxs"][0]
        target = first if field == "box" else first["materials"][0]
        target["id"] = bad
        with pytest.raises(ValueError):
            _read(cfs["boxsInfo"])

    @pytest.mark.parametrize(
        "online,state,expected",
        [
            (0, 1, "unknown"),
            (1, 0, "empty"),
            (1, None, "unknown"),
            (1, True, "unknown"),
        ],
    )
    def test_uncertain_occupancy(self, cfs, online, state, expected):
        box = cfs["boxsInfo"]["materialBoxs"][0]
        box["state"] = online
        box["materials"][0]["state"] = state
        slot = _read(cfs["boxsInfo"])[0]
        assert (slot.state, slot.color_hex, slot.material_type) == (
            expected,
            None,
            None,
        )

    @pytest.mark.parametrize(
        "bad",
        [
            {"materialBoxs": None},
            {"materialBoxs": [{"type": 0, "id": 1}]},
            {"materialBoxs": ["bad"]},
            {"materialBoxs": [{"type": 0, "id": 1, "materials": [None] * 4}]},
        ],
    )
    def test_invalid_report(self, bad):
        with pytest.raises(ValueError):
            _read(bad)

    def test_external_is_not_a_box(self, cfs):
        report = cfs["boxsInfo"]
        before = _read(report)
        report["materialBoxs"].insert(0, {"type": 1, "id": 0, "materials": []})
        assert _read(report) == before

    def test_report_authority(self):
        assert cfs_slots({}, complete=True) is None
        assert cfs_slots({"materialBoxs": []}, complete=True) == ()
        with pytest.raises(ValueError):
            cfs_slots({"materialBoxs": []}, complete=False)

    def test_partial_second_unit(self, cfs):
        report = cfs["boxsInfo"]
        report["materialBoxs"][1]["materials"].pop()
        with pytest.raises(ValueError):
            _read(report)
