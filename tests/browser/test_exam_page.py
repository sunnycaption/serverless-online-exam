"""web/index.html in a real Chrome, against the real handlers on a local port.

    pip install playwright        # uses the Chrome that is already installed
    python3 -m pytest tests/browser

Skipped when either is missing.
"""
import json
import re
import time

import pytest

import conftest
from harness.local_server import LocalApi

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect

PASSWORD = "Str0ng!pass"
EXAM = {
    "title": "Đề thử", "durationMinutes": 15, "passScore": 50, "maxAttempts": 1,
    "questions": [
        {"text": "Câu hỏi số %d" % n, "options": ["Đúng %d" % n, "Sai A", "Sai B", "Sai C"],
         "answerIndex": 0, "explanation": "Giải thích %d" % n}
        for n in (1, 2, 3, 4)
    ],
}
BUSY = {"status": 429, "json": {"message": "Too Many Requests"}}
ALL_LAMBDAS_TAKEN = {"status": 429, "json": {"error": {"code": "SERVER_BUSY", "message": "x"}}}
CRASHED = {"status": 502, "json": {"message": "Internal server error"}}


@pytest.fixture(scope="module")
def chrome():
    with playwright.sync_playwright() as driver:
        try:
            browser = driver.chromium.launch(channel="chrome")
        except playwright.Error as exc:
            pytest.skip("Chrome could not be started: %s" % str(exc).splitlines()[0])
        yield browser
        browser.close()


@pytest.fixture
def api(aws_stub):
    server = LocalApi(aws_stub, grading_delay=0.1)
    yield server
    server.close()


class Student:
    """One tab, and the things a student does in it."""

    def __init__(self, page, api):
        self.page, self.api, self.problems = page, api, []
        page.on("pageerror", lambda error: self.problems.append(str(error)))
        page.on("console", lambda message: self.problems.append(message.text)
                if "Content Security Policy" in message.text else None)

    def open(self):
        self.page.goto(self.api.base + "/app")
        return self

    def button(self, name):
        return self.page.get_by_role("button", name=name, exact=True)

    def heading(self):
        return self.page.get_by_role("heading", level=1)

    def sign_up(self, email="sv@example.com", password=PASSWORD):
        self.button("Tạo tài khoản").click()
        self.page.get_by_label("Họ và tên").fill("Sinh Viên")
        self.fill_in(email, password)
        self.button("Tạo tài khoản").click()
        return self

    def log_in(self, email="sv@example.com", password=PASSWORD):
        self.fill_in(email, password)
        self.button("Đăng nhập").click()
        return self

    def fill_in(self, email, password):
        if email:
            self.page.get_by_label("Email").fill(email)
        self.page.get_by_label("Mật khẩu").fill(password)

    def enter(self):
        self.button("Vào thi").click()
        expect(self.page.get_by_role("timer")).to_be_visible()
        return self

    def question(self, number):
        return self.page.get_by_role("group").filter(has_text="Câu hỏi số %d" % number)

    def choose(self, *answers):
        for number, option in enumerate(answers, 1):
            if option:
                self.question(number).get_by_label(option % number if "%" in option else option).check()
        return self

    def all_right(self):
        return self.choose(*["Đúng %d"] * 4)

    def hand_in(self):
        self.button("Nộp bài").click()
        return self

    def sees_score(self, text):
        expect(self.page.get_by_text(text)).to_be_visible(timeout=15000)

    def answers_first(self, path, *replies):
        """The first calls to a path get these replies, later ones the real server."""
        waiting = list(replies)

        def handle(route):
            reply = waiting.pop(0) if waiting else None
            if reply is None:
                route.continue_()
            elif callable(reply):
                reply(route)
            else:
                route.fulfill(**reply)

        self.page.route("**" + path, handle)


@pytest.fixture
def new_student(chrome, api):
    seed_users = conftest.load_script("load-tests/seed_users.py")
    admin = seed_users.admin_session(api.base, conftest.TEST_ADMIN_CODE)
    api.exam_id = seed_users.publish_exam(admin, api.base, EXAM)
    api.publish = lambda exam: seed_users.publish_exam(admin, api.base, exam)
    context, students = chrome.new_context(locale="vi-VN"), []

    def build(clock=None, quick=True):
        page = context.new_page()
        if clock is not None:
            page.clock.install(time=clock)
        # The page spreads its calls over some random seconds; here it never adds any.
        page.add_init_script("Math.random = () => 0;")
        if quick and clock is None:
            page.add_init_script("const wait = window.setTimeout; window.setTimeout = "
                                 "(call, ms) => wait(call, ms > 60000 ? ms : ms / 10);")
        students.append(Student(page, api))
        return students[-1].open()

    yield build
    context.close()
    assert [problem for student in students for problem in student.problems] == []


@pytest.fixture
def student(new_student):
    return new_student().sign_up()


# --- the normal way through -------------------------------------------------


def test_a_student_signs_up_sits_the_exam_and_reads_the_score(student):
    page = student.page
    expect(student.heading()).to_have_text("Đề đang mở")
    expect(page.get_by_text("4 câu, 15 phút, đạt từ 50 điểm")).to_be_visible()
    student.enter().choose("Đúng %d", "Đúng %d", "Đúng %d", "Sai B")
    expect(page.get_by_text("Đã chọn 4/4")).to_be_visible()
    student.hand_in().sees_score("75 điểm")
    expect(page.get_by_text("Đúng 3/4 câu")).to_be_visible()
    expect(page.get_by_text("Đạt", exact=True)).to_be_visible()

    wrong = page.get_by_role("article").filter(has_text="Câu hỏi số 4")
    for text in ("Sai", "Bạn chọn: Sai B", "Đáp án đúng: Đúng 4", "Giải thích 4"):
        expect(wrong.get_by_text(text, exact=True)).to_be_visible()

    student.button("Về danh sách đề").click()
    expect(student.heading()).to_have_text("Đề đang mở")
    student.button("Đăng xuất").click()
    expect(student.heading()).to_have_text("Đăng nhập")
    assert "sv@example.com" not in page.evaluate("JSON.stringify(sessionStorage)")


def test_reloading_keeps_the_paper_and_the_answers(student):
    starts = []
    student.page.on("request", lambda r: starts.append(r) if r.url.endswith("/start") else None)
    student.enter().choose("Sai A", None, "Đúng %d")
    before = student.page.get_by_role("group").all_inner_texts()
    student.page.reload()
    expect(student.page.get_by_text("Đã chọn 2/4")).to_be_visible()
    assert student.page.get_by_role("group").all_inner_texts() == before
    expect(student.question(1).get_by_label("Sai A")).to_be_checked()
    expect(student.question(3).get_by_label("Đúng 3")).to_be_checked()
    assert len(starts) == 1


def test_blanks_are_named_before_the_paper_goes_in(student):
    student.enter()
    cards = student.page.get_by_role("group")
    for position in (0, 2):
        cards.nth(position).get_by_role("radio").first.check()
    student.hand_in()
    dialog = student.page.get_by_role("dialog")
    expect(dialog).to_contain_text("Câu 2, 4")
    student.button("Làm tiếp").click()
    expect(dialog).to_be_hidden()
    expect(student.page.get_by_role("timer")).to_be_visible()
    student.hand_in().button("Nộp luôn").click()
    expect(student.page.get_by_text("Bỏ trống", exact=True)).to_have_count(2, timeout=15000)


def test_the_whole_exam_by_keyboard(student):
    page, keys = student.page, student.page.keyboard
    student.button("Đăng xuất").click()
    expect(page.get_by_label("Email")).to_be_focused()
    keys.type("sv@example.com")
    keys.press("Tab")
    keys.type(PASSWORD)
    keys.press("Enter")
    expect(student.heading()).to_be_focused()
    expect(student.button("Vào thi")).to_be_visible()

    def tab_to(target):
        for _ in range(8):
            keys.press("Tab")
            if target.evaluate("node => node === document.activeElement"):
                return
        pytest.fail("the Tab key does not reach %s" % target)

    tab_to(student.button("Vào thi"))
    keys.press("Enter")
    expect(page.get_by_role("timer")).to_be_visible()
    for position in range(4):
        keys.press("Tab")
        keys.press("Space")
    expect(page.get_by_text("Đã chọn 4/4")).to_be_visible()
    tab_to(student.button("Nộp bài"))
    keys.press("Enter")
    expect(page.get_by_text(re.compile(r"Đúng \d/4 câu"))).to_be_visible(timeout=15000)


# --- time -------------------------------------------------------------------


def ends_in(student, seconds):
    """Move the end of the exam, for the server and for the page, which then reloads."""
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + seconds))
    [attempt] = student.api.stub.submissions.items.values()
    attempt["expiresAt"] = at
    student.page.evaluate("""at => {
        const state = JSON.parse(sessionStorage.exam);
        state.attempt.expiresAt = at;
        sessionStorage.exam = JSON.stringify(state);
    }""", at)
    student.page.reload()
    return student


def test_the_paper_goes_in_by_itself_when_the_time_is_over(new_student):
    student = new_student(quick=False).sign_up().enter().all_right()
    ends_in(student, 3)
    expect(student.page.get_by_role("timer")).to_have_text("00:01")
    student.sees_score("100 điểm")


def test_the_question_about_blanks_does_not_stop_the_clock(new_student):
    student = new_student(quick=False).sign_up().enter().choose("Đúng %d")
    ends_in(student, 4).hand_in()
    expect(student.page.get_by_role("dialog")).to_be_visible()
    student.sees_score("25 điểm")


def test_a_paper_opened_again_after_the_time_goes_in_at_once(student):
    student.enter().all_right()
    ends_in(student, -20).sees_score("100 điểm")


def test_a_tab_in_the_background_still_hands_in(new_student):
    """Chrome lets a repeating timer in a hidden tab run once a minute, and the server
    accepts a paper for one minute after the end. The deadline has a timer of its own."""
    student = new_student(quick=False).sign_up().enter().all_right()
    student.page.add_init_script("window.setInterval = () => 0;")
    ends_in(student, 3).sees_score("100 điểm")


def test_a_clock_set_forward_does_not_end_the_exam(new_student):
    """A computer that starts with the wrong time gets the right one minutes later."""
    student = new_student(clock=time.time()).sign_up().enter().choose("Đúng %d")
    with student.page.expect_response("**/exams?limit=1"):  # asks the server for the time
        student.page.clock.set_system_time(time.time() + 3 * 3600)
    expect(student.page.get_by_role("timer")).to_have_text(re.compile("^14:"))
    expect(student.button("Nộp bài")).to_be_enabled()
    expect(student.page.get_by_text("Đã chọn 1/4")).to_be_visible()


def test_a_clock_set_back_does_not_stretch_the_exam(new_student):
    student = new_student(clock=time.time()).sign_up().enter().choose("Đúng %d")
    student.page.clock.set_system_time(time.time() - 3 * 3600)
    expect(student.page.get_by_role("timer")).to_have_text(re.compile("^19[45]:"))
    student.page.clock.fast_forward("15:01")
    student.sees_score("25 điểm")


def test_the_clock_is_the_one_of_the_server(new_student):
    student = new_student(clock=time.time() + 3 * 3600).sign_up().enter()
    expect(student.page.get_by_role("timer")).to_have_text(re.compile(r"^(15:00|14:5\d)$"))


# --- a busy system, a bad connection ----------------------------------------


def test_the_page_tries_again_when_the_system_is_busy(new_student):
    student = new_student(quick=False)
    busy = student.page.get_by_role("status").filter(has_text="Hệ thống đang bận")
    student.sign_up().button("Đăng xuất").click()

    student.answers_first("/auth/login", BUSY)
    student.log_in()
    expect(busy).to_be_visible()
    expect(student.button("Vào thi")).to_be_visible()
    expect(busy).to_be_hidden()

    student.answers_first("/start", ALL_LAMBDAS_TAKEN)
    student.button("Vào thi").click()
    expect(busy).to_be_visible()
    expect(student.page.get_by_role("timer")).to_be_visible()

    student.answers_first("/submit", CRASHED)
    student.all_right().hand_in()
    expect(busy).to_be_visible()
    expect(student.question(1).get_by_label("Đúng 1")).to_be_disabled()
    student.sees_score("100 điểm")


def test_a_lost_connection_does_not_lose_the_paper(student):
    student.enter().all_right()
    student.answers_first("/submit", lambda route: route.abort(), lambda route: route.abort())
    student.hand_in()
    expect(student.page.get_by_role("status")).to_contain_text("Mất kết nối")
    student.sees_score("100 điểm")


def test_a_lost_reply_leads_to_the_score_too(student):
    """The paper arrived, the answer did not. The second try is refused as a duplicate."""

    def arrives_but_never_answers(route):
        assert route.fetch().status == 202
        route.abort()

    student.enter().all_right()
    student.answers_first("/submit", arrives_but_never_answers)
    student.hand_in().sees_score("100 điểm")


def test_a_lost_reply_while_signing_up(new_student):
    def arrives_but_never_answers(route):
        assert route.fetch().status == 201
        route.abort()

    student = new_student()
    student.answers_first("/auth/register", arrives_but_never_answers)
    student.sign_up()
    expect(student.heading()).to_have_text("Đề đang mở")


# --- the session ends before the exam does ----------------------------------


def end_session(student):
    """The server stops accepting the tokens handed out so far."""
    for user in student.api.stub.users.items.values():
        user["tokenVersion"] = 1


def test_logging_in_again_returns_to_the_paper(student):
    student.enter().choose("Đúng %d", "Đúng %d")
    end_session(student)
    student.hand_in().button("Nộp luôn").click()
    expect(student.heading()).to_have_text("Đăng nhập")
    expect(student.page.get_by_role("alert")).to_contain_text("các câu đã chọn vẫn còn")
    expect(student.page.get_by_label("Email")).to_have_value("sv@example.com")
    student.log_in(email=None)
    expect(student.page.get_by_text("Đã chọn 2/4")).to_be_visible()
    student.all_right().hand_in().sees_score("100 điểm")


def test_the_page_notices_the_end_of_the_session_by_itself(new_student, api):
    """Learning it from the refused submit would leave no time to log in again."""
    api.stub.exams.items[(api.exam_id, None)]["durationMinutes"] = 120
    student = new_student(clock=time.time()).sign_up().enter().choose("Đúng %d")
    end_session(student)
    student.page.clock.fast_forward("01:00:01")
    expect(student.heading()).to_have_text("Đăng nhập")
    student.log_in(email=None)
    expect(student.page.get_by_text("Đã chọn 1/4")).to_be_visible()


def test_the_next_person_does_not_see_the_paper(student):
    student.enter().all_right()
    end_session(student)
    student.hand_in()
    expect(student.heading()).to_have_text("Đăng nhập")
    student.sign_up(email="ban-hoc@example.com")
    expect(student.heading()).to_have_text("Đề đang mở")
    assert "Câu hỏi số" not in student.page.evaluate("JSON.stringify(sessionStorage)")
    student.enter()
    expect(student.page.get_by_text("Đã chọn 0/4")).to_be_visible()


# --- what the page says -----------------------------------------------------


def test_a_finished_exam_opens_the_score(new_student):
    new_student().sign_up().enter().all_right().hand_in().sees_score("100 điểm")
    another_tab = new_student().log_in()
    another_tab.button("Vào thi").click()
    another_tab.sees_score("100 điểm")


def test_an_attempt_that_ran_out_has_no_score(student, api):
    student.enter()
    [attempt] = api.stub.submissions.items.values()
    attempt["expiresAt"] = "2020-01-01T00:00:00Z"
    student.all_right().hand_in()
    expect(student.page.get_by_role("alert")).to_contain_text("quá giờ")
    student.button("Vào thi").click()
    expect(student.page.get_by_role("alert")).to_contain_text("không có điểm")


def test_a_paper_that_cannot_be_graded(student, api):
    api.grade = lambda: None
    student.enter().all_right().hand_in()
    expect(student.page.get_by_text("Đang chấm bài")).to_be_visible()
    [attempt] = api.stub.submissions.items.values()
    attempt["status"] = "failed"
    expect(student.page.get_by_role("alert")).to_contain_text(attempt["submissionId"], timeout=15000)


def test_login_errors_in_vietnamese(new_student):
    student = new_student()
    alert = student.page.get_by_role("alert")
    student.sign_up(password="matkhauyeu")
    expect(alert).to_contain_text("chưa đạt yêu cầu")
    student.page.reload()
    student.sign_up()
    student.button("Đăng xuất").click()
    student.sign_up(password="An0ther!pass")
    expect(alert).to_contain_text("đã có tài khoản")
    student.page.reload()
    for _ in range(4):  # signing up with a taken address already counted as one try
        student.log_in(password="Wr0ng!pass")
        expect(alert).to_contain_text("Sai email hoặc mật khẩu")
        student.page.reload()
    student.log_in()
    expect(alert).to_contain_text("15 phút")


def test_markup_in_a_question_stays_text(student, api):
    text = "<img src=x onerror=\"document.title='x'\"> và <b>đậm</b>"
    api.publish({"title": "Đề <i>lạ</i>", "durationMinutes": 5, "questions": [
        {"text": text, "options": ["<script>1</script>", "&amp;"], "answerIndex": 0}]})
    student.page.reload()
    expect(student.page.get_by_text("Đề <i>lạ</i>")).to_be_visible()
    student.page.get_by_role("article").filter(has_text="lạ").get_by_role("button").click()
    expect(student.page.get_by_text(text)).to_be_visible()
    expect(student.page.get_by_label("<script>1</script>")).to_be_visible()
    expect(student.page.get_by_label("&amp;")).to_be_visible()
    assert student.page.locator("img, b, i").count() == 0


def test_a_phone_never_scrolls_sideways(student, api):
    page = student.page
    page.set_viewport_size({"width": 360, "height": 740})
    student.button("Đăng xuất").click()
    api.publish({"title": "Đề thi có cái tên rất dài để xem thanh trên cùng có bị tràn không",
                 "durationMinutes": 480, "questions": [
                     {"text": "arn:aws:lambda:us-east-1:123456789012:function:" + "x" * 60,
                      "options": ["y" * 80, "ngắn"], "answerIndex": 0}]})

    def fits():
        return page.evaluate("document.documentElement.scrollWidth") <= 360

    assert fits()
    student.log_in()
    expect(student.button("Vào thi")).to_have_count(2)
    assert fits()
    student.button("Vào thi").first.click()
    expect(page.get_by_role("timer")).to_be_visible()
    assert fits()
    student.hand_in()
    assert fits()
    student.button("Nộp luôn").click()
    expect(page.get_by_text(re.compile("Đáp án đúng"))).to_be_visible(timeout=15000)
    assert fits()


def test_a_damaged_store_does_not_break_the_page(student):
    student.page.evaluate("sessionStorage.setItem('exam', '{')")
    student.page.reload()
    expect(student.heading()).to_have_text("Đăng nhập")
