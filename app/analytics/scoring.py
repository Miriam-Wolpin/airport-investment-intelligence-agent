import math
from dataclasses import dataclass
from typing import Literal


ScoreStatus = Literal["complete", "insufficient_data"]


@dataclass(frozen=True)
class ScoreInputs:
    passenger_volume: float | None
    passenger_growth: float | None
    load_factor: float | None
    departure_delay_rate: float | None
    mean_taxi_out: float | None


@dataclass(frozen=True)
class ScoreResult:
    demand_strength: float | None
    congestion_pressure: float | None
    infrastructure_pressure: float | None
    score: int | None
    status: ScoreStatus


def empirical_midrank_percentiles(values: dict[str, float]) -> dict[str, float]:
    """Return 0..1 midrank percentiles, with tied values sharing a rank."""
    if not values:
        return {}
    if len(values) == 1:
        only_key = next(iter(values))
        return {only_key: 0.5}

    ordered = sorted(values.items(), key=lambda item: item[1])
    result: dict[str, float] = {}
    index = 0
    while index < len(ordered):
        end = index + 1
        while end < len(ordered) and ordered[end][1] == ordered[index][1]:
            end += 1
        average_zero_based_rank = (index + end - 1) / 2
        percentile = average_zero_based_rank / (len(ordered) - 1)
        for key, _ in ordered[index:end]:
            result[key] = percentile
        index = end
    return result


def calculate_expansion_score(inputs: ScoreInputs) -> ScoreResult:
    if any(value is None for value in inputs.__dict__.values()):
        return ScoreResult(None, None, None, None, "insufficient_data")

    passenger_volume = _required(inputs.passenger_volume)
    passenger_growth = _required(inputs.passenger_growth)
    load_factor = _required(inputs.load_factor)
    departure_delay_rate = _required(inputs.departure_delay_rate)
    mean_taxi_out = _required(inputs.mean_taxi_out)

    demand_strength = 0.4 * passenger_volume + 0.6 * passenger_growth
    congestion_pressure = 0.5 * departure_delay_rate + 0.5 * mean_taxi_out
    infrastructure_pressure = 0.4 * load_factor + 0.6 * congestion_pressure
    score = int(100 * math.sqrt(demand_strength * infrastructure_pressure) + 0.5)
    return ScoreResult(
        round(demand_strength, 4),
        round(congestion_pressure, 4),
        round(infrastructure_pressure, 4),
        score,
        "complete",
    )


def ranking_order(values: dict[str, int | None]) -> list[str]:
    return [
        code
        for code, _ in sorted(
            ((code, score) for code, score in values.items() if score is not None),
            key=lambda item: (-item[1], item[0]),
        )
    ]


def _required(value: float | None) -> float:
    if value is None:
        raise ValueError("required score input is missing")
    return value
