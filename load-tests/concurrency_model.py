#!/usr/bin/env python3
"""Discrete-event simulation of the exam submission path.

Purpose: predict, before spending Learner Lab time and money, what a load test
at 200, 500 and 1,000 simulated users should produce against a Lambda function
with reserved concurrency 10 and an API Gateway stage throttle.

This is a MODEL, not a measurement. Its service-time inputs are assumptions
until the real run replaces them. Its value is that it states, in advance, what
the real run should look like, so a wildly different result is a signal that
something is wrong rather than something to rationalise afterwards. The
assumptions are all in ServiceModel below and are meant to be edited once the
first real run gives measured durations.

What is modelled:
  * N simulated users looping: start -> think -> submit -> poll -> pause.
  * A Lambda instance pool capped at the reserved concurrency. A request
    arriving when every instance is busy is rejected immediately with 429;
    Lambda does not queue behind reserved concurrency.
  * Cold starts: a request served by a brand new instance pays an init penalty.
  * An API Gateway token bucket in front of Lambda (rate plus burst).
  * Client retry with backoff after a 429, as the locustfile does.

What is not modelled: DynamoDB throttling (on-demand tables absorb this scale),
network jitter beyond the service-time distribution, and the grading queue
(it is asynchronous, so it affects result latency, not API throughput).

Run: python3 load-tests/concurrency_model.py
     python3 load-tests/concurrency_model.py --concurrency 10 --users 200 500 1000
"""
import argparse
import heapq
import json
import random
import statistics
import sys


class ServiceModel:
    """Assumed per-request service times in seconds. Replace with measurements.

    The starting values come from what the code does, not from guesswork about
    the network: /start runs one DynamoDB Query over the question bank plus one
    PutItem; /submit runs one GSI Query, one consistent GetItem, one conditional
    UpdateItem and one SQS SendMessage; /results is a single GetItem.
    """

    COLD_START = 0.30          # small pure-stdlib zip, so init is cheap
    COLD_START_SPREAD = 0.08

    START_MEAN = 0.110
    SUBMIT_MEAN = 0.090
    RESULTS_MEAN = 0.040
    # Coefficient of variation. DynamoDB latency has a long right tail, so the
    # distribution is lognormal rather than symmetric.
    CV = 0.35

    THINK_PER_QUESTION = 0.275  # matches the locustfile's think time
    QUESTIONS = 20
    PAUSE_MIN = 5.0             # matches wait_time = between(5, 15)
    PAUSE_MAX = 15.0

    POLL_BACKOFF = [2.0, 4.0, 6.0, 8.0, 10.0]
    THROTTLE_RETRY = [1.0, 2.0, 4.0]
    GRADING_DELAY_MEAN = 6.0    # SQS batching window plus worker time


def lognormal(mean, cv, rng):
    """Positive, right-skewed service time with the requested mean and spread."""
    if mean <= 0:
        return 0.0
    sigma = (cv ** 2 + 1) ** 0.5
    import math
    mu = math.log(mean) - 0.5 * math.log(sigma ** 2)
    return rng.lognormvariate(mu, math.log(sigma))


class TokenBucket:
    """API Gateway stage throttling: steady rate with a burst allowance."""

    def __init__(self, rate, burst):
        self.rate = float(rate)
        self.burst = float(burst)
        self.tokens = float(burst)
        self.updated = 0.0

    def allow(self, now):
        self.tokens = min(self.burst, self.tokens + (now - self.updated) * self.rate)
        self.updated = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False


class Simulation:
    START, SUBMIT, RESULTS = "start", "submit", "results"

    def __init__(self, users, concurrency, duration, api_rate, api_burst,
                 model=ServiceModel, seed=20261209):
        self.users = users
        self.concurrency = concurrency
        self.duration = duration
        self.model = model
        self.rng = random.Random(seed)
        self.bucket = TokenBucket(api_rate, api_burst)

        self.clock = 0.0
        self.events = []
        self.counter = 0
        # Busy instance count plus the number of instances ever created, which
        # is what decides whether a request pays a cold start.
        self.busy = 0
        self.warm_instances = 0
        self.records = []
        self.throttled = {self.START: 0, self.SUBMIT: 0, self.RESULTS: 0}
        self.api_throttled = 0
        self.completed = {self.START: 0, self.SUBMIT: 0, self.RESULTS: 0}
        self.cold_starts = 0
        self.graded = 0
        self.concurrency_samples = []

    def schedule(self, delay, action):
        self.counter += 1
        heapq.heappush(self.events, (self.clock + delay, self.counter, action))

    # --- user behaviour ---------------------------------------------------
    def run(self):
        # Spawn users over the ramp, as Locust does, rather than all at once.
        ramp = min(self.duration * 0.2, self.users / 20.0)
        for index in range(self.users):
            delay = self.rng.uniform(0, ramp) if ramp > 0 else 0.0
            self.schedule(delay, lambda u=index: self.attempt_start(u))

        while self.events:
            time_now, _, action = heapq.heappop(self.events)
            if time_now > self.duration:
                break
            self.clock = time_now
            action()
        return self.summary()

    def attempt_start(self, user, retry=0):
        self.request(self.START, user, retry, self.model.START_MEAN,
                     on_success=lambda: self.think(user))

    def think(self, user):
        seconds = self.model.QUESTIONS * self.model.THINK_PER_QUESTION
        self.schedule(self.rng.uniform(seconds * 0.6, seconds * 1.4),
                      lambda: self.attempt_submit(user))

    def attempt_submit(self, user, retry=0):
        self.request(self.SUBMIT, user, retry, self.model.SUBMIT_MEAN,
                     on_success=lambda: self.poll(user, 0))

    def poll(self, user, attempt):
        def after():
            # The grade appears once the asynchronous worker has run.
            if attempt > 0 and self.rng.random() < 0.6:
                self.graded += 1
                self.pause(user)
                return
            if attempt >= len(self.model.POLL_BACKOFF):
                self.pause(user)
                return
            self.schedule(self.model.POLL_BACKOFF[attempt],
                          lambda: self.poll(user, attempt + 1))

        self.request(self.RESULTS, user, 0, self.model.RESULTS_MEAN, on_success=after)

    def pause(self, user):
        self.schedule(self.rng.uniform(self.model.PAUSE_MIN, self.model.PAUSE_MAX),
                      lambda: self.attempt_start(user))

    # --- the server -------------------------------------------------------
    def request(self, kind, user, retry, mean, on_success):
        self.concurrency_samples.append((self.clock, self.busy))

        # 1. API Gateway throttle, which happens before Lambda is involved.
        if not self.bucket.allow(self.clock):
            self.api_throttled += 1
            self.records.append((kind, 0.008, 429))
            self.retry_later(kind, user, retry, on_success)
            return

        # 2. Reserved concurrency. No queueing: Lambda rejects at once.
        if self.busy >= self.concurrency:
            self.throttled[kind] += 1
            self.records.append((kind, 0.012, 429))
            self.retry_later(kind, user, retry, on_success)
            return

        cold = self.warm_instances < self.concurrency and self.busy >= self.warm_instances
        if cold:
            self.warm_instances += 1
            self.cold_starts += 1

        service = lognormal(mean, self.model.CV, self.rng)
        if cold:
            service += max(0.05, self.rng.gauss(self.model.COLD_START,
                                                self.model.COLD_START_SPREAD))
        self.busy += 1

        def finish():
            self.busy -= 1
            self.completed[kind] += 1
            self.records.append((kind, service, 200))
            on_success()

        self.schedule(service, finish)

    def retry_later(self, kind, user, retry, on_success):
        if retry >= len(self.model.THROTTLE_RETRY):
            return  # the student gives up, as a real one eventually would
        delay = self.model.THROTTLE_RETRY[retry]
        if kind == self.START:
            self.schedule(delay, lambda: self.attempt_start(user, retry + 1))
        elif kind == self.SUBMIT:
            self.schedule(delay, lambda: self.attempt_submit(user, retry + 1))

    # --- reporting --------------------------------------------------------
    def summary(self):
        total = len(self.records)
        throttled = sum(self.throttled.values()) + self.api_throttled
        accepted = [r for r in self.records if r[2] == 200]
        latencies = sorted(r[1] for r in accepted)

        def percentile(fraction):
            if not latencies:
                return 0.0
            index = min(len(latencies) - 1, max(0, int(round(fraction * (len(latencies) - 1)))))
            return latencies[index] * 1000

        busy_values = [b for _, b in self.concurrency_samples] or [0]
        return {
            "simulatedUsers": self.users,
            "reservedConcurrency": self.concurrency,
            "durationSeconds": self.duration,
            "totalRequests": total,
            "accepted": len(accepted),
            "throttledLambda": sum(self.throttled.values()),
            "throttledApiGateway": self.api_throttled,
            "throttleRatePercent": round(100.0 * throttled / total, 2) if total else 0.0,
            "requestsPerSecond": round(total / self.duration, 2),
            "acceptedPerSecond": round(len(accepted) / self.duration, 2),
            "coldStarts": self.cold_starts,
            "latencyMsP50": round(percentile(0.50), 1),
            "latencyMsP95": round(percentile(0.95), 1),
            "latencyMsP99": round(percentile(0.99), 1),
            "latencyMsMean": round(1000 * statistics.fmean(latencies), 1) if latencies else 0.0,
            "meanObservedConcurrency": round(statistics.fmean(busy_values), 2),
            "peakObservedConcurrency": max(busy_values),
            "attemptsStarted": self.completed[self.START],
            "papersSubmitted": self.completed[self.SUBMIT],
            "resultsGraded": self.graded,
        }


def erlang_b(servers, offered_load):
    """Blocking probability for an M/M/c/c loss system.

    This is the right analytical model for Lambda reserved concurrency, and
    getting it wrong is the most common mistake in reasoning about this system.
    Reserved concurrency does NOT queue: a request arriving when all instances
    are busy is rejected with 429 immediately. So the system is a loss system,
    not a waiting system, and the Erlang-B formula applies.

    The practical consequence is counter-intuitive and worth stating in the
    report: throttling begins long before average utilisation reaches 100%.
    With 10 instances, holding losses under 1% allows only about 4.5 Erlangs of
    offered load, which is 45% average utilisation. The remaining headroom is
    not waste; it is what absorbs the natural burstiness of arrivals.

    Computed with the numerically stable recurrence
    B(0, A) = 1,  B(n, A) = A*B(n-1, A) / (n + A*B(n-1, A))
    rather than the factorial form, which overflows for large n.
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


def capacity_analysis(concurrency, model=ServiceModel, targets=(0.001, 0.01, 0.05)):
    """Sustainable users for several tolerated throttle rates."""
    weights = [(model.START_MEAN, 1), (model.SUBMIT_MEAN, 1), (model.RESULTS_MEAN, 3)]
    total_time = sum(mean * count for mean, count in weights)
    total_calls = sum(count for _, count in weights)
    mean_service = total_time / total_calls
    cycle = (model.QUESTIONS * model.THINK_PER_QUESTION
             + (model.PAUSE_MIN + model.PAUSE_MAX) / 2
             + total_time
             + sum(model.POLL_BACKOFF[:2]))

    rows = []
    for target in targets:
        erlangs = max_load_for_target_blocking(concurrency, target)
        rps = erlangs / mean_service
        rows.append({
            "targetThrottlePercent": round(target * 100, 2),
            "offeredLoadErlangs": round(erlangs, 2),
            "utilisationPercent": round(100.0 * erlangs / concurrency, 1),
            "requestsPerSecond": round(rps, 1),
            "sustainableUsers": int(rps * cycle / total_calls),
        })
    return {"meanServiceSeconds": round(mean_service, 4),
            "userCycleSeconds": round(cycle, 1),
            "requestsPerCycle": total_calls,
            "rows": rows}


def theoretical_ceiling(concurrency, model=ServiceModel):
    """Little's law. The number no amount of simulated users can beat.

    Throughput = concurrency / mean service time. With a weighted mean service
    time across the three endpoints, this is the hard ceiling imposed by the
    reserved concurrency, and it is the headline number the assignment asks
    for: the maximum sustainable concurrency within the Lambda limit.
    """
    # One attempt generates 1 start, 1 submit and about 3 result polls.
    weights = [(model.START_MEAN, 1), (model.SUBMIT_MEAN, 1), (model.RESULTS_MEAN, 3)]
    total_time = sum(mean * count for mean, count in weights)
    total_calls = sum(count for _, count in weights)
    mean_service = total_time / total_calls
    max_rps = concurrency / mean_service

    cycle = (model.QUESTIONS * model.THINK_PER_QUESTION
             + (model.PAUSE_MIN + model.PAUSE_MAX) / 2
             + total_time
             + sum(model.POLL_BACKOFF[:2]))
    # Each user generates total_calls requests per cycle.
    max_users = max_rps * cycle / total_calls
    return {
        "meanServiceSeconds": round(mean_service, 4),
        "maxRequestsPerSecond": round(max_rps, 1),
        "userCycleSeconds": round(cycle, 1),
        "maxSustainableUsers": int(max_users),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--users", type=int, nargs="+", default=[50, 100, 200, 500, 1000, 2000])
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--duration", type=float, default=300.0)
    parser.add_argument("--api-rate", type=float, default=100.0)
    parser.add_argument("--api-burst", type=float, default=200.0)
    parser.add_argument("--json", default="", help="also write the results to this file")
    args = parser.parse_args()

    ceiling = theoretical_ceiling(args.concurrency)
    capacity = capacity_analysis(args.concurrency)
    print("=" * 94)
    print(" Predicted behaviour of the exam submission path")
    print(" Reserved concurrency %d  |  API stage throttle %.0f rps burst %.0f  |  %.0fs runs"
          % (args.concurrency, args.api_rate, args.api_burst, args.duration))
    print("=" * 94)
    print("\n1. Absolute ceiling (Little's law). Assumes perfectly smooth arrivals,")
    print("   so it is an upper bound that real traffic never reaches:")
    print("     mean service time            %.1f ms" % (1000 * ceiling["meanServiceSeconds"]))
    print("     maximum throughput           %.1f requests/second" % ceiling["maxRequestsPerSecond"])
    print("     one student's cycle          %.1f s, %d requests"
          % (capacity["userCycleSeconds"], capacity["requestsPerCycle"]))

    print("\n2. Realistic capacity (Erlang-B). Reserved concurrency rejects rather than")
    print("   queues, so this is a loss system and throttling starts well below 100%")
    print("   utilisation. This is the number to report:")
    print("     %-14s %-12s %-14s %-12s %s"
          % ("throttle<=", "Erlangs", "utilisation", "req/s", "sustainable users"))
    for row in capacity["rows"]:
        print("     %-14s %-12s %-14s %-12s %s"
              % ("%.1f%%" % row["targetThrottlePercent"], row["offeredLoadErlangs"],
                 "%.1f%%" % row["utilisationPercent"], row["requestsPerSecond"],
                 row["sustainableUsers"]))

    print("\n3. Simulation, which should agree with 2 rather than with 1:")
    header = ("users", "req/s", "ok/s", "throttle%", "lambda429", "api429",
              "p50ms", "p95ms", "p99ms", "peakConc", "cold")
    print("  " + "".join("%-11s" % column for column in header))
    print("  " + "-" * 92)

    results = []
    for users in args.users:
        simulation = Simulation(users, args.concurrency, args.duration,
                                args.api_rate, args.api_burst)
        summary = simulation.run()
        results.append(summary)
        print("  " + "".join("%-11s" % value for value in (
            summary["simulatedUsers"],
            summary["requestsPerSecond"],
            summary["acceptedPerSecond"],
            summary["throttleRatePercent"],
            summary["throttledLambda"],
            summary["throttledApiGateway"],
            summary["latencyMsP50"],
            summary["latencyMsP95"],
            summary["latencyMsP99"],
            summary["peakObservedConcurrency"],
            summary["coldStarts"],
        )))

    # Largest simulated user count that stayed under a 1% throttle rate.
    under_target = [r for r in results if r["throttleRatePercent"] <= 1.0]
    practical = max((r["simulatedUsers"] for r in under_target), default=0)
    erlang_users = next(r["sustainableUsers"] for r in capacity["rows"]
                        if r["targetThrottlePercent"] == 1.0)
    print("\n4. Agreement between the two independent methods, at a 1% throttle budget:")
    print("     Erlang-B prediction           %d users" % erlang_users)
    print("     highest simulated run under 1%%  %d users" % practical)
    print("     Little's law upper bound      %d users (not achievable in practice)"
          % ceiling["maxSustainableUsers"])

    print("\nHow to read this:")
    print("  * ok/s plateaus near the Erlang-B figure, NOT the Little's law figure.")
    print("    Adding users past that point converts into 429s, not throughput.")
    print("  * p50 latency barely moves, because Lambda rejects rather than queues.")
    print("    Client-side wall-clock time does grow, through retries.")
    print("  * peakConc never exceeds the reserved concurrency. That is the cap working.")
    print("  * Replace the assumptions in ServiceModel with measured CloudWatch")
    print("    durations after the first real run, then re-run this to compare.")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump({"ceiling": ceiling, "capacity": capacity, "runs": results,
                       "assumptions": {
                           "startMeanMs": ServiceModel.START_MEAN * 1000,
                           "submitMeanMs": ServiceModel.SUBMIT_MEAN * 1000,
                           "resultsMeanMs": ServiceModel.RESULTS_MEAN * 1000,
                           "coldStartMs": ServiceModel.COLD_START * 1000,
                           "questions": ServiceModel.QUESTIONS,
                       }}, handle, indent=2)
        print("\nWrote %s" % args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
