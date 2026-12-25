#!/usr/bin/env python3
"""The whole platform on one computer: the real handlers behind HTTP, AWS in memory.

    python3 tests/harness/local_server.py [--port 8000]

prints an address to open in a browser, with scripts/sample-exam.json already open
to students. Nothing is stored: stopping the program forgets everything. The browser
tests use the same server.
"""
import argparse
import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)

import conftest  # noqa: E402
import fakes  # noqa: E402

PAGE = os.path.join(ROOT, "web", "index.html")


def page_headers():
    """What API Gateway sends along with the page, as the template says."""
    body = conftest.load_template()["Resources"]["RestApi"]["Properties"]["Body"]
    integration = body["paths"]["/app"]["get"]["x-amazon-apigateway-integration"]
    return {name.rsplit(".", 1)[1]: value[1:-1]
            for name, value in integration["responses"]["200"]["responseParameters"].items()}


class LocalApi:
    """Stands in for API Gateway and for the queue trigger."""

    def __init__(self, stub, port=0, grading_delay=1.0):
        from auth import handler as auth
        from exams import handler as exams
        from reports import handler as reports
        from submissions import handler as submissions

        self.stub = stub
        self.grading_delay = grading_delay
        self.page_headers = page_headers()
        self.lock = threading.RLock()  # the fake tables are plain dicts
        self.routes = [
            (method, resource, re.compile(re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", resource)), module)
            for module in (auth, exams, submissions, reports)
            for method, resource in module._router._routes
        ]
        platform = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                platform.answer(self)

            do_POST = do_GET

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.base = "http://127.0.0.1:%d/dev" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, request):
        url = urlsplit(request.path)
        path = url.path[len("/dev"):]
        body = request.rfile.read(int(request.headers.get("Content-Length") or 0)).decode("utf-8")
        if (request.command, path) == ("GET", "/app"):
            with open(PAGE, "rb") as handle:
                return self.send(request, 200, self.page_headers, handle.read())
        for method, resource, pattern, module in self.routes:
            match = pattern.fullmatch(path)
            if match and method == request.command:
                event = conftest.api_event(method, resource, body or None, match.groupdict(),
                                           query=dict(parse_qsl(url.query)))
                event["headers"] = dict(request.headers)
                with self.lock:
                    reply = module.lambda_handler(event, fakes.FakeContext())
                if resource.endswith("/submit"):
                    threading.Timer(self.grading_delay, self.grade).start()
                return self.send(request, reply["statusCode"], reply["headers"],
                                 reply["body"].encode("utf-8"))
        # What API Gateway says about a path it does not know.
        return self.send(request, 403, {"Content-Type": "application/json"},
                         b'{"message":"Missing Authentication Token"}')

    @staticmethod
    def send(request, status, headers, body):
        request.send_response(status)
        for name, value in dict(headers, **{"Content-Length": str(len(body))}).items():
            request.send_header(name, value)
        request.end_headers()
        request.wfile.write(body)

    def grade(self):
        """What the SQS trigger does: hand the waiting papers to the grading function."""
        from grading import handler as grading

        with self.lock:
            event = self.stub.sqs.as_event()
            self.stub.sqs.messages.clear()
            grading.lambda_handler(event, fakes.FakeContext())

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8000)
    port = parser.parse_args().port

    patch = conftest.pytest.MonkeyPatch()
    conftest.set_environment(patch)
    api = LocalApi(conftest.build_stub(patch), port)

    seed_users = conftest.load_script("load-tests/seed_users.py")
    with open(os.path.join(ROOT, "scripts", "sample-exam.json"), encoding="utf-8") as handle:
        exam = json.load(handle)
    seed_users.publish_exam(seed_users.admin_session(api.base, conftest.TEST_ADMIN_CODE),
                            api.base, exam)
    print("Open %s/app (Ctrl+C stops it)" % api.base, flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        api.close()


if __name__ == "__main__":
    main()
