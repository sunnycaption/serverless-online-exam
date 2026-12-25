"""infra/cleanup.sh against a stand-in AWS command that remembers what was deleted."""
import shutil

import pytest

from harness import mock_aws

pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="cleanup.sh needs bash")

STACK = mock_aws.STACK
REPORTS, CODE = mock_aws.BUCKETS


def cleanup(work, *arguments, typed=STACK + "\n", **settings):
    done, calls = mock_aws.run_script("cleanup.sh", work, *arguments, typed=typed, **settings)
    return done, [call for call in calls if call[1].startswith("delete")]


def about(deletions, bucket):
    return [call[1] for call in deletions if bucket in call]


def test_another_name_deletes_nothing(tmp_path):
    done, deletions = cleanup(tmp_path, "--all", typed="serverless-online-exam-prod\n")
    assert done.returncode == 1
    assert not deletions


def test_an_unknown_option_deletes_nothing(tmp_path):
    done, deletions = cleanup(tmp_path, "--al")
    assert done.returncode != 0
    assert not deletions


def test_without_all_the_results_and_the_keys_stay(tmp_path):
    done, deletions = cleanup(tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert [call[1] for call in deletions] == ["delete-stack", "delete-log-group"]
    assert REPORTS in done.stdout and CODE in done.stdout


def test_all_deletes_everything_and_proves_it(tmp_path):
    done, deletions = cleanup(tmp_path, "--all")
    assert done.returncode == 0, done.stdout + done.stderr
    assert [call[1] for call in deletions][:2] == ["delete-stack", "delete-log-group"]
    for bucket in (REPORTS, CODE):
        # S3 lists 1,000 versions at a time, and lets go of a bucket only when it is empty.
        assert about(deletions, bucket) == ["delete-objects", "delete-objects", "delete-bucket"]
    [keys] = [call for call in deletions if call[1] == "delete-parameters"]
    assert {"/serverless-online-exam/dev/jwt-secret", "/serverless-online-exam/dev/admin-code"} < set(keys)
    assert done.stdout.count("  none ") == 12
    assert "Nothing of %s is left" % STACK in done.stdout


def test_all_goes_on_where_an_interrupted_run_stopped(tmp_path):
    done, deletions = cleanup(tmp_path, "--all", MOCK_AWS_NO_STACK="1")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "delete-stack" not in [call[1] for call in deletions]
    assert about(deletions, REPORTS)[-1] == about(deletions, CODE)[-1] == "delete-bucket"


@pytest.mark.parametrize("trouble, line", [
    ({"MOCK_AWS_STAYS": "dynamodb list-tables"}, "DynamoDB tables: %s-exams" % STACK),
    ({"MOCK_AWS_DENIED": "sns list-topics"}, "SNS topics: no answer"),
], ids=["a table stays", "a service does not answer"])
def test_anything_short_of_nothing_left_is_a_failure(tmp_path, trouble, line):
    done, _ = cleanup(tmp_path, "--all", MOCK_AWS_NO_STACK="1", **trouble)
    assert done.returncode == 1
    assert "  LEFT   " + line in done.stdout
    assert "Nothing of" not in done.stdout
