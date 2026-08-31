from app.analytics.scoring import ranking_order
from app.models import RankingEntry, RankingsResponse
from app.services.airport_service import AirportService
from app.services.analysis_service import AnalysisService


NEW_ENGLAND_REGION_CODES = {"US-CT", "US-ME", "US-MA", "US-NH", "US-RI", "US-VT"}
SUPPORTED_REGIONS = {"US-NE": NEW_ENGLAND_REGION_CODES}


class UnsupportedRegionError(ValueError):
    """Raised when a deterministic region mapping is not available."""


class RankingService:
    def __init__(
        self,
        airport_service: AirportService,
        analysis_service: AnalysisService,
    ) -> None:
        self._airport_service = airport_service
        self._analysis_service = analysis_service

    async def rank_airports(self, region: str, limit: int) -> RankingsResponse:
        region_codes = SUPPORTED_REGIONS.get(region.upper())
        if region_codes is None:
            raise UnsupportedRegionError(f"Unsupported region: {region}")

        airports = await self._airport_service.get_airports()
        artifact = self._analysis_service.get_artifact()
        eligible_scores = {
            code: analysis.expansion_opportunity_score
            for code, analysis in artifact.airports.items()
            if code in airports
            and airports[code].region_code in region_codes
            and analysis.score_status == "complete"
        }
        ordered_codes = ranking_order(eligible_scores)[:limit]
        results = [
            RankingEntry(
                rank=index,
                airport=airports[code],
                expansion_opportunity_score=(
                    artifact.airports[code].expansion_opportunity_score or 0
                ),
                components=artifact.airports[code].components,
            )
            for index, code in enumerate(ordered_codes, start=1)
        ]
        return RankingsResponse(
            region=region.upper(),
            comparison_universe_size=artifact.comparison_universe_size,
            results=results,
        )
