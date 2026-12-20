from dataclasses import replace

import pytest

from planner.kernel import KERNEL
from planner.kernel.messages import message
from planner.kernel.runtime import loader
from tests.kernel.runtime.test_calculation import morning_view, runtime  # noqa: F401

ORDERS = {
    "ru": "{count, plural, =0 {нет заявок} one {# заявка} few {# заявки} many {# заявок} other {# заявки}}",
    "en": "{count, plural, =0 {no orders} =1 {a single order} one {# order} other {# orders}}",
}


@pytest.fixture
def view(runtime, monkeypatch):  # noqa: F811
    monkeypatch.setattr(loader, "dictionaries", lambda registry, lang: {"kernel": {"orders": ORDERS[lang]}})
    return morning_view(runtime)


@pytest.mark.parametrize(
    ("count", "text"),
    [
        (0, "нет заявок"),
        (1, "1 заявка"),
        (2, "2 заявки"),
        (4, "4 заявки"),
        (5, "5 заявок"),
        (11, "11 заявок"),
        (12, "12 заявок"),
        (14, "14 заявок"),
        (21, "21 заявка"),
        (22, "22 заявки"),
        (25, "25 заявок"),
        (101, "101 заявка"),
        (111, "111 заявок"),
        (1.5, "1.5 заявки"),
    ],
)
def test_russian_plurals_follow_the_cldr_rules(view, count, text):
    assert view.text(message(KERNEL, "orders", count=count)) == text


@pytest.mark.parametrize(
    ("count", "text"), [(0, "no orders"), (1, "a single order"), (2, "2 orders"), (21, "21 orders")]
)
def test_english_plurals_take_exact_branches_first(view, count, text):
    assert replace(view, lang="en").text(message(KERNEL, "orders", count=count)) == text


def test_a_missing_category_falls_back_to_other(view, monkeypatch):
    monkeypatch.setattr(
        loader, "dictionaries", lambda registry, lang: {"kernel": {"orders": "{n, plural, one {#} other {# x}}"}}
    )

    assert view.text(message(KERNEL, "orders", n=3)) == "3 x"
