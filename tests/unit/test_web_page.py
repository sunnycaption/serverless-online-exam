"""What the exam page may contain. How it behaves is tested in tests/browser."""
import base64
import hashlib
import pathlib
import re

import pytest

# Text mode turns CRLF into LF, as a browser does before it hashes a script.
PAGE = (pathlib.Path(__file__).resolve().parents[2] / "web" / "index.html").read_text(encoding="utf-8")


def content_of(tag):
    [text] = re.findall(r"<%s>(.*?)</%s>" % (tag, tag), PAGE, flags=re.S)
    return text


def test_the_browser_runs_only_this_script():
    [policy] = re.findall(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', PAGE)
    expected = {"default-src": "'none'", "connect-src": "'self'", "img-src": "data:",
                "base-uri": "'none'", "form-action": "'none'"}
    for directive, tag in (("script-src", "script"), ("style-src", "style")):
        digest = hashlib.sha256(content_of(tag).encode("utf-8")).digest()
        expected[directive] = "'sha256-%s'" % base64.b64encode(digest).decode()
    assert dict(rule.split(" ", 1) for rule in policy.split("; ")) == expected


@pytest.mark.parametrize("banned", [
    "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
    "localStorage", "indexedDB", "document.cookie", "http://", "https://",
])
def test_the_page_does_without(banned):
    """Questions are shown as plain text, nothing outlives the tab, nothing is loaded
    from another address."""
    assert banned not in PAGE


def test_no_handlers_in_the_markup():
    markup = PAGE.replace(content_of("script"), "")
    assert not re.search(r"<[^>]*\s(on\w+|style)\s*=", markup)
