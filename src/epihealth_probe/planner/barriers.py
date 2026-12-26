"""Privacy-safe anonymous barrier aggregation with k-anonymity suppression."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from threading import Lock

from epihealth_probe.city_config import REPO_ROOT
from epihealth_probe.planner.models import (
    BarrierEvent,
    BarrierReason,
    BarrierSummaryResponse,
    BarrierSummaryRow,
)

DEFAULT_BARRIERS_PATH = REPO_ROOT / "data" / "barriers_anon.jsonl"


class BarrierAggregator:
    """Appends consented coarse area barriers and returns k-suppressed counts."""

    def __init__(self, storage_path: Path = DEFAULT_BARRIERS_PATH) -> None:
        self.storage_path = storage_path
        self._lock = Lock()

    def record(self, event: BarrierEvent) -> bool:
        """Persist a barrier event only if consented is True."""
        if not event.consented:
            return False

        with self._lock:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            with self.storage_path.open("a", encoding="utf-8") as fh:
                fh.write(event.model_dump_json() + "\n")
        return True

    def _load_events(self) -> list[BarrierEvent]:
        if not self.storage_path.exists():
            return []
        events: list[BarrierEvent] = []
        with self._lock:
            lines = self.storage_path.read_text(encoding="utf-8").splitlines()
        for raw in lines:
            text = raw.strip()
            if not text:
                continue
            events.append(BarrierEvent.model_validate_json(text))
        return events

    def summarize(
        self,
        *,
        window_days: int = 7,
        reference_date: str | None = None,
        min_group_size: int = 5,
    ) -> BarrierSummaryResponse:
        """Summarize barriers within [ref_date - (window_days - 1), ref_date], suppressing groups < k."""
        ref_dt = (
            date.fromisoformat(reference_date)
            if reference_date is not None
            else date.today()
        )
        eff_window = max(1, window_days)
        eff_min_k = max(1, min_group_size)
        cutoff_dt = ref_dt - timedelta(days=eff_window - 1)

        counts: Counter[tuple[str, BarrierReason]] = Counter()
        for ev in self._load_events():
            ev_dt = date.fromisoformat(ev.date_iso)
            if cutoff_dt <= ev_dt <= ref_dt:
                counts[(ev.area_id, ev.reason)] += 1

        groups: list[BarrierSummaryRow] = []
        suppressed = 0
        for (area_id, reason), cnt in sorted(
            counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1].value)
        ):
            if cnt < eff_min_k:
                suppressed += 1
                continue
            groups.append(
                BarrierSummaryRow(
                    area_id=area_id,
                    reason=reason,
                    count=cnt,
                    window_days=eff_window,
                )
            )

        return BarrierSummaryResponse(
            window_days=eff_window,
            min_group_size=eff_min_k,
            suppressed_group_count=suppressed,
            groups=groups,
        )
