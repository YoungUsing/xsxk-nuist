"""Probe whether direct and WebVPN transports can run in parallel."""
from __future__ import annotations

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from legacy_app.nuist_xsxk_api import XsxkTransport, getSRVTime, reset_transport, use_transport  # noqa: E402


def timed(label, fn):
    started = time.perf_counter()
    try:
        value = fn()
        return {"label": label, "ok": True, "elapsed_ms": int((time.perf_counter() - started) * 1000), "value": value, "error": None}
    except Exception as exc:
        return {"label": label, "ok": False, "elapsed_ms": int((time.perf_counter() - started) * 1000), "value": None, "error": f"{type(exc).__name__}: {exc}"}


def probe_now(transport, label):
    token = use_transport(transport)
    try:
        def work():
            server_time, online = getSRVTime()
            if server_time is None:
                raise RuntimeError("getSRVTime returned None")
            return {"server_time": server_time, "online_count": online, "url": transport.url("/web/now"), "use_vpn": transport.use_vpn}
        return timed(label, work)
    finally:
        reset_transport(token)


def contextvar_isolation_check():
    results = {}

    def worker(name, use_vpn, hold_ms):
        transport = XsxkTransport(use_vpn=use_vpn)
        token = use_transport(transport)
        try:
            time.sleep(hold_ms / 1000)
            from nuist_xsxk_api import get_transport
            active = get_transport()
            results[name] = {"expected_vpn": use_vpn, "active_vpn": active.use_vpn, "same_object": active is transport}
        finally:
            reset_transport(token)

    with ThreadPoolExecutor(max_workers=2) as pool:
        pool.submit(worker, "direct", False, 80).result()
        # run truly concurrent
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(worker, "direct", False, 100)
        f2 = pool.submit(worker, "vpn", True, 100)
        f1.result(); f2.result()
    ok = results.get("direct", {}).get("active_vpn") is False and results.get("vpn", {}).get("active_vpn") is True and results.get("direct", {}).get("same_object") and results.get("vpn", {}).get("same_object")
    return {"ok": ok, "results": results}


def main():
    load_dotenv(ROOT / ".env", override=True)
    username = os.getenv("username")
    password = os.getenv("pwd")

    print("=== ContextVar isolation ===")
    isolation = contextvar_isolation_check()
    print("PASS" if isolation["ok"] else "FAIL", isolation["results"])

    print("=== Sequential probes ===")
    direct_result = probe_now(XsxkTransport(use_vpn=False), "direct/web/now")
    print(("PASS" if direct_result["ok"] else "FAIL"), direct_result["label"], f"{direct_result['elapsed_ms']}ms", direct_result.get("error") or f"online={direct_result['value'].get('online_count')}")

    vpn = XsxkTransport(use_vpn=True)
    if username and password:
        sso = timed("vpn/sso", lambda: vpn.establish_vpn(username, password) or True)
        print(("PASS" if sso["ok"] else "FAIL"), sso["label"], f"{sso['elapsed_ms']}ms", sso.get("error") or "ok")
    else:
        print("SKIP vpn/sso")

    vpn_result = probe_now(vpn, "vpn/web/now")
    print(("PASS" if vpn_result["ok"] else "FAIL"), vpn_result["label"], f"{vpn_result['elapsed_ms']}ms", vpn_result.get("error") or f"online={vpn_result['value'].get('online_count')}")

    print("=== Parallel probes ===")
    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(probe_now, XsxkTransport(use_vpn=False), "parallel-direct"), pool.submit(probe_now, vpn, "parallel-vpn")]
        for fut in as_completed(futs):
            item = fut.result()
            print(("PASS" if item["ok"] else "FAIL"), item["label"], f"{item['elapsed_ms']}ms", item.get("error") or f"online={item['value'].get('online_count')}")

    print("=== Summary ===")
    print("context_isolation=", isolation["ok"])
    print("direct=", direct_result["ok"], "vpn=", vpn_result["ok"])
    if isolation["ok"] and direct_result["ok"] and vpn_result["ok"]:
        print("RESULT: parallel OK on this machine")
        return 0
    if isolation["ok"]:
        print("RESULT: architecture parallel-capable; one path failed live")
        return 1
    print("RESULT: isolation failed")
    return 2

if __name__ == "__main__":
    raise SystemExit(main())
