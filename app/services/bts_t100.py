import csv
import io
import math
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

import httpx

from app.analytics.airport_metrics import LONG_HAUL_DISTANCE_MILES, PeriodTotals


T100_DOWNLOAD_URL = (
    "https://www.transtats.bts.gov/"
    "DL_SelectFields.aspx?gnoyr_VQ=FMG&QO_fu146_anzr="
)
T100_SOURCE_PAGE = "https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FMG"
DOWNLOAD_FIELDS = (
    "YEAR",
    "MONTH",
    "ORIGIN",
    "ORIGIN_COUNTRY",
    "CLASS",
    "DEPARTURES_PERFORMED",
    "SEATS",
    "PASSENGERS",
    "DISTANCE",
)
MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024


class T100DataError(Exception):
    """Raised when BTS data cannot be retrieved or validated."""


class _DownloadFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hidden_fields: dict[str, str] = {}
        self.years: list[int] = []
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
                self.years.append(int(value))

    def handle_endtag(self, tag: str) -> None:
        if tag == "select":
            self._select_name = None


class T100Downloader:
    """Downloads bounded annual exports from the official BTS TranStats form."""

    def __init__(self, client: httpx.Client, raw_directory: Path) -> None:
        self._client = client
        self._raw_directory = raw_directory

    def available_years(self) -> list[int]:
        response = self._request("GET", T100_DOWNLOAD_URL)
        parser = _DownloadFormParser()
        parser.feed(response.text)
        if not parser.years:
            raise T100DataError("BTS did not provide any available T-100 years")
        return sorted(set(parser.years))

    def download_year(self, year: int, *, refresh: bool = False) -> Path:
        destination = self._raw_directory / f"t100_segment_all_carriers_{year}.zip"
        if destination.exists() and not refresh:
            self._validate_zip(destination)
            return destination

        form_response = self._request("GET", T100_DOWNLOAD_URL)
        parser = _DownloadFormParser()
        parser.feed(form_response.text)
        if year not in parser.years:
            raise T100DataError(f"BTS does not offer T-100 data for {year}")

        form_data = dict(parser.hidden_fields)
        form_data.update(
            {
                "cboGeography": "All",
                "cboYear": str(year),
                "cboPeriod": "All",
                "btnDownload": "Download",
            }
        )
        form_data.update({field: "on" for field in DOWNLOAD_FIELDS})

        response = self._request("POST", T100_DOWNLOAD_URL, data=form_data)
        if response.headers.get("content-type", "").split(";", 1)[0] != "application/zip":
            raise T100DataError("BTS did not return the expected ZIP archive")
        if len(response.content) > MAX_DOWNLOAD_BYTES:
            raise T100DataError("BTS archive exceeded the 50 MB safety limit")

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
            raise T100DataError("The BTS T-100 provider is unavailable") from exc

    @staticmethod
    def _validate_zip(path: Path) -> None:
        try:
            with zipfile.ZipFile(path) as archive:
                if archive.testzip() is not None or not archive.namelist():
                    raise T100DataError(f"Invalid BTS archive: {path}")
        except zipfile.BadZipFile as exc:
            raise T100DataError(f"Invalid BTS archive: {path}") from exc


@dataclass(frozen=True)
class T100MonthlyRecord:
    year: int
    month: int
    origin: str
    totals: PeriodTotals


def read_t100_archive(path: Path) -> list[T100MonthlyRecord]:
    """Validate and aggregate scheduled-passenger rows by origin and month."""
    monthly: dict[tuple[int, int, str], list[int]] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            if len(csv_names) != 1:
                raise T100DataError(f"Expected one CSV in {path}, found {len(csv_names)}")
            with archive.open(csv_names[0]) as binary_file:
                text_file = io.TextIOWrapper(binary_file, encoding="utf-8-sig", newline="")
                reader = csv.DictReader(text_file)
                required = set(DOWNLOAD_FIELDS)
                if not reader.fieldnames or not required.issubset(reader.fieldnames):
                    missing = required.difference(reader.fieldnames or [])
                    raise T100DataError(f"BTS CSV is missing fields: {sorted(missing)}")

                for line_number, row in enumerate(reader, start=2):
                    if (row["CLASS"] or "").strip().upper() != "F":
                        continue
                    if (row["ORIGIN_COUNTRY"] or "").strip().upper() != "US":
                        continue
                    try:
                        year = _parse_integer(row["YEAR"], "YEAR")
                        month = _parse_integer(row["MONTH"], "MONTH")
                        origin = (row["ORIGIN"] or "").strip().upper()
                        departures = _parse_integer(
                            row["DEPARTURES_PERFORMED"], "DEPARTURES_PERFORMED"
                        )
                        seats = _parse_integer(row["SEATS"], "SEATS")
                        passengers = _parse_integer(row["PASSENGERS"], "PASSENGERS")
                        distance = _parse_number(row["DISTANCE"], "DISTANCE")
                    except T100DataError as exc:
                        raise T100DataError(f"{path.name} line {line_number}: {exc}") from exc

                    if not 1 <= month <= 12 or len(origin) != 3:
                        raise T100DataError(
                            f"{path.name} line {line_number}: invalid month or origin"
                        )
                    values = monthly.setdefault((year, month, origin), [0, 0, 0, 0])
                    values[0] += passengers
                    values[1] += seats
                    values[2] += departures
                    if distance >= LONG_HAUL_DISTANCE_MILES:
                        values[3] += departures
    except (OSError, zipfile.BadZipFile, csv.Error, UnicodeError) as exc:
        raise T100DataError(f"Could not read BTS archive {path}") from exc

    return [
        T100MonthlyRecord(year, month, origin, PeriodTotals(*values))
        for (year, month, origin), values in monthly.items()
    ]


def _parse_number(value: str | None, field: str) -> float:
    if value is None or not value.strip():
        raise T100DataError(f"missing {field}")
    try:
        number = float(value)
    except ValueError as exc:
        raise T100DataError(f"invalid {field}: {value!r}") from exc
    if not math.isfinite(number) or number < 0:
        raise T100DataError(f"invalid {field}: {value!r}")
    return number


def _parse_integer(value: str | None, field: str) -> int:
    number = _parse_number(value, field)
    if not number.is_integer():
        raise T100DataError(f"non-integral {field}: {value!r}")
    return int(number)
