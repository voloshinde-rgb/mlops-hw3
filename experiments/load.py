"""Measure client-side streaming latency on the baseline."""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from uuid import uuid4

import httpx

from client import session
from common import EXPERIMENT, MOCK, VERSION


def measure(level, index, case):
    room = "bench-" + uuid4().hex
    row = dict(version=VERSION, concurrency=level, index=index, case=case["id"],
               room=room, first_ms=None, state="incomplete")
    with session(case["user"]) as c:
        start = perf_counter()

        def ms():
            return round((perf_counter() - start) * 1000, 2)

        try:
            with c.stream("POST", "/chat/" + room, json={"text": case["input"]}) as response:
                response.raise_for_status()
                kind = ""
                for line in response.iter_lines():
                    if line.startswith("event: "):
                        kind = line[7:]
                    elif line.startswith("data: "):
                        value = json.loads(line[6:])
                        if kind == "start":
                            row["id"] = value
                        if kind == "text" and value.strip() and row["first_ms"] is None:
                            row["first_ms"] = ms()
                        if kind == "finish":
                            row["state"] = value
        except (httpx.HTTPError, ValueError) as exc:
            row["state"] = type(exc).__name__
        row["total_ms"] = ms()
        row["error"] = row["state"] != "ok" or row["first_ms"] is None
        return row


if __name__ == "__main__":
    if MOCK or EXPERIMENT != "baseline":
        raise RuntimeError("Requires the real baseline")
    mix = [json.loads(line) for line in sys.argv[1].splitlines()][:5] * 2
    for level in (1, 4):
        warm = measure(level, 0, mix[0])
        print(json.dumps(warm), flush=True)
        if warm["error"]:
            raise RuntimeError("Warm-up failed")
        with ThreadPoolExecutor(max_workers=level) as pool:
            jobs = [pool.submit(measure, level, i, case) for i, case in enumerate(mix, 1)]
            for job in jobs:
                print(json.dumps(job.result()), flush=True)
