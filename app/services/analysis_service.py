import json
from pathlib import Path

from pydantic import ValidationError

from app.models import AnalysisArtifact, AirportAnalysisData


DEFAULT_ANALYSIS_PATH = Path("data/derived/airport_analysis.json")


class AnalysisDataError(Exception):
    """Raised when the prepared analysis artifact is missing or invalid."""


class AnalysisService:
    def __init__(self, path: Path = DEFAULT_ANALYSIS_PATH) -> None:
        self._path = path
        self._artifact: AnalysisArtifact | None = None

    def get_airport_analysis(self, iata_code: str) -> AirportAnalysisData | None:
        return self.get_artifact().airports.get(iata_code.upper())

    def get_artifact(self) -> AnalysisArtifact:
        if self._artifact is not None:
            return self._artifact
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
            self._artifact = AnalysisArtifact.model_validate(payload)
        except FileNotFoundError as exc:
            raise AnalysisDataError(
                "Prepared airport analysis is unavailable; run "
                "'python -m scripts.prepare_ontime_data'"
            ) from exc
        except (OSError, json.JSONDecodeError, ValidationError) as exc:
            raise AnalysisDataError("Prepared airport analysis is invalid") from exc
        return self._artifact
