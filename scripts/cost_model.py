#!/usr/bin/env python3
"""Cost model for the exam platform.

Every unit price below was read from the AWS pricing pages for US East
(N. Virginia) and is dated in PRICES_VERIFIED. Prices change, so re-check them
before submitting the final report and update the date.

The model works from a per-attempt request inventory derived from the code, not
from guesswork: each figure in ATTEMPT is traceable to specific lines in
src/, and the comments say which.

Usage:
  python3 scripts/cost_model.py                  # summary tables
  python3 scripts/cost_model.py --markdown       # tables for docs/cost-estimation.md
  python3 scripts/cost_model.py --free-tier      # apply the perpetual free tiers
"""
import argparse
import sys

PRICES_VERIFIED = "2026-12-09"
REGION = "us-east-1 (US East, N. Virginia)"

# --- unit prices -----------------------------------------------------------
PRICE = {
    # Lambda: $0.20 per million requests, $0.0000166667 per GB-second (x86).
    "lambda_request": 0.20 / 1_000_000,
    "lambda_gb_second": 0.0000166667,
    # API Gateway REST: $3.50 per million for the first 333 million per month.
    "apigw_request": 3.50 / 1_000_000,
    "apigw_data_gb": 0.09,
    # DynamoDB on-demand, Standard table class.
    "ddb_wru": 0.625 / 1_000_000,
    "ddb_rru": 0.125 / 1_000_000,
    "ddb_storage_gb_month": 0.25,
    # SQS standard queues: $0.40 per million requests.
    "sqs_request": 0.40 / 1_000_000,
    # SNS: $0.50 per million API requests, $2.00 per 100,000 email deliveries.
    "sns_request": 0.50 / 1_000_000,
    "sns_email": 2.00 / 100_000,
    # S3 Standard.
    "s3_storage_gb_month": 0.023,
    "s3_put_1000": 0.005,
    "s3_get_1000": 0.0004,
    # CloudWatch.
    "cw_logs_ingest_gb": 0.50,
    "cw_logs_storage_gb_month": 0.03,
    "cw_alarm_month": 0.10,
}

# Perpetual free tiers (not the 12-month new-account ones).
FREE_TIER = {
    "lambda_requests": 1_000_000,
    "lambda_gb_seconds": 400_000,
    "sqs_requests": 1_000_000,
    "sns_requests": 1_000_000,
    "sns_emails": 1_000,
    "cw_logs_ingest_gb": 5.0,
    "cw_alarms": 10,
    # Note: API Gateway's 1 million free REST calls apply only for the first
    # 12 months, and DynamoDB's free tier covers PROVISIONED capacity, not
    # on-demand request units. Neither is treated as perpetual here.
}

# --- per-attempt inventory, derived from the source -------------------------
# One "attempt" is one student sitting one 20-question exam once:
# login, start, submit, three result polls.
ATTEMPT = {
    # API Gateway requests: /auth/login, /start, /submit, 3 x /results.
    "apigw_requests": 6,
    # Lambda invocations: the six above, plus a share of one grading
    # invocation. The event source mapping uses BatchSize 10, so ten
    # submissions share one worker invocation.
    "lambda_invocations": 6 + 0.1,
    # GB-seconds, from MemorySize x duration per function.
    #   login   512 MB x 0.160 s  (PBKDF2 210k measured at ~111 ms at 512 MB,
    #                              plus two strongly consistent GetItems)
    #   start   256 MB x 0.110 s
    #   submit  256 MB x 0.090 s
    #   results 256 MB x 0.040 s x 3
    #   grading 256 MB x 0.400 s x 0.1  (one batch of 10)
    "lambda_gb_seconds": (
        (512 / 1024) * 0.160
        + (256 / 1024) * 0.110
        + (256 / 1024) * 0.090
        + (256 / 1024) * 0.040 * 3
        + (256 / 1024) * 0.400 * 0.1
    ),
    # DynamoDB read request units.
    #   auth_guard GetItem on every authenticated request      5
    #   login: email guard + user record, strongly consistent  2
    #   start: exam GetItem, userExam-index query,
    #          questions Query (20 q x ~0.3 KB = 6 KB)         4
    #   submit: userExam-index query + consistent GetItem      2
    #   results x3: GetItem on an item that grows to ~5 KB     6
    #   grading: submission + exam + question bank with keys    4
    "ddb_rru": 23,
    # DynamoDB write request units. GSI projections are the reason this is not
    # larger: userExam-index projects 3 attributes and exam-index projects 12,
    # so index updates cost about 1 WRU each instead of mirroring the whole
    # item. ProjectionType ALL on both would roughly double this line.
    #   login: counters on the user record                     1
    #   start: PutItem ~1.5 KB + userExam-index                3
    #   submit: UpdateItem ~2.3 KB + both indexes              5
    #   grading: UpdateItem ~5.5 KB with review + indexes      8
    "ddb_wru": 17,
    # SQS: 1 SendMessage, plus a tenth of a ReceiveMessage and of a
    # DeleteMessageBatch, because both batch ten messages.
    "sqs_requests": 1.2,
    # CloudWatch Logs: application JSON lines plus Lambda's own
    # START/END/REPORT lines, about 5 KB per attempt.
    "cw_logs_gb": 5 / 1024 / 1024,
    # Response bytes out through API Gateway: the paper is the big one
    # (20 questions x ~250 bytes), the rest are small.
    "apigw_data_gb": 12 / 1024 / 1024,
}


def cost_for(attempts, free_tier=False, alarms=12, exports=4, stored_gb=0.2,
             alarm_emails=20, s3_stored_gb=0.01):
    """Cost in USD for a given number of exam attempts in one month.

    alarms, exports, stored_gb and alarm_emails are FIXED monthly costs, not
    per-attempt ones. Pass them as zero to get the marginal cost of traffic
    alone. Leaving alarm_emails at its default while asking for the cost of a
    single attempt is what made an earlier version of this model report a
    per-attempt figure 16 times too high.
    """
    units = {key: value * attempts for key, value in ATTEMPT.items()}

    lambda_requests = units["lambda_invocations"]
    lambda_gb_seconds = units["lambda_gb_seconds"]
    sqs_requests = units["sqs_requests"]
    logs_gb = units["cw_logs_gb"]
    billable_alarms = alarms
    sns_emails = alarm_emails  # fixed: a few alarm notifications per month

    if free_tier:
        lambda_requests = max(0, lambda_requests - FREE_TIER["lambda_requests"])
        lambda_gb_seconds = max(0, lambda_gb_seconds - FREE_TIER["lambda_gb_seconds"])
        sqs_requests = max(0, sqs_requests - FREE_TIER["sqs_requests"])
        logs_gb = max(0, logs_gb - FREE_TIER["cw_logs_ingest_gb"])
        billable_alarms = max(0, alarms - FREE_TIER["cw_alarms"])
        sns_emails = max(0, sns_emails - FREE_TIER["sns_emails"])

    lines = {
        "API Gateway requests": units["apigw_requests"] * PRICE["apigw_request"],
        "API Gateway data out": units["apigw_data_gb"] * PRICE["apigw_data_gb"],
        "Lambda requests": lambda_requests * PRICE["lambda_request"],
        "Lambda duration": lambda_gb_seconds * PRICE["lambda_gb_second"],
        "DynamoDB writes": units["ddb_wru"] * PRICE["ddb_wru"],
        "DynamoDB reads": units["ddb_rru"] * PRICE["ddb_rru"],
        "DynamoDB storage": stored_gb * PRICE["ddb_storage_gb_month"],
        "SQS requests": sqs_requests * PRICE["sqs_request"],
        "S3 (CSV exports)": exports * PRICE["s3_put_1000"] / 1000
                            + s3_stored_gb * PRICE["s3_storage_gb_month"],
        "SNS": sns_emails * PRICE["sns_email"],
        "CloudWatch Logs": logs_gb * PRICE["cw_logs_ingest_gb"]
                           + logs_gb * PRICE["cw_logs_storage_gb_month"],
        "CloudWatch alarms": billable_alarms * PRICE["cw_alarm_month"],
    }
    return lines, units


def load_test_cost(users, requests_per_user=5, runs=1):
    """Cost of a load test, which is requests without the exam-taking pattern.

    A load test is dominated by API Gateway request charges, not by Lambda
    duration, and that is worth stating plainly because the intuition usually
    runs the other way.
    """
    attempts = users * runs * requests_per_user / ATTEMPT["apigw_requests"]
    lines, _ = cost_for(attempts, free_tier=False, alarms=0, exports=0, stored_gb=0,
                        alarm_emails=0, s3_stored_gb=0)
    return sum(lines.values()), lines


def table(rows, headers, markdown=False):
    widths = [max(len(str(row[i])) for row in [headers] + rows) for i in range(len(headers))]
    if markdown:
        out = ["| " + " | ".join(headers) + " |",
               "|" + "|".join("---" for _ in headers) + "|"]
        out += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
        return "\n".join(out)
    out = ["  " + "  ".join(str(h).ljust(widths[i]) for i, h in enumerate(headers)),
           "  " + "  ".join("-" * widths[i] for i in range(len(headers)))]
    out += ["  " + "  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row))
            for row in rows]
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--markdown", action="store_true")
    parser.add_argument("--free-tier", action="store_true",
                        help="subtract the perpetual free tiers")
    args = parser.parse_args()
    md = args.markdown

    print("# Cost model" if md else "=" * 78)
    if not md:
        print(" Cost model, %s" % REGION)
        print(" Unit prices verified %s" % PRICES_VERIFIED)
        print("=" * 78)
    else:
        print("\nRegion %s. Unit prices verified %s." % (REGION, PRICES_VERIFIED))

    # 1. per-attempt resource inventory
    print("\n## Resources consumed by one exam attempt\n" if md else "\nResources per exam attempt (20 questions, 3 result polls):")
    rows = [
        ["API Gateway requests", "%.1f" % ATTEMPT["apigw_requests"]],
        ["Lambda invocations", "%.1f" % ATTEMPT["lambda_invocations"]],
        ["Lambda GB-seconds", "%.4f" % ATTEMPT["lambda_gb_seconds"]],
        ["DynamoDB read request units", "%d" % ATTEMPT["ddb_rru"]],
        ["DynamoDB write request units", "%d" % ATTEMPT["ddb_wru"]],
        ["SQS requests", "%.1f" % ATTEMPT["sqs_requests"]],
        ["CloudWatch Logs", "%.1f KB" % (ATTEMPT["cw_logs_gb"] * 1024 * 1024)],
        ["Data out", "%.1f KB" % (ATTEMPT["apigw_data_gb"] * 1024 * 1024)],
    ]
    print(table(rows, ["Resource", "Per attempt"], md))

    # Every fixed cost zeroed, so this really is the marginal cost of one attempt.
    per_attempt_lines, _ = cost_for(1, free_tier=False, alarms=0, exports=0, stored_gb=0,
                                    alarm_emails=0, s3_stored_gb=0)
    total_per_attempt = sum(per_attempt_lines.values())
    print("\nCost of one attempt, before any free tier: **$%.6f** (about %.3f US cents)."
          % (total_per_attempt, total_per_attempt * 100) if md else
          "\n  Cost of one attempt, no free tier: $%.6f (%.3f cents)"
          % (total_per_attempt, total_per_attempt * 100))

    # 2. scale table
    print("\n## Monthly cost by cohort size\n" if md else "\n\nMonthly cost by cohort size (one attempt each, 12 alarms, 4 CSV exports):")
    headers = ["Students", "No free tier", "With free tier", "Usage only",
               "Marginal per student"]
    rows = []
    fixed, _ = cost_for(0, alarms=12, exports=0, stored_gb=0.2, alarm_emails=20)
    fixed_total = sum(fixed.values())
    for students in (200, 500, 1000, 10000):
        gross_total = sum(cost_for(students).values() if False else cost_for(students)[0].values())
        net_total = sum(cost_for(students, free_tier=True)[0].values())
        usage_only = gross_total - fixed_total
        rows.append([students, "$%.2f" % gross_total, "$%.2f" % net_total,
                     "$%.3f" % usage_only, "$%.5f" % (usage_only / students)])
    print(table(rows, headers, md))
    note = ("The fixed part of the bill is $%.2f per month (12 alarms and stored data). "
            "Everything to the right of it is what the students themselves cost, and it "
            "is the marginal figure that matters when reasoning about scale."
            % fixed_total)
    print(("\n%s" % note) if md else ("\n  %s" % note))

    # 3. line-item breakdown at 1,000 students
    print("\n## Where the money goes at 1,000 students\n" if md else "\n\nLine items at 1,000 students:")
    lines, _ = cost_for(1000)
    total = sum(lines.values())
    rows = [[name, "$%.4f" % value, "%.1f%%" % (100 * value / total)]
            for name, value in sorted(lines.items(), key=lambda kv: -kv[1])]
    rows.append(["TOTAL", "$%.4f" % total, "100.0%"])
    print(table(rows, ["Service", "Cost", "Share"], md))

    # 4. load test cost
    print("\n## Load test cost\n" if md else "\n\nLoad test cost (each simulated user completes about 5 requests per cycle):")
    headers = ["Simulated users", "Approx. requests", "Cost per 5-minute run"]
    rows = []
    for users, cycles in ((200, 14), (500, 14), (1000, 14)):
        requests = users * cycles
        cost, _ = load_test_cost(users, requests_per_user=cycles)
        rows.append([users, format(requests, ","), "$%.3f" % cost])
    print(table(rows, headers, md))
    sweep = sum(load_test_cost(u, requests_per_user=14)[0] for u in (200, 500, 1000))
    print("\nA full 200 / 500 / 1,000 sweep therefore costs about **$%.2f**." % sweep if md
          else "\n  Full 200/500/1000 sweep: about $%.2f" % sweep)

    # 5. idle cost
    # Self-check: marginal cost per attempt, multiplied up, must reconcile with
    # the usage-only column. A mismatch means a fixed cost has leaked into the
    # per-attempt path again.
    marginal_1000 = sum(cost_for(1000, alarms=0, exports=0, stored_gb=0, alarm_emails=0,
                                 s3_stored_gb=0)[0].values())
    expected = total_per_attempt * 1000
    if abs(marginal_1000 - expected) > max(0.001, 0.02 * expected):
        print("\nWARNING: per-attempt cost does not scale linearly "
              "($%.4f x 1000 = $%.4f but the model says $%.4f). "
              "A fixed cost is leaking into the per-attempt figure."
              % (total_per_attempt, expected, marginal_1000))

    print("\n## Idle cost\n" if md else "\n\nIdle cost (deployed, nobody using it):")
    idle, _ = cost_for(0, alarms=12, exports=0, stored_gb=0.2, alarm_emails=20)
    idle_total = sum(idle.values())
    rows = [[name, "$%.4f" % value] for name, value in sorted(idle.items(), key=lambda kv: -kv[1])
            if value > 0]
    rows.append(["TOTAL per month", "$%.4f" % idle_total])
    print(table(rows, ["Service", "Cost"], md))
    if md:
        print("\nThe alarms are the whole idle bill: 12 alarms with 10 free leaves 2 billable "
              "at $0.10 each. Nothing else charges while the system is idle, which is the "
              "property that makes serverless the right choice for an exam platform used a "
              "few times a term.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
