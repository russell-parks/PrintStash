"""Decode a full Creality boxsInfo report into printer-local CFS sources.

Synthetic IDs and colors await hardware confirmation.
The external holder has a separate identity and is outside this contract.
"""

import re
from collections.abc import Mapping

from .models import MaterialSlotSnapshot


def _slot(
    box: int, index: int, online: object, item: Mapping[str, object]
) -> MaterialSlotSnapshot:
    presence = item.get("state")
    state = "unknown"
    if type(online) is int and online == 1 and type(presence) is int:
        state = {0: "empty", 1: "loaded"}.get(presence, "unknown")
    color = item.get("color")
    material = item.get("type")
    rgb = None
    if (
        state == "loaded"
        and isinstance(color, str)
        and re.fullmatch(r"#0[0-9a-fA-F]{6}", color)
    ):
        rgb = "#" + color[2:].upper()
    return MaterialSlotSnapshot(
        slot_key=f"cfs:{box}:{index}",
        label=f"{box}{'ABCD'[index]}",
        state=state,
        material_type=material.strip() or None
        if state == "loaded" and isinstance(material, str)
        else None,
        color_hex=rgb,
    )


def cfs_slots(
    report: Mapping[str, object], *, complete: bool
) -> tuple[MaterialSlotSnapshot, ...] | None:
    """Return None for no update and () for confirmed removal.

    The transport must establish completeness. On ValueError keep previous
    observations stale instead of replacing a source with partial data.
    """
    if "materialBoxs" not in report:
        return None
    if complete is not True:
        raise ValueError("Incomplete CFS report")
    boxes = report.get("materialBoxs")
    if not isinstance(boxes, list):
        raise ValueError("Invalid CFS inventory")
    units: set[int] = set()
    slots: dict[tuple[int, int], MaterialSlotSnapshot] = {}
    for box in boxes:
        if not isinstance(box, dict):
            raise ValueError("Invalid CFS inventory")
        unit, kind = box.get("id"), box.get("type")
        if type(unit) is not int or type(kind) is not int:
            raise ValueError("Invalid CFS inventory")
        if kind == 1 and unit == 0:
            continue
        if kind != 0 or not 1 <= unit <= 4 or unit in units:
            raise ValueError("Invalid CFS inventory")
        units.add(unit)
        materials = box.get("materials")
        if not isinstance(materials, list) or len(materials) != 4:
            raise ValueError("Invalid CFS inventory")
        for item in materials:
            if not isinstance(item, dict):
                raise ValueError("Invalid CFS inventory")
            index = item.get("id")
            if type(index) is not int or not 0 <= index < 4 or (unit, index) in slots:
                raise ValueError("Invalid CFS inventory")
            slots[unit, index] = _slot(unit, index, box.get("state"), item)
    return tuple(slots[key] for key in sorted(slots))
