"""The template validator and its mutation runner, run as the student runs them."""
import json
import os
import pathlib
import subprocess
import sys

import pytest

from conftest import load_template

ROOT = pathlib.Path(__file__).resolve().parents[2]
VALIDATOR = ROOT / "infra" / "validate_template.py"
TEMPLATE = ROOT / "infra" / "template-week1.yaml"


def run_validator(template=None):
    env = dict(os.environ)
    if template is not None:
        env["CFN_TEMPLATE"] = str(template)
    return subprocess.run([sys.executable, str(VALIDATOR)], capture_output=True,
                          text=True, env=env, encoding="utf-8")


def test_real_template_passes_without_override():
    result = run_validator()
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("right, wrong", [
    ("                credentials: !Ref LabRoleArn\n", ""),
    ("s3:path/${CodeBucket}/${CodeKeyWeb}", "s3:path/${ReportsBucket}/${CodeKeyWeb}"),
    ("                httpMethod: GET\n", "                httpMethod: PUT\n"),
], ids=["no role", "another bucket", "another method"])
def test_the_page_route_reads_the_page_and_nothing_else(tmp_path, right, wrong):
    """API Gateway goes there with LabRole, which may read every bucket of the account."""
    text = TEMPLATE.read_text(encoding="utf-8")
    assert text.count(right) == 1
    copy = tmp_path / "template.yaml"
    copy.write_text(text.replace(right, wrong), encoding="utf-8")
    result = run_validator(copy)
    assert result.returncode == 1
    assert "PROBLEM GET /app" in result.stdout


def test_any_other_route_needs_a_function(tmp_path):
    text = TEMPLATE.read_text(encoding="utf-8")
    copy = tmp_path / "template.yaml"
    copy.write_text(text.replace("          /app:\n", "          /files:\n"), encoding="utf-8")
    result = run_validator(copy)
    assert result.returncode == 1
    assert "exposes GET /files but no handler registers it" in result.stdout


def page_route():
    body = load_template()["Resources"]["RestApi"]["Properties"]["Body"]
    route = body["paths"]["/app"]["get"]
    return route["responses"], route["x-amazon-apigateway-integration"]["responses"]


def headers_of(reply):
    """API Gateway wants a fixed value in single quotes and a name declared by the method."""
    values = {name[len("method.response.header."):]: value
              for name, value in reply["responseParameters"].items()}
    assert all(value[0] == value[-1] == "'" for value in values.values())
    return {name: value[1:-1] for name, value in values.items()}


def test_the_page_comes_with_its_headers():
    declared, replies = page_route()
    headers = headers_of(replies["200"])
    assert headers == {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    }
    assert set(declared["200"]["headers"]) == set(headers)


def test_what_s3_says_about_an_error_stays_inside():
    """Its XML names buckets and keys."""
    declared, replies = page_route()
    assert set(replies) == {"200", "default"}
    error = replies["default"]
    assert error["statusCode"] == "502"
    assert headers_of(error) == {"Content-Type": "application/json"}
    assert set(declared["502"]["headers"]) == {"Content-Type"}
    # S3 answers in XML; without a template for that type the text would pass through.
    assert set(error["responseTemplates"]) == {"application/json", "application/xml"}
    for text in error["responseTemplates"].values():
        assert json.loads(text)["error"]["code"] == "PAGE_UNAVAILABLE"


def test_the_dashboard_can_be_switched_off():
    template = load_template()
    setting = template["Parameters"]["DashboardEnabled"]
    assert (setting["Default"], setting["AllowedValues"]) == ("on", ["on", "off"])
    assert (template["Resources"]["Dashboard"]["Condition"]
            == template["Outputs"]["DashboardUrl"]["Condition"] == "HasDashboard")


def test_lambda_proxy_integration_with_get_is_rejected(tmp_path):
    text = TEMPLATE.read_text(encoding="utf-8")
    needle = "            get:\n"
    start = text.index(needle)
    method_at = text.index("httpMethod: POST", start)
    mutated = text[:method_at] + "httpMethod: GET" + text[method_at + len("httpMethod: POST"):]
    copy = tmp_path / "template.yaml"
    copy.write_text(mutated, encoding="utf-8")

    result = run_validator(copy)

    assert result.returncode == 1
    assert "must be POST" in result.stdout


def test_every_deliberate_error_is_caught(tmp_path):
    log = tmp_path / "mutation.txt"
    before = TEMPLATE.read_bytes()
    result = subprocess.run([sys.executable, str(ROOT / "infra" / "mutation_test.py"),
                             "--log", str(log)], capture_output=True, text=True,
                            encoding="utf-8")
    assert result.returncode == 0, result.stdout
    assert "8/8 caught" in log.read_text(encoding="utf-8")
    assert TEMPLATE.read_bytes() == before, "the runner must never touch the real template"


def test_all_functions_together_stay_within_ten_instances():
    """The Learner Lab allows 10 running Lambda instances for the account, not per function."""
    defaults = [spec["Default"] for name, spec in load_template()["Parameters"].items()
                if name.endswith("ReservedConcurrency")]
    assert len(defaults) == 5 and sum(defaults) <= 10


def test_a_number_written_into_a_function_counts_towards_the_limit(tmp_path):
    text = TEMPLATE.read_text(encoding="utf-8")
    copy = tmp_path / "template.yaml"
    copy.write_text(text.replace("!Ref ReportsReservedConcurrency", "9"), encoding="utf-8")
    result = run_validator(copy)
    assert result.returncode == 1
    assert "adds up to 18 across all functions" in result.stdout


def test_the_throttle_alarm_names_the_limit_in_force():
    """This text is in the alarm e-mail. It said 10 when the function had 5 instances."""
    alarm = load_template()["Resources"]["SubmissionsThrottleAlarm"]["Properties"]
    assert "${SubmissionsReservedConcurrency}" in alarm["AlarmDescription"]


def test_grading_never_pulls_more_batches_than_it_has_instances():
    """Otherwise refused batches count as failed receives and end up in the DLQ."""
    template = load_template()
    mapping = template["Resources"]["GradingEventSourceMapping"]["Properties"]
    assert mapping["ScalingConfig"]["MaximumConcurrency"] == "GradingReservedConcurrency"
    # SQS accepts no value below 2 here
    assert template["Parameters"]["GradingReservedConcurrency"]["Default"] >= 2


def test_grading_keeps_up_with_the_submit_route():
    """Otherwise the queue grows for as long as students hand in papers. On 2026-12-23 it
    did, at 1,000 users: 2 instances, 10 papers at a time (evidence/week3/after/run2)."""
    template = load_template()
    mapping = template["Resources"]["GradingEventSourceMapping"]["Properties"]
    memory = template["Resources"]["GradingFunction"]["Properties"]["MemorySize"]
    submit = next(entry for entry in template["Resources"]["ApiStage"]["Properties"]["MethodSettings"]
                  if entry["ResourcePath"] == "/~1exams~1{examId}~1submit")
    between_batches = 0.9  # seconds an instance waits for its next batch, queue full
    paper = {256: 0.093, 1024: 0.022}[memory]  # seconds, measured at 1,000 users
    batch = mapping["BatchSize"]
    instances = template["Parameters"]["GradingReservedConcurrency"]["Default"]
    papers_per_second = instances * batch / (between_batches + batch * paper)
    assert papers_per_second >= submit["ThrottlingRateLimit"]


def test_route_limits_stay_below_what_the_exam_function_can_serve():
    template = load_template()
    instances = template["Parameters"]["SubmissionsReservedConcurrency"]["Default"]
    settings = {entry["ResourcePath"]: entry for entry in
                template["Resources"]["ApiStage"]["Properties"]["MethodSettings"]}
    routes = [settings[path] for path in ("/~1exams~1{examId}~1start", "/~1exams~1{examId}~1submit",
                                          "/~1results~1{submissionId}")]
    slowest_request = 0.025  # seconds, the busiest minutes of 2026-12-23 at 1,024 MB
    assert sum(route["ThrottlingRateLimit"] for route in routes) < instances / slowest_request
    # Fewer than the instances refuses students while Lambda is idle; more at once
    # would only be refused one step later.
    assert {route["ThrottlingBurstLimit"] for route in routes} == {instances}


def test_a_full_lambda_reaches_the_client_as_429():
    """Lambda refuses with 429 when no instance is free; API Gateway hid that as a 500."""
    body = load_template()["Resources"]["RestApi"]["Properties"]["Body"]
    reply = body["x-amazon-apigateway-gateway-responses"]["INTEGRATION_FAILURE"]
    assert reply["statusCode"] == "429"
    assert reply["responseParameters"]["gatewayresponse.header.Retry-After"] == "'2'"
    assert json.loads(reply["responseTemplates"]["application/json"]) == {"error": {
        "code": "SERVER_BUSY",
        "message": "All exam servers are busy. Retry in a few seconds."}}


def test_a_crash_in_any_function_raises_an_alarm():
    """A crashed function has the same response type as a full one, so the client gets
    429 for both, and the api-5xx alarm fires for both. This one tells them apart."""
    alarm = load_template()["Resources"]["LambdaErrorsAlarm"]["Properties"]
    assert (alarm["Namespace"], alarm["MetricName"]) == ("AWS/Lambda", "Errors")
    assert "Dimensions" not in alarm, "without a dimension the metric covers every function"
    assert alarm["Threshold"] == 1
    assert alarm["AlarmActions"] == ["AlertsTopic"]


def test_alarms_that_count_events_also_see_counts_that_arrive_late():
    """The crash of 2026-12-23, 17:39 UTC reached CloudWatch after the alarm had judged that
    minute, so nobody was told. One bad minute out of the last five is enough now."""
    alarms = [resource["Properties"] for resource in load_template()["Resources"].values()
              if resource["Type"] == "AWS::CloudWatch::Alarm"]
    counting = [alarm for alarm in alarms if alarm.get("Statistic") == "Sum" and alarm["Threshold"] <= 5]
    assert len(counting) == 7
    for alarm in counting:
        assert (alarm.get("DatapointsToAlarm"), alarm["EvaluationPeriods"]) == (1, 5), alarm["AlarmName"]


def test_any_other_gateway_error_names_its_type():
    """AWS does not document which type a full Lambda produces. This reply showed it on
    2026-12-23, when the 429 above was still attached to API_CONFIGURATION_ERROR."""
    body = load_template()["Resources"]["RestApi"]["Properties"]["Body"]
    reply = body["x-amazon-apigateway-gateway-responses"]["DEFAULT_5XX"]
    assert "statusCode" not in reply, "every error would get the same status"
    text = reply["responseTemplates"]["application/json"]
    assert json.loads(text.replace("$context.error.messageString", '"m"')) == {
        "error": {"code": "$context.error.responseType", "message": "m"}}
