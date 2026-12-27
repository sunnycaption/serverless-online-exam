"""scripts/run-week4.sh deletes a working system in its second step, so it has to stop
before that when the new one could not work, and at every step that fails."""
import shutil

import pytest

from harness import mock_aws

pytestmark = pytest.mark.skipif(
    not (shutil.which("bash") and shutil.which("zip")),
    reason="the script needs a Linux shell with zip and python3",
)


def part1(work, **settings):
    """No stack name is typed, so the clean-up is not confirmed. LOAD_PYTHON=true skips
    the check for packages that only later steps need."""
    done, calls = mock_aws.run_script("../scripts/run-week4.sh", work, "part1",
                                      OUT=(work / "out").as_posix(), LOAD_PYTHON="true", **settings)
    changes = ("create", "put", "delete", "update", "deploy", "cp")
    return done, [" ".join(call[:2]) for call in calls if call[1].startswith(changes)]


def test_a_labrole_closed_to_api_gateway_stops_before_anything_changes(tmp_path):
    done, changes = part1(tmp_path, MOCK_AWS_NO_TRUST="1")
    assert done.returncode == 1
    assert not changes
    assert "API Gateway may not use" in (tmp_path / "out" / "00-labrole.txt").read_text()


def test_a_failed_trial_leaves_the_running_system_alone(tmp_path):
    done, changes = part1(tmp_path, MOCK_AWS_THROUGH_ROLE="500")
    assert done.returncode == 1
    assert [change for change in changes if "delete" in change] == ["apigateway delete-rest-api"]


def test_a_step_that_fails_is_the_last_one(tmp_path):
    done, changes = part1(tmp_path)
    assert done.returncode == 1
    assert "Confirmation did not match" in done.stdout
    assert changes[-1] == "apigateway delete-rest-api"
    assert (tmp_path / "out.tgz").exists(), "the transcripts so far are needed most now"


def test_the_finish_does_without_the_dashboard_before_it_deletes_everything(tmp_path):
    out = tmp_path / "out"
    done, calls = mock_aws.run_script("../scripts/run-week4.sh", tmp_path, "finish",
                                      typed=mock_aws.STACK + "\n", OUT=out.as_posix(), LOAD_PYTHON="true")
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    order = [" ".join(call[:2]) for call in calls]
    assert order.index("cloudformation deploy") < order.index("cloudformation delete-stack")
    assert "Dashboards left: none. Alarms left: 12." in (out / "21-dashboard-off.txt").read_text()
    assert "Nothing of %s is left." % mock_aws.STACK in (out / "22-final-cleanup.txt").read_text()
