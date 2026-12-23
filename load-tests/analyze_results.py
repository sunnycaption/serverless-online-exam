#!/usr/bin/env python3
"""Turn Locust CSV output into the table that goes in the report.

Locust writes <prefix>_stats.csv (totals per endpoint) and, with
--csv-full-history, <prefix>_stats_history.csv (a time series). This reads both
and reports, per run: achieved throughput, the throttle rate, latency
percentiles, and when throttling began.

It also compares every run against the prediction in
load-tests/results/model-prediction.json, so the report can state whether the
system behaved as the capacity model said it would.

Usage:
  python3 load-tests/analyze_results.py load-tests/results
  python3 load-tests/analyze_results.py load-tests/results --markdown > table.md
"""
import argparse
import csv
import glob
import json
import os
import re
import sys


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def number(row, *names, default=0.0):
    """Locust column names have changed across versions; try several."""
    for name in names:
        if name in row and row[name] not in ("", "N/A", None):
            try:
                return float(row[name])
            except ValueError:
                continue
    return default


def run_name(prefix):
    """(users, "users label") from a file name such as u200-cold-20261224T130000Z."""
    match = re.match(r"u(\d+)(?:-([a-z]+))?-", os.path.basename(prefix))
    if not match:
        return 0, os.path.basename(prefix)
    return int(match.group(1)), " ".join(part for part in match.groups() if part)


def analyse_run(prefix):
    stats = read_csv(prefix + "_stats.csv")
    history = read_csv(prefix + "_stats_history.csv")
    failures = read_csv(prefix + "_failures.csv")
    if not stats:
        return None

    aggregated = next((r for r in stats if r.get("Name") in ("Aggregated", "Total")), None)
    endpoints = [r for r in stats if r is not aggregated]

    users, name = run_name(prefix)

    # Locust records 429s as successes here, because the locustfile calls
    # response.success() on them. The throttle count therefore has to come from
    # the run log, where the summary block prints it.
    text = ""
    log_path = prefix + ".log"
    if os.path.exists(log_path):
        text = open(log_path, encoding="utf-8", errors="replace").read()

    def logged(line):
        found = re.search(re.escape(line) + r"\s+(\d+)", text)
        return int(found.group(1)) if found else 0

    lambda_full = logged("refused by a full Lambda")

    # What AWS counted in the same window; absent when the run was not on AWS.
    server = {}
    if os.path.exists(prefix + "-cloudwatch.json"):
        with open(prefix + "-cloudwatch.json", encoding="utf-8") as handle:
            server = json.load(handle)["metrics"]

    total_requests = number(aggregated, "Request Count", "# requests")
    total_failures = number(aggregated, "Failure Count", "# failures")
    throttled = lambda_full + sum(
        logged("throttled on /" + route) for route in ("start", "submit", "results"))

    # When throttling started: the first history row with a non-zero throttle
    # count is not available, so use the point where throughput stopped rising.
    peak_rps = 0.0
    plateau_at = None
    for row in history:
        rps = number(row, "Requests/s", "Total Requests/s")
        user_count = number(row, "User Count", "Users")
        if rps > peak_rps:
            peak_rps = rps
            plateau_at = user_count

    return {
        "prefix": os.path.basename(prefix),
        "users": users,
        "name": name,
        "requests": int(total_requests),
        "failures": int(total_failures),
        "throttled": throttled,
        "throttlePercent": round(100.0 * throttled / total_requests, 2) if total_requests else 0.0,
        "failurePercent": round(100.0 * total_failures / total_requests, 2) if total_requests else 0.0,
        "rps": round(number(aggregated, "Requests/s"), 2),
        "peakRps": round(peak_rps, 2),
        "plateauUsers": int(plateau_at) if plateau_at else 0,
        "median": int(number(aggregated, "Median Response Time", "50%")),
        "p95": int(number(aggregated, "95%", "95%ile")),
        "p99": int(number(aggregated, "99%", "99%ile")),
        "max": int(number(aggregated, "Max Response Time")),
        "endpoints": [
            {
                "name": row.get("Name", ""),
                "method": row.get("Type", row.get("Method", "")),
                "requests": int(number(row, "Request Count", "# requests")),
                "median": int(number(row, "Median Response Time", "50%")),
                "p95": int(number(row, "95%")),
                "rps": round(number(row, "Requests/s"), 2),
            }
            for row in endpoints
        ],
        "distinctFailures": len(failures),
        "http500": sum(int(row["Occurrences"]) for row in failures
                       if "returned 500" in row["Error"]),
        "lambdaFull": lambda_full,
        "lambdaThrottles": int(server["sub_Throttles"]["sum"]) if server else None,
        "api5xx": int(server["api_5XXError"]["sum"]) if server else None,
        "peakLambdas": (server.get("account_ConcurrentExecutions") or {}).get("max"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory", nargs="?", default="load-tests/results")
    parser.add_argument("--markdown", action="store_true", help="emit a markdown table")
    args = parser.parse_args()

    prefixes = sorted({path[: -len("_stats.csv")]
                       for path in glob.glob(os.path.join(args.directory, "*_stats.csv"))})
    if not prefixes:
        print("No Locust CSV files found in %s." % args.directory)
        print("Run load-tests/run-load-test.sh first; it writes them there.")
        return 1

    runs = [run for run in (analyse_run(prefix) for prefix in prefixes) if run]
    runs.sort(key=lambda run: run["users"])

    prediction_path = os.path.join(args.directory, "model-prediction.json")
    prediction = {}
    if os.path.exists(prediction_path):
        with open(prediction_path, encoding="utf-8") as handle:
            prediction = json.load(handle)

    if args.markdown:
        print("| Simulated users | Requests | req/s | Throttled (429) | Throttle rate | "
              "p50 ms | p95 ms | p99 ms | Failures |")
        print("|---|---|---|---|---|---|---|---|---|")
        for run in runs:
            print("| %s | %d | %.2f | %d | %.2f%% | %d | %d | %d | %.2f%% |"
                  % (run["name"], run["requests"], run["rps"], run["throttled"],
                     run["throttlePercent"], run["median"], run["p95"], run["p99"],
                     run["failurePercent"]))
        return 0

    print("=" * 100)
    print(" Load test results from %s" % args.directory)
    print("=" * 100)
    header = ("users", "requests", "req/s", "peak r/s", "429s", "throttle%",
              "p50ms", "p95ms", "p99ms", "fail%")
    print("  " + "".join("%-11s" % column for column in header))
    print("  " + "-" * 96)
    for run in runs:
        print("  " + "".join("%-11s" % value for value in (
            run["name"], run["requests"], run["rps"], run["peakRps"], run["throttled"],
            run["throttlePercent"], run["median"], run["p95"], run["p99"],
            run["failurePercent"])))

    print("\nClient against AWS. Every request Lambda refused must show up at the client,")
    print("as a 500 or as a 429 SERVER_BUSY:")
    print("  " + "".join("%-16s" % column for column in (
        "users", "HTTP 500", "429, full", "429, route", "Lambda refused", "API 5XX", "agree")))
    for run in runs:
        agree = run["http500"] + run["lambdaFull"] == run["lambdaThrottles"]
        print("  " + "".join("%-16s" % value for value in (
            run["name"], run["http500"], run["lambdaFull"],
            run["throttled"] - run["lambdaFull"], run["lambdaThrottles"], run["api5xx"],
            "yes" if agree else "NO")))

    print("\nPer-endpoint detail:")
    for run in runs:
        print("\n  %d users (%s)" % (run["users"], run["prefix"]))
        for endpoint in run["endpoints"]:
            print("    %-28s %7d req  %6.2f r/s  p50 %5d ms  p95 %5d ms"
                  % (endpoint["name"][:28], endpoint["requests"], endpoint["rps"],
                     endpoint["median"], endpoint["p95"]))

    if prediction:
        print("\n" + "=" * 100)
        print(" Measured against the capacity model")
        print("=" * 100)
        rows = prediction.get("capacity", {}).get("rows", [])
        target = next((r for r in rows if r["targetThrottlePercent"] == 1.0), None)
        if target:
            print("  Erlang-B predicted %d sustainable users at a 1%% throttle budget (%.1f req/s)."
                  % (target["sustainableUsers"], target["requestsPerSecond"]))
        measured = [run["users"] for run in runs if run["throttlePercent"] <= 1.0]
        if measured:
            print("  Measured: throttling stayed at or below 1%% up to %d users." % max(measured))
        over = [run for run in runs if run["throttlePercent"] > 1.0]
        if over:
            print("  Measured: throttling first exceeded 1%% at %d users (%.2f%%)."
                  % (over[0]["users"], over[0]["throttlePercent"]))
        print("\n  Per-run comparison with the simulation:")
        by_users = {r["simulatedUsers"]: r for r in prediction.get("runs", [])}
        print("    %-9s %-14s %-14s %-14s %s"
              % ("users", "predicted r/s", "measured r/s", "pred throttle%", "meas throttle%"))
        for run in runs:
            predicted = by_users.get(run["users"])
            if predicted:
                print("    %-9d %-14s %-14s %-14s %s"
                      % (run["users"], predicted["acceptedPerSecond"], run["rps"],
                         predicted["throttleRatePercent"], run["throttlePercent"]))
            else:
                print("    %-9d %-14s %-14s %-14s %s"
                      % (run["users"], "not modelled", run["rps"], "-", run["throttlePercent"]))
        print("\n  A large gap means an assumption in ServiceModel is wrong. Replace the")
        print("  service times with the measured CloudWatch Duration and re-run the model.")

    print("\nRemember to attach, for each run: the Locust HTML report, the CloudWatch")
    print("dashboard screenshot showing Throttles and ConcurrentExecutions, and the")
    print("queue's ApproximateAgeOfOldestMessage chart.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
