from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class Airport(BaseModel):
    """Basic airport metadata returned by the API."""

    iata_code: str = Field(min_length=3, max_length=3)
    name: str
    airport_type: str
    municipality: str | None = None
    region_code: str | None = None
    country_code: str
    latitude: float
    longitude: float


class HealthResponse(BaseModel):
    status: str


class ErrorResponse(BaseModel):
    detail: str


class AnalysisPeriod(BaseModel):
    current_start: date
    current_end: date
    previous_start: date
    previous_end: date


class AirportMetrics(BaseModel):
    passengers: int | None
    previous_passengers: int | None
    passenger_growth: float | None
    seats: int | None
    load_factor: float | None
    departures: int | None
    previous_departures: int | None
    flight_growth: float | None
    long_haul_share: float | None


class AirportMetricData(BaseModel):
    metrics: AirportMetrics


class MetricsSource(BaseModel):
    provider: str
    dataset: str
    url: str
    retrieved_at: datetime
    raw_years: list[int]


class MetricsArtifact(BaseModel):
    period: AnalysisPeriod
    assumptions: list[str]
    source: MetricsSource
    airports: dict[str, AirportMetricData]


class AirportMetricsResponse(BaseModel):
    airport: Airport
    period: AnalysisPeriod
    metrics: AirportMetrics
    assumptions: list[str]
    source: MetricsSource


class CongestionMetrics(BaseModel):
    departure_delay_rate: float | None
    mean_taxi_out_minutes: float | None
    cancellation_rate: float | None
    departure_delay_covered_flights: int
    taxi_out_covered_flights: int
    scheduled_flights: int


class AnalysisMetrics(AirportMetrics, CongestionMetrics):
    pass


class AnalysisPercentiles(BaseModel):
    passenger_volume: float | None
    passenger_growth: float | None
    load_factor: float | None
    departure_delay_rate: float | None
    mean_taxi_out: float | None


class AnalysisComponents(BaseModel):
    demand_strength: float | None
    congestion_pressure: float | None
    infrastructure_pressure: float | None


class AnalysisSource(BaseModel):
    provider: str
    dataset: str
    url: str
    retrieved_at: datetime
    raw_period: str


class AirportAnalysisData(BaseModel):
    metrics: AnalysisMetrics
    percentiles: AnalysisPercentiles
    components: AnalysisComponents
    expansion_opportunity_score: int | None
    score_status: Literal["complete", "insufficient_data"]


class AnalysisArtifact(BaseModel):
    period: AnalysisPeriod
    comparison_universe_size: int
    minimum_covered_flights: int
    assumptions: list[str]
    limitations: list[str]
    sources: list[AnalysisSource]
    airports: dict[str, AirportAnalysisData]


class AirportAnalysisResponse(AirportAnalysisData):
    airport: Airport
    period: AnalysisPeriod
    comparison_universe_size: int
    assumptions: list[str]
    limitations: list[str]
    sources: list[AnalysisSource]


class RankingEntry(BaseModel):
    rank: int
    airport: Airport
    expansion_opportunity_score: int
    components: AnalysisComponents


class RankingsResponse(BaseModel):
    region: str
    comparison_universe_size: int
    results: list[RankingEntry]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8_000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8_000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=30)


class ChatResponse(BaseModel):
    answer: str
    tools_used: list[str]
    assumptions: list[str]
