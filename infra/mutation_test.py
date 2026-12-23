#!/usr/bin/env python3
"""Prove infra/validate_template.py catches real mistakes (mutation testing).

Each mutation injects one deliberate error into a temporary COPY of the template,
runs the validator on that copy (via CFN_TEMPLATE) and requires it to fail with
the expected message. The real template is never written.

A mutation whose original text is no longer in the template counts as a FAILURE,
so a template edit cannot silently turn a check into a no-op.

Run:  python infra/mutation_test.py --log evidence/week2/mutation-test.txt
Exit status 0 only when every mutation is caught.
"""
import argparse
import datetime
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(ROOT, "infra", "template-week1.yaml")
VALIDATOR = os.path.join(ROOT, "infra", "validate_template.py")

# (name, original text, replacement, phrase the validator must print)
MUTATIONS = [
    ("1. vuot gioi han concurrency (MaxValue 10 -> 50)",
     "    Default: 5\n    MinValue: 1\n    MaxValue: 10\n",
     "    Default: 5\n    MinValue: 1\n    MaxValue: 50\n",
     "above the limit of 10"),
    ("2. doi ten route /exams/{examId}/start -> /begin",
     "          /exams/{examId}/start:\n",
     "          /exams/{examId}/begin:\n",
     "no handler registers it"),
    ("3. thieu AttributeDefinition submittedAt cua bang submissions",
     "        - AttributeName: submittedAt\n          AttributeType: S\n",
     "",
     "not in AttributeDefinitions"),
    ("4. thieu bien moi truong GRADING_QUEUE_URL",
     "          GRADING_QUEUE_URL: !Ref GradingQueue\n",
     "",
     "GRADING_QUEUE_URL is not in its environment"),
    ("5. them mot IAM role",
     "  AlertsTopic:\n",
     "  ExtraRole:\n    Type: AWS::IAM::Role\n    Properties: {}\n\n  AlertsTopic:\n",
     "forbids creating IAM"),
    ("6. dung YAML anchor",
     "      RedrivePolicy:\n",
     "      RedrivePolicy: &redrive\n",
     "YAML anchor"),
    ("7. integration GET /exams khai httpMethod GET thay vi POST",
     "          /exams:\n            get:\n              responses:\n                \"200\":\n"
     "                  description: ok\n              x-amazon-apigateway-integration:\n"
     "                type: aws_proxy\n                httpMethod: POST\n",
     "          /exams:\n            get:\n              responses:\n                \"200\":\n"
     "                  description: ok\n              x-amazon-apigateway-integration:\n"
     "                type: aws_proxy\n                httpMethod: GET\n",
     "must be POST"),
    ("8. tong concurrency cua 5 function vuot 10 (grading 2 -> 3)",
     "    Default: 2\n    MinValue: 1\n    MaxValue: 10\n",
     "    Default: 3\n    MinValue: 1\n    MaxValue: 10\n",
     "adds up to 11 across all functions"),
]


def validate(path):
    env = dict(os.environ, CFN_TEMPLATE=path, PYTHONIOENCODING="utf-8")
    result = subprocess.run([sys.executable, VALIDATOR], capture_output=True, text=True,
                            env=env, encoding="utf-8")
    return result.returncode, result.stdout + result.stderr


def commit_hash():
    try:
        return subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True).stdout.strip() or "?"
    except OSError:
        return "?"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", help="also write the transcript to this file")
    args = parser.parse_args(argv)

    original = open(TEMPLATE, encoding="utf-8").read()
    lines = [
        "=" * 72,
        "Mutation test: infra/validate_template.py",
        "UTC time : %s" % datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ"),
        "Commit   : %s" % commit_hash(),
        "=" * 72,
    ]
    code, output = validate(TEMPLATE)
    baseline_ok = code == 0
    lines.append("baseline (template goc): %s" % ("PASS" if baseline_ok else "FAIL\n" + output))

    caught = 0
    with tempfile.TemporaryDirectory() as tmp:
        for name, old, new, expected in MUTATIONS:
            if original.count(old) != 1:
                lines.append("[FAIL] %s -> chuoi goc khong xuat hien dung 1 lan" % name)
                continue
            path = os.path.join(tmp, "template.yaml")
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(original.replace(old, new, 1))
            code, output = validate(path)
            problem = next((l.strip() for l in output.splitlines() if expected in l), "")
            if code == 1 and problem:
                caught += 1
                lines.append("[CAUGHT] %s\n         %s" % (name, problem))
            else:
                lines.append("[MISSED] %s (exit %d)\n%s" % (name, code, output))

    lines.append("")
    lines.append("Result: %d/%d caught, baseline %s"
                 % (caught, len(MUTATIONS), "PASS" if baseline_ok else "FAIL"))
    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    if args.log:
        os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
        with open(args.log, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    return 0 if baseline_ok and caught == len(MUTATIONS) else 1


if __name__ == "__main__":
    sys.exit(main())
