from factory_tools import runner


def test_gap_over_threshold_is_a_standby_in_seconds() -> None:
    assert runner.gap_seconds(45 * 60 + 0.5) == 45 * 60
    assert runner.gap_seconds(300.5) == 300.0


def test_gap_under_threshold_or_none_is_not() -> None:
    assert runner.gap_seconds(299) == 0.0
    assert runner.gap_seconds(0.5) == 0.0
    assert runner.gap_seconds(-1) == 0.0
