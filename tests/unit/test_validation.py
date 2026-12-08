import json

import pytest

from common import validation as v
from common.errors import PayloadTooLarge, ValidationError


# --- body parsing -----------------------------------------------------------


def test_parse_body_accepts_object():
    assert v.parse_body(json.dumps({"a": 1}), 1000) == {"a": 1}


@pytest.mark.parametrize("raw", [None, "", "not json", "[1,2,3]", '"a string"', "42", "null", "{"])
def test_parse_body_rejects_non_objects(raw):
    with pytest.raises(ValidationError):
        v.parse_body(raw, 1000)


def test_parse_body_enforces_size_limit():
    with pytest.raises(PayloadTooLarge):
        v.parse_body(json.dumps({"x": "y" * 5000}), 1000)


def test_size_limit_counts_bytes_not_characters():
    """A multi-byte payload must not slip past a byte budget."""
    with pytest.raises(PayloadTooLarge):
        v.parse_body(json.dumps({"x": "ạ" * 200}), 300)


# --- register ---------------------------------------------------------------


def test_register_happy_path_normalises_email_and_defaults_role():
    out = v.validate_register(
        {"email": "  Thuy@Example.COM ", "password": "Str0ng!pass", "fullName": " Le Thi Thanh Thuy "}
    )
    assert out["email"] == "thuy@example.com"
    assert out["fullName"] == "Le Thi Thanh Thuy"
    assert out["role"] == "student"


@pytest.mark.parametrize(
    "email",
    ["plainaddress", "no-at-sign.com", "a@b", "a@@b.com", "a b@c.com", "a@b.c", "@example.com",
     "a@example..com", "x" * 250 + "@example.com"],
)
def test_register_rejects_bad_emails(email):
    with pytest.raises(ValidationError):
        v.validate_register({"email": email, "password": "Str0ng!pass", "fullName": "Thanh Thuy"})


@pytest.mark.parametrize(
    "password",
    ["short1!", "alllowercase", "ALLUPPERCASE", "12345678", "onlylower123", "x" * 200 + "A1!"],
)
def test_register_enforces_password_policy(password):
    with pytest.raises(ValidationError):
        v.validate_register({"email": "a@example.com", "password": password, "fullName": "Thanh Thuy"})


def test_register_accepts_three_character_classes():
    assert v.validate_register(
        {"email": "a@example.com", "password": "Abcdef12", "fullName": "Thanh Thuy"}
    )["role"] == "student"


def test_register_rejects_unknown_fields():
    """Mass-assignment guard: a client cannot smuggle in extra attributes."""
    with pytest.raises(ValidationError) as exc:
        v.validate_register(
            {"email": "a@example.com", "password": "Str0ng!pass", "fullName": "T T",
             "tokenVersion": 99, "status": "active"}
        )
    assert "status" in str(exc.value) or "tokenVersion" in str(exc.value)


def test_register_rejects_bad_role():
    with pytest.raises(ValidationError):
        v.validate_register(
            {"email": "a@example.com", "password": "Str0ng!pass", "fullName": "T T", "role": "root"}
        )


def test_register_rejects_control_characters_in_name():
    with pytest.raises(ValidationError):
        v.validate_register(
            {"email": "a@example.com", "password": "Str0ng!pass", "fullName": "Thanh\x00Thuy"}
        )


@pytest.mark.parametrize("value", [None, 123, [], {}, True])
def test_register_rejects_wrong_types(value):
    with pytest.raises(ValidationError):
        v.validate_register({"email": value, "password": "Str0ng!pass", "fullName": "T T"})


# --- login ------------------------------------------------------------------


def test_login_happy_path():
    assert v.validate_login({"email": "A@B.com", "password": "x"})["email"] == "a@b.com"


def test_login_rejects_extra_fields():
    with pytest.raises(ValidationError):
        v.validate_login({"email": "a@b.com", "password": "x", "role": "admin"})


# --- exams ------------------------------------------------------------------


def test_create_exam_defaults():
    out = v.validate_create_exam({"title": "Cloud Midterm", "durationMinutes": 45})
    assert out["passScore"] == 50 and out["shuffleQuestions"] is True and out["status"] == "draft"


@pytest.mark.parametrize("duration", [0, -5, 481, 1000])
def test_create_exam_rejects_bad_duration(duration):
    with pytest.raises(ValidationError):
        v.validate_create_exam({"title": "Cloud Midterm", "durationMinutes": duration})


def test_create_exam_rejects_boolean_as_duration():
    """True == 1 in Python; an int check that forgets bool is a real hole."""
    with pytest.raises(ValidationError):
        v.validate_create_exam({"title": "Cloud Midterm", "durationMinutes": True})


def test_create_exam_rejects_non_boolean_shuffle_flag():
    with pytest.raises(ValidationError):
        v.validate_create_exam(
            {"title": "Cloud Midterm", "durationMinutes": 30, "shuffleQuestions": "yes"}
        )


# --- questions --------------------------------------------------------------


def good_question(**overrides):
    question = {"text": "Which AWS service is serverless compute?",
                "options": ["Lambda", "EC2", "ECS", "Batch"], "answerIndex": 0}
    question.update(overrides)
    return question


def test_questions_happy_path():
    out = v.validate_questions({"questions": [good_question(), good_question(points=5)]})
    assert len(out) == 2 and out[0]["points"] == 1 and out[1]["points"] == 5


@pytest.mark.parametrize(
    "overrides",
    [
        {"options": ["only one"]},
        {"options": []},
        {"options": ["a"] * 7},
        {"options": ["same", "same"]},
        {"options": ["a", ""]},
        {"options": ["a", None]},
        {"options": "not a list"},
        {"answerIndex": 4},
        {"answerIndex": -1},
        {"answerIndex": "0"},
        {"answerIndex": True},
        {"text": "hi"},
        {"text": ""},
    ],
)
def test_questions_reject_bad_shapes(overrides):
    with pytest.raises(ValidationError):
        v.validate_questions({"questions": [good_question(**overrides)]})


def test_questions_reject_empty_list_and_oversized_batch():
    with pytest.raises(ValidationError):
        v.validate_questions({"questions": []})
    with pytest.raises(ValidationError):
        v.validate_questions({"questions": [good_question()] * 101})


def test_questions_reject_unknown_nested_field():
    with pytest.raises(ValidationError):
        v.validate_questions({"questions": [good_question(answer="Lambda")]})


def test_questions_reject_non_object_entry():
    with pytest.raises(ValidationError):
        v.validate_questions({"questions": ["not an object"]})


# --- submit -----------------------------------------------------------------


def test_submit_happy_path_drops_nulls():
    out = v.validate_submit({"answers": {"q_1": 0, "q_2": 3, "q_3": None}})
    assert out == {"q_1": 0, "q_2": 3}


@pytest.mark.parametrize(
    "answers",
    [{"q_1": 6}, {"q_1": -1}, {"q_1": "0"}, {"q_1": True}, {"q_1": 1.0},
     {"bad id!": 0}, {"": 0}, {"q" * 100: 0}],
)
def test_submit_rejects_bad_answers(answers):
    with pytest.raises(ValidationError):
        v.validate_submit({"answers": answers})


def test_submit_rejects_non_object_answers():
    for value in ([], "x", 5, None):
        with pytest.raises(ValidationError):
            v.validate_submit({"answers": value})


def test_submit_rejects_too_many_answers():
    with pytest.raises(ValidationError):
        v.validate_submit({"answers": {"q_%d" % i: 0 for i in range(201)}})


# --- path and query parameters ---------------------------------------------


def test_path_param_happy_path():
    assert v.path_param({"pathParameters": {"examId": "ex_abc123"}}, "examId") == "ex_abc123"


@pytest.mark.parametrize(
    "value", [None, "", "../etc/passwd", "ex abc", "ex/abc", "a" * 65, "ex;DROP", "ex'--"]
)
def test_path_param_rejects_bad_values(value):
    with pytest.raises(ValidationError):
        v.path_param({"pathParameters": {"examId": value}}, "examId")


def test_path_param_rejects_missing_section():
    with pytest.raises(ValidationError):
        v.path_param({}, "examId")


def test_query_int_bounds_and_default():
    assert v.query_int({}, "limit", 1, 100, 50) == 50
    assert v.query_int({"queryStringParameters": {"limit": "10"}}, "limit", 1, 100, 50) == 10
    for bad in ("0", "101", "abc", "-5", "1.5"):
        with pytest.raises(ValidationError):
            v.query_int({"queryStringParameters": {"limit": bad}}, "limit", 1, 100, 50)
