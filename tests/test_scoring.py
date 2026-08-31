from app.analytics.scoring import (
    ScoreInputs,
    calculate_expansion_score,
    empirical_midrank_percentiles,
    ranking_order,
)


def test_empirical_percentiles_span_zero_to_one() -> None:
    result = empirical_midrank_percentiles({"A": 10.0, "B": 20.0, "C": 30.0})
    assert result == {"A": 0.0, "B": 0.5, "C": 1.0}


def test_empirical_percentiles_use_midrank_for_ties() -> None:
    result = empirical_midrank_percentiles({"A": 10.0, "B": 10.0, "C": 30.0})
    assert result == {"A": 0.25, "B": 0.25, "C": 1.0}


def test_expansion_score_formula() -> None:
    result = calculate_expansion_score(
        ScoreInputs(
            passenger_volume=0.8,
            passenger_growth=0.6,
            load_factor=0.7,
            departure_delay_rate=0.9,
            mean_taxi_out=0.5,
        )
    )
    assert result.demand_strength == 0.68
    assert result.congestion_pressure == 0.7
    assert result.infrastructure_pressure == 0.7
    assert result.score == 69
    assert result.status == "complete"


def test_missing_score_input_returns_insufficient_data() -> None:
    result = calculate_expansion_score(
        ScoreInputs(0.8, None, 0.7, 0.9, 0.5)
    )
    assert result.score is None
    assert result.status == "insufficient_data"
    assert result.demand_strength is None


def test_ranking_order_is_score_descending_then_code() -> None:
    values = {"BOS": 70, "BDL": 70, "PWM": 50, "ACK": None}
    assert ranking_order(values) == ["BDL", "BOS", "PWM"]
