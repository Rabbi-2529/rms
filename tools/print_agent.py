#!/usr/bin/env python3
"""RMS print agent: prints the branch's kitchen tickets and receipts on network (port 9100) and USB thermal
printers. Python 3.9+, no extra packages. Run it on a computer in the branch that can reach the printers.

    python print_agent.py --server https://rms.example.com --token pa_xxxxx
    python print_agent.py --server ... --token ... --usb usb1=/dev/usb/lp0          (Linux USB printer)
    python print_agent.py --server ... --token ... --usb usb1=\\\\localhost\\KOT       (Windows shared printer)

The token comes from Integrations > Printers in the web app (shown once). Set it in RMS_AGENT_TOKEN to keep it off the command
line. USB printers are only written to when named here: the server cannot make the agent write anywhere else.
"""
import argparse
import base64
import json
import logging
import os
import socket
import sys
import time
import urllib.error
import urllib.request

log = logging.getLogger("print-agent")


def api(server, token, method, path, body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(server.rstrip("/") + path, data=data, method=method, headers={
        "Authorization": f"Agent {token}", "Content-Type": "application/json", "User-Agent": "RMS-PrintAgent/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def send_network(host, port, data, timeout=8):
    with socket.create_connection((host, int(port)), timeout=timeout) as s:
        s.sendall(data)


def send_usb(path, data):
    with open(path, "wb") as f:  # a printer device (/dev/usb/lp0) or a Windows printer share (\\localhost\NAME)
        f.write(data)


def print_job(job, usb):
    data = base64.b64decode(job["data"]) * max(1, int(job.get("copies") or 1))
    if job.get("device"):
        path = usb.get(job["device"])
        if not path:
            raise RuntimeError(f"USB printer '{job['device']}' is not set up in this agent (use --usb {job['device']}=PATH)")
        send_usb(path, data)
    elif job.get("host"):
        send_network(job["host"], job.get("port") or 9100, data)
    else:
        raise RuntimeError("The job has no printer")


def run(args):
    usb = dict(x.split("=", 1) for x in args.usb)
    wait = args.interval
    log.info("Print agent started: %s (USB printers: %s)", args.server, ", ".join(usb) or "none")
    while True:
        try:
            got = api(args.server, args.token, "GET", "/api/print-agent/jobs/")
            wait = args.interval
            for job in got.get("jobs", []):
                try:
                    print_job(job, usb)
                    api(args.server, args.token, "POST", f"/api/print-agent/jobs/{job['id']}/result/", {"ok": True})
                    log.info("Printed %s", job.get("title") or job["id"])
                except Exception as e:  # noqa: BLE001 - report and continue with the next job
                    log.warning("Could not print %s: %s", job.get("title") or job["id"], e)
                    api(args.server, args.token, "POST", f"/api/print-agent/jobs/{job['id']}/result/",
                        {"ok": False, "error": str(e)[:200]})
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                log.error("The server refused the token. Add the agent again under Integrations > Printers and use the new token.")
                return 2
            log.warning("Server answered %s; trying again", e.code)
            wait = min(wait * 2, 60)
        except (urllib.error.URLError, OSError, ValueError) as e:
            log.warning("Server not reachable (%s); trying again", e)
            wait = min(wait * 2, 60)
        if args.once:
            return 0
        time.sleep(wait)


def main(argv=None):
    p = argparse.ArgumentParser(description="RMS print agent")
    p.add_argument("--server", required=True, help="RMS address, e.g. https://rms.example.com")
    p.add_argument("--token", default=os.getenv("RMS_AGENT_TOKEN", ""), help="Agent token (or RMS_AGENT_TOKEN)")
    p.add_argument("--usb", action="append", default=[], metavar="NAME=PATH", help="A USB printer the server may use")
    p.add_argument("--interval", type=float, default=2.0, help="Seconds between checks")
    p.add_argument("--once", action="store_true", help="Check once and stop (for testing)")
    args = p.parse_args(argv)
    if not args.token:
        p.error("give --token or set RMS_AGENT_TOKEN")
    if any("=" not in x for x in args.usb):
        p.error("--usb takes NAME=PATH")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
