from abc import ABC, abstractmethod
from core.telemetry_model import TelemetryData

class TelemetrySource(ABC):

    @abstractmethod
    def connect(self) -> None:
        pass

    @abstractmethod
    def read(self) -> TelemetryData:
        """Return latest telemetry snapshot"""
        pass

    @abstractmethod
    def disconnect(self) -> None:
        pass

    @property
    def port(self) -> int | None:
        """UDP port this source listens on; None for non-network sources."""
        return getattr(self, "_port", None)

    @property
    def last_packet_time(self) -> float:
        """`time.monotonic()` when a packet last arrived; 0.0 if none ever.

        "Is the game actually sending?" has no answer in TelemetryData — the
        fields are all plausible at rest, and a stationary car in a loaded
        session looks exactly like no session at all. Inferring it from an
        empty `track` or a zero `session_type` would be wrong on precisely
        the sources hardest to test: Forza free-roam has no track name, and
        GT7 sends none at all.

        Sources that do not track it inherit 0.0 and therefore read as "no
        telemetry", which is the safe way round — a display that says it has
        nothing is better than one confidently showing a wall of zeroes.
        """
        return getattr(self, "_last_packet", 0.0)
