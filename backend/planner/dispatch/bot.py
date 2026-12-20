"""Опциональный Telegram-адаптер. Токен и привязки доступны только серверу."""
import json
import os
import time
from datetime import datetime

import httpx

from .models import NOVOSIBIRSK, Day, Job
from .service import Store, mark

FAILURES = {"away": "Клиент отсутствует", "parts": "Нет запчасти", "access": "Нет доступа"}


def card(job: Job, failures=False):
    if failures:
        actions = FAILURES.items()
    elif job.status == "assigned":
        actions = [("accept", "Принял")]
    elif job.status == "accepted":
        actions = [("done", "Выполнил"), ("fail", "Не получилось")]
    else:
        actions = []
    text = f"№ {job.id} · {job.title}\n{job.address}\n{job.start}–{job.end}\n{job.note}".strip()
    if job.status in ("done", "deferred"):
        text += "\n" + ("Выполнено" if job.status == "done" else job.reason)
    elif failures:
        text += "\nЧто помешало?"
    return dict(text=text, reply_markup={"inline_keyboard": [
        [dict(text=label, callback_data=f"{job.ticket}:{code}")] for code, label in actions
    ]})


def resolve(day: Day, token: str, wid: str):
    if not day.demo and day.day == datetime.now(NOVOSIBIRSK).date():
        for job in day.jobs.values():
            if token and job.ticket == token and job.owner == wid:
                return job
    raise ValueError("Назначение устарело")


def handle(store: Store, update: dict, chats: dict, call):
    query = update.get("callback_query", {})
    message = query.get("message", update.get("message", {}))
    chat = str(message.get("chat", {}).get("id", ""))
    wid = chats.get(chat)
    if not wid or message.get("chat", {}).get("type") != "private":
        return
    if not query:
        day = store.apply()
        if not day.demo and day.day == datetime.now(NOVOSIBIRSK).date():
            active = [j for j in day.jobs.values() if j.owner == wid and j.status in ("assigned", "accepted")]
            if not active:
                call("sendMessage", chat_id=chat, text="На сегодня заявок нет")
            for job in active:
                call("sendMessage", chat_id=chat, **card(job))
        return
    token, _, action = query.get("data", "").partition(":")
    try:
        job = resolve(store.apply(), token, wid)
        if action != "fail":
            def change(day):
                current = resolve(day, token, wid)
                mark(day, current, wid, "fail" if action in FAILURES else action,
                     FAILURES.get(action, ""), "telegram")
            job = store.apply(change).jobs[job.id]
        call("answerCallbackQuery", callback_query_id=query["id"])
        call("editMessageText", chat_id=chat, message_id=message["message_id"], **card(job, action == "fail"))
    except ValueError:
        call("answerCallbackQuery", callback_query_id=query["id"], text="Заявка изменилась. Откройте /today")


def deliver(store: Store, bindings: dict, call):
    day = store.apply()
    if day.demo or day.day != datetime.now(NOVOSIBIRSK).date():
        return
    for job in day.jobs.values():
        if job.delivery != "queued" or job.status != "assigned":
            continue
        try:
            call("sendMessage", chat_id=bindings[job.owner], **card(job))
            delivery = "sent"
        except (KeyError, httpx.HTTPError):
            delivery = "failed"

        def receipt(current):
            item = resolve(current, job.ticket, job.owner)
            item.delivery = delivery
            current.record("delivery", "Доставлено в Telegram" if delivery == "sent" else "Ошибка доставки",
                           worker=item.owner, job=item.id, source="telegram")
        try:
            store.apply(receipt)
        except ValueError:
            continue


def main():
    token = os.environ["MITYA_BOT_TOKEN"]
    bindings = json.loads(os.environ["MITYA_CHATS"])
    chats = {str(v): k for k, v in bindings.items()}
    if not chats or len(chats) != len(bindings):
        raise SystemExit("Каждому мастеру нужен отдельный чат")
    store = Store()
    offset = 0
    with httpx.Client(timeout=12) as client:
        def call(method, **params):
            response = client.post(f"https://api.telegram.org/bot{token}/{method}", json=params)
            response.raise_for_status()
            return response.json()["result"]

        while True:
            try:
                deliver(store, bindings, call)
                for update in call("getUpdates", offset=offset, timeout=3,
                                   allowed_updates=["message", "callback_query"]):
                    try:
                        handle(store, update, chats, call)
                    finally:
                        offset = update["update_id"] + 1
            except httpx.HTTPError:
                print("Нет ответа Telegram. Повтор через 5 секунд", flush=True)
                time.sleep(5)


if __name__ == "__main__":
    main()
