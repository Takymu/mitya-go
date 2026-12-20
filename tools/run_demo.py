"""Local demonstration launcher. Run from a checkout with the UI already built."""
import os
import threading
import time
import urllib.request
import webbrowser

import uvicorn

PORT = 8012
URL = f"http://127.0.0.1:{PORT}/"


def available():
    try:
        with urllib.request.urlopen(URL + "api/dispatch", timeout=1) as r:
            return r.status == 200 and b'"home_rule"' in r.read()
    except OSError:
        return False


def show():
    for _ in range(120):
        if available():
            webbrowser.open(URL)
            return
        time.sleep(0.25)


if __name__ == "__main__":
    print(f"МитяGo · {URL}")
    if available():
        webbrowser.open(URL)
    else:
        os.environ["MITYA_QUICK"] = "1"
        threading.Thread(target=show, daemon=True).start()
        uvicorn.run("planner.api.app:app", host="127.0.0.1", port=PORT)
