#!/usr/bin/env python3
"""Capacity model of the exam submission path.

Two methods that do not depend on each other:

  * Erlang-B. Lambda refuses a request when no instance is free; it does not queue.
    That makes it a loss system, where refusals begin long before the instances are
    busy on average.
  * A simulation of what load-tests/locustfile.py sends, request by request.

The model is checked against every measured run (--compare, and the unit tests)
before it is used to predict the next one.

What was wrong in week 1. The first version predicted 13,224 requests for 200
users; 5,249 and 3,330 were measured. It left out the 5-15 s that locust waits
between every two steps, so one pass took 22 s in the model and 56 s in reality.
"Only one attempt per student", the explanation given in week 2, works the other
way: a student with no attempt left keeps asking every 10 s or so, which is more
requests than sitting a paper.

What it cannot do is predict how many 429s API Gateway itself returns. AWS applies
those limits on a best-effort basis: on 2026-12-23, 20 simultaneous requests passed
a burst limit of 3. It does not know the grading queue either.

Run: python3 load-tests/concurrency_model.py --compare
     python3 load-tests/concurrency_model.py --json prediction.json
"""
import argparse
import collections
import glob
import heapq
import itertools
import json
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze_results import analyse_run  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Seconds, from the 2026-12-23 runs at 256 MB: the mean Lambda Duration of 77 ms,
# split over the routes by the client's median latency, which is 74 ms higher.
SERVICE = {"start": 0.106, "submit": 0.086, "results": 0.031}
OUTSIDE_LAMBDA = 0.074
FIRST_REQUEST = 4.1         # extra time of the first request in a new instance
NEW_CONNECTION = 0.127      # TCP and TLS, once per user (evidence/week3/after/20-new-connection.txt)
SPREAD = 0.15               # coefficient of variation that gives CloudWatch's p95 Duration

# From the locustfile: wait_time, and answer_the_paper for 20 questions.
WAIT = (5.0, 15.0)
READING = (20 * 0.15, 20 * 0.40)
REQUESTS_PER_PASS = 3
# start, wait, read, wait, submit, wait, result, wait, done, wait
PASS_SECONDS = 5 * sum(WAIT) / 2 + sum(READING) / 2 + sum(SERVICE.values()) + 3 * OUTSIDE_LAMBDA

LIMITS_1223 = {"start": (25, 3), "submit": (25, 3), "results": (25, 3)}
LIMITS_NOW = {"start": (40, 5), "submit": (40, 5), "results": (40, 5)}

# Since the second set of runs on 2026-12-23: 1,024 MB, and a refused submit is sent again.
NOW = dict(tokens=1050, max_attempts=10, slots=5, service_scale=0.31, first_request=0.74,
           resend_submit=True)

# At 200 users API Gateway returned next to no 429, so these runs are modelled without
# its limits. evidence/week3/after/run2 is left out: at 1,000 users its grading queue was
# the bottleneck. The load of 2026-12-28 came from CloudShell in the region of the API, so its
# latency lacks the network time in OUTSIDE_LAMBDA and NEW_CONNECTION.
MEASURED_RUNS = [
    {"name": "2026-12-17, 200 users", "evidence": "evidence/week2/load-u200/u200-", "papers": 250,
     "settings": dict(users=200, spawn_rate=20, tokens=250, max_attempts=1, slots=10)},
    {"name": "2026-12-23, 200 users", "evidence": "evidence/week3/load/u200-", "papers": 1013,
     "settings": dict(users=200, spawn_rate=20, tokens=1050, max_attempts=10, slots=10)},
    {"name": "2026-12-23, 500 users", "evidence": "evidence/week3/load/u500-", "papers": 2557,
     "settings": dict(users=500, spawn_rate=50, tokens=1050, max_attempts=10, slots=10,
                      route_limits=LIMITS_1223)},
    {"name": "2026-12-23, 1000 users", "evidence": "evidence/week3/load/u1000-", "papers": 4768,
     "settings": dict(users=1000, spawn_rate=100, tokens=1050, max_attempts=10, slots=10,
                      route_limits=LIMITS_1223)},
    {"name": "third run, 200 new", "evidence": "evidence/week3/after/u200-cold-", "papers": 1024,
     "settings": dict(NOW, users=200, spawn_rate=20)},
    {"name": "third run, 200 warm", "evidence": "evidence/week3/after/u200-warm-", "papers": 1024,
     "settings": dict(NOW, users=200, spawn_rate=20, warm=True)},
    {"name": "third run, 500 warm", "evidence": "evidence/week3/after/u500-warm-", "papers": 2558,
     "settings": dict(NOW, users=500, spawn_rate=50, warm=True, route_limits=LIMITS_NOW)},
    {"name": "third run, 1000 warm", "evidence": "evidence/week3/after/u1000-warm-", "papers": 4917,
     "settings": dict(NOW, users=1000, spawn_rate=100, warm=True, route_limits=LIMITS_NOW)},
    {"name": "2026-12-28, 200 warm", "evidence": "evidence/week4/u200-warm-", "papers": 1016,
     "settings": dict(NOW, users=200, spawn_rate=20, warm=True, tokens=249)},
]


def simulate(users, spawn_rate, tokens, max_attempts, slots, route_limits=None,
             service_scale=1.0, first_request=FIRST_REQUEST, warm=False,
             resend_submit=False, duration=300.0, seed=1):
    """Play one load test. Every user follows SitExam in the locustfile."""
    rng = random.Random(seed)
    events, order = [], itertools.count()
    count = collections.Counter()
    latencies = []
    buckets = {}                          # route -> (tokens left, time)
    clock, busy, peak = 0.0, 0, 0
    instances = slots if warm else 0      # started so far
    next_token = itertools.count()
    used = collections.Counter()          # token -> papers handed in
    open_paper = {}                       # token -> id of the paper being sat
    spread = math.sqrt(math.log(1 + SPREAD ** 2))

    def later(delay, action):
        heapq.heappush(events, (clock + delay, next(order), action))

    def wait():
        return rng.uniform(*WAIT)

    def within_limit(route):
        if not route_limits:
            return True
        rate, burst = route_limits[route]
        left, since = buckets.get(route, (burst, 0.0))
        left = min(burst, left + (clock - since) * rate)
        buckets[route] = (left - 1 if left >= 1 else left, clock)
        return left >= 1

    def send(route, served, refused, connect=0.0):
        nonlocal busy, peak, instances
        count["requests"] += 1
        limited = not within_limit(route)
        if limited or busy >= slots:
            count["routeLimited" if limited else "refused"] += 1
            latencies.append(OUTSIDE_LAMBDA + connect)
            return later(OUTSIDE_LAMBDA, refused)
        seconds = SERVICE[route] * service_scale * rng.lognormvariate(-spread ** 2 / 2, spread)
        if busy == instances:             # nobody idle: Lambda starts a new instance
            instances += 1
            seconds += first_request
        busy += 1
        peak = max(peak, busy)
        latencies.append(seconds + OUTSIDE_LAMBDA + connect)

        def finish():
            nonlocal busy
            busy -= 1
            served()

        later(seconds, finish)

    def begin(connect=0.0):
        token = next(next_token) % tokens
        send("start", lambda: sit(token), lambda: later(wait(), begin), connect)

    def sit(token):
        if token not in open_paper:       # otherwise the open paper is resumed
            if used[token] >= max_attempts:
                count["attemptLimit"] += 1
                return later(wait(), begin)
            open_paper[token] = object()
        paper = open_paper[token]
        later(wait() + rng.uniform(*READING) + wait(), lambda: submit(token, paper, 1))

    def submit(token, paper, attempt):
        def served():
            if open_paper.get(token) is not paper:
                return later(wait(), begin)           # 409, already handed in
            del open_paper[token]
            used[token] += 1
            count["papers"] += 1
            later(wait(), result)

        def refused():
            if resend_submit and attempt < 6:
                return later(attempt * rng.uniform(1, 3),
                             lambda: submit(token, paper, attempt + 1))
            count["papersLost"] += 1
            later(wait(), begin)

        send("submit", served, refused)

    def result():
        send("results", lambda: later(wait() + wait(), begin), lambda: later(2.0, result))

    for user in range(users):
        # locust releases a whole batch every second
        later(user // spawn_rate, lambda: begin(NEW_CONNECTION))
    while events and events[0][0] <= duration:
        clock, _, action = heapq.heappop(events)
        action()

    latencies.sort()
    refused = count["refused"] + count["routeLimited"]
    return {
        "requests": count["requests"],
        "papers": count["papers"],
        "refused": count["refused"],
        "routeLimited": count["routeLimited"],
        "attemptLimit": count["attemptLimit"],
        "papersLost": count["papersLost"],
        "refusedPercent": round(100.0 * refused / count["requests"], 2),
        "requestsPerSecond": round(count["requests"] / duration, 1),
        "peakLambdas": peak,
        "p50Ms": round(1000 * latencies[len(latencies) // 2]),
        "p95Ms": round(1000 * latencies[int(len(latencies) * 0.95)]),
    }


def measured(run):
    """What locust recorded for one of MEASURED_RUNS. A full Lambda reached the client as
    500 until the second run of 2026-12-23, and as 429 since."""
    path = glob.glob(os.path.join(ROOT, run["evidence"] + "*_stats.csv"))[0]
    found = analyse_run(path[:-len("_stats.csv")])
    return {"requests": found["requests"], "papers": run["papers"],
            "refused": found["http500"] + found["lambdaFull"],
            "p50Ms": found["median"], "p95Ms": found["p95"]}


def erlang_b(servers, offered_load):
    """Share of requests that find every server busy (M/M/c/c loss system).

    Uses the stable recurrence B(n, A) = A*B(n-1, A) / (n + A*B(n-1, A)); the
    factorial form overflows for large n.
    """
    blocking = 1.0
    for n in range(1, int(servers) + 1):
        blocking = (offered_load * blocking) / (n + offered_load * blocking)
    return blocking


def max_load_for_target_blocking(servers, target, precision=1e-6):
    """Offered load in Erlangs that keeps blocking at or below target."""
    low, high = 0.0, float(servers) * 50
    while high - low > precision:
        middle = (low + high) / 2
        if erlang_b(servers, middle) > target:
            high = middle
        else:
            low = middle
    return low


def capacity(slots, service_scale=1.0, targets=(0.001, 0.01, 0.05)):
    """How much load fits, for several shares of refused requests."""
    mean = sum(SERVICE.values()) / len(SERVICE) * service_scale
    rows = []
    for target in targets:
        erlangs = max_load_for_target_blocking(slots, target)
        rows.append({"refusedPercent": 100 * target, "erlangs": round(erlangs, 2),
                     "requestsPerSecond": round(erlangs / mean, 1),
                     "loopingUsers": int(erlangs / mean * PASS_SECONDS / REQUESTS_PER_PASS)})
    return {"slots": slots, "meanServiceMs": round(1000 * mean, 1), "rows": rows}


def compare():
    print("%-24s %-20s %-18s %-16s %s" % (
        "run", "requests", "papers", "p50 / p95 ms", "refused by Lambda"))
    for run in MEASURED_RUNS:
        real, sim = measured(run), simulate(**run["settings"])
        print("%-24s %6d / %-6d %+4.1f%%  %5d / %-5d     %3d/%3d - %3d/%-3d  %5d / %d" % (
            run["name"], sim["requests"], real["requests"],
            100.0 * (sim["requests"] - real["requests"]) / real["requests"],
            sim["papers"], real["papers"], sim["p50Ms"], sim["p95Ms"],
            real["p50Ms"], real["p95Ms"], sim["refused"], real["refused"]))
    print("\nEach pair is model / measured. The last column fits only where API Gateway let")
    print("everything through: the model enforces its limits exactly, AWS does not.")


def next_run(slots, service_scale, first_request):
    runs = []
    for name, users, warm in (("200 cold", 200, False), ("200 warm", 200, True),
                              ("500 warm", 500, True), ("1000 warm", 1000, True)):
        result = simulate(users, users // 10, 1050, 10, slots, route_limits=LIMITS_NOW,
                          service_scale=service_scale, first_request=first_request,
                          warm=warm, resend_submit=True)
        runs.append(dict(result, name=name, users=users))
    return runs


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--compare", action="store_true", help="check against the measured runs")
    parser.add_argument("--slots", type=int, default=5)
    parser.add_argument("--service-scale", type=float, default=0.31,
                        help="Lambda time relative to the 256 MB runs")
    parser.add_argument("--first-request", type=float, default=0.74)
    parser.add_argument("--json", default="", help="also write the prediction to this file")
    args = parser.parse_args()

    if args.compare:
        return compare()

    print("Load that fits (Erlang-B)")
    print("  %-26s %-9s %-9s %-7s %s" % ("instances, time/request", "refused", "Erlangs",
                                         "req/s", "looping users"))
    limits = [capacity(10), capacity(args.slots, args.service_scale)]
    for limit in limits:
        for row in limit["rows"]:
            print("  %-26s %-9s %-9s %-7s %d" % (
                "%d, %.0f ms" % (limit["slots"], limit["meanServiceMs"]),
                "%.1f%%" % row["refusedPercent"], row["erlangs"], row["requestsPerSecond"],
                row["loopingUsers"]))

    print("\nNext run, simulated with exact route limits")
    runs = next_run(args.slots, args.service_scale, args.first_request)
    print("  %-10s %-9s %-7s %-12s %-12s %-6s %s" % (
        "users", "requests", "papers", "429, route", "429, full", "lost", "peak Lambda"))
    for run in runs:
        print("  %-10s %-9d %-7d %-12d %-12d %-6d %d" % (
            run["name"], run["requests"], run["papers"], run["routeLimited"], run["refused"],
            run["papersLost"], run["peakLambdas"]))

    if args.json:
        with open(args.json, "w", encoding="utf-8", newline="\n") as handle:
            json.dump({"assumptions": {"slots": args.slots, "serviceScale": args.service_scale,
                                       "firstRequestSeconds": args.first_request,
                                       "routeLimits": LIMITS_NOW},
                       "capacity": limits[1], "runs": runs}, handle, indent=2)
            handle.write("\n")
        print("\nWrote %s" % args.json)


if __name__ == "__main__":
    sys.exit(main())
