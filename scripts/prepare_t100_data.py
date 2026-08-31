import argparse
import json
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

from app.analytics.airport_metrics import (
    LONG_HAUL_DISTANCE_MILES,
    PeriodTotals,
    calculate_growth,
    calculate_load_factor,
    calculate_long_haul_share,
    sum_period_totals,
)
from app.services.bts_t100 import (
    T100_SOURCE_PAGE,
    T100DataError,
    T100Downloader,
    T100MonthlyRecord,
    read_t100_archive,
)


RAW_DIRECTORY = Path("data/raw/t100")
OUTPUT_PATH = Path("data/derived/t100_airport_metrics.json")


def previous_month(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


def month_sequence(end_year: int, end_month: int, count: int) -> list[tuple[int, int]]:
    months: list[tuple[int, int]] = []
    current = (end_year, end_month)
    for _ in range(count):
        months.append(current)
        current = previous_month(*current)
    return list(reversed(months))


def build_artifact(
    records: list[T100MonthlyRecord],
    *,
    retrieved_at: datetime,
    raw_years: list[int],
) -> dict[str, object]:
    available_months = sorted({(record.year, record.month) for record in records})
    if not available_months:
        raise T100DataError("No scheduled passenger records were found")
    latest_year, latest_month = available_months[-1]
    required_months = month_sequence(latest_year, latest_month, 24)
    missing_months = set(required_months).difference(available_months)
    if missing_months:
        raise T100DataError(
            f"Cannot form two complete 12-month periods; missing {sorted(missing_months)}"
        )

    current_months = set(required_months[12:])
    previous_months = set(required_months[:12])
    by_airport: dict[str, dict[tuple[int, int], PeriodTotals]] = defaultdict(dict)
    for record in records:
        by_airport[record.origin][(record.year, record.month)] = record.totals

    airports: dict[str, object] = {}
    for origin, monthly in sorted(by_airport.items()):
        current_values = [monthly[month] for month in current_months if month in monthly]
        previous_values = [monthly[month] for month in previous_months if month in monthly]
        if not current_values and not previous_values:
            continue
        current = sum_period_totals(current_values)
        previous = sum_period_totals(previous_values)
        airports[origin] = {
            "metrics": {
                "passengers": current.passengers,
                "previous_passengers": previous.passengers,
                "passenger_growth": _round_ratio(
                    calculate_growth(current.passengers, previous.passengers)
                ),
                "seats": current.seats,
                "load_factor": _round_ratio(
                    calculate_load_factor(current.passengers, current.seats)
                ),
                "departures": current.departures,
                "previous_departures": previous.departures,
                "flight_growth": _round_ratio(
                    calculate_growth(current.departures, previous.departures)
                ),
                "long_haul_share": _round_ratio(
                    calculate_long_haul_share(
                        current.departures, current.long_haul_departures
                    )
                ),
            }
        }

    return {
        "period": {
            "current_start": _month_start(required_months[12]),
            "current_end": _month_end(required_months[-1]),
            "previous_start": _month_start(required_months[0]),
            "previous_end": _month_end(required_months[11]),
        },
        "assumptions": [
            "Airport KPIs use departures from the airport only.",
            "Only BTS service class F (scheduled passenger/cargo service) is included.",
            (
                "Long-haul means a nonstop segment distance of at least "
                f"{int(LONG_HAUL_DISTANCE_MILES):,} statute miles; this is a "
                "product assumption, not a BTS definition."
            ),
            "The latest 24 consecutive months in the combined all-carrier dataset are used.",
        ],
        "source": {
            "provider": "US Bureau of Transportation Statistics",
            "dataset": "T-100 Segment (All Carriers)",
            "url": T100_SOURCE_PAGE,
            "retrieved_at": retrieved_at,
            "raw_years": raw_years,
        },
        "airports": airports,
    }


def _month_start(month: tuple[int, int]) -> date:
    return date(month[0], month[1], 1)


def _round_ratio(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _month_end(month: tuple[int, int]) -> date:
    next_year, next_month = (
        (month[0] + 1, 1) if month[1] == 12 else (month[0], month[1] + 1)
    )
    return date.fromordinal(date(next_year, next_month, 1).toordinal() - 1)


def prepare(*, refresh: bool = False) -> Path:
    retrieved_at = datetime.now(UTC)
    with httpx.Client(timeout=httpx.Timeout(300.0), follow_redirects=True) as client:
        downloader = T100Downloader(client, RAW_DIRECTORY)
        latest_year = max(downloader.available_years())
        years = [latest_year - 2, latest_year - 1, latest_year]
        records: list[T100MonthlyRecord] = []
        for year in years:
            print(f"Preparing BTS T-100 {year}...")
            archive_path = downloader.download_year(year, refresh=refresh)
            records.extend(read_t100_archive(archive_path))

    artifact = build_artifact(records, retrieved_at=retrieved_at, raw_years=years)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(artifact, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {OUTPUT_PATH}")
    return OUTPUT_PATH


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare airport KPIs from BTS T-100")
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="redownload annual archives instead of using the raw cache",
    )
    arguments = parser.parse_args()
    try:
        prepare(refresh=arguments.refresh)
    except T100DataError as exc:
        raise SystemExit(f"T-100 preparation failed: {exc}") from exc


if __name__ == "__main__":
    main()
