"""Non-mutating authenticated Tailscale smoke and warm latency test."""

import argparse
import math
import os
import time

import httpx


def check(base, token, count):
    with httpx.Client(
        base_url=base,
        headers={"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream"},
        trust_env=False,
        timeout=15,
    ) as c:
        states = c.get("/api/printers").raise_for_status().json()
        for printer in states:
            key = printer["id"]
            stats = c.get(f"/api/printers/{key}/stats").raise_for_status().json()
            print(key, printer["online"], printer.get("gcode_state"), stats["samples"])
        for path in ["/api/printers", "/mcp", "/api/printers/" + states[0]["id"] + "/context"]:
            elapsed = []
            for i in range(count + 1):
                start = time.perf_counter()
                if path == "/mcp":
                    r = c.post(
                        path,
                        json={
                            "jsonrpc": "2.0",
                            "id": i,
                            "method": "tools/call",
                            "params": {"name": "fleet_status", "arguments": {}},
                        },
                    )
                    if r.raise_for_status().json()["result"]["isError"]:
                        raise RuntimeError("MCP read failed")
                else:
                    c.get(path).raise_for_status().json()
                if i:
                    elapsed.append((time.perf_counter() - start) * 1000)
            elapsed.sort()
            print(
                path,
                "ms P50/P95/max",
                *[round(elapsed[math.ceil(q * count) - 1], 1) for q in (0.5, 0.95, 1)],
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("--count", type=int, default=40)
    args = parser.parse_args()
    if not args.base.startswith("https://") or not 1 <= args.count <= 1000:
        parser.error("Use HTTPS and a sample count between 1 and 1000")
    check(args.base, os.environ["PRINTDOCK_READ_TOKEN"], args.count)
