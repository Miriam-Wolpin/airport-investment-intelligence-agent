from collections.abc import Iterable
from dataclasses import dataclass


LONG_HAUL_DISTANCE_MILES = 1_500.0


def calculate_growth(current: int, previous: int) -> float | None:
    if previous <= 0:
        return None
    return (current - previous) / previous


def calculate_load_factor(passengers: int, seats: int) -> float | None:
    if seats <= 0:
        return None
    return passengers / seats


def calculate_long_haul_share(
    total_departures: int,
    long_haul_departures: int,
) -> float | None:
    if total_departures <= 0:
        return None
    return long_haul_departures / total_departures


@dataclass(frozen=True)
class PeriodTotals:
    passengers: int
    seats: int
    departures: int
    long_haul_departures: int


def sum_period_totals(values: Iterable[PeriodTotals]) -> PeriodTotals:
    passengers = seats = departures = long_haul_departures = 0
    for value in values:
        passengers += value.passengers
        seats += value.seats
        departures += value.departures
        long_haul_departures += value.long_haul_departures
    return PeriodTotals(passengers, seats, departures, long_haul_departures)
