import csv
import io
import math
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

import httpx


ONTIME_DOWNLOAD_URL = (
    "https://www.transtats.bts.gov/"
    "DL_SelectFields.aspx?gnoyr_VQ=FGJ&QO_fu146_anzr="
)
ONTIME_SOURCE_PAGE = "https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ"
DOWNLOAD_FIELDS = (
    "YEAR",
    "MONTH",
    "ORIGIN",
    "DEP_DEL15",
    "TAXI_OUT",
    "CANCELLED",
    "FLIGHTS",
)
MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024


class OnTimeDataError(Exception):
    """Raised when BTS On-Time data cannot be retrieved or validated."""


class _FormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hidden_fields: dict[str, str] = {}
        self.years: set[int] = set()
        self._select_name: str | None = None

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attributes = dict(attrs)
        if tag == "input" and attributes.get("type", "").lower() == "hidden":
            name = attributes.get("name")
            if name:
                self.hidden_fields[name] = attributes.get("value") or ""
        elif tag == "select":
            self._select_name = attributes.get("name")
        elif tag == "option" and self._select_name == "cboYear":
            value = attributes.get("value")
            if value and value.isdigit():
                self.years.add(int(value))

    def handle_endtag(self, tag: str) -> None:
        if tag == "select":
            self._select_name = None


class OnTimeDownloader:
    """Downloads selected-column monthly BTS Reporting Carrier On-Time data."""

    def __init__(self, client: httpx.Client, raw_directory: Path) -> None:
        self._client = client
        self._raw_directory = raw_directory

    def download_month(
        self,
        year: int,
        month: int,
        *,
        refresh: bool = False,
    ) -> Path:
        destination = self._raw_directory / f"reporting_carrier_ontime_{year}_{month:02d}.zip"
        if destination.exists() and not refresh:
            self._validate_zip(destination)
            return destination

        form_response = self._request("GET", ONTIME_DOWNLOAD_URL)
        parser = _FormParser()
        parser.feed(form_response.text)
        if year not in parser.years or not 1 <= month <= 12:
            raise OnTimeDataError(f"BTS does not offer On-Time data for {year}-{month:02d}")

        form_data = dict(parser.hidden_fields)
        form_data.update(
            {
                "cboGeography": "All",
                "cboYear": str(year),
                "cboPeriod": str(month),
                "btnDownload": "Download",
            }
        )
        form_data.update({field: "on" for field in DOWNLOAD_FIELDS})
        response = self._request("POST", ONTIME_DOWNLOAD_URL, data=form_data)
        if response.headers.get("content-type", "").split(";", 1)[0] != "application/zip":
            raise OnTimeDataError("BTS did not return the expected On-Time ZIP archive")
        if len(response.content) > MAX_DOWNLOAD_BYTES:
            raise OnTimeDataError("BTS On-Time archive exceeded the 10 MB safety limit")

        self._raw_directory.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(response.content)
        self._validate_zip(destination)
        return destination

    def _request(
        self,
        method: str,
        url: str,
        **kwargs: object,
    ) -> httpx.Response:
        try:
            response = self._client.request(method, url, **kwargs)
            response.raise_for_status()
            return response
        except httpx.HTTPError as exc:
            raise OnTimeDataError("The BTS On-Time provider is unavailable") from exc

    @staticmethod
    def _validate_zip(path: Path) -> None:
        try:
            with zipfile.ZipFile(path) as archive:
                if archive.testzip() is not None or not archive.namelist():
                    raise OnTimeDataError(f"Invalid BTS On-Time archive: {path}")
        except zipfile.BadZipFile as exc:
            raise OnTimeDataError(f"Invalid BTS On-Time archive: {path}") from exc


@dataclass
class CongestionAccumulator:
    delayed_departures: int = 0
    delay_covered_departures: int = 0
    taxi_out_minutes: float = 0.0
    taxi_out_covered_departures: int = 0
    cancellations: int = 0
    scheduled_flights: int = 0

    def add(self, other: "CongestionAccumulator") -> None:
        self.delayed_departures += other.delayed_departures
        self.delay_covered_departures += other.delay_covered_departures
        self.taxi_out_minutes += other.taxi_out_minutes
        self.taxi_out_covered_departures += other.taxi_out_covered_departures
        self.cancellations += other.cancellations
        self.scheduled_flights += other.scheduled_flights


def read_ontime_archive(path: Path) -> dict[str, CongestionAccumulator]:
    airports: dict[str, CongestionAccumulator] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            if len(csv_names) != 1:
                raise OnTimeDataError(
                    f"Expected one CSV in {path}, found {len(csv_names)}"
                )
            with archive.open(csv_names[0]) as binary_file:
                text_file = io.TextIOWrapper(binary_file, encoding="utf-8-sig", newline="")
                reader = csv.DictReader(text_file)
                required = set(DOWNLOAD_FIELDS)
                if not reader.fieldnames or not required.issubset(reader.fieldnames):
                    missing = required.difference(reader.fieldnames or [])
                    raise OnTimeDataError(f"BTS CSV is missing fields: {sorted(missing)}")
                for line_number, row in enumerate(reader, start=2):
                    try:
                        origin = (row["ORIGIN"] or "").strip().upper()
                        flights = _required_integer(row["FLIGHTS"], "FLIGHTS")
                        cancelled = _required_flag(row["CANCELLED"], "CANCELLED")
                        dep_del15 = _optional_flag(row["DEP_DEL15"], "DEP_DEL15")
                        taxi_out = _optional_number(row["TAXI_OUT"], "TAXI_OUT")
                    except OnTimeDataError as exc:
                        raise OnTimeDataError(
                            f"{path.name} line {line_number}: {exc}"
                        ) from exc
                    if len(origin) != 3:
                        raise OnTimeDataError(
                            f"{path.name} line {line_number}: invalid origin"
                        )
                    accumulator = airports.setdefault(origin, CongestionAccumulator())
                    accumulator.scheduled_flights += flights
                    accumulator.cancellations += cancelled * flights
                    if dep_del15 is not None:
                        accumulator.delay_covered_departures += flights
                        accumulator.delayed_departures += dep_del15 * flights
                    if taxi_out is not None:
                        accumulator.taxi_out_covered_departures += flights
                        accumulator.taxi_out_minutes += taxi_out * flights
    except (OSError, zipfile.BadZipFile, csv.Error, UnicodeError) as exc:
        raise OnTimeDataError(f"Could not read BTS On-Time archive {path}") from exc
    return airports


def _optional_number(value: str | None, field: str) -> float | None:
    if value is None or not value.strip():
        return None
    try:
        number = float(value)
    except ValueError as exc:
        raise OnTimeDataError(f"invalid {field}: {value!r}") from exc
    if not math.isfinite(number) or number < 0:
        raise OnTimeDataError(f"invalid {field}: {value!r}")
    return number


def _required_integer(value: str | None, field: str) -> int:
    number = _optional_number(value, field)
    if number is None or not number.is_integer():
        raise OnTimeDataError(f"invalid {field}: {value!r}")
    return int(number)


def _optional_flag(value: str | None, field: str) -> int | None:
    if value is None or not value.strip():
        return None
    return _required_flag(value, field)


def _required_flag(value: str | None, field: str) -> int:
    number = _required_integer(value, field)
    if number not in (0, 1):
        raise OnTimeDataError(f"invalid {field}: {value!r}")
    return number
