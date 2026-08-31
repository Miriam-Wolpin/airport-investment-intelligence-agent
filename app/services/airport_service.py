import asyncio
import csv
import time
from io import StringIO

import httpx

from app.models import Airport


OURAIRPORTS_URL = (
    "https://davidmegginson.github.io/ourairports-data/airports.csv"
)


class AirportDataError(Exception):
    """Raised when airport data cannot be retrieved or parsed."""


class AirportService:
    """Retrieves airport metadata from the OurAirports public CSV."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        cache_ttl_seconds: int = 3600,
    ) -> None:
        self._client = client
        self._cache_ttl_seconds = cache_ttl_seconds
        self._airports: dict[str, Airport] | None = None
        self._cache_expires_at = 0.0
        self._lock = asyncio.Lock()

    async def get_airport(self, iata_code: str) -> Airport | None:
        airports = await self._get_airports()
        return airports.get(iata_code.upper())

    async def get_airports(self) -> dict[str, Airport]:
        return await self._get_airports()

    async def _get_airports(self) -> dict[str, Airport]:
        if self._cache_is_fresh():
            return self._airports or {}

        async with self._lock:
            if self._cache_is_fresh():
                return self._airports or {}
            self._airports = await self._fetch_airports()
            self._cache_expires_at = time.monotonic() + self._cache_ttl_seconds
            return self._airports

    def _cache_is_fresh(self) -> bool:
        return self._airports is not None and time.monotonic() < self._cache_expires_at

    async def _fetch_airports(self) -> dict[str, Airport]:
        try:
            response = await self._client.get(OURAIRPORTS_URL)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AirportDataError("The airport data provider is unavailable") from exc

        try:
            rows = csv.DictReader(StringIO(response.text))
            airports: dict[str, Airport] = {}
            for row in rows:
                code = (row.get("iata_code") or "").strip().upper()
                if len(code) != 3:
                    continue
                airports[code] = Airport(
                    iata_code=code,
                    name=row["name"],
                    airport_type=row["type"],
                    municipality=row.get("municipality") or None,
                    region_code=row.get("iso_region") or None,
                    country_code=row["iso_country"],
                    latitude=float(row["latitude_deg"]),
                    longitude=float(row["longitude_deg"]),
                )
            return airports
        except (KeyError, TypeError, ValueError, csv.Error) as exc:
            raise AirportDataError("The airport data provider returned invalid data") from exc
