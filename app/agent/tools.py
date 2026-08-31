import json
import logging
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.models import AirportAnalysisResponse, AirportMetricsResponse
from app.services.airport_service import AirportDataError, AirportService
from app.services.analysis_service import AnalysisDataError, AnalysisService
from app.services.metrics_service import MetricsDataError, MetricsService
from app.services.ranking_service import RankingService, UnsupportedRegionError


logger = logging.getLogger(__name__)


def _normalize_iata(value: str) -> str:
    code = value.strip().upper()
    if len(code) != 3 or not code.isalpha():
        raise ValueError("IATA code must contain exactly three letters")
    return code


class AirportArgs(BaseModel):
    iata_code: str

    @field_validator("iata_code")
    @classmethod
    def validate_iata(cls, value: str) -> str:
        return _normalize_iata(value)


class CompareArgs(BaseModel):
    iata_codes: list[str] = Field(min_length=2, max_length=10)

    @field_validator("iata_codes")
    @classmethod
    def validate_iatas(cls, values: list[str]) -> list[str]:
        codes = [_normalize_iata(value) for value in values]
        if len(set(codes)) != len(codes):
            raise ValueError("IATA codes must be unique")
        return codes


class RankArgs(BaseModel):
    region: Literal["US-NE"]
    limit: int = Field(default=10, ge=1, le=100)


@dataclass(frozen=True)
class ToolExecution:
    result: dict[str, Any]
    assumptions: list[str]


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "analyze_airport",
        "description": "Get the full deterministic analysis and score for one US airport.",
        "parameters": {
            "type": "object",
            "properties": {"iata_code": {"type": "string", "description": "Three-letter IATA code"}},
            "required": ["iata_code"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "compare_airports",
        "description": "Compare deterministic analyses for two or more US airports.",
        "parameters": {
            "type": "object",
            "properties": {
                "iata_codes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 2,
                    "maxItems": 10,
                }
            },
            "required": ["iata_codes"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "rank_airports",
        "description": "Return the deterministic airport ranking for a supported region.",
        "parameters": {
            "type": "object",
            "properties": {
                "region": {"type": "string", "enum": ["US-NE"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["region", "limit"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "get_airport_metrics",
        "description": "Get descriptive T-100 demand, capacity, flight, and long-haul metrics.",
        "parameters": {
            "type": "object",
            "properties": {"iata_code": {"type": "string", "description": "Three-letter IATA code"}},
            "required": ["iata_code"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]


class AirportToolLayer:
    def __init__(
        self,
        airport_service: AirportService,
        metrics_service: MetricsService,
        analysis_service: AnalysisService,
        ranking_service: RankingService,
    ) -> None:
        self._airport_service = airport_service
        self._metrics_service = metrics_service
        self._analysis_service = analysis_service
        self._ranking_service = ranking_service

    async def execute(self, name: str, arguments_json: str) -> ToolExecution:
        logger.info("Executing agent tool %s", name)
        try:
            arguments = json.loads(arguments_json)
            if not isinstance(arguments, dict):
                raise ValueError("Tool arguments must be a JSON object")
            if name == "analyze_airport":
                args = AirportArgs.model_validate(arguments)
                return await self._analyze(args.iata_code)
            if name == "get_airport_metrics":
                args = AirportArgs.model_validate(arguments)
                return await self._metrics(args.iata_code)
            if name == "compare_airports":
                args = CompareArgs.model_validate(arguments)
                return await self._compare(args.iata_codes)
            if name == "rank_airports":
                args = RankArgs.model_validate(arguments)
                ranking = await self._ranking_service.rank_airports(args.region, args.limit)
                assumptions = self._analysis_service.get_artifact().assumptions
                return ToolExecution(ranking.model_dump(mode="json"), assumptions)
            return self._error(f"Unknown tool: {name}")
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            return self._error(f"Invalid tool arguments: {exc}")
        except (AirportDataError, MetricsDataError, AnalysisDataError, UnsupportedRegionError) as exc:
            return self._error(str(exc))
        except Exception:
            logger.exception("Unexpected failure in agent tool %s", name)
            return self._error("The requested airport data could not be retrieved")

    async def _airport(self, code: str):
        airport = await self._airport_service.get_airport(code)
        if airport is None or airport.country_code != "US":
            return None
        return airport

    async def _analyze(self, code: str) -> ToolExecution:
        airport = await self._airport(code)
        artifact = self._analysis_service.get_artifact()
        analysis = artifact.airports.get(code)
        if airport is None or analysis is None:
            return self._error(f"No prepared US airport analysis was found for {code}")
        response = AirportAnalysisResponse(
            **analysis.model_dump(), airport=airport, period=artifact.period,
            comparison_universe_size=artifact.comparison_universe_size,
            assumptions=artifact.assumptions, limitations=artifact.limitations,
            sources=artifact.sources,
        )
        return ToolExecution(response.model_dump(mode="json"), artifact.assumptions)

    async def _metrics(self, code: str) -> ToolExecution:
        airport = await self._airport(code)
        artifact = self._metrics_service.get_artifact()
        data = artifact.airports.get(code)
        if airport is None or data is None:
            return self._error(f"No prepared US airport metrics were found for {code}")
        response = AirportMetricsResponse(
            airport=airport, period=artifact.period, metrics=data.metrics,
            assumptions=artifact.assumptions, source=artifact.source,
        )
        return ToolExecution(response.model_dump(mode="json"), artifact.assumptions)

    async def _compare(self, codes: list[str]) -> ToolExecution:
        analyses: list[dict[str, Any]] = []
        assumptions: list[str] = []
        for code in codes:
            execution = await self._analyze(code)
            if "error" in execution.result:
                return execution
            analyses.append(execution.result)
            assumptions.extend(execution.assumptions)

        baseline = analyses[0]
        differences = []
        for candidate in analyses[1:]:
            differences.append({
                "from": baseline["airport"]["iata_code"],
                "to": candidate["airport"]["iata_code"],
                "departure_delay_rate_difference": self._difference(
                    candidate["metrics"]["departure_delay_rate"],
                    baseline["metrics"]["departure_delay_rate"],
                ),
                "mean_taxi_out_minutes_difference": self._difference(
                    candidate["metrics"]["mean_taxi_out_minutes"],
                    baseline["metrics"]["mean_taxi_out_minutes"],
                ),
                "congestion_pressure_difference": self._difference(
                    candidate["components"]["congestion_pressure"],
                    baseline["components"]["congestion_pressure"],
                ),
            })
        return ToolExecution(
            {"airports": analyses, "differences": differences},
            list(dict.fromkeys(assumptions)),
        )

    @staticmethod
    def _difference(left: float | None, right: float | None) -> float | None:
        if left is None or right is None:
            return None
        return round(left - right, 4)

    @staticmethod
    def _error(message: str) -> ToolExecution:
        return ToolExecution({"error": message}, [])
