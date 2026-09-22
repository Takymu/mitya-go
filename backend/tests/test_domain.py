"""Контракт предметной области и её поиск (docs/REFACTORING.md §3).

Проверяем то, на чём держится вся затея: ядро находит плагин, не зная
о нём ничего, а плагин отвечает на вопросы ядра текстами своей предметной
области.
"""

from __future__ import annotations

import pytest

from planner.core import registry
from planner.core.domain import Constraint
from planner_beeline.models import Skill, Transport
from planner.core.domain import Break, PriorityClass
from planner.core.texts import Noun, Vocabulary
from planner.core.travel import INF, Segment, TravelPolicy, TravelProfile
from tests.conftest import make_job, make_worker


@pytest.fixture(scope="module")
def domain():
    return registry.get("beeline")


def test_registry_finds_the_plugin_without_importing_it():
    """Ядро не знает про билайн — оно обходит пакеты planner_* и спрашивает DOMAIN."""
    domains = registry.all_domains()
    assert "beeline" in domains
    assert domains["beeline"].title


def test_unknown_domain_is_a_readable_error():
    with pytest.raises(registry.DomainError, match="нет предметной области"):
        registry.get("плиточники")


def test_domain_declares_its_constraints(domain):
    assert domain.constraints, "без ограничений совместимости планировать нечего"
    for constraint in domain.constraints:
        assert isinstance(constraint, Constraint)
        assert constraint.code and constraint.title


def test_skill_constraint_speaks_the_language_of_the_domain(domain):
    skill_constraint = next(c for c in domain.constraints if c.code == "skill")
    worker = make_worker("E01", [Skill.LOCAL])
    ok = make_job("A", 1, Skill.LOCAL)
    wrong = make_job("B", 1, Skill.EMERGENCY)

    assert skill_constraint.reject(worker, ok) is None
    assert "не владеет навыком" in skill_constraint.reject(worker, wrong)
    assert "Локальные работы" in skill_constraint.explain(worker, ok)
    assert "ни у одного инженера" in skill_constraint.nobody(wrong, [worker])


def test_transport_constraint_only_bites_when_the_job_demands_it(domain):
    transport_constraint = next(c for c in domain.constraints if c.code == "transport")
    walker = make_worker("E01", [Skill.CONNECTION], Transport.FOOT)
    free = make_job("A", 1, Skill.CONNECTION)
    needs_car = make_job("B", 1, Skill.CONNECTION, required_transport=Transport.CAR)

    assert transport_constraint.reject(walker, free) is None
    assert "нужен транспорт" in transport_constraint.reject(walker, needs_car)
    assert "ограничения нет" in transport_constraint.explain(walker, free)
    assert "передвигаются так: пешком" in transport_constraint.nobody(needs_car, [walker])


# ------------------------------------------- ядро действительно спрашивает плагин


class OnlyListed:
    """Ограничение чужой предметной области: задание может взять только тот,
    кто указан в его атрибуте `allowed`. Ядро о таком правиле знать не может."""

    code = "listed"
    title = "Допуск"
    missing = "нет допуска"

    def reject(self, worker, job):
        allowed = job.attributes.get("allowed")
        if allowed is None or worker.id in allowed:
            return None
        return f"{worker.name} не допущен к {job.id}"

    def explain(self, worker, job):
        return f"Допуск к {job.id} — есть"

    def nobody(self, job, workers):
        return f"к {job.id} никто не допущен"


class SingleClass:
    """Очерёдности нет: все задания равны."""

    only = PriorityClass("any", "любое", drop_penalty=1_000_000)
    classes = [only]

    def of(self, job):
        return self.only


class ForeignDomain:
    """Минимальная предметная область: всё, что ядро требует от плагина."""

    id = "foreign"
    title = "Чужая предметная область"
    constraints = [OnlyListed()]
    consumables: list = []
    # Один режим с постоянной скоростью. Имя «car» — просто строка: так его
    # записал в исполнителя тестовый помощник, ядро смысла в нём не ищет.
    travel = TravelPolicy(profiles={"car": TravelProfile(0.0, (Segment(INF, 30.0),))})
    priority = SingleClass()
    breaks = None
    vocabulary = Vocabulary(
        job=Noun("вызов", "вызова", "вызову", "вызов", "вызовы", "вызовов", "вызовам", "m"),
        worker=Noun("мастер", "мастера", "мастеру", "мастера", "мастера", "мастеров", "мастерам", "m"),
        shift=Noun("смена", "смены", "смене", "смену", "смены", "смен", "сменам", "f"),
        resources=Noun(
            "материалы", "материалов", "материалам", "материалы",
            "материалы", "материалов", "материалам", "m",
        ),
    )

    def universal_worker(self, scenario):
        return make_worker("virtual", shift=("00:00", "23:59"))


@pytest.fixture
def foreign_scenario():
    from tests.conftest import make_scenario

    jobs = [make_job("A", 1), make_job("B", 2)]
    jobs[0].attributes["allowed"] = ["E02"]
    workers = [make_worker("E01"), make_worker("E02")]
    return make_scenario(jobs, workers)


def test_compatibility_comes_from_the_plugin(foreign_scenario):
    from planner.core.validate import Geo

    geo = Geo(foreign_scenario, domain=ForeignDomain())
    assert [w.id for w in geo.capable(geo.jobs["A"])] == ["E02"]
    assert geo.rejection(geo.workers["E01"], geo.jobs["A"]).text == "Инженер E01 не допущен к A"
    assert len(geo.capable(geo.jobs["B"])) == 2


def test_solver_obeys_a_constraint_it_has_never_heard_of(foreign_scenario):
    from planner.core import explain, solver
    from planner.core.models import PlanParams
    from planner.core.validate import Geo

    geo = Geo(foreign_scenario, domain=ForeignDomain())
    plan = solver.plan(foreign_scenario, geo, PlanParams(objective="min_distance", time_limit_s=2))
    assert plan.assignment["A"] == "E02"

    card = explain.explain_job(geo, plan, "A")
    assert card.checks[0].text == "Допуск к A — есть"


class Mixers:
    """Расходник чужой области: смесители, по одному в день на сантехника."""

    kind = "mixer"
    title = "смеситель"

    def demand(self, job):
        return int(job.attributes.get("mixers", 0))

    def capacity(self, worker):
        return 1


class PlumbingDomain(ForeignDomain):
    consumables = [Mixers()]


def test_solver_respects_a_resource_it_has_never_heard_of():
    """Два вызова со сменой смесителя, а смеситель с собой один — взять можно только один."""
    from planner.core import solver
    from planner.core.models import PlanParams
    from planner.core.validate import Geo, evaluate
    from tests.conftest import make_scenario

    jobs = [make_job("A", 1), make_job("B", 2), make_job("C", 3)]
    jobs[0].attributes["mixers"] = 1
    jobs[1].attributes["mixers"] = 1
    scenario = make_scenario(jobs, [make_worker("E01")])

    geo = Geo(scenario, domain=PlumbingDomain())
    plan = solver.plan(scenario, geo, PlanParams(objective="min_distance", time_limit_s=2))
    assigned = set(plan.assignment)
    assert "C" in assigned, "задание без смесителя ничем не ограничено"
    assert len(assigned & {"A", "B"}) == 1

    _, violations = evaluate(geo, {"E01": ["A", "B"]})
    assert [v.code for v in violations] == ["NO_CAPACITY"]
    assert "«смеситель» нужен 2-й раз" in violations[0].text


def test_speeds_come_from_the_plugin(foreign_scenario):
    """Одна и та же дорога, разные предметные области — разное время в пути."""
    from planner.core import registry
    from planner.core.validate import Geo

    ours = Geo(foreign_scenario, domain=ForeignDomain())
    beeline = Geo(foreign_scenario, domain=registry.get("beeline"))
    worker = foreign_scenario.workers[0]
    route = (ours.start_node(worker), ours.node("B"))

    assert ours.leg(worker, *route)[0] == beeline.leg(worker, *route)[0], "дорога одна"
    assert ours.leg(worker, *route)[1] != beeline.leg(worker, *route)[1], "скорости разные"


def test_unknown_mode_is_a_readable_error(foreign_scenario):
    from planner.core.validate import Geo

    stranger = foreign_scenario.workers[0].model_copy(update={"mode": "вертолёт"})
    geo = Geo(foreign_scenario, domain=ForeignDomain())
    with pytest.raises(ValueError, match="нет профиля движения «вертолёт»"):
        geo.leg(stranger, 0, 1)



class VipFirst:
    """Чужая очерёдность: задание с атрибутом vip важнее любого другого."""

    vip = PriorityClass("vip", "VIP", drop_penalty=5_000_000, asap=True)
    rest = PriorityClass("rest", "обычное", drop_penalty=1_000_000)
    classes = [vip, rest]

    def of(self, job):
        return self.vip if job.attributes.get("vip") else self.rest


class VipDomain(ForeignDomain):
    priority = VipFirst()


def _two_jobs_one_slot():
    """Два задания в одно и то же часовое окно, исполнитель один — влезет одно."""
    from tests.conftest import make_scenario

    window = ("10:00", "11:00")
    near = make_job("NEAR", 1, window=window, duration=55)
    far = make_job("FAR", 8, window=window, duration=55)
    far.attributes["vip"] = True
    return make_scenario([near, far], [make_worker("E01")])


def test_priority_comes_from_the_plugin():
    """Без очерёдности солвер возьмёт ближнее задание, с ней — важное."""
    from planner.core import solver
    from planner.core.models import PlanParams
    from planner.core.validate import Geo

    params = PlanParams(objective="min_distance", time_limit_s=2)
    scenario = _two_jobs_one_slot()
    flat = solver.plan(scenario, Geo(scenario, domain=ForeignDomain()), params)
    assert set(flat.assignment) == {"NEAR"}

    vip = solver.plan(scenario, Geo(scenario, domain=VipDomain()), params)
    assert set(vip.assignment) == {"FAR"}
    assert vip.metrics.jobs_by_priority == {"vip": 1, "rest": 1}
    assert vip.metrics.assigned_by_priority == {"vip": 1, "rest": 0}
    assert (vip.metrics.urgent_total, vip.metrics.urgent_assigned) == (1, 1), "vip — «как можно раньше»"


class LongSiesta:
    """Чужие перерывы: три часа отдыха посреди дня."""

    def breaks(self, worker):
        return [Break(11 * 60, 15 * 60, 180)]


class SiestaDomain(ForeignDomain):
    breaks = LongSiesta()


def test_breaks_come_from_the_plugin():
    """Перерыв, о котором ядро ничего не знает, выбивает задание из середины дня."""
    from planner.core import solver
    from planner.core.models import PlanParams
    from planner.core.validate import Geo
    from tests.conftest import make_scenario

    jobs = [make_job("MID", 1, window=("12:00", "13:00"), duration=30)]
    scenario = make_scenario(jobs, [make_worker("E01", shift=("09:00", "18:00"))])

    off = PlanParams(objective="min_distance", time_limit_s=2, breaks=False)
    on = off.model_copy(update={"breaks": True})
    assert "MID" in solver.plan(scenario, Geo(scenario, domain=SiestaDomain()), off).assignment
    assert "MID" not in solver.plan(scenario, Geo(scenario, domain=SiestaDomain()), on).assignment
    assert "MID" in solver.plan(scenario, Geo(scenario, domain=ForeignDomain()), on).assignment, (
        "область без перерывов: параметр ни на что не влияет"
    )


def test_beeline_priority_reproduces_the_expert_order(domain):
    """Эксперты (п.15): авария → подключение → ремонт и дозаказ."""
    penalties = [c.drop_penalty for c in domain.priority.classes]
    assert penalties == sorted(penalties, reverse=True)
    assert [c.code for c in domain.priority.classes if c.asap] == ["emergency"]
