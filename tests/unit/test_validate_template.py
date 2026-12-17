"""The template validator and its mutation runner, run as the student runs them."""
import os
import pathlib
import subprocess
import sys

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
