#!/usr/bin/env python3
"""Create exam-taker accounts and cache their tokens before a load test.

Why this exists, and why the load test does not just log in:

Login runs PBKDF2 at 210,000 iterations, which is CPU bound and deliberately
slow. If the load test logged in, the auth function (one instance)
would saturate first and every measurement would describe password hashing
rather than the exam submission path we are trying to measure. Real students
also log in once and then sit the exam, so logging in inside the load loop
would not be realistic either.

So: seed accounts here, once, at a gentle rate; cache the bearer tokens; and
let the load test spend its whole budget on /start and /submit.

Usage:
  export API_BASE_URL=https://abc123.execute-api.us-east-1.amazonaws.com/dev
  export ADMIN_REGISTRATION_CODE=...   # from SSM, see docs/deployment-guide.md
  python3 load-tests/seed_users.py --users 250
"""
import argparse
import base64
import json
import os
import random
import secrets
import string
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    import requests
except ImportError:
    sys.exit("requests is required: pip install -r requirements-dev.txt")

DEFAULT_PASSWORD = os.environ.get("LOCUST_PASSWORD", "LoadTest!2026")
TOKENS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tokens.json")
RUN_SECONDS = 600  # wait for the next full minute, five minutes of load, the last polls

QUESTION_BANK = [
    ("Which AWS service runs code without managing servers?",
     ["AWS Lambda", "Amazon EC2", "Amazon ECS", "AWS Batch"], 0),
    ("Which service is a managed NoSQL key-value database?",
     ["Amazon RDS", "Amazon DynamoDB", "Amazon Redshift", "Amazon Neptune"], 1),
    ("Which service decouples a producer from a consumer with a queue?",
     ["Amazon SNS", "Amazon SQS", "Amazon SES", "AWS Step Functions"], 1),
    ("Which service stores objects and serves them over HTTPS?",
     ["Amazon EBS", "Amazon EFS", "Amazon S3", "Amazon FSx"], 2),
    ("Which service collects metrics, logs and alarms?",
     ["AWS Config", "Amazon CloudWatch", "AWS CloudTrail", "AWS X-Ray"], 1),
    ("What is the maximum timeout of a Lambda function?",
     ["30 seconds", "5 minutes", "15 minutes", "1 hour"], 2),
    ("Which HTTP status does API Gateway return when a request is throttled?",
     ["401", "403", "429", "503"], 2),
    ("What does a DynamoDB write request unit cover?",
     ["Up to 1 KB", "Up to 4 KB", "Up to 64 KB", "Up to 400 KB"], 0),
    ("Which SQS feature moves repeatedly failing messages aside?",
     ["Long polling", "Dead-letter queue", "Visibility timeout", "FIFO ordering"], 1),
    ("What does Lambda reserved concurrency do?",
     ["Pre-warms containers", "Caps and guarantees concurrent executions",
      "Increases memory", "Enables VPC access"], 1),
]


def api(base, path):
    return "%s%s" % (base.rstrip("/"), path)


def random_suffix(length=8):
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=length))


def seconds_left(token):
    """How long a token is still valid, from its own exp claim."""
    claims = token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))
    return claims["exp"] - time.time()


def when_free(call, url, **options):
    """Auth and exams have one Lambda instance each, so a call is refused now and then."""
    for _ in range(30):
        response = call(url, timeout=30, **options)
        if response.status_code != 429:
            break
        time.sleep(random.uniform(0.1, 0.5))
    return response


def create_one(base, index, password, run_tag):
    email = "load-%s-%04d@example.com" % (run_tag, index)
    session = requests.Session()
    try:
        created = when_free(
            session.post, api(base, "/auth/register"),
            json={"email": email, "password": password,
                  "fullName": "Load Test Student %04d" % index, "role": "student"},
        )
        if created.status_code not in (201, 409):
            return None, "register %s: %s" % (created.status_code, created.text[:120])
        logged_in = when_free(
            session.post, api(base, "/auth/login"), json={"email": email, "password": password})
        if logged_in.status_code != 200:
            return None, "login %s: %s" % (logged_in.status_code, logged_in.text[:120])
        return {"email": email, "token": logged_in.json()["accessToken"]}, None
    except requests.RequestException as exc:
        return None, "network: %s" % exc
    finally:
        session.close()


def admin_session(base, admin_code):
    """Log in as an administrator made for this one run.

    The address and the password are random and kept nowhere: with fixed ones, anyone
    who reads this file could log in as an administrator of the deployed system.
    Creating the account needs the registration code from SSM:
      aws ssm get-parameter --name /<project>/<stage>/admin-code \
          --with-decryption --query Parameter.Value --output text
    """
    session = requests.Session()
    account = {"email": "admin-%s@example.com" % secrets.token_hex(6),
               "password": secrets.token_urlsafe(24) + "aA1!"}
    expect(201, "create the administrator", when_free(
        session.post, api(base, "/auth/register"),
        json=dict(account, fullName="Exam Admin", role="admin", adminCode=admin_code)))
    logged_in = expect(200, "log in as administrator", when_free(
        session.post, api(base, "/auth/login"), json=account))
    session.headers["Authorization"] = "Bearer %s" % logged_in["accessToken"]
    return session


def expect(status, action, response):
    if response.status_code != status:
        sys.exit("could not %s: %s %s" % (action, response.status_code, response.text[:200]))
    return response.json()


def publish_exam(session, base, exam):
    """Create an exam, add its questions and open it to students. Returns its id."""
    settings = {name: value for name, value in exam.items() if name != "questions"}
    created = expect(201, "create the exam",
                     when_free(session.post, api(base, "/exams"), json=settings))
    exam_id = created["exam"]["examId"]
    # The API accepts at most 100 questions per request.
    for offset in range(0, len(exam["questions"]), 100):
        expect(201, "add questions", when_free(
            session.post, api(base, "/exams/%s/questions" % exam_id),
            json={"questions": exam["questions"][offset:offset + 100]}))
    set_status(session, base, exam_id, "published")
    return exam_id


def set_status(session, base, exam_id, status):
    expect(200, "set the exam to %s" % status, when_free(
        session.post, api(base, "/exams/%s/status" % exam_id), json={"status": status}))


def load_test_exam(questions, title):
    bank = (QUESTION_BANK[position % len(QUESTION_BANK)] for position in range(questions))
    return {
        "title": title, "description": "Generated for load testing",
        # 10 is the API maximum. With 1, every student is used up within minutes
        # and the rest of the run only measures ATTEMPT_LIMIT_REACHED.
        "durationMinutes": 120, "passScore": 50, "maxAttempts": 10,
        "questions": [
            {"text": "Q%02d. %s" % (position, text), "options": list(options),
             "answerIndex": answer, "points": 1}
            for position, (text, options, answer) in enumerate(bank, 1)
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.environ.get("API_BASE_URL", ""))
    parser.add_argument("--users", type=int, default=250)
    parser.add_argument("--questions", type=int, default=20)
    parser.add_argument("--concurrency", type=int, default=4,
                        help="Parallel seeding requests. Auth has a single Lambda instance; "
                             "refused requests are sent again.")
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--admin-code", default=os.environ.get("ADMIN_REGISTRATION_CODE", ""),
                        help="Administrator registration code from SSM. Needed to create "
                             "the exam, not with --exam-id.")
    parser.add_argument("--exam-id", default="", help="Reuse an existing published exam.")
    parser.add_argument("--title", default="Load Test Exam")
    parser.add_argument("--reuse-tokens", action="store_true",
                        help="Keep the students in tokens.json and only create a new exam, "
                             "so the next run starts with unused attempts.")
    args = parser.parse_args()

    if not args.base_url:
        sys.exit("set API_BASE_URL or pass --base-url")

    if args.reuse_tokens:
        with open(TOKENS_PATH, encoding="utf-8") as handle:
            seed = json.load(handle)
        left = min(seconds_left(student["token"]) for student in seed["tokens"])
        if left < RUN_SECONDS:
            sys.exit("The students' tokens expire before a run would end (%d s left). "
                     "Run this script again without --reuse-tokens." % max(0, left))

    run_tag = random_suffix(6)
    print("Seeding against %s" % args.base_url)

    exam_id = args.exam_id
    if exam_id:
        print("Reusing exam %s" % exam_id)
    else:
        if not args.admin_code:
            sys.exit(
                "An administrator account is needed to create the exam, and admin\n"
                "registration is gated. Supply the code with --admin-code or\n"
                "ADMIN_REGISTRATION_CODE, retrieved with:\n"
                "  aws ssm get-parameter --name /<project>/<stage>/admin-code \\\n"
                "      --with-decryption --query Parameter.Value --output text\n"
                "Alternatively pass --exam-id to reuse an exam that already exists."
            )
        exam_id = publish_exam(admin_session(args.base_url, args.admin_code), args.base_url,
                               load_test_exam(args.questions, args.title))
        print("Created and published exam %s with %d questions" % (exam_id, args.questions))

    if args.reuse_tokens:
        seed["examId"] = exam_id
        with open(TOKENS_PATH, "w", encoding="utf-8") as handle:
            json.dump(seed, handle, indent=2)
        print("Kept %d students, now on exam %s" % (len(seed["tokens"]), exam_id))
        return

    print("Creating %d students at concurrency %d ..." % (args.users, args.concurrency))
    started = time.time()
    tokens = []
    errors = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [
            pool.submit(create_one, args.base_url, index, args.password, run_tag)
            for index in range(args.users)
        ]
        for done, future in enumerate(as_completed(futures), 1):
            record, error = future.result()
            if record:
                tokens.append(record)
            else:
                errors.append(error)
            if done % 25 == 0 or done == args.users:
                print("  %d/%d  ok=%d failed=%d  %.0fs"
                      % (done, args.users, len(tokens), len(errors), time.time() - started))

    with open(TOKENS_PATH, "w", encoding="utf-8") as handle:
        json.dump({"baseUrl": args.base_url, "examId": exam_id, "runTag": run_tag,
                   "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "tokens": tokens}, handle, indent=2)

    print("\nWrote %d tokens to %s" % (len(tokens), TOKENS_PATH))
    if errors:
        print("%d failures; first few:" % len(errors))
        for error in errors[:5]:
            print("  %s" % error)
    print("\nNow run:")
    print("  export EXAM_ID=%s" % exam_id)
    print("  bash load-tests/run-load-test.sh")


if __name__ == "__main__":
    main()
