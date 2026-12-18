import random

import pytest

from monitor.domain.detector import Baseline, Event, Level, Settings, VariableDetector

NORMAL = Baseline(mean=50, std=1)


def detector(**kwargs) -> VariableDetector:
    return VariableDetector(limit=80, baseline=NORMAL, **kwargs)


def feed(d: VariableDetector, *values: float) -> list[Event]:
    return [e for v in values if (e := d.update(v))]


def test_learns_mean_and_deviation_from_first_readings():
    d = VariableDetector(limit=80, settings=Settings(learning=4))
    feed(d, 49, 51, 49, 51)
    assert d.baseline.mean == 50
    assert d.baseline.std == pytest.approx(1.1547, abs=1e-3)


def test_out_of_limit_readings_are_not_learned_as_normal():
    d = VariableDetector(limit=80, settings=Settings(learning=3))
    feed(d, 50, 500, 50, 50)
    assert d.baseline.mean == 50


def test_constant_sensor_does_not_divide_by_zero():
    d = VariableDetector(limit=80, settings=Settings(learning=3))
    feed(d, 50, 50, 50, 50)
    assert d.score == 0


def test_normal_noise_does_not_warn():
    rng = random.Random(1)
    assert feed(detector(), *(rng.gauss(50, 1) for _ in range(5000))) == []


def test_sustained_shift_warns_before_reaching_the_limit():
    d = detector()
    assert feed(d, *[56] * 15) == [Event.OPENED]
    assert d.level == Level.WARNING


def test_single_spike_is_ignored():
    assert feed(detector(), 50, 200, *[50] * 20) == []


def test_escalates_when_the_limit_is_confirmed():
    d = detector()
    feed(d, *[56] * 15)
    assert feed(d, 81) == []
    assert feed(d, 81) == [Event.ESCALATED]
    assert d.level == Level.CRITICAL


def test_sudden_fault_opens_directly_as_critical():
    d = detector()
    assert feed(d, 90, 90) == [Event.OPENED]
    assert d.level == Level.CRITICAL


def test_limit_is_watched_while_learning():
    d = VariableDetector(limit=80)
    assert feed(d, 90, 90) == [Event.OPENED]


def test_closes_only_after_staying_normal():
    d = detector()
    feed(d, *[90] * 10)
    events = [d.update(50) for _ in range(40)]
    assert events.count(Event.CLOSED) == 1
    assert events.index(Event.CLOSED) >= d.settings.recover
    assert d.level is None


def test_warm_up_restores_the_score_without_events():
    d = detector(level=Level.WARNING)
    d.warm_up([56] * 30)
    assert d.score > d.settings.threshold
    assert feed(d, 56) == []
