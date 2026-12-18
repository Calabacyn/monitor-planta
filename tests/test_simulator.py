import pytest

from monitor.domain.detector import Settings
from monitor.domain.machines import MACHINES, VARIABLES
from monitor.domain.simulator import FAULTS, HOLD, MachineSimulator
from monitor.evaluation import evaluate, summarize

NEVER = 10**9


@pytest.fixture(params=MACHINES)
def simulator(request):
    return MachineSimulator(MACHINES[request.param], seed=7, first_fault_after=NEVER)


def test_same_seed_gives_same_readings():
    a, b = (MachineSimulator(MACHINES["MOT-01"], seed=3) for _ in range(2))
    assert [a.next() for _ in range(500)] == [b.next() for _ in range(500)]


@pytest.mark.parametrize("kind", FAULTS)
def test_fault_reaches_the_limit_and_then_is_repaired(simulator, kind):
    assert simulator.start_fault(kind)
    main = FAULTS[kind].main
    limit = simulator.machine.specs[main].limit
    duration = simulator.fault.duration
    values = [simulator.next()[main] for _ in range(duration + HOLD)]
    assert max(values[duration:]) > limit
    simulator.next()
    assert simulator.fault is None


def test_only_one_fault_at_a_time(simulator):
    assert simulator.start_fault("jam")
    assert not simulator.start_fault("bearing")


def test_healthy_machine_stays_near_its_base(simulator):
    readings = [simulator.next() for _ in range(1000)]
    for v in VARIABLES:
        spec = simulator.machine.specs[v]
        mean = sum(r[v] for r in readings) / len(readings)
        assert abs(mean - spec.base) < 0.2 * (spec.limit - spec.base)


def test_detection_quality_does_not_regress():
    result = evaluate([1], Settings(), readings=10_000)
    assert len(result.faults) > 10
    assert summarize(result.faults)["earlyPct"] >= 90
    assert result.false_alarms <= 4
