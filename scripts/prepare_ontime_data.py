import argparse
import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

from app.analytics.scoring import (
    ScoreInputs,
    calculate_expansion_score,
    empirical_midrank_percentiles,
)
from app.models import MetricsArtifact
from app.services.bts_ontime import (
    ONTIME_SOURCE_PAGE,
    CongestionAccumulator,
    OnTimeDataError,
    OnTimeDownloader,
    read_ontime_archive,
)
from app.services.metrics_service import DEFAULT_METRICS_PATH, MetricsDataError, MetricsService


RAW_DIRECTORY = Path("data/raw/ontime")
ONTIME_OUTPUT_PATH = Path("data/derived/ontime_airport_metrics.json")
ANALYSIS_OUTPUT_PATH = Path("data/derived/airport_analysis.json")
MINIMUM_COVERED_FLIGHTS = 1_000


def included_months(start: date, end: date) -> list[tuple[int, int]]:
    months: list[tuple[int, int]] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def safe_ratio(numerator: float, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return numerator / denominator


def build_analysis_artifact(
    t100: MetricsArtifact,
    congestion: dict[str, CongestionAccumulator],
    *,
    retrieved_at: datetime,
) -> tuple[dict[str, object], dict[str, object]]:
    congestion_metrics: dict[str, dict[str, float | int | None]] = {}
    for code, values in congestion.items():
        congestion_metrics[code] = {
            "departure_delay_rate": _rounded(
                safe_ratio(values.delayed_departures, values.delay_covered_departures)
            ),
            "mean_taxi_out_minutes": _rounded(
                safe_ratio(values.taxi_out_minutes, values.taxi_out_covered_departures)
            ),
            "cancellation_rate": _rounded(
                safe_ratio(values.cancellations, values.scheduled_flights)
            ),
            "departure_delay_covered_flights": values.delay_covered_departures,
            "taxi_out_covered_flights": values.taxi_out_covered_departures,
            "scheduled_flights": values.scheduled_flights,
        }

    eligible: set[str] = set()
    for code, t100_data in t100.airports.items():
        metrics = t100_data.metrics
        congestion_data = congestion_metrics.get(code)
        if (
            metrics.passengers is not None
            and metrics.passenger_growth is not None
            and metrics.load_factor is not None
            and congestion_data is not None
            and congestion_data["departure_delay_rate"] is not None
            and congestion_data["mean_taxi_out_minutes"] is not None
            and congestion_data["departure_delay_covered_flights"]
            >= MINIMUM_COVERED_FLIGHTS
            and congestion_data["taxi_out_covered_flights"] >= MINIMUM_COVERED_FLIGHTS
        ):
            eligible.add(code)

    raw_values = {
        "passenger_volume": {
            code: float(t100.airports[code].metrics.passengers or 0) for code in eligible
        },
        "passenger_growth": {
            code: float(t100.airports[code].metrics.passenger_growth or 0)
            for code in eligible
        },
        "load_factor": {
            code: float(t100.airports[code].metrics.load_factor or 0) for code in eligible
        },
        "departure_delay_rate": {
            code: float(congestion_metrics[code]["departure_delay_rate"] or 0)
            for code in eligible
        },
        "mean_taxi_out": {
            code: float(congestion_metrics[code]["mean_taxi_out_minutes"] or 0)
            for code in eligible
        },
    }
    percentiles = {
        name: empirical_midrank_percentiles(values) for name, values in raw_values.items()
    }

    airports: dict[str, object] = {}
    for code, t100_data in t100.airports.items():
        congestion_data = congestion_metrics.get(code) or {
            "departure_delay_rate": None,
            "mean_taxi_out_minutes": None,
            "cancellation_rate": None,
            "departure_delay_covered_flights": 0,
            "taxi_out_covered_flights": 0,
            "scheduled_flights": 0,
        }
        percentile_data = {
            name: _rounded(values.get(code)) for name, values in percentiles.items()
        }
        score_result = calculate_expansion_score(
            ScoreInputs(
                passenger_volume=percentile_data["passenger_volume"],
                passenger_growth=percentile_data["passenger_growth"],
                load_factor=percentile_data["load_factor"],
                departure_delay_rate=percentile_data["departure_delay_rate"],
                mean_taxi_out=percentile_data["mean_taxi_out"],
            )
        )
        airports[code] = {
            "metrics": {**t100_data.metrics.model_dump(), **congestion_data},
            "percentiles": percentile_data,
            "components": {
                "demand_strength": score_result.demand_strength,
                "congestion_pressure": score_result.congestion_pressure,
                "infrastructure_pressure": score_result.infrastructure_pressure,
            },
            "expansion_opportunity_score": score_result.score,
            "score_status": score_result.status,
        }

    raw_period = f"{t100.period.current_start}/{t100.period.current_end}"
    ontime_source = {
        "provider": "US Bureau of Transportation Statistics",
        "dataset": "Reporting Carrier On-Time Performance (1987-present)",
        "url": ONTIME_SOURCE_PAGE,
        "retrieved_at": retrieved_at,
        "raw_period": raw_period,
    }
    t100_source = {
        "provider": t100.source.provider,
        "dataset": t100.source.dataset,
        "url": t100.source.url,
        "retrieved_at": t100.source.retrieved_at,
        "raw_period": raw_period,
    }
    assumptions = [
        *t100.assumptions,
        "Departure delay rate uses flights with a non-null BTS DepDel15 value.",
        "Mean taxi-out uses flights with a non-null BTS TaxiOut value.",
        (
            f"Score eligibility requires at least {MINIMUM_COVERED_FLIGHTS:,} "
            "covered flights for each congestion proxy."
        ),
        "All percentile normalization uses one fixed national eligible universe.",
        "The Expansion Opportunity Score is a screening score, not expected ROI.",
    ]
    limitations = [
        "On-Time data covers reporting carriers and reportable domestic flights, not every airport operation.",
        "Delay and taxi-out are congestion pressure proxies, not direct terminal or runway capacity measurements.",
        "Weather, airline operations, airspace constraints, and downstream disruption can affect both proxies.",
        "A high score does not prove that terminal expansion is required or financially feasible.",
    ]
    artifact = {
        "period": t100.period.model_dump(),
        "comparison_universe_size": len(eligible),
        "minimum_covered_flights": MINIMUM_COVERED_FLIGHTS,
        "assumptions": assumptions,
        "limitations": limitations,
        "sources": [t100_source, ontime_source],
        "airports": airports,
    }
    ontime_artifact = {
        "period": {
            "current_start": t100.period.current_start,
            "current_end": t100.period.current_end,
        },
        "source": ontime_source,
        "airports": congestion_metrics,
    }
    return ontime_artifact, artifact


def prepare(*, refresh: bool = False) -> Path:
    try:
        t100 = MetricsService(DEFAULT_METRICS_PATH).get_artifact()
    except MetricsDataError as exc:
        raise OnTimeDataError(str(exc)) from exc

    months = included_months(t100.period.current_start, t100.period.current_end)
    if len(months) != 12:
        raise OnTimeDataError("The prepared T-100 current period is not exactly 12 months")

    combined: dict[str, CongestionAccumulator] = {}
    retrieved_at = datetime.now(UTC)
    with httpx.Client(timeout=httpx.Timeout(300.0), follow_redirects=True) as client:
        downloader = OnTimeDownloader(client, RAW_DIRECTORY)
        for year, month in months:
            print(f"Preparing BTS On-Time {year}-{month:02d}...", flush=True)
            path = downloader.download_month(year, month, refresh=refresh)
            for code, values in read_ontime_archive(path).items():
                combined.setdefault(code, CongestionAccumulator()).add(values)

    ontime_artifact, analysis_artifact = build_analysis_artifact(
        t100, combined, retrieved_at=retrieved_at
    )
    ONTIME_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    ONTIME_OUTPUT_PATH.write_text(
        json.dumps(ontime_artifact, indent=2, default=str) + "\n", encoding="utf-8"
    )
    ANALYSIS_OUTPUT_PATH.write_text(
        json.dumps(analysis_artifact, indent=2, default=str) + "\n", encoding="utf-8"
    )
    print(f"Wrote {ONTIME_OUTPUT_PATH}")
    print(f"Wrote {ANALYSIS_OUTPUT_PATH}")
    return ANALYSIS_OUTPUT_PATH


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare congestion proxies and expansion opportunity scores"
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="redownload monthly archives instead of using the raw cache",
    )
    arguments = parser.parse_args()
    try:
        prepare(refresh=arguments.refresh)
    except OnTimeDataError as exc:
        raise SystemExit(f"On-Time preparation failed: {exc}") from exc


if __name__ == "__main__":
    main()
