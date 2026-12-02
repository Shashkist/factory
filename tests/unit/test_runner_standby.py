from factory_tools import runner


def test_gap_at_or_over_threshold_is_a_standby() -> None:
    assert runner.standby_minutes(45 * 60 + 1, 1) == 45.0
    assert runner.standby_minutes(300, 0) == 5.0


def test_gap_under_threshold_or_none_is_not() -> None:
    assert runner.standby_minutes(299, 0) == 0.0
    assert runner.standby_minutes(0.5, 0.5) == 0.0
    assert runner.standby_minutes(1, 3) == 0.0
