"""Вторая предметная область в интерфейсе: сантехники (docs/REFACTORING.md §8 п.5).

    python tools/plumbers_flow.py [каталог-для-снимков]

Сервис должен быть запущен, а сценарий `plumbers-demo` собран
(`python -m planner_plumbers.generate`). Проверяет, что интерфейс
говорит на языке сантехников: вызовы, сантехники, легенда по допускам,
форма «аварийный вызов», причины неназначения — и ни одного слова
билайна ни на одной вкладке.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

from browser import Browser  # noqa: E402

URL = os.environ.get("PLANNER_URL", "http://127.0.0.1:8000")
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "screenshots-plumbers")

#: Слова билайна, которых не должно быть на экране сантехников.
FOREIGN = ("инженер", "заявк", "бригад", "навык", "ТЗ", "роутер")

problems: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("  [ok] " if condition else "  [!!] ") + message)
    if not condition:
        problems.append(message)


def screen(browser: Browser) -> str:
    return browser.eval("document.body.innerText") or ""


def no_foreign_words(browser: Browser, where: str) -> None:
    text = screen(browser)
    # Аббревиатуры — с учётом регистра: «тз» внутри слова не в счёт.
    found = [w for w in FOREIGN if (w in text if w.isupper() else w in text.lower())]
    check(not found, f"{where}: нет чужих слов" + (f" (нашлись: {', '.join(found)})" if found else ""))


def click(browser: Browser, selector: str, text: str, exact: bool = False) -> None:
    test = f"b.textContent.trim() === {text!r}" if exact else f"b.textContent.includes({text!r})"
    browser.eval(f"[...document.querySelectorAll({selector!r})].find(b => {test}).click()")


def run() -> int:
    with Browser(width=1680, height=1000) as browser:
        browser.install_error_trap()

        print("\n1. Выбираем день сантехников")
        browser.goto(URL, wait_ms=3000)
        browser.eval(
            "(() => { const s = document.querySelector('select');"
            " s.value = 'plumbers-demo';"
            " s.dispatchEvent(new Event('change', { bubbles: true })); })()"
        )
        check(browser.wait_for("document.body.innerText.includes('вызов')", timeout_s=15), "сценарий открыт")
        browser.wait(800)
        text = screen(browser)
        check("40 вызовов" in text and "6 сантехников" in text, "в сводке вызовы и сантехники")
        no_foreign_words(browser, "до расчёта")
        browser.screenshot(OUT / "01-сценарий.png")

        print("\n2. Считаем план")
        click(browser, "button", "Спланировать день")
        check(browser.wait_for("document.body.innerText.includes('Задействовано')", timeout_s=120), "план посчитан")
        browser.wait_for(
            "[...document.querySelectorAll('img.leaflet-tile')]"
            ".filter(i => i.complete && i.naturalWidth > 0).length >= 12",
            timeout_s=45,
        )
        browser.wait(1200)
        summary = browser.eval("document.querySelector('.summary')?.textContent || ''")
        print("     ", summary[:220])
        check("сантехник" in summary and "вызов" in summary, "сводка плана — словами сантехников")
        # Легенда карты и форма события появляются вместе с планом.
        text = screen(browser)
        for title in ("Водопровод и канализация", "Отопление", "Газовое оборудование"):
            check(title in text, f"легенда: «{title}»")
        check("Аварийный вызов" in text, "форма события — «аварийный вызов»")
        no_foreign_words(browser, "маршруты")
        browser.screenshot(OUT / "02-план.png")

        print("\n3. Карточка вызова")
        browser.eval("document.querySelectorAll('tr.clickable')[0]?.click()")
        browser.wait(1200)
        card = browser.eval("document.querySelector('.card')?.innerText || ''")
        print("     ", card.replace("\n", " | ")[:200])
        check("Допуск" in card and "Окно" in card, "карточка показывает проверки ограничений")
        no_foreign_words(browser, "карточка")
        browser.screenshot(OUT / "03-карточка.png")

        print("\n4. Неназначенные и метрики")
        click(browser, ".tabs button", "Не назначены")
        browser.wait(900)
        no_foreign_words(browser, "не назначены")
        browser.screenshot(OUT / "04-не-назначены.png")
        click(browser, ".tabs button", "Метрики")
        browser.wait(900)
        metrics = screen(browser)
        check("Задействовано сантехников" in metrics, "метрика «задействовано сантехников»")
        no_foreign_words(browser, "метрики")
        browser.screenshot(OUT / "05-метрики.png")

        print("\n5. Аварийный вызов")
        click(browser, "button", "Аварийный вызов", exact=True)
        browser.wait(400)
        check(
            browser.eval("[...document.querySelectorAll('select option')].some(o => o.textContent === 'Отопление')"),
            "допуск выбирается из списка",
        )
        click(browser, "button", "Перестроить план")
        check(browser.wait_for("document.body.innerText.includes('Событие:')", timeout_s=180), "план перестроен")
        browser.wait(2000)
        diff = browser.eval("document.querySelector('.summary')?.textContent || ''")
        print("     ", diff[:220])
        check("вызов" in diff, "событие описано словами сантехников")
        no_foreign_words(browser, "после события")
        browser.screenshot(OUT / "06-после-события.png")
        click(browser, ".tabs button", "Изменения")
        browser.wait(900)
        no_foreign_words(browser, "изменения")
        browser.screenshot(OUT / "07-изменения.png")

        errors = browser.eval("window.__errors__ || []") or []
        check(not errors, f"ошибок в консоли нет (найдено {len(errors)})")
        for item in errors[:10]:
            print("      ошибка:", item)

    print("\n" + ("ВСЁ ХОРОШО" if not problems else f"ПРОБЛЕМЫ ({len(problems)}):"))
    for item in problems:
        print("  -", item)
    print(f"снимки: {OUT.resolve()}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(run())
