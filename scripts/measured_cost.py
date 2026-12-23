#!/usr/bin/env python3
"""Cost of real load test runs, from what CloudWatch measured.

cost_model.py estimates from the source code. This prices the measured usage of
each run instead, with the same unit prices, and scales the cost per submitted
paper to larger cohorts. No AWS access needed, so anyone can re-check it.

Usage: python3 scripts/measured_cost.py evidence/week3/load
"""
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(1, os.path.join(sys.path[0], "..", "load-tests"))
from analyze_results import run_name  # noqa: E402
from cost_model import PRICE  # noqa: E402

# Runs before 2026-12-24 did not record the memory size; both functions had 256 MB.
MEMORY_MB = {"sub": 256, "grad": 256}


def run_cost(data):
    metrics = data["metrics"]

    def total(label):
        return metrics[label]["sum"]

    papers = total("q_sent")
    return papers, {
        "API Gateway": total("api_Count") * PRICE["apigw_request"],
        "Lambda": sum(total(fn + "_Invocations") * PRICE["lambda_request"]
                      + total(fn + "_DurationTotal") / 1000 * mb / 1024 * PRICE["lambda_gb_second"]
                      for fn, mb in data.get("memoryMb", MEMORY_MB).items()),
        "DynamoDB": sum(entry["sum"] * PRICE["ddb_" + label.split("_")[1]]
                        for label, entry in metrics.items() if label.startswith("ddb_")),
        # Send per paper, receive and delete per batch of ten.
        "SQS": papers * 1.2 * PRICE["sqs_request"],
    }


def main(directory):
    runs = []
    for path in glob.glob(os.path.join(directory, "*-cloudwatch.json")):
        with open(path, encoding="utf-8") as handle:
            papers, lines = run_cost(json.load(handle))
        runs.append((run_name(path), papers, lines))
    if not runs:
        sys.exit("no *-cloudwatch.json in %s" % directory)
    runs.sort(key=lambda run: run[0])
    names = list(runs[0][2])
    print("%-10s %-8s %s %-10s %s" % ("users", "papers", " ".join("%-12s" % n for n in names),
                                     "total", "per paper"))
    for (_, name), papers, lines in runs:
        cost = sum(lines.values())
        print("%-10s %-8d %s $%-9.4f $%.6f" % (
            name, papers, " ".join("$%-11.5f" % lines[n] for n in names), cost, cost / papers))
    papers = sum(run[1] for run in runs)
    cost = sum(sum(run[2].values()) for run in runs)
    print("all        %-8d total $%.4f, $%.6f per paper" % (papers, cost, cost / papers))
    print("\nAt that cost per paper (request charges only; 12 alarms and the dashboard add $4.20 a month):")
    for students in (1000, 10000, 100000):
        print("  %7d papers  $%.2f" % (students, students * cost / papers))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "evidence/week3/load")
