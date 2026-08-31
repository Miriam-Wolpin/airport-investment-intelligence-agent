from app.analytics.airport_metrics import (
    calculate_growth,
    calculate_load_factor,
    calculate_long_haul_share,
)


def test_growth_calculation() -> None:
    assert calculate_growth(120, 100) == 0.2
    assert calculate_growth(80, 100) == -0.2


def test_load_factor_calculation() -> None:
    assert calculate_load_factor(80, 100) == 0.8


def test_long_haul_share_calculation() -> None:
    assert calculate_long_haul_share(200, 50) == 0.25


def test_zero_denominators_return_none() -> None:
    assert calculate_growth(100, 0) is None
    assert calculate_load_factor(100, 0) is None
    assert calculate_long_haul_share(0, 0) is None
