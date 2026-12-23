"""The template validator and its mutation runner, run as the student runs them."""
import json
import os
import pathlib
import re
import subprocess
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
VALIDATOR = ROOT / "infra" / "validate_template.py"
TEMPLATE = ROOT / "infra" / "template-week1.yaml"


def run_validator(template=None):
    env = dict(os.environ)
    if template is not None:
        env["CFN_TEMPLATE"] = str(template)
    return subprocess.run([sys.executable, str(VALIDATOR)], capture_output=True,
                          text=True, env=env, encoding="utf-8")


def load_template():
    """The template as plain data; !Ref, !Sub and the like become their text."""
    class Loader(yaml.SafeLoader):
        pass

    def plain(loader, _suffix, node):
        build = {yaml.ScalarNode: loader.construct_scalar,
                 yaml.SequenceNode: loader.construct_sequence,
                 yaml.MappingNode: loader.construct_mapping}[type(node)]
        return build(node)

    Loader.add_multi_constructor("!", plain)
    return yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=Loader)


def test_real_template_passes_without_override():
    result = run_validator()
    assert result.returncode == 0, result.stdout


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
    assert "7/7 caught" in log.read_text(encoding="utf-8")
    assert TEMPLATE.read_bytes() == before, "the runner must never touch the real template"


def test_submissions_routes_are_throttled_below_the_lambda_reserve():
    """Otherwise the 10 slots run out first and the client gets a 500, not a 429."""
    text = TEMPLATE.read_text(encoding="utf-8")
    settings = text[text.index("      MethodSettings:"):]
    settings = settings[:settings.index("      Tags:")]
    for path in ("/~1exams~1{examId}~1start", "/~1exams~1{examId}~1submit",
                 "/~1results~1{submissionId}"):
        assert '"%s"' % path in settings
    bursts = [int(n) for n in re.findall(r"ThrottlingBurstLimit: (\d+)", settings)]
    assert len(bursts) == 3 and sum(bursts) < 10


def test_a_full_lambda_reaches_the_client_as_429():
    """Lambda refuses with 429 when no instance is free; API Gateway hid that as a 500."""
    body = load_template()["Resources"]["RestApi"]["Properties"]["Body"]
    reply = body["x-amazon-apigateway-gateway-responses"]["API_CONFIGURATION_ERROR"]
    assert reply["statusCode"] == "429"
    assert reply["responseParameters"]["gatewayresponse.header.Retry-After"] == "'2'"
    assert json.loads(reply["responseTemplates"]["application/json"]) == {"error": {
        "code": "SERVER_BUSY",
        "message": "All exam servers are busy. Retry in a few seconds."}}
