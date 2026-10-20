import contextlib
import json
import socket
import threading
import time
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from planner.plugins.engine_external import HttpEngine
from tests.plugins.engine_external.fake_vrp import answer
from tests.plugins.engine_external.test_engine import reason, toy, view

GREEDY = {"e1": ("o1", "o2", "o3"), "e2": ()}
PATIENCE_S = 15


@dataclass
class Silent:
    """Сервер, который принимает соединение и молчит до конца теста."""

    url: str
    accepted: threading.Event
    release: threading.Event


class Solver(BaseHTTPRequestHandler):
    """Сервер решателя: режим это первая часть пути, ход двумя строками NDJSON в ответе chunked."""

    protocol_version = "HTTP/1.1"

    def do_POST(self):
        self.close_connection = True
        mode = self.path.strip("/").split("/")[0]
        closing = mode.endswith("-close")
        mode = mode.removesuffix("-close")
        instance = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if mode == "broken":
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.framed = mode != "unframed"
        self.send_response(200)
        if closing:
            self.send_header("Connection", "close")
        if self.framed:
            self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        self.server.headers.set()
        if mode == "flood":
            with contextlib.suppress(OSError):
                self.chunk(b"{" + b"a" * (17 << 20))
        if mode in ("stall", "flood"):
            self.server.release.wait()
            return
        empty, greedy = {**answer(instance, "greedy"), "routes": {}}, json.dumps(answer(instance, "greedy"))
        self.chunk(f"{json.dumps(empty)}\n".encode())
        if mode == "torn":
            self.wfile.write(b"ff\r\n{")
        if mode in ("crash", "torn"):
            return
        self.chunk(f"{greedy}\n".encode())
        if mode == "cut":
            self.chunk(greedy[: len(greedy) // 2].encode())
            self.server.release.wait()
            return
        if mode == "wait":
            self.wait()
            return
        self.chunk(b"")

    def chunk(self, data):
        self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data) if self.framed else data)

    def wait(self):
        try:
            while not self.server.release.is_set():
                self.chunk(b"\n")
                self.server.release.wait(0.05)
        except OSError:
            self.server.closed.set()

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    running = ThreadingHTTPServer(("127.0.0.1", 0), Solver)
    running.block_on_close = False
    running.url = f"http://127.0.0.1:{running.server_port}"
    running.release = threading.Event()
    running.closed = threading.Event()
    running.headers = threading.Event()
    threading.Thread(target=running.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    yield running
    running.release.set()
    running.shutdown()
    running.server_close()


def solve(url, progress=lambda _: None, **settings):
    return HttpEngine().solve(toy(), progress, view(url=url, **settings))


def test_the_server_streams_progress_and_its_last_line_is_the_answer(server):
    seen = []

    solution = solve(f"{server.url}/greedy/", seen.append)

    assert solution.routes == GREEDY
    assert [item.routes for item in seen] == [{}, GREEDY]


def test_an_error_status_raises_a_reason_for_the_kernel(server):
    with pytest.raises(ValueError) as error:
        solve(f"{server.url}/broken")

    assert reason(error) == ("engine-external.http", {"status": 500})


def test_cancel_closes_the_connection_and_keeps_the_best_line(server):
    cancel = threading.Event()

    def progress(solution):
        if solution.routes:
            cancel.set()

    solution = HttpEngine().solve(toy(), progress, replace(view(url=f"{server.url}/wait"), cancel=cancel))

    assert solution.routes == GREEDY
    assert server.closed.wait(PATIENCE_S)


def test_cancel_in_the_middle_of_a_line_keeps_the_best_line(server):
    cancel = threading.Event()

    def progress(solution):
        if solution.routes:
            cancel.set()

    solution = HttpEngine().solve(toy(), progress, replace(view(url=f"{server.url}/cut"), cancel=cancel))

    assert solution.routes == GREEDY


@pytest.mark.parametrize("mode", ["wait", "cut", "stall"])
def test_cancel_after_connection_close_headers_interrupts_the_body(server, mode):
    cancel = threading.Event()
    released = threading.Timer(3, server.release.set)
    released.start()

    def progress(solution):
        if solution.routes:
            cancel.set()

    def cancel_silence():
        if server.headers.wait(PATIENCE_S):
            time.sleep(0.1)
            cancel.set()

    if mode == "stall":
        threading.Thread(target=cancel_silence, daemon=True).start()
    started = time.monotonic()
    settings = replace(view(url=f"{server.url}/{mode}-close"), cancel=cancel)
    try:
        if mode == "stall":
            with pytest.raises(ValueError) as error:
                HttpEngine().solve(toy(), progress, settings)
            assert reason(error) == ("engine-external.no-answer", {})
        else:
            assert HttpEngine().solve(toy(), progress, settings).routes == GREEDY
    finally:
        released.cancel()
        server.release.set()

    assert time.monotonic() - started < 2


@pytest.mark.parametrize("mode", ["wait", "cut", "stall"])
def test_deadline_after_connection_close_headers_interrupts_the_body(server, mode):
    released = threading.Timer(3, server.release.set)
    released.start()
    started = time.monotonic()
    try:
        with pytest.raises(ValueError) as error:
            solve(f"{server.url}/{mode}-close", time_cap_s=1, exit_margin_s=0)
    finally:
        released.cancel()
        server.release.set()

    assert reason(error) == ("engine-external.timeout", {"seconds": 1})
    assert time.monotonic() - started < 2.5


def test_a_line_cut_by_the_timeout_is_not_a_wrong_answer(server):
    with pytest.raises(ValueError) as error:
        solve(f"{server.url}/cut", time_cap_s=1, exit_margin_s=0)

    assert reason(error) == ("engine-external.timeout", {"seconds": 1})


@pytest.mark.parametrize("mode", ["crash", "torn", "unframed"])
def test_a_stream_without_its_http_end_is_not_an_answer(server, mode):
    with pytest.raises(ValueError) as error:
        solve(f"{server.url}/{mode}")

    assert reason(error) == ("engine-external.cut", {})


def test_a_line_over_the_size_limit_is_refused_before_it_ends(server):
    started = time.monotonic()

    with pytest.raises(ValueError) as error:
        solve(f"{server.url}/flood")

    assert reason(error) == ("kernel.solution.size", {"max_mb": 16})
    assert time.monotonic() - started < PATIENCE_S


def test_a_server_silent_past_the_budget_raises_timeout(server):
    with pytest.raises(ValueError) as error:
        solve(f"{server.url}/stall", time_cap_s=1, exit_margin_s=0)

    assert reason(error) == ("engine-external.timeout", {"seconds": 1})


def test_an_unreachable_server_raises_a_reason_without_its_address():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{probe.getsockname()[1]}/api"

    with pytest.raises(ValueError) as error:
        solve(url)

    assert reason(error) == ("engine-external.unreachable", {})


@pytest.fixture
def silent():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(0.05)
    accepted, release = threading.Event(), threading.Event()
    fake = Silent(f"http://127.0.0.1:{listener.getsockname()[1]}", accepted, release)

    def serve():
        while not release.is_set():
            try:
                channel, _ = listener.accept()
            except OSError:
                continue
            accepted.set()
            release.wait()
            channel.close()
            return

    threading.Thread(target=serve, daemon=True).start()
    yield fake
    release.set()
    listener.close()


def test_cancel_does_not_wait_for_the_connection(silent):
    cancel = threading.Event()

    def cancel_on_connect():
        if silent.accepted.wait(PATIENCE_S):
            cancel.set()

    threading.Thread(target=cancel_on_connect, daemon=True).start()
    started = time.monotonic()
    settings = view(url=silent.url, time_cap_s=2, exit_margin_s=2)

    with pytest.raises(ValueError) as error:
        HttpEngine().solve(toy(), lambda _: None, replace(settings, cancel=cancel))

    assert reason(error) == ("engine-external.no-answer", {})
    assert silent.accepted.is_set()
    assert time.monotonic() - started < PATIENCE_S


def test_a_slow_connection_counts_toward_the_budget(silent):
    started = time.monotonic()

    with pytest.raises(ValueError) as error:
        solve(silent.url, time_cap_s=1, exit_margin_s=1)

    assert reason(error) == ("engine-external.timeout", {"seconds": 1})
    assert silent.accepted.wait(PATIENCE_S)
    assert time.monotonic() - started < PATIENCE_S
