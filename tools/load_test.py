#!/usr/bin/env python3
"""Simple load test for an RMS server (standard library only).

Signs in once per virtual user, then each user repeats a mix of what staff do all day:
open the POS menu, list orders, open the dashboard, look at a report and, with --write,
place a takeaway order. Prints requests per second and response times (median / 95% / 99%).

    python tools/load_test.py --server http://localhost:8000 --users 20 --seconds 60
    python tools/load_test.py --server https://staging.example.com --users 50 --write

Credentials come from RMS_LT_USERNAME / RMS_LT_PASSWORD (a manager or cashier of a TEST
restaurant). Run it against a test or staging server, never against live restaurants.
The server counts each user's requests (USER_THROTTLE_RATE, default 1200/min): raise it on the
test server, or expect 429 answers, which are counted apart.
On Windows use http://127.0.0.1:PORT rather than localhost (localhost adds ~2 s per request there).
"""
import argparse
import json
import os
import random
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict

LOCK = threading.Lock()
TIMES = defaultdict(list)   # label -> [seconds]
CODES = Counter()


def call(server, method, path, token=None, branch=None, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(server + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if branch:
        req.add_header("X-Branch-ID", str(branch))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw and r.headers.get_content_type() == "application/json" else None)
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return 0, None


def timed(label, server, method, path, **kw):
    t = time.perf_counter()
    code, data = call(server, method, path, **kw)
    took = time.perf_counter() - t
    with LOCK:
        TIMES[label].append(took)
        CODES[code] += 1
    return code, data


def sign_in(server, username, password):
    code, data = call(server, "POST", "/api/auth/login/", body={"username": username, "password": password})
    if code != 200:
        sys.exit(f"Sign-in failed (HTTP {code}). Check RMS_LT_USERNAME / RMS_LT_PASSWORD.")
    user = data.get("user") or {}
    branch = (user.get("branch") or {}).get("id") if isinstance(user.get("branch"), dict) else user.get("branch")
    if not branch:
        _, branches = call(server, "GET", "/api/branches/", token=data["access"])
        rows = branches.get("results", branches) if branches else []
        branch = rows[0]["id"] if rows else None
    return data["access"], branch


def worker(server, token, branch, stop_at, write, items):
    rnd = random.Random()
    while time.time() < stop_at:
        pick = rnd.random()
        if pick < 0.35:
            timed("POS menu", server, "GET", "/api/menu/pos/", token=token, branch=branch)
        elif pick < 0.65:
            timed("Orders list", server, "GET", "/api/orders/?page_size=25", token=token, branch=branch)
        elif pick < 0.80:
            timed("Dashboard", server, "GET", "/api/reports/dashboard/", token=token, branch=branch)
        elif pick < 0.90:
            timed("Sales report", server, "GET", "/api/reports/sales-summary/", token=token, branch=branch)
        elif write and items:
            item = rnd.choice(items)
            line = {"menu_item": item["id"], "quantity": rnd.randint(1, 3)}
            if item.get("variants"):
                line["variant"] = item["variants"][0]["id"]
            timed("New order", server, "POST", "/api/orders/", token=token, branch=branch,
                  body={"order_type": "takeaway", "items": [line], "notes": "load test"})
        else:
            timed("Menu items", server, "GET", "/api/menu/items/", token=token, branch=branch)
        time.sleep(rnd.uniform(0.05, 0.3))   # people do not click non-stop


def pct(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p))] if values else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default="http://localhost:8000")
    ap.add_argument("--users", type=int, default=10, help="virtual users at the same time")
    ap.add_argument("--seconds", type=int, default=30)
    ap.add_argument("--write", action="store_true", help="also place takeaway orders (TEST restaurants only)")
    a = ap.parse_args()
    username, password = os.getenv("RMS_LT_USERNAME"), os.getenv("RMS_LT_PASSWORD")
    if not username or not password:
        sys.exit("Set RMS_LT_USERNAME and RMS_LT_PASSWORD (a user of a test restaurant).")
    server = a.server.rstrip("/")
    token, branch = sign_in(server, username, password)
    items = []
    if a.write:
        _, menu = call(server, "GET", "/api/menu/pos/", token=token, branch=branch)
        for cat in (menu or {}).get("categories", []):
            items += [i for i in cat.get("items", []) if i.get("available", True)]
    print(f"{a.users} users for {a.seconds}s against {server} (branch {branch}){' with orders' if a.write else ''}...")
    stop_at = time.time() + a.seconds
    threads = [threading.Thread(target=worker, args=(server, token, branch, stop_at, a.write, items), daemon=True)
               for _ in range(a.users)]
    started = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    took = time.time() - started
    total = sum(len(v) for v in TIMES.values())
    print(f"\n{'Request':<14}{'count':>7}{'median':>9}{'95%':>9}{'99%':>9}   (milliseconds)")
    for label, v in sorted(TIMES.items()):
        print(f"{label:<14}{len(v):>7}{statistics.median(v) * 1000:>9.0f}{pct(v, .95) * 1000:>9.0f}{pct(v, .99) * 1000:>9.0f}")
    print(f"\n{total} requests in {took:.0f}s = {total / took:.1f} per second")
    print("Answers: " + ", ".join(f"{'no answer' if c == 0 else c}: {n}" for c, n in sorted(CODES.items())))
    bad = sum(n for c, n in CODES.items() if c == 0 or c >= 500)
    if bad:
        print(f"{bad} server errors / no answers: check the server log.")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
