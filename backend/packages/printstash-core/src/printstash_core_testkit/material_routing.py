"""Replay synthetic inventory against a single PLA input with a 0.4 mm nozzle.

The clock belongs to the test. Reports expire after five ticks. A binding
describes the preview only and grants no authority to start a printer.
"""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from printstash_core.printers.creality_cfs import cfs_slots
from printstash_core.printers.models import MaterialSlotSnapshot, PrinterSnapshot


@dataclass(frozen=True)
class Binding:
    printer: str
    artifact: str
    plate: int
    source: str
    revision: int
    origin: str
    generation: int
    head: str | None


class Inventory:
    def __init__(
        self, printer: str, clock: Callable[[], int], *, origin: str = "simulation"
    ):
        self.origin = origin
        self._generation = 0
        self._last_event: int | None = None
        self.printer = printer
        self.clock = clock
        self.snapshot = PrinterSnapshot()
        self.revision = 0
        self.session = 0
        self._tick: int | None = None
        self.observed: list[str] = []

    def _accept(self, origin: str, session: int, tick: int) -> bool:
        return (
            origin == self.origin
            and session == self.session
            and tick <= self.clock()
            and (self._last_event is None or tick > self._last_event)
        )

    def observe_cfs(
        self, report: Mapping[str, object], *, session: int, tick: int, complete: bool
    ) -> None:
        if not self._accept("cfs", session, tick):
            return
        try:
            slots = cfs_slots(report, complete=complete)
        except ValueError:
            self._last_event = tick
            self._tick = None
            return
        if slots is not None:
            self._replace(PrinterSnapshot(material_slots=slots), tick)

    def observe(
        self,
        snapshot: PrinterSnapshot,
        *,
        session: int,
        tick: int,
        origin: str = "simulation",
    ) -> None:
        if self._accept(origin, session, tick):
            self._replace(snapshot, tick)

    def _replace(self, snapshot: PrinterSnapshot, tick: int) -> None:
        if self._tick is None or self.clock() - self._tick >= 5:
            self._generation += 1
        if Counter(snapshot.material_slots) != Counter(
            self.snapshot.material_slots
        ) or Counter(snapshot.material_tools) != Counter(self.snapshot.material_tools):
            self.revision += 1
        self.snapshot = snapshot
        self._last_event = self._tick = tick

    def reconnect(self) -> None:
        self.session += 1
        self._last_event = self._tick = None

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
            tools = [
                t for t in self.snapshot.material_tools if t.tool_key == slot.tool_key
            ]
            if len(tools) != 1 or tools[0].nozzle_diameter_mm != 0.4:
                return "nozzle"
        return "available"

    def choices(self, head: str | None = None) -> list[tuple[str, str, str]]:
        return [
            (s.slot_key, s.label, self._status(s, head))
            for s in self.snapshot.material_slots
        ]

    def binding(
        self, artifact: str, plate: int, source: str, *, head: str | None = None
    ) -> Binding | None:
        if [status for key, _, status in self.choices(head) if key == source] != [
            "available"
        ]:
            return None
        return Binding(
            self.printer,
            artifact,
            plate,
            source,
            self.revision,
            self.origin,
            self._generation,
            head,
        )

    def report_feed(self, source: str) -> None:
        self.observed.append(source)
