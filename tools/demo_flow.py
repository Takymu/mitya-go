"""Capture the stage 2 storyboard through the current product interface."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qs, urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8")

from browser import Browser

URL = os.environ.get("PLANNER_URL", "http://127.0.0.1:8000")
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "screenshots")
TIMEOUT = 240
STAGE2_DAY: str | None = None


class Skipped(Exception):
    pass


class DemoFlow:
    """Run UI actions and retain a result and evidence for every frame."""

    def __init__(self, browser: Browser) -> None:
        self.browser = browser
        self.results: list[dict] = []
        self.initial_plan: str | None = None
        self.legacy_url: str | None = None
        self.rating_plan: str | None = None
        self.move_parent: str | None = None
        self.moved = False
        self.order: str | None = None
        self.engineer: str | None = None
        self.candidate: str | None = None
        self.stage2 = False
        self.stage2_url: str | None = None
        self.recovered = False
        self.notice = ""

    def expression(self, selector: str) -> str:
        return f"document.querySelector({json.dumps(selector)})"

    def has(self, selector: str) -> bool:
        return bool(self.browser.eval(f"!!{self.expression(selector)}"))

    def wait(self, expression: str, message: str, timeout: float = 30) -> None:
        if not self.browser.wait_for(expression, timeout_s=timeout):
            raise AssertionError(message + ": " + (self.browser.eval("document.querySelector('.sh-status')?.textContent || document.body.textContent.slice(-350)") or ""))

    def click(self, name: str, selector: str = "button, [role=tab], a", prefix: bool = False) -> None:
        finder = (
            "(() => { const name = " + json.dumps(name) + ";"
            "const nodes = [...document.querySelectorAll(" + json.dumps(selector) + ")];"
            "return nodes.find(n => n.getClientRects().length && !n.matches(':disabled') && "
            "[n.getAttribute('aria-label'), n.textContent.trim()].some(t => t && "
            + ("t.startsWith(name)" if prefix else "t === name") + ")); })"
        )
        self.wait(f"!!{finder}()", f"UI control unavailable or disabled: {name}", 15)
        clicked = self.browser.eval(f"(() => {{ const node = {finder}(); if (!node) return false; node.scrollIntoView({{block:'nearest'}}); node.click(); return true; }})()")
        if not clicked:
            raise AssertionError(f"UI control disappeared before click: {name}")

    def field(self, label: str, value: str | bool, scope: str = "body") -> None:
        changed = self.browser.eval(
            "(() => { const root = document.querySelector(" + json.dumps(scope) + ");"
            "if (!root) return false; const label = " + json.dumps(label) + ";"
            "const node = [...root.querySelectorAll('input, select, textarea')].find(n => "
            "n.getAttribute('aria-label') === label || n.closest('label')?.textContent.trim().startsWith(label));"
            "if (!node || node.disabled || node.closest('fieldset:disabled')) return false;"
            "const value = " + json.dumps(value) + ";"
            "if (node.type === 'checkbox') { if (node.checked !== value) node.click(); } else {"
            "const proto = node instanceof HTMLSelectElement ? HTMLSelectElement.prototype : "
            "node instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;"
            "Object.getOwnPropertyDescriptor(proto, 'value').set.call(node, String(value));"
            "node.dispatchEvent(new Event('input', {bubbles:true}));"
            "node.dispatchEvent(new Event('change', {bubbles:true})); } return true; })()"
        )
        if not changed:
            raise AssertionError(f"Editable UI field unavailable: {label}")

    def workspace(self, name: str) -> None:
        self.click(name, '[aria-label="Рабочие пространства"] button', prefix=True)
        self.wait(
            "[...document.querySelectorAll('[aria-label=\"Рабочие пространства\"] button')]"
            f".some(n => n.getAttribute('aria-current') === 'page' && n.textContent.startsWith({json.dumps(name)}))",
            f"Workspace did not open: {name}",
        )

    def tab(self, name: str) -> None:
        if name == "Заявки" and self.has('[role="region"][aria-label="Заявки"]'):
            return
        self.click(name, '[role="tablist"][aria-label="Заявки, инженеры и события"] [role="tab"]', prefix=True)
        self.wait(
            "[...document.querySelectorAll('[role=tablist][aria-label=\"Заявки, инженеры и события\"] [role=tab]')]"
            f".some(n => n.getAttribute('aria-selected') === 'true' && n.textContent.startsWith({json.dumps(name)}))",
            f"Bottom tab did not open: {name}",
        )

    def plan_id(self) -> str | None:
        return self.browser.eval("new URL(location.href).searchParams.get('plan')")

    def shot(self, name: str) -> None:
        if self.has(".leaflet-container"):
            self.wait("!document.querySelector('.leaflet-zoom-anim') && [...document.querySelectorAll('img.leaflet-tile-current')].every(n => n.complete && n.naturalWidth > 0)", "Visible map tiles did not finish loading", 30)
        self.browser.eval("document.fonts.ready.then(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))")
        self.browser.screenshot(OUT / f"{name}.png")

    def decision_shot(self, name: str) -> None:
        self.browser.eval("document.querySelector('[role=separator][aria-label=\"Высота карты и нижней панели\"]')?.focus()")
        for _ in range(20):
            self.browser.send("Input.dispatchKeyEvent", type="keyDown", key="ArrowUp", code="ArrowUp", windowsVirtualKeyCode=38)
            self.browser.send("Input.dispatchKeyEvent", type="keyUp", key="ArrowUp", code="ArrowUp", windowsVirtualKeyCode=38)
        self.shot(name)
        self.browser.send("Input.dispatchKeyEvent", type="keyDown", key="Home", code="Home", windowsVirtualKeyCode=36)
        self.browser.send("Input.dispatchKeyEvent", type="keyUp", key="Home", code="Home", windowsVirtualKeyCode=36)

    def open_order(self, order_id: str | None = None) -> None:
        self.tab("Заявки")
        selector = '[aria-label^="Выбрать заявку "]'
        if order_id:
            selector = f'[aria-label="Выбрать заявку {order_id}"]'
        self.wait(f"!!{self.expression(selector)}", "Order list did not load")
        self.order = self.browser.eval(f"{self.expression(selector)}.getAttribute('aria-label').slice(15)")
        self.browser.click(selector)
        if self.has('button[aria-label="Показать правую панель"]'):
            self.click("Показать правую панель", 'button[aria-label="Показать правую панель"]')
        self.wait(r'!!document.querySelector("[aria-label^=\"Заявка \"].panel")', "Shared order inspector did not open")
        self.browser.eval("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        self.tab("Заявки")

    def disclosures(self) -> None:
        self.browser.eval(
            "document.querySelectorAll('[aria-label^=\"Заявка \"].panel .disclosure-toggle[aria-expanded=false]')"
            ".forEach(n => n.click())"
        )

    def settings(self) -> None:
        self.workspace("Планирование")
        self.click("Настроить", 'button[aria-label="Настроить"]')
        self.wait(r'!!document.querySelector("dialog[aria-label=\"Настроить план\"]")', "Plan settings did not open")

    def compute(self, settings: bool = False, running_shot: str | None = None) -> None:
        before = self.plan_id()
        self.click("Спланировать с этими настройками" if settings else "План", prefix=False)
        self.wait(
            r'!!document.querySelector("[aria-label=\"Идёт расчёт\"]") || '
            '[...document.querySelectorAll("[role=status]")].some(n => n.textContent.includes("План готов"))',
            "Neither the running tree row nor completion status appeared", 30,
        )
        if running_shot and self.has('[aria-label="Идёт расчёт"]'):
            self.shot(running_shot)
        self.wait(
            '!document.querySelector("[aria-busy=true]") && '
            '[...document.querySelectorAll("[role=status]")].some(n => n.textContent.includes("План готов"))',
            "Plan computation did not finish", TIMEOUT,
        )
        self.wait(
            f"new URL(location.href).searchParams.get('plan') !== {json.dumps(before)} && "
            "!!new URL(location.href).searchParams.get('plan')",
            "The finished plan was not opened", 30,
        )
        self.wait('!!document.querySelector(".an-tray") && !!document.querySelector(".leaflet-container")', "Plan metrics and map are missing")
        calls = self.browser.eval("window.__demoCalls || []")
        if not any('/operations/kernel.compute' in call['url'] for call in calls):
            raise AssertionError("The Plan action did not call kernel.compute")

    def clock(self, hhmm: str, frame: str) -> None:
        self.workspace("День")
        if self.has('[aria-label="Режим дня"]'):
            self.click("Симуляция", '[role=radio]')
        self.tab("События")
        hour, minute = map(int, hhmm.split(":"))
        for index in range(8):
            pending = self.browser.eval(
                "[...document.querySelectorAll('.scrub-ticks .tick.pending')].filter(n => "
                f"n.title.slice(0, 5) <= {json.dumps(hhmm)}).length"
            )
            self.wait(r'!document.querySelector("input[aria-label=\"Время дня\"]:disabled")', "Simulation remained busy", TIMEOUT)
            self.field("Время дня", str(hour * 60 + minute))
            if pending:
                self.wait('!!document.querySelector(".dy-decision")', "Prepared event produced no decision", TIMEOUT)
            self.wait(
                '!!document.querySelector(".dy-decision") || '
                r'(!document.querySelector("input[aria-label=\"Время дня\"]:disabled") && '
                rf'document.querySelector("input[aria-label=\"Время дня\"]")?.value === "{hour * 60 + minute}")',
                "Event calculation did not settle", TIMEOUT,
            )
            if not self.has(".dy-decision"):
                return
            self.decision_shot(f"{frame}-decision-{index + 1}")
            self.click("Применить", ".dy-decision button")
            if self.has('[role=alertdialog][aria-label="Снять с плана"]'):
                self.click("Снять и применить", '[role=alertdialog] button')
            self.wait('!document.querySelector(".dy-decision")', "Event decision was not applied", 45)
        raise AssertionError("Too many pending event decisions")

    def select_project(self, name: str) -> None:
        selected = self.browser.eval(
            "(() => { const n = [...document.querySelectorAll('[aria-label=\"Проекты и планы\"] .tr-project-open[title]')]"
            f".find(n => n.title.toLowerCase().includes({json.dumps(name.lower())}));"
            "if (!n) return false; n.click(); return true; })()"
        )
        if not selected:
            raise Skipped(f"Project is not available in the plans tree: {name}")
        self.wait(r'!document.querySelector("[aria-label=\"Рабочие пространства\"] button[aria-current=page]:disabled")', "Project did not open")

    def data(self) -> None:
        parsed = urlsplit(URL)
        self.browser.goto(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", "")), wait_ms=500)
        self.wait(r'!!document.querySelector("[aria-label=\"Проекты и планы\"]")', "Project tree did not load", 45)
        self.wait('!!document.querySelector(".leaflet-container")', "Map did not load", 45)
        self.wait('!!document.querySelector(".tr-project-open[aria-current=true]")', "Current project did not load")
        self.wait("[...document.querySelectorAll('img.leaflet-tile')].filter(n => n.complete && n.naturalWidth > 0).length >= 8", "Map tiles did not load", 45)
        current = self.browser.eval("document.querySelector('.tr-project-open[aria-current=true]')?.title || ''")
        if "demo" not in current.lower() and "демо" not in current.lower():
            self.select_project("демо")
        self.tab("Заявки")
        if self.plan_id():
            self.legacy_url = self.browser.eval("location.href")

    def montage(self) -> None:
        raise Skipped("Editing frame: assemble real K05, K06 and K21 captures in the video editor")

    def choose(self) -> None:
        self.browser.goto(URL, wait_ms=500)
        self.wait("!!new URL(location.href).searchParams.get('day') && !!document.querySelector('.tr-project-open[aria-current=true]')", "Kernel project did not open", 45)
        self.workspace("Планирование")
        self.settings()
        self.field("Время на расчёт", "30", 'dialog')
        self.field("Строить с нуля", True, 'dialog')
        self.shot("K03-settings-detail")

    def planning(self) -> None:
        self.compute(settings=True, running_shot="K04-running")
        self.initial_plan = self.plan_id()
        self.notice = "Kernel compute finished; actual resulting plans are visible in the plans tree"

    def routes(self) -> None:
        self.workspace("Планирование")
        self.tab("Инженеры")
        self.wait('!!document.querySelector(".eng-row button, button.eng-row, .engineer-name")', "Engineer list did not load")
        picked = self.browser.eval("(() => { const node = [...document.querySelectorAll('button.eng-row')].find(n => n.textContent.includes('автомобиль') && Number.parseInt(n.querySelector('.eng-visits')?.textContent || '0', 10) > 0); if (!node) return false; node.click(); return true; })()")
        if not picked:
            raise Skipped("No assigned car engineer is available for the street-route frame")
        self.wait('!!document.querySelector(".in-panel [role=tabpanel]")', "Engineer inspector did not open")
        self.wait("[...document.querySelectorAll('.leaflet-overlay-pane canvas')].some(c => { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let painted = 0; for (let i = 3; i < d.length; i += 388) if (d[i]) painted++; return painted > 200; }) || [...document.querySelectorAll('.leaflet-overlay-pane path')].some(n => n.getAttribute('d')?.length > 80)", "Routes were not rendered", 45)
        if self.has('button[aria-label="Скрыть правую панель"]'):
            self.click("Скрыть правую панель", 'button[aria-label="Скрыть правую панель"]')
            self.notice = "Actual engineer route highlighted with the inspector collapsed"

    def explanation(self) -> None:
        self.open_order()
        if self.has('[aria-label="Метки диспетчера"]'):
            self.field("Новая метка", "На проверку", '[aria-label="Метки диспетчера"]')
            self.click("Добавить", '[aria-label="Метки диспетчера"] button')
            self.wait("!!document.querySelector('[aria-label=\"Снять метку На проверку\"]')", "Dispatcher tag did not save")
            self.click("На проверку", '[aria-label="Фильтр по меткам"] button')
            self.wait("new URL(location.href).searchParams.getAll('tag').includes('own:на проверку')", "Dispatcher tag filter did not apply")
            self.click("Скрыть правую панель", 'button[aria-label="Скрыть правую панель"]')
            self.shot("K06-tags")
            self.click("Показать правую панель", 'button[aria-label="Показать правую панель"]')
            self.click("Сбросить метки", '[aria-label="Фильтр по меткам"] button')
        if "Проверки" not in self.browser.text('.in-panel'):
            parsed = urlsplit(URL)
            self.browser.goto(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "day=demo", "")), wait_ms=500)
            self.wait('!!document.querySelector(".tr-plan-new:not(:disabled)")', "Built-in product data did not load", 45)
            before = self.plan_id()
            self.click("План")
            self.wait(f"!!new URL(location.href).searchParams.get('plan') && new URL(location.href).searchParams.get('plan') !== {json.dumps(before)} && !document.querySelector('[aria-busy=true]')", "Fresh built-in product plan did not finish", TIMEOUT)
            self.legacy_url = self.browser.eval("location.href")
            self.wait('!!document.querySelector(".an-tray")', "Legacy product plan did not open", 45)
            self.notice = "Storyboard fallback: checks, manual edits and day events use the real built-in product plan; kernel.compute footage remains K04/K05"
            self.open_order()
        self.disclosures()
        self.wait('!!document.querySelector(".checks")', "Assignment checks did not load")
        self.wait('!!document.querySelector(".cand-list")', "Candidates did not load", 30)
        self.candidate = self.browser.eval("document.querySelector('.cand.ok .cand-name')?.textContent || null")

    def schedule(self) -> None:
        self.workspace("Планирование")
        self.tab("Расписание")
        self.wait('!!document.querySelector("[draggable=true][role=button]")', "Schedule has no draggable visits")

    def manual(self) -> None:
        if not self.candidate:
            self.tab("Заявки")
            ids = self.browser.eval("[...document.querySelectorAll('[aria-label^=\"Выбрать заявку \" ]')].map(n => n.getAttribute('aria-label').slice(15)).slice(-12)")
            for order_id in ids:
                self.open_order(order_id)
                self.wait('!!document.querySelector(".cand-list")', "Move candidates did not load", 30)
                self.candidate = self.browser.eval("document.querySelector('.cand.ok .cand-name')?.textContent || null")
                if self.candidate:
                    break
        self.schedule()
        self.move_parent = self.plan_id()
        errors = []
        for target_index in range(3):
            dragged = self.browser.eval(
                "(() => { const source = [...document.querySelectorAll('[draggable=true][role=button]')].find(n => n.querySelector('.g-order-id')?.textContent === " + json.dumps(self.order) + ") || document.querySelector('[draggable=true][role=button]');"
                "const row = source?.closest('.g-row'); const target = [...document.querySelectorAll('.g-row')].find(n => n.querySelector('.g-name-text')?.textContent === " + json.dumps(self.candidate) + ") || [...document.querySelectorAll('.g-row')].filter(n => n !== row)[" + str(target_index) + "];"
                "if (!source || !target) return false; const transfer = new DataTransfer();"
                "source.dispatchEvent(new DragEvent('dragstart', {bubbles:true, dataTransfer:transfer}));"
                "target.dispatchEvent(new DragEvent('dragover', {bubbles:true, cancelable:true, dataTransfer:transfer}));"
                "target.dispatchEvent(new DragEvent('drop', {bubbles:true, cancelable:true, dataTransfer:transfer}));"
                "source.dispatchEvent(new DragEvent('dragend', {bubbles:true, dataTransfer:transfer})); return true; })()"
            )
            if not dragged:
                break
            self.wait('!!document.querySelector(".drop-card.done, .drop-card.error")', "Schedule drop produced no result", 45)
            if self.has(".drop-card.error"):
                errors.append(self.browser.text(".drop-card.error"))
                self.shot(f"K08-refused-{target_index + 1}")
                self.click("Закрыть", ".drop-card button")
                continue
            self.wait(f"new URL(location.href).searchParams.get('plan') !== {json.dumps(self.move_parent)}", "Transfer did not create a plan")
            self.moved = True
            return
        raise Skipped("Actual schedule drag attempts were refused: " + "; ".join(errors))

    def undo(self) -> None:
        if not self.moved:
            raise Skipped("The preceding manual move was not applied")
        self.wait('!document.querySelector(".drop-card.done")', "Transfer result did not clear", 5)
        self.browser.send("Input.dispatchKeyEvent", type="keyDown", key="z", code="KeyZ", modifiers=2, windowsVirtualKeyCode=90)
        self.browser.send("Input.dispatchKeyEvent", type="keyUp", key="z", code="KeyZ", modifiers=2, windowsVirtualKeyCode=90)
        self.wait(f"new URL(location.href).searchParams.get('plan') === {json.dumps(self.move_parent)}", "Ctrl+Z did not restore the parent plan")

    def add_event(self, kind: str, frame: str) -> None:
        self.click(kind, ".dy-add button", prefix=True)
        if kind == "Авария":
            point = self.browser.eval("(() => { const r = document.querySelector('.leaflet-container').getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}; })()")
            self.browser.send("Input.dispatchMouseEvent", type="mousePressed", button="left", clickCount=1, **point)
            self.browser.send("Input.dispatchMouseEvent", type="mouseReleased", button="left", clickCount=1, **point)
        self.wait('!!document.querySelector(".ev-form button.primary:not(:disabled)")', "Event form did not become ready", 30)
        self.shot(frame + "-form")
        self.click("Добавить и перестроить", ".ev-form button")
        self.wait('!!document.querySelector(".dy-decision")', "The added event did not produce a decision", TIMEOUT)
        self.decision_shot(frame + "-decision")
        self.click("Применить", ".dy-decision button")
        if self.has('[role=alertdialog][aria-label="Снять с плана"]'):
            self.click("Снять и применить", '[role=alertdialog] button')
        self.wait('!document.querySelector(".dy-decision")', "Event decision was not applied", 45)

    def cancel(self) -> None:
        self.clock("11:10", "K10")
        if not self.has(".scrub-ticks .tick"):
            self.add_event("Отмена", "K10")
            self.notice = "Prepared events are absent in the kernel simulation; cancellation entered through the actual UI at 11:10"


    def events(self) -> None:
        urgent_prepared = self.browser.eval("[...document.querySelectorAll('.scrub-ticks .tick')].some(n => n.title.startsWith('12:30'))")
        self.clock("12:30", "K11-urgent")
        if not urgent_prepared:
            self.add_event("Авария", "K11-urgent")
        unavailable_prepared = self.browser.eval("[...document.querySelectorAll('.scrub-ticks .tick')].some(n => n.title.startsWith('13:00'))")
        self.clock("13:00", "K11-unavailable")
        if not unavailable_prepared:
            self.add_event("Инженер недоступен", "K11-unavailable")

    def feedback(self) -> None:
        self.workspace("День")
        self.open_order()
        self.click("Отзыв клиента", "summary")
        self.click("5 из 5", '[aria-label="Оценка клиента"] button')
        self.click("Подтвердить выполнение и сохранить отзыв")
        self.wait('[...document.querySelectorAll("[role=status]")].some(n => n.textContent.includes("Оценка сохранена") || n.textContent.includes("Отзыв сохранён"))', "Feedback did not save")
        notice = self.browser.eval("[...document.querySelectorAll('.stage2-details [role=status]')].find(n => n.textContent.startsWith('Оценка сохранена: '))?.textContent || ''")
        self.engineer = notice.partition(": ")[2]

    def rating(self) -> None:
        self.tab("Инженеры")
        if not self.engineer:
            raise Skipped("The preceding feedback frame did not record its actual completing engineer")
        self.click(self.engineer, "button.eng-row", prefix=True)
        if self.has('button[aria-label="Показать правую панель"]'):
            self.click("Показать правую панель", 'button[aria-label="Показать правую панель"]')
        self.wait('!!document.querySelector(".in-panel [role=tabpanel]")', "Engineer inspector did not open")
        self.wait(f"document.querySelector('.in-panel .stage2-details')?.textContent.includes({json.dumps(self.order)})", "The completing engineer's review did not load")
        if "★" not in self.browser.text(".in-panel"):
            raise Skipped("Selected engineer has no visible customer rating")

    def priority(self) -> None:
        self.browser.goto(URL, wait_ms=500)
        self.wait('!!document.querySelector(".tr-project-open[aria-current=true]")', "Kernel project did not reopen", 45)
        self.settings()
        self.field("Цель", "rating_priority", 'dialog')
        self.field("Учитывать сложность объекта", True, 'dialog')
        self.shot("K14-rating-settings")
        self.compute(settings=True, running_shot="K14-running")
        self.rating_plan = self.plan_id()

    def compare_objectives(self) -> None:
        if not self.rating_plan:
            raise Skipped("No rating-priority plan was computed")
        self.settings()
        self.field("Цель", "min_distance", 'dialog')
        self.compute(settings=True)
        self.compare_plan(self.rating_plan)
        self.wait(r'!!document.querySelector("[aria-label=\"Планы для сравнения\"]") && !document.querySelector(".an-loading")', "Objective comparison did not load")
        self.notice = "Two actual objectives shown; verify reserve-pool equality from saved responses before narrating it"

    def compare_plan(self, plan_id: str | None) -> None:
        self.browser.click(".tr-project.is-current .tr-more[aria-expanded=false]")
        self.browser.eval("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        finder = "[...document.querySelectorAll('.tr-project.is-current .tr-plan')].filter(n => !n.querySelector('[aria-current=true]'))"
        count = self.browser.eval(finder + '.length')
        for index in range(count):
            self.workspace("Планирование")
            self.browser.click(".tr-project.is-current .tr-more[aria-expanded=false]")
            clicked = self.browser.eval("(() => { const row = (" + finder + ")[" + str(index) + "]; const button = row?.querySelector('button[aria-label=\"Сравнить с открытым\"]'); if (!button) return false; button.click(); return true; })()")
            if not clicked:
                continue
            self.wait('!!document.querySelector(".an-picker")', "Plan comparison did not open")
            self.browser.eval("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            picked = self.browser.eval("document.querySelector('select[aria-label=\"План B\"]')?.value")
            if picked == plan_id or (plan_id is None and picked and picked != 'baseline' and picked != self.plan_id()):
                if self.browser.wait_for('!!document.querySelector(".cf")', timeout_s=15):
                    return
        raise AssertionError("The requested earlier plan was not selectable in the actual plans tree: " + str(plan_id))

    def controlled_rating(self) -> None:
        raise Skipped("No controlled fixture identifies a higher-rated engineer busy in this exact customer window")

    def factors(self) -> None:
        self.workspace("Планирование")
        self.open_order()
        self.wait("[...document.querySelectorAll('.in-panel summary')].some(n => n.textContent === 'Характеристики дома')", "House factors editor did not load", 30)
        self.click("Характеристики дома", "summary")
        self.field("Этаж", "8", ".in-panel")
        self.field("Есть лифт", False, ".in-panel")
        self.field("Проводка", "complex", ".factors")
        self.shot("K17-factors-before")
        self.click("Сохранить и пересчитать", ".in-panel button")
        self.wait('[...document.querySelectorAll("[role=status]")].some(n => n.textContent.includes("Черновик плана готов"))', "Factor recomputation did not finish", TIMEOUT)

    def duration(self) -> None:
        if not any(r["id"] == "K17" and r["status"] == "done" for r in self.results):
            raise Skipped("Factors were not changed and recomputed in K17")
        self.schedule()
        self.notice = "Actual schedule after factor recomputation; before/after durations require the saved K17 responses"

    def home(self) -> None:
        self.settings()
        self.field("Старт рабочего дня", "home", 'dialog')
        self.shot("K19-home-settings")
        self.compute(settings=True)
        self.notice = "Storyboard fallback: all engineers start at home through the actual plan settings"

    def second_day(self) -> None:
        self.workspace("Планирование")
        if STAGE2_DAY:
            parsed = urlsplit(URL)
            self.browser.goto(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode({'day':STAGE2_DAY}), "")), wait_ms=500)
            self.wait('!!document.querySelector(".tr-project-open[aria-current=true]")', "Second-day project did not open", 45)
        else:
            self.select_project("Второй этап")
        self.settings()
        self.field("Цель", "min_distance", 'dialog')
        self.field("Старт рабочего дня", "existing", 'dialog')
        self.compute(settings=True)
        self.stage2 = True
        self.stage2_url = self.browser.eval("location.href")

    def emergency_road(self) -> None:
        if not self.stage2:
            raise Skipped("The stage2-demo project is unavailable")
        if not self.has(".scrub-ticks .tick.pending"):
            parsed = urlsplit(URL)
            self.browser.goto(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "day=stage2-demo", "")), wait_ms=500)
            self.wait('!!document.querySelector(".tr-project-open[aria-current=true]")', "Legacy emergency project did not open", 45)
            self.wait('!!document.querySelector(".tr-plan-new:not(:disabled)")', "Emergency data did not load", 45)
            before = self.plan_id()
            self.click("План")
            self.wait(f"!!new URL(location.href).searchParams.get('plan') && new URL(location.href).searchParams.get('plan') !== {json.dumps(before)} && !document.querySelector('[aria-busy=true]')", "Fresh emergency demonstration plan did not finish", TIMEOUT)
            self.notice = "Storyboard fallback: actual prepared S-U1/S-U2 events in the built-in product scenario"
        self.clock("09:05", "K21")

    def emergency_onsite(self) -> None:
        if not self.stage2:
            raise Skipped("The stage2-demo project is unavailable")
        self.clock("09:50", "K22")
        self.tab("Расписание")

    def recovery(self) -> None:
        if not self.stage2:
            raise Skipped("The controlled stage2-demo emergency scenario did not run")
        self.workspace("Планирование")
        if self.stage2_url:
            previous = self.browser.eval("location.href")
            self.browser.goto(self.stage2_url, wait_ms=500)
            self.workspace("Планирование")
            self.wait('!!document.querySelector(".an-tray")', "Kernel recovery plan did not open", 45)
            self.tab("Сдвинутые")
            self.wait("!!document.querySelector('[aria-label=\"Сдвинутые заявки\"] .rc-count')", "Shared recovery panel did not finish loading", 45)
            self.shot('K23-recovery-panel')
            self.browser.goto(previous, wait_ms=500)
            self.workspace("Планирование")
            self.wait('!!document.querySelector(".an-tray")', "Emergency plan did not reopen", 45)
        if self.browser.eval("new URL(location.href).searchParams.get('day')") == 'stage2-demo':
            self.open_order('S-A')
            self.wait('!!document.querySelector(".nearest")', "Recovery window did not load", 30)
            self.field("Изменение согласовано с клиентом", True, ".stage2-details")
            before = self.plan_id()
            if not self.browser.eval("[...document.querySelectorAll('.stage2-details button')].some(n => n.textContent.startsWith('Назначить на'))"):
                raise Skipped("The real displaced S-A order has no recovery offer today")
            self.click("Назначить на", ".stage2-details button", prefix=True)
            self.wait(f"new URL(location.href).searchParams.get('plan') !== {json.dumps(before)}", "Recovery did not produce an updated plan", 45)
            self.recovered = True
            self.notice = "Storyboard fallback: actual S-A recovery through the built-in product order card"
            return
        self.tab("Сдвинутые")
        self.wait(r'!!document.querySelector("[aria-label=\"Сдвинутые заявки\"]")', "Recovery panel did not load")
        if not self.has(".rc-order"):
            raise Skipped("The actual plan has no displaced orders to recover")
        self.click("Варианты", '[aria-label="Сдвинутые заявки"] button')
        self.wait('!document.querySelector(".rc-panel")?.textContent.includes("Загружаем окна сегодня")', "Recovery offers did not load", 45)
        if not self.has('.rc-order [aria-label="Ближайшее окно сегодня"] input'):
            raise Skipped("The displaced order has no available recovery window today")
        self.field("Согласовано", True, ".rc-order")
        self.shot("K23-offers")
        before = self.plan_id()
        self.click("Применить", ".rc-order button")
        self.wait(f"new URL(location.href).searchParams.get('plan') !== {json.dumps(before)}", "Recovery did not create an updated plan", 45)
        self.recovered = True

    def tomorrow(self) -> None:
        if not self.stage2:
            raise Skipped("The controlled stage2-demo emergency scenario did not run")
        self.workspace("Планирование")
        if self.browser.eval("new URL(location.href).searchParams.get('day')") == 'stage2-demo':
            self.open_order('S-B')
            self.field("Изменение согласовано с клиентом", True, ".stage2-details")
            self.click("Передать в очередь следующего дня", ".stage2-details button")
            self.wait("document.querySelector('.in-panel')?.textContent.includes('Очередь следующего дня')", "Tomorrow queue did not appear", 45)
            before = self.plan_id()
            self.shot('K24-before-reload')
            self.browser.send('Page.reload')
            self.wait('!!document.querySelector(".an-tray")', "Reload did not finish", 45)
            self.open_order('S-B')
            self.wait("document.querySelector('.in-panel')?.textContent.includes('Очередь следующего дня')", "Tomorrow queue was lost after reload", 45)
            if self.plan_id() != before:
                raise AssertionError('Reload changed the current plan')
            self.notice = "Storyboard fallback: actual next-day queue and reload in the built-in product order card"
            return
        self.tab("Сдвинутые")
        if not self.has(".rc-order"):
            raise Skipped("The actual plan has no displaced orders to recover")
        self.click("Варианты", '[aria-label="Сдвинутые заявки"] button')
        self.field("Согласовано", True, ".rc-order")
        self.click("Перенести на", ".rc-order button", prefix=True)
        self.wait(r'!!document.querySelector("[aria-label^=\"Очередь на \" ]")', "Tomorrow queue did not appear", 45)
        before = self.plan_id()
        self.shot("K24-before-reload")
        self.browser.send("Page.reload")
        self.wait(r'!!document.querySelector("[aria-label=\"Проекты и планы\"]")', "Reload did not finish", 45)
        self.tab("Сдвинутые")
        self.wait(r'!!document.querySelector("[aria-label^=\"Очередь на \" ]")', "Tomorrow queue was lost after reload", 45)
        if self.plan_id() != before:
            raise AssertionError("Reload changed the current plan")

    def engines(self) -> None:
        if self.initial_plan:
            self.open_initial()
        self.settings()
        choices = self.browser.eval("[...document.querySelectorAll('dialog label')].find(n => n.textContent.trim().startsWith('Движок'))?.querySelector('select')?.options.length || 0")
        if choices < 2:
            self.click("Закрыть", 'dialog button')
            raise Skipped("Only one enabled engine is available in plan settings")
        before = self.plan_id()
        alternative = self.browser.eval("(() => { const n = [...document.querySelectorAll('dialog label')].find(n => n.textContent.trim().startsWith('Движок')).querySelector('select'); return [...n.options].find(o => o.value && o.value !== n.value)?.value; })()")
        self.field("Движок", alternative, 'dialog')
        self.shot("K25-engine-settings")
        self.compute(settings=True)
        self.compare_plan(before)
        self.wait('!document.querySelector(".an-loading")', "Engine comparison did not load", 45)

    def transit(self) -> None:
        if self.initial_plan:
            self.open_initial()
        self.workspace("Планирование")
        self.tab("Инженеры")
        picked = self.browser.eval("(() => { const n = [...document.querySelectorAll('button.eng-row')].find(n => n.textContent.includes('обществен')); if (!n) return false; n.click(); return true; })()")
        if not picked:
            raise Skipped("No public-transport engineer is present in the current project")
        self.wait('!!document.querySelector(".in-panel [role=tabpanel]")', "Transit engineer inspector did not open")
        self.shot("K26-public-transport-engineer")
        if not any(word in self.browser.text(".in-panel").lower() for word in ("метро", "автобус", "пересадк")):
            raise Skipped("Public-transport engineer captured, but neither live transport nor the static metro/bus leg breakdown is exposed in this UI")
        self.notice = "Storyboard static-transit fallback: actual leg breakdown, without claiming a live vehicle feed"

    def parking(self) -> None:
        raise Skipped("Separate moving car and walking engineer trackers are not exposed in this UI")

    def field_app(self) -> None:
        self.workspace("Планирование")
        select = '.tr-plan.is-current button[aria-label="Выбрать к исполнению"]'
        if self.has(select):
            self.browser.click(select)
            if self.has('[role=alertdialog][aria-label="Смена плана"]'):
                self.click("Переключить план", '[role=alertdialog] button')
            self.wait("!!document.querySelector('.tr-plan.is-current [aria-label=\"Выбран к исполнению\"], .tr-plan.is-current [aria-label=\"Исполняется\"]')", "The plan was not selected for execution", 45)
        self.workspace("День")
        self.click("Исполнение", '[role=radio]')
        self.tab("События")
        self.wait(r'!!document.querySelector("[aria-label=\"Инженеры на связи\"]")', "Execution panel did not open")
        self.tab("Данные с поля")
        self.shot("K28-execution")
        self.tab("Инженеры")
        if not self.browser.click(".eng-row button, button.eng-row, .engineer-name"):
            raise Skipped("No engineer available for the field application link")
        if self.has('button[aria-label="Показать правую панель"]'):
            self.click("Показать правую панель", 'button[aria-label="Показать правую панель"]')
        self.wait('!!document.querySelector(".in-panel [role=tabpanel]")', "Selected engineer inspector did not load", 30)
        if not self.browser.wait_for("!!document.querySelector('[aria-label=\"Приложение инженера\"] a')", timeout_s=15):
            raise Skipped("Real execution and field data captured; the selected engineer's app link is not exposed by this build")
        link = self.browser.eval("document.querySelector('[aria-label=\"Приложение инженера\"] a')?.href")
        if not link:
            raise Skipped("Execution is real, but no engineer application link is available")
        self.shot("K28-dispatcher")
        self.browser.goto(link, wait_ms=500)
        self.wait('!!document.querySelector("button")', "Engineer application did not load", 30)
        departed = self.browser.eval("[...document.querySelectorAll('button')].find(n => n.textContent.trim() === 'Выехал' && !n.disabled)?.textContent || null")
        if departed:
            self.click("Выехал", "button")
            self.wait("[...document.querySelectorAll('button')].some(n => n.textContent.trim() === 'Прибыл' && !n.disabled)", "Departure did not enable the arrival action", 30)
        if not self.browser.click_text("Прибыл", "button"):
            self.shot("K28-engineer-app")
            self.browser.goto(URL, wait_ms=500)
            raise Skipped("No arrival action is rendered by the engineer-link page in this build; the real execution screen was captured separately")
        self.wait('!document.querySelector("button:disabled")', "Arrival status did not settle", 30)
        self.shot("K28-engineer-arrived")
        self.browser.goto(URL, wait_ms=500)
        self.workspace("День")
        self.click("Исполнение", '[role=radio]')
        self.tab("Данные с поля")
        self.wait('document.body.textContent.includes("На объекте") || document.body.textContent.includes("Прибыл") || document.body.textContent.includes("В работе")', "Dispatcher did not receive arrival status", 30)
        self.notice = "Captured real engineer and dispatcher states separately; assemble the split screen in editing"

    def baseline(self) -> None:
        self.workspace("Планирование")
        if self.initial_plan:
            self.open_initial()
        self.workspace("Анализ")
        self.wait(r'!!document.querySelector("[aria-label=\"Планы для сравнения\"]")', "Analysis did not open")
        self.field("План B", "baseline")
        self.wait('!document.querySelector(".an-loading") && !!document.querySelector(".an-picker")', "Baseline comparison did not load", 45)
        if not self.has(".cf") and self.legacy_url:
            self.browser.goto(self.legacy_url, wait_ms=500)
            self.workspace("Анализ")
            self.field("План B", "baseline")
            self.notice = "Storyboard fallback: actual baseline comparison for the built-in product plan; the imported kernel day has no baseline"
        self.wait('!!document.querySelector(".cf .cf-summary")', "No actual baseline comparison metrics were rendered", 45)

    def open_initial(self) -> None:
        parsed = urlsplit(URL)
        query = parse_qs(parsed.query)
        query['plan'] = [self.initial_plan]
        self.browser.goto(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query, doseq=True), "")), wait_ms=500)
        self.workspace("Планирование")
        self.wait('!!document.querySelector(".an-tray")', "Original plan did not reopen", 45)
        self.wait('!!document.querySelector(".tr-project.is-current .tr-plan-open")', "Original project's tree did not load", 30)
        self.browser.click(".tr-project.is-current .tr-more[aria-expanded=false]")
        self.wait('!!document.querySelector(".tr-plan-open[aria-current=true]")', "The opened plan was not visible in the plans tree", 30)

    def manual_control(self) -> None:
        self.workspace("Анализ")
        options = self.browser.eval("[...document.querySelectorAll('select[aria-label=\"План B\"] option')].map(n => ({value:n.value, text:n.textContent}))")
        manual = next((item for item in options if any(word in item['text'].lower() for word in ('факт', 'вручную'))), None)
        if manual is None:
            raise Skipped("No same-day manual-control plan in Analysis options: " + ", ".join(item['text'] for item in options))
        self.field("План B", manual['value'])
        self.wait('!document.querySelector(".an-loading")', "Manual comparison did not load", 45)

    def stress(self) -> None:
        if self.initial_plan:
            self.open_initial()
        self.compare_plan(None)
        if not self.has('[aria-label="Слабые места плана"]'):
            raise Skipped("The emergency-stress analysis section is not enabled for the actual kernel plan")
        self.click("Проверить авариями", '[aria-label="Слабые места плана"] button')
        self.wait('!!document.querySelector(".es-section .es-error, .es-grid, .es-section table")', "Emergency stress check did not finish", 420)
        if self.has('.es-section .es-error'):
            error = self.browser.text('.es-section .es-error')
            self.shot('K31-stress-rejected')
            if 'Запрос не подходит к схеме' in error:
                raise Skipped("The actual stress-check UI request was rejected by the API schema: " + error)
            raise AssertionError("Emergency stress check failed: " + error)
        self.notice = "Real emergency stress report captured; numerical montage and team card belong in editing"

    def strengths(self) -> None:
        self.stress()
        self.shot("K31-stress-analysis")
        raise Skipped("Real stress-analysis supplement captured; the storyboard strengths montage must be assembled in editing")

    def closing(self) -> None:
        raise Skipped("Editing frame: team card and future architecture diagram are not product screens")

    def frame(self, frame_id: str, slug: str, action) -> None:
        self.notice = ""
        started = time.monotonic()
        print(f"{frame_id} started: {slug}", flush=True)
        result = {"id": frame_id, "name": slug, "status": "done", "reason": ""}
        try:
            action()
            self.shot(f"{frame_id}-{slug}")
            result["screenshot"] = f"{frame_id}-{slug}.png"
            result["reason"] = self.notice
        except Skipped as error:
            result.update(status="skipped", reason=str(error))
        except Exception as error:
            result.update(status="failed", reason=str(error))
            try:
                self.shot(f"{frame_id}-failed")
            except Exception:
                pass
        result["elapsed_s"] = round(time.monotonic() - started, 2)
        result["plan_id"] = self.plan_id()
        if result["plan_id"]:
            snapshot = self.browser.eval("""(async () => {
                const args = {day_id:new URL(location.href).searchParams.get('day'), plan_id:new URL(location.href).searchParams.get('plan')};
                const response = await fetch('/api/queries/kernel.plan', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(args)});
                if (response.ok) return {source:'kernel.plan', body:await response.json()};
                const legacy = await fetch('/api/plans/' + args.plan_id);
                return {source:'legacy.plan', status:legacy.status, body:await legacy.json()};
            })()""")
            (OUT / f"{frame_id}-plan.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        self.results.append(result)
        evidence = self.browser.eval("({responses:window.__demoEvidence || [], calls:window.__demoCalls || [], comparison:Object.fromEntries([...document.querySelectorAll('.an-picker select')].map(n => [n.getAttribute('aria-label'), {value:n.value, text:n.selectedOptions[0]?.textContent}]))})")
        (OUT / f"{frame_id}-responses.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        self.browser.eval("window.__demoEvidence = []; window.__demoCalls = []")
        (OUT / "frames.json").write_text(json.dumps(self.results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{frame_id} {result['status']}: {slug}" + (f" ({result['reason']})" if result["reason"] else ""), flush=True)


FRAMES = (
    ("K01", "orders", "data"), ("K02", "strengths-intro", "montage"),
    ("K03", "settings", "choose"), ("K04", "compute", "planning"),
    ("K05", "routes", "routes"), ("K06", "explanation", "explanation"),
    ("K07", "schedule", "schedule"), ("K08", "manual-move", "manual"),
    ("K09", "undo", "undo"), ("K10", "cancel", "cancel"),
    ("K11", "events", "events"), ("K12", "feedback", "feedback"),
    ("K13", "engineer-rating", "rating"), ("K14", "rating-priority", "priority"),
    ("K15", "objective-comparison", "compare_objectives"), ("K16", "rating-explanation", "controlled_rating"),
    ("K17", "house-factors", "factors"), ("K18", "duration-schedule", "duration"),
    ("K19", "home-start", "home"), ("K20", "second-day", "second_day"),
    ("K21", "emergency-enroute", "emergency_road"), ("K22", "emergency-onsite", "emergency_onsite"),
    ("K23", "recover-today", "recovery"), ("K24", "tomorrow-reload", "tomorrow"),
    ("K25", "engines", "engines"), ("K26", "transit", "transit"),
    ("K27", "parking", "parking"), ("K28", "field-app", "field_app"),
    ("K29", "baseline-comparison", "baseline"), ("K30", "manual-comparison", "manual_control"),
    ("K31", "strengths", "strengths"), ("K32", "team-card", "closing"),
)


def prepare(url: str) -> str:
    """Import fresh real scenarios and freeze their operational clock at 08:00."""
    global STAGE2_DAY
    parsed = urlsplit(url)
    base = urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
    if parse_qs(parsed.query).get('day'):
        return url
    setup = {}
    for name in ("demo", "stage2-demo"):
        boundary = "demo-flow-upload"
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\nContent-Type: application/json\r\n\r\n\r\n--{boundary}--\r\n').encode()
        request = Request(base + "/api/imports/data-beeline.scenario-json", data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "X-Session": "demo-flow"})
        with urlopen(request, timeout=30) as response:
            operation = json.load(response)
        deadline = time.monotonic() + 60
        while operation['state'] == 'running' and time.monotonic() < deadline:
            time.sleep(0.25)
            with urlopen(Request(base + '/api/operations/' + operation['id'], headers={'X-Session':'demo-flow'}), timeout=30) as response:
                operation = json.load(response)
        if operation['state'] != 'done':
            raise RuntimeError(f"Scenario import failed: {operation}")
        committed = json.loads(operation['result'])
        day_id = committed['day_id']
        command = {"name":"kernel.clock", "day_id":day_id, "request_id":str(uuid4()), "args":{"at_s":28800}}
        request = Request(base + '/api/commands', data=json.dumps(command).encode(), headers={"Content-Type":"application/json", "X-Session":"demo-flow"})
        with urlopen(request, timeout=30) as response:
            clock = json.load(response)
        setup[name] = {"import":operation, "clock":clock, "day_id":day_id}
        print(f"Prepared {name}: {day_id}, clock 08:00", flush=True)
    STAGE2_DAY = setup['stage2-demo']['day_id']
    (OUT / 'setup.json').write_text(json.dumps(setup, ensure_ascii=False, indent=2), encoding='utf-8')
    return base + '/?' + urlencode({'day':setup['demo']['day_id']})


def run() -> int:
    global URL
    OUT.mkdir(parents=True, exist_ok=True)
    URL = prepare(URL)
    with Browser(width=1920, height=1080) as browser:
        browser.install_error_trap()
        browser.send("Page.addScriptToEvaluateOnNewDocument", source="""
            window.__demoEvidence = [];
            window.__demoCalls = [];
            const originalFetch = window.fetch;
            window.fetch = async (...args) => {
              window.__demoCalls.push({url:String(args[0]), method:args[1]?.method || 'GET', body:args[1]?.body || null});
              const response = await originalFetch(...args);
              const url = String(args[0]);
              if (url.includes('/api/')) {
                response.clone().json().then(body => {
                  window.__demoEvidence.push({url, status:response.status, body});
                }).catch(() => {});
              }
              return response;
            };
        """)
        flow = DemoFlow(browser)
        for frame_id, slug, method in FRAMES:
            flow.frame(frame_id, slug, getattr(flow, method))
        errors = browser.console_errors()
        (OUT / "console-errors.json").write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
    failed = sum(row["status"] == "failed" for row in flow.results)
    skipped = sum(row["status"] == "skipped" for row in flow.results)
    print(f"Frames: {len(flow.results) - failed - skipped} done, {skipped} skipped, {failed} failed. Output: {OUT.resolve()}")
    return 1 if failed or errors else 0


if __name__ == "__main__":
    sys.exit(run())
