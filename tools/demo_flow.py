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
        self.factor_plan: str | None = None
        self.move_parent: str | None = None
        self.manual_plan: str | None = None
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
        expression = (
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
        for _ in range(10):
            if self.browser.eval(expression):
                return
            self.browser.wait(200)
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
        self.browser.send("Page.bringToFront")
        if self.has(".leaflet-container"):
            self.browser.wait(400)
            self.wait("!document.querySelector('.leaflet-zoom-anim') && [...document.querySelectorAll('img.leaflet-tile-current')].every(n => n.complete && n.naturalWidth > 0)", "Visible map tiles did not finish loading", 30)
        self.browser.eval("Promise.race([document.fonts.ready, new Promise(resolve => setTimeout(resolve, 2000))])")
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
        if self.plan_id():
            self.wait("!!document.querySelector('.leaflet-container') && [...document.querySelectorAll('img.leaflet-tile')].filter(n => n.complete && n.naturalWidth > 0).length >= 8", "Map did not finish loading before settings", 45)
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
            f'(new URL(location.href).searchParams.get("plan") !== {json.dumps(before)} || '
            '[...document.querySelectorAll("[role=status]")].some(n => n.textContent.includes("План готов")))',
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

    def kernel_request(self, path: str, payload: dict | None = None) -> dict:
        options = "{headers:{'X-Session':sessionStorage.getItem('kernel-session') || 'demo-flow'}}" if payload is None else "{method:'POST',headers:{'Content-Type':'application/json','X-Session':sessionStorage.getItem('kernel-session') || 'demo-flow'},body:JSON.stringify(" + json.dumps(payload, ensure_ascii=False) + ")}"
        return self.browser.eval("(async () => { const response = await fetch(" + json.dumps(path) + ", " + options + "); return {status:response.status, body:await response.json()}; })()")

    def kernel_preset(self, index: int, source_frame: str, at: int) -> None:
        day_id = self.browser.eval("new URL(location.href).searchParams.get('day')")
        plan_id = self.plan_id()
        day = self.kernel_request('/api/queries/kernel.day', {'day_id': day_id})
        if day['status'] != 200:
            raise Skipped(f"Kernel day unavailable for preset {index}: {day['body']}")
        event_id = f'data-beeline.preset-{index}'
        if any(event['id'] == event_id for event in day['body']['events']):
            selected = day['body']['plan']
            if selected is None:
                raise Skipped(f"Preset {index} fired on the day clock, but no execution plan was selected")
            parsed = urlsplit(URL)
            self.browser.goto(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode({'day': day_id, 'plan': selected['id']}), '')), wait_ms=500)
            self.wait('!!document.querySelector(".an-tray")', "Kernel event plan did not open", 45)
            return
        current = self.kernel_request('/api/queries/kernel.plan', {'day_id': day_id, 'plan_id': plan_id})
        if current['status'] != 200:
            raise Skipped(f"Kernel plan unavailable for preset {index}: {current['body']}")
        version = current['body']['plan']['version']
        fired = self.kernel_request('/api/commands', {'name': 'data-beeline.fire-preset', 'day_id': day_id, 'args': {'index': index}, 'request_id': uuid4().hex})
        if fired['status'] != 200:
            raise Skipped(f"Existing scenario preset {index} was rejected: {fired['body']}")
        calls = json.loads((OUT / f'{source_frame}-responses.json').read_text(encoding='utf-8'))['calls']
        original = next((json.loads(call['body']) for call in calls if call['url'].endswith('/operations/kernel.compute')), None)
        if original is None:
            raise Skipped(f"K{source_frame} kernel compute settings were not captured")
        args = original['args']
        args['settings']['kernel']['from_scratch'] = False
        args['events'] = [event_id]
        started = self.kernel_request('/api/operations/kernel.compute', {'name': 'kernel.compute', 'day_id': day_id, 'plan_id': plan_id, 'expected_version': version, 'at': at, 'args': args, 'request_id': uuid4().hex})
        if started['status'] != 200:
            raise Skipped(f"Kernel preset {index} recomputation was rejected: {started['body']}")
        operation = started['body']
        deadline = time.monotonic() + TIMEOUT
        while operation['state'] == 'running' and time.monotonic() < deadline:
            self.browser.wait(500)
            operation = self.kernel_request('/api/operations/' + operation['id'])['body']
        if operation['state'] != 'done':
            raise Skipped(f"Kernel preset {index} recomputation ended {operation['state']}: {operation['message']}")
        committed = json.loads(operation['result'])
        selected = self.kernel_request('/api/commands', {'name': 'kernel.select', 'day_id': day_id, 'plan_id': committed['plan_id'], 'expected_version': committed['version'], 'request_id': uuid4().hex})
        if selected['status'] != 200:
            raise Skipped(f"Kernel preset {index} plan could not be selected: {selected['body']}")
        parsed = urlsplit(URL)
        self.browser.goto(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode({'day': day_id, 'plan': committed['plan_id']}), '')), wait_ms=500)
        self.wait('!!document.querySelector(".an-tray")', "Kernel event plan did not open", 45)

    def select_current(self) -> None:
        day_id = self.browser.eval("new URL(location.href).searchParams.get('day')")
        plan_id = self.plan_id()
        current = self.kernel_request('/api/queries/kernel.plan', {'day_id': day_id, 'plan_id': plan_id})
        if current['status'] != 200:
            raise Skipped("Current kernel plan cannot be selected: " + str(current['body']))
        selected = self.kernel_request('/api/commands', {'name': 'kernel.select', 'day_id': day_id, 'plan_id': plan_id, 'expected_version': current['body']['plan']['version'], 'request_id': uuid4().hex})
        if selected['status'] != 200:
            raise Skipped("Current kernel plan selection was rejected: " + str(selected['body']))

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
            self.wait("(window.__demoCalls || []).some(e => e.url.includes('/api/commands') && e.body && (() => { const call = JSON.parse(e.body); return call.name === 'kernel.clock' && call.args?.at_s === " + str((hour * 60 + minute) * 60) + "; })()) && (window.__demoEvidence || []).some(e => e.url.includes('/api/commands') && e.status === 200)", "Kernel day clock did not commit", 45)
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
        self.browser.goto(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "day=demo", "")), wait_ms=500)
        self.wait(r'!!document.querySelector("[aria-label=\"Проекты и планы\"]")', "Project tree did not load", 45)
        self.wait('!!document.querySelector(".tr-project-open[aria-current=true]")', "Current project did not load")
        self.tab("Заявки")
        self.wait('!!document.querySelector(".ls-table tbody .ls-row")', "Built-in demo orders did not load", 45)
        self.notice = "Source orders are shown in the built-in demo before the imported kernel day is planned"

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
        self.disclosures()
        self.browser.click('.job-transfer-trigger[aria-expanded=false]')
        self.wait('!!document.querySelector(".cand-list, .cands .note.bad")', "Kernel candidates did not settle", 30)
        if self.has('.cands .note.bad'):
            raise Skipped("Kernel candidates unavailable: " + self.browser.text('.cands .note.bad'))
        self.candidate = self.browser.eval("document.querySelector('.cand.ok .cand-name')?.textContent || null")
        if not self.has(".checks"):
            self.shot("K06-kernel-inspector")
            raise Skipped("The current kernel inspector shows assignment and candidates, but no assignment-check section")

    def schedule(self) -> None:
        self.workspace("Планирование")
        self.tab("Расписание")
        self.wait('!!document.querySelector("[draggable=true][role=button]")', "Schedule has no draggable visits")
        if self.has('button[aria-label="Скрыть правую панель"]'):
            self.click("Скрыть правую панель", 'button[aria-label="Скрыть правую панель"]')

    def manual(self) -> None:
        if not self.candidate:
            self.tab("Заявки")
            ids = self.browser.eval("[...document.querySelectorAll('[aria-label^=\"Выбрать заявку \" ]')].map(n => n.getAttribute('aria-label').slice(15)).slice(-12)")
            for order_id in ids:
                self.open_order(order_id)
                self.browser.click('.job-transfer-trigger[aria-expanded=false]')
                if not self.browser.wait_for('!!document.querySelector(".cand-list, .cands .note.bad")', timeout_s=5):
                    continue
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
            self.browser.eval("document.querySelector('.shell-header, header')?.dispatchEvent(new MouseEvent('mousemove', {bubbles:true}))")
            self.wait('!!document.querySelector(".drop-card.done, .drop-card.error")', "Schedule drop produced no result", 45)
            if self.has(".drop-card.error"):
                errors.append(self.browser.text(".drop-card.error"))
                self.shot(f"K08-refused-{target_index + 1}")
                self.click("Закрыть", ".drop-card button")
                continue
            self.wait("(window.__demoEvidence || []).some(e => e.url.includes('/api/commands') && e.status === 200 && e.body?.version > 1)", "Kernel manual move was not committed", 45)
            self.moved = True
            self.manual_plan = self.plan_id() if self.plan_id() != self.move_parent else None
            return
        raise Skipped("Actual schedule drag attempts were refused: " + "; ".join(errors))

    def undo(self) -> None:
        if not self.moved:
            raise Skipped("The preceding manual move was not applied")
        self.browser.send("Input.dispatchKeyEvent", type="keyDown", key="z", code="KeyZ", modifiers=2, windowsVirtualKeyCode=90)
        self.browser.send("Input.dispatchKeyEvent", type="keyUp", key="z", code="KeyZ", modifiers=2, windowsVirtualKeyCode=90)
        if not self.browser.wait_for("(window.__demoCalls || []).some(e => e.url.includes('/api/commands') && e.body?.includes('kernel.undo'))", timeout_s=10):
            raise Skipped("Ctrl+Z did not offer kernel.undo for this in-place manual edit")
        self.wait("(window.__demoEvidence || []).some(e => e.url.includes('/api/commands'))", "kernel.undo returned no response", 45)
        response = self.browser.eval("(window.__demoEvidence || []).filter(e => e.url.includes('/api/commands')).at(-1)")
        if response['status'] != 200:
            raise Skipped("kernel.undo was rejected by the current plan: " + str(response['body']))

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
        self.settings()
        self.compute(settings=True)
        self.select_current()
        self.clock("11:10", "K10")
        self.kernel_preset(1, 'K04', 670)
        self.notice = "Existing demo cancellation preset fired and recomputed by the kernel at 11:10"


    def events(self) -> None:
        self.clock("12:30", "K11-urgent")
        self.kernel_preset(0, 'K04', 750)
        self.shot('K11-urgent-kernel')
        self.clock("13:00", "K11-unavailable")
        self.kernel_preset(2, 'K04', 780)
        self.notice = "Existing demo emergency and engineer-unavailable presets fired and recomputed by the kernel"

    def feedback(self) -> None:
        self.workspace("День")
        self.open_order()
        if not self.browser.eval("[...document.querySelectorAll('.in-panel summary')].some(n => n.textContent === 'Отзыв клиента')"):
            raise Skipped("Current kernel order card exposes no customer-feedback section")
        self.click("Отзыв клиента", "summary")
        if not self.browser.eval("!!document.querySelector('[aria-label=\"Оценка клиента\"] button:not(:disabled)')"):
            raise Skipped("Current kernel order has no completed visit eligible for customer feedback")
        self.click("5 из 5", '[aria-label="Оценка клиента"] button')
        self.click("Подтвердить выполнение и сохранить отзыв")
        if not self.browser.wait_for('!!document.querySelector(".stage2-details [role=status], .stage2-details [role=alert]")', timeout_s=15):
            raise Skipped("Customer-feedback action showed no saved result for this kernel order")
        if self.has('.stage2-details [role=alert]'):
            raise Skipped("Customer feedback was rejected for the current kernel order: " + self.browser.text('.stage2-details [role=alert]'))
        notice = self.browser.eval("[...document.querySelectorAll('.stage2-details [role=status]')].find(n => n.textContent.startsWith('Оценка сохранена: '))?.textContent || ''")
        self.engineer = notice.partition(": ")[2]

    def rating(self) -> None:
        self.tab("Инженеры")
        if not self.engineer:
            self.wait("[...document.querySelectorAll('button.eng-row')].some(n => n.textContent.includes('Оценка'))", "Engineer ratings did not load", 30)
            self.engineer = self.browser.eval("[...document.querySelectorAll('button.eng-row')].find(n => /Оценка\\s+\\d+[.,]\\d+/.test(n.textContent))?.querySelector('.eng-name-text')?.textContent || null")
            if not self.engineer:
                raise Skipped("Current kernel plan exposes no engineer with a recorded customer rating")
            self.notice = "Existing customer rating and history for a current kernel engineer"
        else:
            self.notice = "Customer rating and history for the engineer rated in K12"
        self.click(self.engineer, "button.eng-row", prefix=True)
        if self.has('button[aria-label="Показать правую панель"]'):
            self.click("Показать правую панель", 'button[aria-label="Показать правую панель"]')
        self.wait('!!document.querySelector(".in-panel [role=tabpanel]")', "Engineer inspector did not open")
        self.wait("document.querySelector('.in-panel .stage2-details')?.textContent.includes('Оценка')", "Engineer rating did not load")
        if "Оценка" not in self.browser.text(".in-panel"):
            raise Skipped("Selected engineer has no visible customer rating")

    def priority(self) -> None:
        self.browser.goto(URL, wait_ms=500)
        self.workspace("Планирование")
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
        self.workspace("Планирование")
        self.tab("Инженеры")
        self.wait("[...document.querySelectorAll('button.eng-row')].some(n => n.textContent.includes('Оценка'))", "Engineer ratings did not load", 30)
        ratings = self.browser.eval("Object.fromEntries([...document.querySelectorAll('button.eng-row')].map(row => [row.querySelector('.eng-name-text')?.textContent.trim(), Number(row.textContent.match(/Оценка\\s+(\\d+[.,]\\d+)/)?.[1].replace(',', '.')) || 0]))")
        self.tab("Заявки")
        order_ids = self.browser.eval("[...document.querySelectorAll('[aria-label^=\"Выбрать заявку \"]')].map(n => n.getAttribute('aria-label').slice(15))")
        for order_id in order_ids:
            self.open_order(order_id)
            self.browser.click('.job-transfer-trigger[aria-expanded=false]')
            if not self.browser.wait_for('!!document.querySelector(".cand-list, .cands .note.bad")', timeout_s=5):
                continue
            self.disclosures()
            found = self.browser.eval("""(() => {
                const assigned = document.querySelector('.status-main button, .status-main .engineer-name')?.textContent.trim();
                const score = text => Number(text?.match(/Оценка\\s+(\\d+[.,]\\d+)/)?.[1].replace(',', '.')) || 0;
                const current = ASSIGNED_RATINGS[assigned];
                if (!assigned || !current) return false;
                return [...document.querySelectorAll('.cand.no')].some(row => {
                    const reason = row.querySelector('.cand-reason')?.textContent || '';
                    return score(row.querySelector('.cand-rating')?.textContent) > current && /окн|врем|маршрут/.test(reason);
                });
            })()""".replace("ASSIGNED_RATINGS", json.dumps(ratings, ensure_ascii=False)))
            if found:
                self.notice = "Current kernel candidates show a higher-rated engineer blocked by the customer window or route timing"
                return
        raise Skipped("No current kernel order shows a higher-rated candidate blocked by its window or route timing")

    def factors(self) -> None:
        self.workspace("Планирование")
        self.tab("Заявки")
        order_ids = self.browser.eval("[...document.querySelectorAll('.ls-row:not(.unplaced)')].map(n => n.getAttribute('aria-label')?.slice(15)).filter(Boolean)")
        for order_id in order_ids:
            self.open_order(order_id)
            if self.has('.status-block.ok'):
                break
        if not self.has('.status-block.ok'):
            raise Skipped("No assigned future order is available for the house-factors scene")
        if not self.browser.eval("[...document.querySelectorAll('.in-panel summary')].some(n => n.textContent === 'Характеристики дома')"):
            self.shot("K17-kernel-factors-unavailable")
            raise Skipped("Current kernel order inspector exposes only the legacy complexity editor, which rejects this kernel plan ID")
        self.click("Характеристики дома", "summary")
        self.field("Этаж", "8", ".in-panel")
        self.field("Есть лифт", False, ".in-panel")
        self.field("Проводка", "complex", ".factors")
        self.shot("K17-factors-before")
        self.click("Сохранить и пересчитать", ".in-panel button")
        self.wait('[...document.querySelectorAll("[role=status]")].some(n => n.textContent.includes("Черновик плана готов"))', "Factor recomputation did not finish", TIMEOUT)
        self.wait("(window.__demoEvidence || []).some(e => e.url.includes('/api/operations/') && e.body?.state === 'done' && e.body?.kind === 'kernel.compute')", "Factor draft response was not captured", 30)
        self.factor_plan = self.browser.eval("(() => { const done = (window.__demoEvidence || []).filter(e => e.url.includes('/api/operations/') && e.body?.state === 'done' && e.body?.kind === 'kernel.compute'); return done.length ? JSON.parse(done.at(-1).body.result).plan_id : null; })()")
        if not self.factor_plan:
            raise Skipped("Factor editor reported a draft, but its completed kernel plan was not returned")

    def duration(self) -> None:
        if not self.factor_plan:
            raise Skipped("K17 did not return a recomputed kernel plan")
        parsed = urlsplit(URL)
        query = parse_qs(parsed.query)
        query['plan'] = [self.factor_plan]
        self.browser.goto(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query, doseq=True), "")), wait_ms=500)
        self.schedule()
        self.wait(f"new URL(location.href).searchParams.get('plan') === {json.dumps(self.factor_plan)}", "Recomputed factor plan did not open")
        self.notice = "Schedule of the actual kernel draft returned by K17 factor recomputation"

    def home(self) -> None:
        self.settings()
        self.field("Старт рабочего дня", "home", 'dialog')
        self.shot("K19-home-settings")
        self.compute(settings=True)
        self.notice = "The current kernel settings select home as the start for all engineers"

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
        self.settings()
        self.compute(settings=True)
        self.select_current()
        self.clock("09:05", "K21")
        self.kernel_preset(0, 'K20', 545)
        self.notice = "Existing stage2-demo first emergency preset fired and recomputed by the kernel at 09:05"

    def emergency_onsite(self) -> None:
        if not self.stage2:
            raise Skipped("The stage2-demo project is unavailable")
        self.clock("09:50", "K22")
        self.kernel_preset(1, 'K20', 590)
        self.tab("Расписание")
        self.notice = "Existing stage2-demo second emergency preset fired and recomputed by the kernel at 09:50"

    def recovery(self) -> None:
        if not self.stage2:
            raise Skipped("The controlled stage2-demo emergency scenario did not run")
        self.workspace("Планирование")
        self.tab("Сдвинутые")
        self.wait(r'!!document.querySelector("[aria-label=\"Сдвинутые заявки\"] .rc-count")', "Kernel recovery panel did not load", 45)
        if not self.has(".rc-order"):
            raise Skipped("The current kernel plan has no displaced orders in the recovery panel")
        count = self.browser.eval("document.querySelectorAll('.rc-order').length")
        for index in range(count):
            if not self.browser.eval(f"document.querySelectorAll('.rc-order')[{index}]?.querySelector('.rc-expand')?.getAttribute('aria-expanded') === 'true'"):
                self.browser.click(".rc-order .rc-expand", index)
            self.wait(f"!!document.querySelectorAll('.rc-order')[{index}]?.querySelector('.rc-option')", "Recovery options did not open")
            self.wait(f"!document.querySelectorAll('.rc-order')[{index}]?.textContent.includes('Загружаем окна сегодня')", "Recovery offers did not settle", 45)
            if self.browser.eval(f"!!document.querySelectorAll('.rc-order')[{index}]?.querySelector('.rc-choices input')"):
                self.field("Согласовано", True, f".rc-order:nth-child({index + 1})")
                self.shot("K23-offers")
                self.click("Применить", f".rc-order:nth-child({index + 1}) button")
                self.wait("(window.__demoCalls || []).some(e => e.url.includes('/api/commands') && e.body?.includes('recommendations.today')) && (window.__demoEvidence || []).some(e => e.url.includes('/api/commands') && e.status === 200)", "Kernel recovery was not committed", 45)
                self.recovered = True
                return
        raise Skipped("Kernel recovery checked every displaced order; none has an available window today")

    def tomorrow(self) -> None:
        if not self.stage2:
            raise Skipped("The controlled stage2-demo emergency scenario did not run")
        self.workspace("Планирование")
        self.tab("Сдвинутые")
        if not self.has(".rc-order"):
            raise Skipped("The current kernel plan has no displaced order for tomorrow's queue")
        count = self.browser.eval("document.querySelectorAll('.rc-order').length")
        target = None
        for index in range(count):
            if not self.browser.eval(f"document.querySelectorAll('.rc-order')[{index}]?.querySelector('.rc-expand')?.getAttribute('aria-expanded') === 'true'"):
                self.browser.click(".rc-order .rc-expand", index)
            self.wait(f"!!document.querySelectorAll('.rc-order')[{index}]?.querySelector('.rc-option')", "Recovery options did not open")
            if self.browser.eval(f"!!document.querySelectorAll('.rc-order')[{index}]?.querySelector('.rc-agreed input')"):
                target = f".rc-order:nth-child({index + 1})"
                break
        if target is None:
            raise Skipped("Kernel recovery inspected every displaced order; none is eligible for tomorrow's queue")
        self.field("Согласовано", True, target)
        self.click("Перенести на", target + " button", prefix=True)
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
        self.settings()
        self.field("Строить с нуля", True, 'dialog')
        self.compute(settings=True)
        self.tab("Инженеры")
        assigned = self.browser.eval("[...document.querySelectorAll('button.eng-row')].find(n => Number.parseInt(n.querySelector('.eng-visits')?.textContent || '0', 10) > 0)?.querySelector('.eng-name-text')?.textContent || null")
        if not assigned:
            raise Skipped("The current kernel plan has no engineer with assigned visits")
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
        selected = self.browser.eval("(() => { const row = [...document.querySelectorAll('button.eng-row')].find(n => n.querySelector('.eng-name-text')?.textContent === " + json.dumps(assigned) + "); if (!row) return false; row.click(); return true; })()")
        if not selected:
            raise Skipped("Assigned engineer is missing from the Day engineer list: " + assigned)
        if self.has('button[aria-label="Показать правую панель"]'):
            self.click("Показать правую панель", 'button[aria-label="Показать правую панель"]')
        self.wait('!!document.querySelector(".in-panel [role=tabpanel] .el-section")', "Engineer link section did not load", 30)
        self.click("Выдать ссылку", '.el-section button')
        self.wait("!!document.querySelector('.el-section a.el-url, .el-section [role=alert]')", "Engineer link issue did not settle", 30)
        if self.has('.el-section [role=alert]'):
            raise Skipped("Engineer link issue was rejected: " + self.browser.text('.el-section [role=alert]'))
        link = self.browser.eval("document.querySelector('[aria-label=\"Приложение инженера\"] a')?.href")
        if not link:
            raise Skipped("Engineer link command returned no application URL")
        self.shot("K28-dispatcher")
        dispatcher = self.browser.eval("location.href")
        linked = urlsplit(link)
        linked_query = parse_qs(linked.query)
        linked_query['day'] = [self.browser.eval("new URL(location.href).searchParams.get('day')")]
        link = urlunsplit((linked.scheme, linked.netloc, linked.path, urlencode(linked_query, doseq=True), linked.fragment))
        try:
            self.browser.viewport(390, 844, mobile=True)
            self.browser.goto(link, wait_ms=500)
            if not self.browser.wait_for('!!document.querySelector(".ea-primary, .ea-empty, .ea-notice, .ea-stage [role=alert]")', timeout_s=30):
                raise Skipped("Engineer application did not render a route or status")
            if not self.has('.ea-primary'):
                raise Skipped("Engineer application has no route action: " + self.browser.text('.ea-stage'))
            self.shot("K28-engineer-app")
            if not self.browser.wait_for("document.querySelector('.ea-primary-name')?.textContent === 'Выехал' && !document.querySelector('.ea-primary').disabled", timeout_s=30):
                raise Skipped("Engineer application did not offer an enabled departure action")
            self.browser.click('.ea-primary')
            if not self.browser.wait_for("document.querySelector('.ea-primary-name')?.textContent === 'Прибыл' && !document.querySelector('.ea-primary').disabled", timeout_s=30):
                raise Skipped("Departure was sent, but engineer application did not offer an enabled arrival action")
            self.shot("K28-engineer-departed")
            self.browser.click('.ea-primary')
            if not self.browser.wait_for("[...document.querySelectorAll('.ea-track-item')].some(n => n.textContent.includes('Прибыл') && n.classList.contains('ea-track-done'))", timeout_s=30):
                raise Skipped("Arrival was sent, but no confirmed arrival appears in the engineer application")
            self.shot("K28-engineer-arrived")
            mobile = self.browser.eval("({calls:(window.__demoCalls || []).filter(e => e.url.includes('/api/commands')), responses:(window.__demoEvidence || []).filter(e => e.url.includes('/api/commands'))})")
            (OUT / "K28-mobile-responses.json").write_text(json.dumps(mobile, ensure_ascii=False, indent=2), encoding="utf-8")
        finally:
            self.browser.viewport(1920, 1080)
            self.browser.goto(dispatcher, wait_ms=500)
        self.workspace("День")
        self.click("Исполнение", '[role=radio]')
        self.tab("Данные с поля")
        self.wait('!!document.querySelector(".fd-table tbody tr")', "Dispatcher field-data table did not load", 30)
        self.shot("K28-dispatcher-after-arrival")
        row = self.browser.eval("[...document.querySelectorAll('.fd-table tbody tr')].find(n => n.textContent.includes(" + json.dumps(assigned) + "))?.textContent || ''")
        self.notice = "Real issued link opened with this day selected in its URL because the issued URL omitted day; mobile departure and arrival were accepted; dispatcher Field Data shows: " + row.strip()

    def baseline(self) -> None:
        if not self.initial_plan:
            raise Skipped("The original kernel plan is unavailable for baseline comparison")
        self.open_initial()
        self.settings()
        baseline = self.browser.eval("[...document.querySelectorAll('dialog select')].flatMap(n => [...n.options]).find(n => n.value.startsWith('engine-baseline'))?.value || null")
        if not baseline:
            self.click("Закрыть", 'dialog button')
            raise Skipped("The current kernel engine settings do not expose engine-baseline")
        self.field("Движок", baseline, 'dialog')
        self.compute(settings=True)
        self.compare_plan(self.initial_plan)
        self.wait('!!document.querySelector(".cf .cf-summary")', "Kernel baseline engine comparison did not load", 45)
        self.notice = "Current kernel baseline-engine plan compared with the K04 plan"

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
        manual = next((item for item in options if item['value'] == self.manual_plan), None)
        if manual is None:
            manual = next((item for item in options if any(word in item['text'].lower() for word in ('факт', 'вручную', 'ручная правка'))), None)
        if manual is None:
            raise Skipped("The current Analysis options contain no saved manual plan: " + ", ".join(item['text'] for item in options))
        self.field("План B", manual['value'])
        self.wait('!document.querySelector(".an-loading") && !!document.querySelector(".cf .cf-summary")', "Manual plan comparison did not load", 45)
        self.notice = "Analysis compares the current kernel plan with the saved manual edit from K08"

    def stress(self) -> None:
        self.workspace("Планирование")
        self.settings()
        self.compute(settings=True)
        self.select_current()
        self.compare_plan(None)
        if not self.has('[aria-label="Слабые места плана"]'):
            raise Skipped("The emergency-stress analysis section is not enabled for the actual kernel plan")
        self.click("Проверить авариями", '[aria-label="Слабые места плана"] button')
        if not self.browser.wait_for('!!document.querySelector(".es-section .es-error, .es-grid, .es-section table")', timeout_s=420):
            self.shot('K31-stress-still-running')
            raise Skipped("The current emergency stress operation remained in progress after 420 seconds")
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
        if self.browser.width != 1920:
            self.browser.viewport(1920, 1080)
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
    """Import fresh scenarios at their initial clock."""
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
        setup[name] = {"import":operation, "day_id":day_id}
        print(f"Prepared {name}: {day_id}, clock 00:00", flush=True)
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
