import json
from pathlib import Path

from pydantic import ValidationError

from app.models import AirportMetricData, MetricsArtifact


DEFAULT_METRICS_PATH = Path("data/derived/t100_airport_metrics.json")


class MetricsDataError(Exception):
    """Raised when the prepared metrics artifact is missing or invalid."""


class MetricsService:
    def __init__(self, path: Path = DEFAULT_METRICS_PATH) -> None:
        self._path = path
        self._artifact: MetricsArtifact | None = None

    def get_airport_metrics(self, iata_code: str) -> AirportMetricData | None:
        artifact = self._load()
        return artifact.airports.get(iata_code.upper())

    def get_artifact(self) -> MetricsArtifact:
        return self._load()

    def _load(self) -> MetricsArtifact:
        if self._artifact is not None:
            return self._artifact
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
            self._artifact = MetricsArtifact.model_validate(payload)
        except FileNotFoundError as exc:
            raise MetricsDataError(
                "Prepared T-100 metrics are unavailable; run "
                "'python -m scripts.prepare_t100_data'"
            ) from exc
        except (OSError, json.JSONDecodeError, ValidationError) as exc:
            raise MetricsDataError("Prepared T-100 metrics are invalid") from exc
        return self._artifact
