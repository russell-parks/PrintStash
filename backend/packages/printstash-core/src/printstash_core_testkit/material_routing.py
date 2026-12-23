"""Replay synthetic inventory against a single PLA input with a 0.4 mm nozzle.

The clock belongs to the test. Reports expire after five ticks. A binding
describes the preview only and grants no authority to start a printer.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from printstash_core.printers.models import MaterialSlotSnapshot, PrinterSnapshot


@dataclass(frozen=True)
class Binding:
    printer: str
    artifact: str
    plate: int
    source: str
    revision: int


class Inventory:
    def __init__(self, printer: str, clock: Callable[[], int]):
        self.printer = printer
        self.clock = clock
        self.snapshot = PrinterSnapshot()
        self.revision = 0
        self.session = 0
        self._tick: int | None = None
        self.observed: list[str] = []

    def observe(self, snapshot: PrinterSnapshot, *, session: int, tick: int) -> None:
        if (
            session != self.session
            or tick > self.clock()
            or (self._tick is not None and tick <= self._tick)
        ):
            return
        if (
            self._tick is None
            or tick - self._tick >= 5
            or Counter(snapshot.material_slots) != Counter(self.snapshot.material_slots)
            or Counter(snapshot.material_tools) != Counter(self.snapshot.material_tools)
        ):
            self.revision += 1
        self.snapshot = snapshot
        self._tick = tick

    def reconnect(self) -> None:
        self.session += 1
        self._tick = None

    def _status(self, slot: MaterialSlotSnapshot, head: str | None) -> str:
        if self._tick is None or not 0 <= self.clock() - self._tick < 5:
            return "stale"
        if slot.state != "loaded":
            return slot.state
        if not slot.material_type:
            return "unverified"
        if slot.material_type != "PLA":
            return "material"
        if head is not None and head != slot.tool_key:
            return "unreachable"
        if slot.tool_key is not None:
            tool = next(
                (
                    t
                    for t in self.snapshot.material_tools
                    if t.tool_key == slot.tool_key
                ),
                None,
            )
            if tool is None or tool.nozzle_diameter_mm != 0.4:
                return "nozzle"
        return "available"

    def choices(self, head: str | None = None) -> list[tuple[str, str, str]]:
        return [
            (s.slot_key, s.label, self._status(s, head))
            for s in self.snapshot.material_slots
        ]

    def binding(self, artifact: str, plate: int, source: str) -> Binding | None:
        if [status for key, _, status in self.choices() if key == source] != [
            "available"
        ]:
            return None
        return Binding(self.printer, artifact, plate, source, self.revision)

    def report_feed(self, source: str) -> None:
        self.observed.append(source)
