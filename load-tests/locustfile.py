"""Locust load test for the exam submission path.

What is measured: POST /exams/{examId}/start, POST /exams/{examId}/submit and
GET /results/{submissionId}, the three routes of the submissions function.

What is deliberately NOT measured here: registration and login. Those run
PBKDF2 at 210,000 iterations and would saturate the auth function long before
the submission path showed anything interesting. Accounts and tokens are
prepared beforehand by load-tests/seed_users.py. A separate user class below,
behind the "auth" tag, exists for when login itself is the subject.

Vocabulary, because these four numbers are different and the report must not
confuse them:

  simulated users     Locust greenlets. Each one sits in think time most of the
                      time, so 1,000 users is NOT 1,000 requests in flight.
  HTTP concurrency    requests actually in flight at one instant.
  Lambda concurrency  function instances executing at one instant. The lab allows
                      10, of which this function has 5; beyond that Lambda
                      refuses, which is what the Throttles metric counts.
  requests per second throughput. Bounded by Lambda concurrency divided by mean
                      duration: 5 / 0.024 s is about 208 rps, whatever the
                      number of simulated users.

A 429 is a successful measurement, not a test failure. Throttled requests are
recorded as their own named entries so the report can state the throttle rate
rather than hiding it inside a generic failure count.

Run headless:
    locust -f load-tests/locustfile.py --headless -u 200 -r 20 -t 5m \
           --host "$API_BASE_URL" --csv load-tests/results/run

Run with the web UI:
    locust -f load-tests/locustfile.py --host "$API_BASE_URL"
"""
import datetime
import itertools
import json
import os
import random
import threading
import time

from locust import HttpUser, SequentialTaskSet, between, events, tag, task

TOKENS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tokens.json")

_token_cycle = None
_token_lock = threading.Lock()
_seed = {}
# Counters reported in the summary at the end of the run.
_stats = {"throttled_start": 0, "throttled_submit": 0, "throttled_results": 0, "lambda_full": 0,
          "submit_retried": 0, "papers_lost": 0, "attempt_limit": 0, "submitted": 0,
          "graded": 0, "grading_timeout": 0, "started": 0}
_stats_lock = threading.Lock()
_grading_latencies = []


def bump(name, amount=1):
    with _stats_lock:
        _stats[name] = _stats.get(name, 0) + amount


def count_refusal(response, route_counter):
    """A 429 comes from the route limit, or from Lambda having no free instance."""
    bump("lambda_full" if "SERVER_BUSY" in response.text else route_counter)


def grading_seconds(result):
    """Submitted to graded, both stamped by the server (to the second)."""
    submitted, graded = (
        datetime.datetime.fromisoformat(result[key].replace("Z", "+00:00"))
        for key in ("submittedAt", "gradedAt"))
    return (graded - submitted).total_seconds()


def load_seed():
    global _token_cycle, _seed
    if not os.path.exists(TOKENS_PATH):
        raise RuntimeError(
            "%s not found. Run load-tests/seed_users.py first." % TOKENS_PATH
        )
    with open(TOKENS_PATH, encoding="utf-8") as handle:
        _seed = json.load(handle)
    tokens = _seed.get("tokens", [])
    if not tokens:
        raise RuntimeError("tokens.json contains no tokens")
    _token_cycle = itertools.cycle(tokens)
    return _seed


def next_token():
    # itertools.cycle is not thread-safe, and Locust runs many greenlets.
    with _token_lock:
        return next(_token_cycle)


@events.init.add_listener
def on_init(environment, **kwargs):
    seed = load_seed()
    print("Loaded %d tokens, exam %s, seeded %s"
          % (len(seed["tokens"]), seed.get("examId"), seed.get("createdAt")))


@events.test_stop.add_listener
def on_stop(environment, **kwargs):
    """Print the numbers the report needs, including the throttle rate."""
    total_requests = environment.stats.total.num_requests
    throttled = (_stats["throttled_start"] + _stats["throttled_submit"]
                 + _stats["throttled_results"] + _stats["lambda_full"])
    print("\n" + "=" * 68)
    print(" Load test summary")
    print("=" * 68)
    print("  attempts started          %d" % _stats["started"])
    print("  papers submitted          %d" % _stats["submitted"])
    print("  throttled on /start       %d" % _stats["throttled_start"])
    print("  throttled on /submit      %d" % _stats["throttled_submit"])
    print("  throttled on /results     %d" % _stats["throttled_results"])
    print("  refused by a full Lambda  %d" % _stats["lambda_full"])
    print("  submits sent again        %d" % _stats["submit_retried"])
    print("  papers lost               %d" % _stats["papers_lost"])
    print("  attempt limit (not load)  %d" % _stats["attempt_limit"])
    print("  total requests            %d" % total_requests)
    if total_requests:
        print("  throttle rate             %.2f%%" % (100.0 * throttled / total_requests))
    print("  results confirmed graded  %d" % _stats["graded"])
    print("  grading poll timeouts     %d" % _stats["grading_timeout"])
    if _grading_latencies:
        ordered = sorted(_grading_latencies)
        print("  submitted to graded p50   %.0fs" % ordered[len(ordered) // 2])
        print("  submitted to graded p95   %.0fs" % ordered[int(len(ordered) * 0.95)])
        print("  submitted to graded max   %.0fs" % ordered[-1])
    print("=" * 68)
    print("  A 429 is the concurrency cap working as configured, not a defect.")
    print("  Cross-check against CloudWatch: Lambda Throttles for the")
    print("  submissions function, and ApproximateAgeOfOldestMessage on the queue.")
    print("=" * 68 + "\n")


class SitExam(SequentialTaskSet):
    # Every early exit uses reschedule=False so the user waits wait_time
    # (5-15 s) first: reschedule=True retried instantly and turned the first
    # u200 run (2026-12-17) into a 300 req/s retry storm against the throttle.
    """One student: start the paper, answer it, submit, then poll the result."""

    def on_start(self):
        record = next_token()
        self.token = record["token"]
        self.email = record["email"]
        self.exam_id = _seed.get("examId") or os.environ.get("EXAM_ID", "")
        self.submission_id = None
        self.questions = []
        self.headers = {"Authorization": "Bearer %s" % self.token,
                        "Content-Type": "application/json"}

    @task
    def start_attempt(self):
        with self.client.post(
            "/exams/%s/start" % self.exam_id,
            headers=self.headers, name="POST /exams/{id}/start", catch_response=True,
        ) as response:
            if response.status_code == 429 and "ATTEMPT_LIMIT_REACHED" in response.text:
                # The API answers a finished student's new /start with 429, not 409.
                bump("attempt_limit")
                response.success()
                self.interrupt(reschedule=False)
            elif response.status_code == 429:
                count_refusal(response, "throttled_start")
                # Counted as a success so that the failure column stays
                # meaningful; the throttle rate is reported separately.
                response.success()
                self.interrupt(reschedule=False)
            elif response.status_code == 200:
                payload = response.json()
                self.submission_id = payload["submissionId"]
                self.questions = payload.get("questions", [])
                bump("started")
                response.success()
            elif response.status_code == 409:
                # Attempt limit reached: this student already sat the exam.
                response.success()
                self.interrupt(reschedule=False)
            else:
                response.failure("start returned %s: %s"
                                 % (response.status_code, response.text[:120]))
                self.interrupt(reschedule=False)

    @task
    def answer_the_paper(self):
        """Think time proportional to the paper length.

        Without this the test would be a request flood rather than an exam, and
        the relationship between simulated users and Lambda concurrency would
        stop resembling anything real.
        """
        seconds = min(30.0, max(1.0, len(self.questions) * random.uniform(0.15, 0.4)))
        time.sleep(seconds)

    @task
    def submit_answers(self):
        if not self.submission_id:
            self.interrupt(reschedule=False)
            return
        # Answer most questions, leave a few blank, as a real cohort would.
        answers = {}
        for question in self.questions:
            if random.random() < 0.92:
                answers[question["questionId"]] = random.randrange(len(question["options"]))
        # A 429 means nothing was executed, so a client keeps the paper and sends it
        # again. That is the point of answering 429 instead of 500.
        for attempt in range(1, 7):
            with self.client.post(
                "/exams/%s/submit" % self.exam_id,
                json={"answers": answers}, headers=self.headers,
                name="POST /exams/{id}/submit", catch_response=True,
            ) as response:
                if response.status_code == 429:
                    count_refusal(response, "throttled_submit")
                    response.success()
                elif response.status_code == 202:
                    bump("submitted")
                    response.success()
                    return
                elif response.status_code == 409:
                    response.success()  # already submitted
                    self.interrupt(reschedule=False)
                else:
                    response.failure("submit returned %s: %s"
                                     % (response.status_code, response.text[:120]))
                    self.interrupt(reschedule=False)
            bump("submit_retried")
            time.sleep(attempt * random.uniform(1, 3))
        bump("papers_lost")
        self.interrupt(reschedule=False)

    @task
    def wait_for_the_grade(self):
        """Poll until graded, which measures the asynchronous SQS path.

        This is where a grading backlog becomes visible: the API stays fast
        while results take longer and longer to appear.
        """
        if not self.submission_id:
            self.interrupt(reschedule=False)
            return
        deadline = time.time() + 120
        attempt = 0
        while time.time() < deadline:
            attempt += 1
            with self.client.get(
                "/results/%s" % self.submission_id,
                headers=self.headers, name="GET /results/{id}", catch_response=True,
            ) as response:
                if response.status_code == 429:
                    count_refusal(response, "throttled_results")
                    response.success()
                elif response.status_code == 200:
                    response.success()
                    result = response.json()
                    if result.get("status") == "graded":
                        bump("graded")
                        with _stats_lock:
                            _grading_latencies.append(grading_seconds(result))
                        return
                else:
                    response.failure("results returned %s" % response.status_code)
                    return
            # Back off so polling does not itself become the load.
            time.sleep(min(10.0, 2.0 * attempt))
        bump("grading_timeout")

    @task
    def done(self):
        self.interrupt(reschedule=False)


class ExamTaker(HttpUser):
    """The main load profile: students sitting the exam."""

    tasks = [SitExam]
    # Gap between finishing one paper and a token being reused for another.
    wait_time = between(5, 15)


@tag("auth")
class LoginOnly(HttpUser):
    """Separate profile for measuring the login path on its own.

    Run with: locust -f load-tests/locustfile.py --tags auth -u 20 -r 2 -t 2m
    Keep the user count low. PBKDF2 at 210,000 iterations is intentionally
    expensive, and this function has a single instance, so a large run
    here measures nothing except the throttle.
    """

    wait_time = between(3, 8)

    @task
    def login(self):
        record = next_token()
        password = os.environ.get("LOCUST_PASSWORD", "LoadTest!2026")
        with self.client.post(
            "/auth/login", json={"email": record["email"], "password": password},
            name="POST /auth/login", catch_response=True,
        ) as response:
            if response.status_code in (200, 429):
                response.success()
            else:
                response.failure("login returned %s" % response.status_code)
