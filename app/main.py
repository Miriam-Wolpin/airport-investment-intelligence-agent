from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, status
from dotenv import load_dotenv

from app.agent.service import (
    AgentConfigurationError,
    AgentServiceError,
    ChatAgentService,
)
from app.agent.tools import AirportToolLayer
from app.models import (
    Airport,
    AirportAnalysisResponse,
    AirportMetricsResponse,
    ChatRequest,
    ChatResponse,
    ErrorResponse,
    HealthResponse,
    RankingsResponse,
)
from app.services.analysis_service import AnalysisDataError, AnalysisService
from app.services.airport_service import AirportDataError, AirportService
from app.services.metrics_service import MetricsDataError, MetricsService
from app.services.ranking_service import RankingService


load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        app.state.airport_service = AirportService(client)
        app.state.metrics_service = MetricsService()
        app.state.analysis_service = AnalysisService()
        yield


app = FastAPI(
    title="Airport Investment Intelligence API",
    version="0.4.0",
    lifespan=lifespan,
)


def get_airport_service(request: Request) -> AirportService:
    return request.app.state.airport_service


def get_metrics_service(request: Request) -> MetricsService:
    return request.app.state.metrics_service


def get_analysis_service(request: Request) -> AnalysisService:
    return request.app.state.analysis_service


def get_chat_agent_service(request: Request) -> ChatAgentService:
    airport_service = get_airport_service(request)
    metrics_service = get_metrics_service(request)
    analysis_service = get_analysis_service(request)
    ranking_service = RankingService(airport_service, analysis_service)
    tools = AirportToolLayer(
        airport_service, metrics_service, analysis_service, ranking_service
    )
    try:
        return ChatAgentService.from_environment(tools)
    except AgentConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok")


@app.get(
    "/airports/{iata_code}",
    response_model=Airport,
    responses={
        404: {"model": ErrorResponse, "description": "Airport not found"},
        502: {"model": ErrorResponse, "description": "Upstream provider error"},
    },
)
async def get_airport(
    iata_code: str = Path(pattern=r"^[A-Za-z]{3}$"),
    service: AirportService = Depends(get_airport_service),
) -> Airport:
    try:
        airport = await service.get_airport(iata_code)
    except AirportDataError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    if airport is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Airport with IATA code {iata_code.upper()} was not found",
        )
    return airport


@app.get(
    "/airports/{iata_code}/metrics",
    response_model=AirportMetricsResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Airport or metrics not found"},
        502: {"model": ErrorResponse, "description": "Airport metadata provider error"},
        503: {"model": ErrorResponse, "description": "Prepared metrics unavailable"},
    },
)
async def get_airport_metrics(
    iata_code: str = Path(pattern=r"^[A-Za-z]{3}$"),
    airport_service: AirportService = Depends(get_airport_service),
    metrics_service: MetricsService = Depends(get_metrics_service),
) -> AirportMetricsResponse:
    code = iata_code.upper()
    try:
        airport = await airport_service.get_airport(code)
    except AirportDataError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    if airport is None or airport.country_code != "US":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"US airport with IATA code {code} was not found",
        )

    try:
        artifact = metrics_service.get_artifact()
        airport_data = artifact.airports.get(code)
    except MetricsDataError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if airport_data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No prepared T-100 metrics were found for {code}",
        )

    return AirportMetricsResponse(
        airport=airport,
        period=artifact.period,
        metrics=airport_data.metrics,
        assumptions=artifact.assumptions,
        source=artifact.source,
    )


@app.get(
    "/airports/{iata_code}/analysis",
    response_model=AirportAnalysisResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Airport or analysis not found"},
        502: {"model": ErrorResponse, "description": "Airport metadata provider error"},
        503: {"model": ErrorResponse, "description": "Prepared analysis unavailable"},
    },
)
async def get_airport_analysis(
    iata_code: str = Path(pattern=r"^[A-Za-z]{3}$"),
    airport_service: AirportService = Depends(get_airport_service),
    analysis_service: AnalysisService = Depends(get_analysis_service),
) -> AirportAnalysisResponse:
    code = iata_code.upper()
    try:
        airport = await airport_service.get_airport(code)
    except AirportDataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if airport is None or airport.country_code != "US":
        raise HTTPException(status_code=404, detail=f"US airport {code} was not found")
    try:
        artifact = analysis_service.get_artifact()
        analysis = artifact.airports.get(code)
    except AnalysisDataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if analysis is None:
        raise HTTPException(status_code=404, detail=f"No prepared analysis was found for {code}")
    return AirportAnalysisResponse(
        **analysis.model_dump(),
        airport=airport,
        period=artifact.period,
        comparison_universe_size=artifact.comparison_universe_size,
        assumptions=artifact.assumptions,
        limitations=artifact.limitations,
        sources=artifact.sources,
    )


@app.get("/rankings", response_model=RankingsResponse)
async def get_rankings(
    region: str = Query(pattern=r"^US-NE$"),
    limit: int = Query(default=10, ge=1, le=100),
    airport_service: AirportService = Depends(get_airport_service),
    analysis_service: AnalysisService = Depends(get_analysis_service),
) -> RankingsResponse:
    service = RankingService(airport_service, analysis_service)
    try:
        return await service.rank_airports(region, limit)
    except AirportDataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except AnalysisDataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post(
    "/chat",
    response_model=ChatResponse,
    responses={
        503: {"model": ErrorResponse, "description": "Chat service unavailable"},
    },
)
async def chat(
    payload: ChatRequest,
    service: ChatAgentService = Depends(get_chat_agent_service),
) -> ChatResponse:
    try:
        return await service.chat(payload.message, payload.history)
    except (AgentConfigurationError, AgentServiceError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
