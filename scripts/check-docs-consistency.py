#!/usr/bin/env python3
"""Kiểm tra các con số trong tài liệu có khớp với thực tế của kho mã nguồn không.

Vì sao cần: tài liệu viết tay luôn trôi khỏi thực tế. Trong dự án này, sau vài
vòng sửa đổi, tài liệu còn ghi 280 test (thực tế 289), 15 commit (thực tế 16),
11 tài liệu (thực tế 12), và bảng số dòng từng module sai ở 6 chỗ. Không chỗ
nào là lỗi cố ý, nhưng một báo cáo chấm điểm mà số liệu không khớp thì mất uy
tín ngay.

Script này đọc số liệu THẬT từ kho (đếm test bằng pytest, đếm dòng bằng wc,
đếm resource bằng chính bộ validate template) rồi đối chiếu với những con số
được khẳng định trong các tệp .md. Chỉ quét tài liệu sống: báo cáo tuần, nhật ký
và bản bàn giao ghi lại con số của ngày viết, nên không được sửa theo hiện tại.

Chạy:  python3 scripts/check-docs-consistency.py
Mã thoát 0 nếu khớp, 1 nếu có sai lệch.
"""
import os
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")  # cửa sổ lệnh Windows mặc định không in được tiếng Việt
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDS = ("week1-report.md", "bao-cao-tuan-")
problems = []
notes = []


def run(cmd, cwd=ROOT):
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                              timeout=180, shell=isinstance(cmd, str)).stdout
    except Exception as exc:  # noqa: BLE001
        return ""


# --- 1. số liệu thật -------------------------------------------------------
def real_test_count():
    out = run([sys.executable, "-m", "pytest", "tests/unit", "--collect-only", "-q"])
    match = re.search(r"(\d+) tests? collected", out)
    return int(match.group(1)) if match else None


def real_commits():
    out = run(["git", "log", "--oneline"])
    return len([l for l in out.splitlines() if l.strip()]) or None


def real_src_lines():
    total = 0
    for base, _, files in os.walk(os.path.join(ROOT, "src")):
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(base, name), encoding="utf-8") as handle:
                    total += sum(1 for _ in handle)
    return total


def real_doc_count():
    docs = os.path.join(ROOT, "docs")
    return len([n for n in os.listdir(docs) if n.endswith(".md")])


def real_cfn_resources():
    out = run([sys.executable, "infra/validate_template.py"])
    match = re.search(r"parsed (\d+) resources", out)
    return int(match.group(1)) if match else None


def real_module_lines():
    sizes = {}
    for base, _, files in os.walk(os.path.join(ROOT, "src")):
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            rel = os.path.relpath(path, os.path.join(ROOT, "src")).replace(os.sep, "/")
            with open(path, encoding="utf-8") as handle:
                sizes[rel] = sum(1 for _ in handle)
    return sizes


def real_remote():
    return run(["git", "remote", "get-url", "origin"]).strip() or None


REAL = {
    "tests": real_test_count(),
    "commits": real_commits(),
    "src_lines": real_src_lines(),
    "docs": real_doc_count(),
    "cfn": real_cfn_resources(),
    "remote": real_remote(),
}

# --- 2. các tệp tài liệu ---------------------------------------------------
MD_FILES = []
for name in ("README.md", "PROGRESS.md"):
    path = os.path.join(ROOT, name)
    if os.path.exists(path):
        MD_FILES.append(path)
for name in sorted(os.listdir(os.path.join(ROOT, "docs"))):
    if name.endswith(".md") and not name.startswith(RECORDS):
        MD_FILES.append(os.path.join(ROOT, "docs", name))

TEXT = {p: open(p, encoding="utf-8").read() for p in MD_FILES}


def rel(path):
    return os.path.relpath(path, ROOT)


def check_number(patterns, real, label, tolerance=0):
    """Tìm mọi con số được khẳng định theo các mẫu cho trước và so với thực tế."""
    if real is None:
        notes.append("không xác định được %s thật, bỏ qua" % label)
        return
    for path, text in TEXT.items():
        for pattern in patterns:
            for match in re.finditer(pattern, text, re.I):
                claimed = int(match.group(1).replace(",", "").replace(".", ""))
                if abs(claimed - real) > tolerance:
                    line = text[:match.start()].count("\n") + 1
                    problems.append(
                        "%s:%d khẳng định %s = %d, thực tế %d  [%s]"
                        % (rel(path), line, label, claimed, real,
                           match.group(0).strip()[:48]))


check_number([r"(\d+)\s+(?:offline\s+)?tests?\s+(?:pass|passed|collected|run)",
              r"(\d+)\s+test\s+(?:pass|chạy đạt)",
              r"\*\*(\d+)\s+test\*\*"],
             REAL["tests"], "số test")

# Số commit được nới lỏng ±2: chính các commit sửa tài liệu cũng làm con số
# này thay đổi, nên đòi khớp tuyệt đối sẽ luôn sai ngay sau khi commit.
check_number([r"(\d+)\s+commits?\b", r"\*\*(\d+)\s+commit\*\*"],
             REAL["commits"], "số commit", tolerance=2)

check_number([r"(\d{1,2})\s+(?:technical\s+)?documents?\s+in\s+`?docs",
              r"\*\*(\d{1,2})\s+tài liệu"],
             REAL["docs"], "số tài liệu")

check_number([r"(\d+)\s+resources?,\s+\d+\s+parameters?",
              r"\*\*(\d+)\s+resource",
              r"(\d+)\s+resource,\s"],
             REAL["cfn"], "số resource CloudFormation")

check_number([r"([\d,\.]+)\s+lines\s+across",
              r"\*\*([\d\.,]+)\s+dòng"],
             REAL["src_lines"], "số dòng mã nguồn")

# --- 3. bảng số dòng từng module ------------------------------------------
module_lines = real_module_lines()
for path, text in TEXT.items():
    for match in re.finditer(r"`(common/[\w]+\.py|\w+/handler\.py)`\s*\|\s*(\d+)\s*\|", text):
        name, claimed = match.group(1), int(match.group(2))
        actual = module_lines.get(name)
        if actual is not None and claimed != actual:
            line = text[:match.start()].count("\n") + 1
            problems.append("%s:%d khẳng định %s có %d dòng, thực tế %d"
                            % (rel(path), line, name, claimed, actual))

# --- 4. các khẳng định đã lỗi thời ----------------------------------------
STALE = [
    (r"ch[ưu]a [đd][ẩa]y m[ãa] ngu[ồo]n l[êe]n GitHub", "nói chưa đẩy lên GitHub"),
    (r"nothing has been pushed to GitHub", "nói chưa đẩy lên GitHub"),
    (r"GitHub (?:repository )?\|\s*BLOCKED", "đánh dấu GitHub là BLOCKED"),
    (r"GitHub push \| BLOCKED", "đánh dấu GitHub push là BLOCKED"),
    (r"ch[ưu]a export(?: th[àa]nh)? [ảa]nh", "nói sơ đồ chưa export"),
    (r"export as an image for submission", "nói sơ đồ chưa export"),
    (r"Remote:\*\* none configured", "nói chưa cấu hình remote"),
]
if REAL["remote"]:
    for path, text in TEXT.items():
        for pattern, label in STALE:
            for match in re.finditer(pattern, text, re.I):
                line = text[:match.start()].count("\n") + 1
                problems.append("%s:%d %s, nhưng remote đã là %s"
                                % (rel(path), line, label, REAL["remote"]))

# --- 5. tệp được nhắc tới phải tồn tại ------------------------------------
# Tệp sẽ được tạo ra về sau không tính là sai lệch: tokens.json do script sinh
# ra và bị .gitignore loại, còn evidence/ là chỗ sinh viên sẽ chụp bằng chứng
# sau khi triển khai lên AWS. Nhắc tới chúng trong tài liệu là đúng, không phải lỗi.
EXPECTED_LATER = ("load-tests/tokens.json", "load-tests/results/", "evidence/")

for path, text in TEXT.items():
    for match in re.finditer(r"`((?:src|infra|tests|docs|scripts|load-tests|evidence)/[\w\-./{}]+)`", text):
        target = match.group(1)
        if any(ch in target for ch in "{}*"):
            continue
        if target.startswith(EXPECTED_LATER):
            continue
        if not os.path.exists(os.path.join(ROOT, target)):
            line = text[:match.start()].count("\n") + 1
            problems.append("%s:%d nhắc tới tệp không tồn tại: %s" % (rel(path), line, target))

# --- báo cáo ---------------------------------------------------------------
print("=" * 74)
print(" Đối chiếu tài liệu với thực tế")
print("=" * 74)
print("  số test thật:        %s" % REAL["tests"])
print("  số commit thật:      %s" % REAL["commits"])
print("  số dòng mã nguồn:    %s" % REAL["src_lines"])
print("  số tài liệu docs/:   %s" % REAL["docs"])
print("  resource CFN:        %s" % REAL["cfn"])
print("  remote:              %s" % (REAL["remote"] or "chưa cấu hình"))
print("  tệp .md đã quét:     %d" % len(MD_FILES))
for note in notes:
    print("  lưu ý: %s" % note)

if problems:
    print()
    for item in sorted(set(problems)):
        print("  SAI LỆCH  %s" % item)
    print("\n%d sai lệch." % len(set(problems)))
    sys.exit(1)
print("\nKhông có sai lệch.")
