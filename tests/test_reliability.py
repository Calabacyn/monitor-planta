import pytest

from monitor.domain.reliability import AlarmFacts, failures, summarize

HOUR = 3600


def alarm(opened, critical=None, closed=None, outcome=None):
    return AlarmFacts(opened, critical, closed, outcome)


def test_overlapping_critical_alarms_are_one_failure():
    found = failures([alarm(0, 100, 300), alarm(50, 200, 400), alarm(500, 600, 700)])
    assert [(f.start, f.end, f.warned) for f in found] == [(100, 400, 0), (600, 700, 500)]


def test_false_alarms_and_warnings_are_not_failures():
    assert failures([alarm(0, 100, 200, outcome="false"), alarm(300, None, 400)]) == []


def test_failure_still_open_stays_open_when_merged():
    [f] = failures([alarm(0, 100, 300), alarm(50, 200, None)])
    assert f.end is None


def test_summary_of_a_day_with_two_failures():
    alarms = [alarm(0, 600, 1200, "real"), alarm(10 * HOUR, 10 * HOUR, 10 * HOUR + 1800, "false"),
              alarm(20 * HOUR, 20 * HOUR + 300, 20 * HOUR + 900), alarm(5 * HOUR, None, 5 * HOUR + 60)]
    s = summarize(alarms, observed=24 * HOUR, since=0, until=24 * HOUR)
    assert s["failures"] == 2
    assert s["downtime"] == 600 + 600
    assert s["availability"] == pytest.approx(1 - 1200 / (24 * HOUR))
    assert s["mtbf"] == pytest.approx((24 * HOUR - 1200) / 2)
    assert s["mttr"] == 600
    assert (s["early"], s["medianLead"]) == (2, 450)
    assert (s["real"], s["false"], s["pending"]) == (1, 1, 2)
    assert s["precision"] == 0.5


def test_failure_is_clipped_to_the_period():
    s = summarize([alarm(-500, -100, 300)], observed=1000, since=0, until=1000)
    assert s["failures"] == 0  # empezó antes del período
    assert s["downtime"] == 300


def test_without_data_there_are_no_ratios():
    s = summarize([], observed=0, since=0, until=1000)
    assert (s["availability"], s["mtbf"], s["mttr"], s["precision"]) == (None, None, None, None)
