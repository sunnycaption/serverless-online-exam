#!/usr/bin/env python3
"""Pull the CloudWatch metrics that corroborate a load test.

Locust reports what the client saw. CloudWatch reports what AWS did. The report
needs both, because a 429 at the client could come from API Gateway throttling
or from Lambda reserved concurrency, and only the server-side metrics tell them
apart.

Usage:
  python3 load-tests/fetch_cloudwatch.py --minutes 15
  python3 load-tests/fetch_cloudwatch.py --minutes 15 --output run-cloudwatch.json
"""
import argparse
import datetime
import json
import os
import sys

try:
    import boto3
except ImportError:
    sys.exit("boto3 is required: pip install -r requirements-dev.txt")

PROJECT = os.environ.get("PROJECT_NAME", "serverless-online-exam")
STAGE = os.environ.get("STAGE", "dev")


def metric(namespace, name, dimensions, statistic="Sum"):
    return {
        "Namespace": namespace,
        "MetricName": name,
        "Dimensions": [{"Name": key, "Value": value} for key, value in dimensions.items()],
        "Statistic": statistic,
    }


def build_queries():
    api_dimensions = {"ApiName": "%s-%s-api" % (PROJECT, STAGE), "Stage": STAGE}
    queries = []
    for short, function in (("sub", "submissions"), ("grad", "grading"), ("auth", "auth")):
        name = "%s-%s-%s" % (PROJECT, STAGE, function)
        for label, statistic in (("Invocations", "Sum"), ("Throttles", "Sum"),
                                 ("Errors", "Sum"), ("ConcurrentExecutions", "Maximum"),
                                 ("Duration", "Average")):
            queries.append(("%s_%s" % (short, label),
                            metric("AWS/Lambda", label, {"FunctionName": name}, statistic)))
        queries.append(("%s_DurationTotal" % short,
                        metric("AWS/Lambda", "Duration", {"FunctionName": name}, "Sum")))
        queries.append(("%s_DurationP95" % short,
                        metric("AWS/Lambda", "Duration", {"FunctionName": name}, "p95")))
    # No dimensions means every function in the account: what the lab's limit counts.
    queries.append(("account_ConcurrentExecutions",
                    metric("AWS/Lambda", "ConcurrentExecutions", {}, "Maximum")))
    for label in ("Count", "4XXError", "5XXError"):
        queries.append(("api_%s" % label, metric("AWS/ApiGateway", label, api_dimensions, "Sum")))
    queries.append(("api_Latency", metric("AWS/ApiGateway", "Latency", api_dimensions, "p95")))
    for short, queue in (("q", "grading"), ("dlq", "grading-dlq")):
        name = "%s-%s-%s" % (PROJECT, STAGE, queue)
        for label in ("ApproximateNumberOfMessagesVisible", "ApproximateAgeOfOldestMessage"):
            queries.append(("%s_%s" % (short, label),
                            metric("AWS/SQS", label, {"QueueName": name}, "Maximum")))
    queries.append(("q_sent", metric("AWS/SQS", "NumberOfMessagesSent",
                                     {"QueueName": "%s-%s-grading" % (PROJECT, STAGE)})))
    # For the bill. A GSI is billed separately and is its own dimension.
    for table, index in (("users", ""), ("exams", ""), ("questions", ""), ("submissions", ""),
                         ("exams", "status-index"), ("submissions", "userExam-index"),
                         ("submissions", "exam-index")):
        dimensions = {"TableName": "%s-%s-%s" % (PROJECT, STAGE, table)}
        if index:
            dimensions["GlobalSecondaryIndexName"] = index
        for short, label in (("rru", "ConsumedReadCapacityUnits"),
                             ("wru", "ConsumedWriteCapacityUnits")):
            queries.append(("ddb_%s_%s%s" % (short, table, "_" + index if index else ""),
                            metric("AWS/DynamoDB", label, dimensions)))
    return queries


def memory_sizes(region):
    """The size in force now, stored with the run so that it is priced correctly later."""
    client = boto3.client("lambda", region_name=region)
    return {short: client.get_function_configuration(
                FunctionName="%s-%s-%s" % (PROJECT, STAGE, name))["MemorySize"]
            for short, name in (("sub", "submissions"), ("grad", "grading"))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=15)
    parser.add_argument("--since", type=int, default=0,
                        help="Start of the window in epoch seconds, instead of --minutes.")
    parser.add_argument("--window-of", default="",
                        help="Re-read the exact window of an earlier --output file, once "
                             "late CloudWatch data points have arrived.")
    parser.add_argument("--period", type=int, default=60)
    parser.add_argument("--output", default="")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    args = parser.parse_args()

    client = boto3.client("cloudwatch", region_name=args.region)
    end = datetime.datetime.now(datetime.timezone.utc)
    start = end - datetime.timedelta(minutes=args.minutes)
    if args.since:
        start = datetime.datetime.fromtimestamp(args.since, datetime.timezone.utc)
    if args.window_of:
        with open(args.window_of, encoding="utf-8") as handle:
            earlier = json.load(handle)
        start, end = (datetime.datetime.fromisoformat(earlier["window"][key])
                      for key in ("start", "end"))
        memory = earlier.get("memoryMb")  # today's size may differ from that run's
    else:
        memory = memory_sizes(args.region)
    # CloudWatch returns the whole minute a window ends in, with whatever ran next.
    end = end.replace(second=0, microsecond=0)
    args.minutes = round((end - start).total_seconds() / 60)

    collected = {}
    for label, spec in build_queries():
        try:
            # Pass only the non-empty list: older botocore rejects an empty one.
            kind = "ExtendedStatistics" if spec["Statistic"].startswith("p") else "Statistics"
            response = client.get_metric_statistics(
                Namespace=spec["Namespace"], MetricName=spec["MetricName"],
                Dimensions=spec["Dimensions"], StartTime=start, EndTime=end,
                Period=args.period, **{kind: [spec["Statistic"]]}
            )
        except Exception as exc:  # noqa: BLE001
            collected[label] = {"error": str(exc)[:160]}
            continue
        points = sorted(response.get("Datapoints", []), key=lambda p: p["Timestamp"])
        key = spec["Statistic"]
        values = [
            point.get(key) if not key.startswith("p") else point["ExtendedStatistics"][key]
            for point in points
        ]
        values = [v for v in values if v is not None]
        collected[label] = {
            "statistic": key,
            "points": len(values),
            "sum": round(sum(values), 2) if values else 0,
            "max": round(max(values), 2) if values else 0,
            "mean": round(sum(values) / len(values), 2) if values else 0,
            "series": [[point["Timestamp"].astimezone(datetime.timezone.utc).strftime("%H:%M"), round(value, 2)]
                       for point, value in zip(points, values)],
        }

    print("=" * 78)
    print(" CloudWatch, %d minutes, region %s" % (args.minutes, args.region))
    print(" Window: %s to %s UTC" % (start.strftime("%H:%M:%S"), end.strftime("%H:%M:%S")))
    print("=" * 78)

    def show(label, title, field="sum", unit=""):
        entry = collected.get(label, {})
        if "error" in entry:
            print("  %-40s unavailable (%s)" % (title, entry["error"][:40]))
        else:
            print("  %-40s %s%s" % (title, entry.get(field, 0), unit))

    print("\n All Lambda functions together (the lab allows 10)")
    show("account_ConcurrentExecutions", "peak concurrent executions", "max")

    print("\n Submissions function")
    show("sub_Invocations", "invocations")
    show("sub_Throttles", "THROTTLES")
    show("sub_Errors", "errors")
    show("sub_ConcurrentExecutions", "peak concurrent executions", "max")
    show("sub_Duration", "mean duration", "mean", " ms")
    show("sub_DurationP95", "p95 duration", "max", " ms")

    print("\n API Gateway")
    show("api_Count", "requests")
    show("api_4XXError", "4XX (includes 429 from the stage throttle)")
    show("api_5XXError", "5XX (includes a full Lambda)")
    show("api_Latency", "p95 latency", "max", " ms")

    print("\n Grading")
    show("grad_Invocations", "worker invocations")
    show("grad_Errors", "worker errors")
    show("grad_Throttles", "worker throttles")
    show("q_sent", "messages queued")
    show("q_ApproximateAgeOfOldestMessage", "worst queue backlog", "max", " s")
    show("dlq_ApproximateNumberOfMessagesVisible", "DEAD LETTERS", "max")

    invocations = collected.get("sub_Invocations", {}).get("sum", 0)
    throttles = collected.get("sub_Throttles", {}).get("sum", 0)
    offered = invocations + throttles
    print("\n Server-side throttle rate for the submissions function:")
    if offered:
        print("   %d throttled of %d offered = %.2f%%" % (throttles, offered, 100.0 * throttles / offered))
    else:
        print("   no data in this window")

    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            json.dump(dict({"region": args.region,
                            "window": {"start": start.isoformat(), "end": end.isoformat()},
                            "metrics": collected},
                           **({"memoryMb": memory} if memory else {})), handle, indent=2)
        print("\n Wrote %s" % args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
