#!/usr/bin/env python3
"""Dựng baocaotuan2.docx: báo cáo tuần 2 (docs/bao-cao-tuan-2.md) + phụ lục ảnh minh chứng.

Chạy:  python scripts/build-baocaotuan2-word.py      (cần python-docx)
"""
import pathlib
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.shared import Cm, Pt

ROOT = pathlib.Path(__file__).resolve().parent.parent
EV = ROOT / "evidence" / "week2"
SHOT = EV / "screenshots"
SOURCE = ROOT / "docs" / "bao-cao-tuan-2.md"
OUT = ROOT / "baocaotuan2.docx"

doc = Document()
doc.styles["Normal"].font.name = "Times New Roman"
doc.styles["Normal"].font.size = Pt(13)
for section in doc.sections:
    section.left_margin = section.right_margin = Cm(2)


def inline(p, text):
    """**đậm** và `mã` trong một dòng markdown."""
    for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
        if part.startswith("**"):
            p.add_run(part[2:-2]).bold = True
        elif part.startswith("`"):
            run = p.add_run(part[1:-1])
            run.font.name = "Consolas"
            run.font.size = Pt(11)
        elif part:
            p.add_run(part.replace("*", ""))


def code(lines, size=9):
    run = doc.add_paragraph().add_run("\n".join(lines))
    run.font.name = "Consolas"
    run.font.size = Pt(size)


def markdown(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            j = lines.index("```", i + 1) if "```" in lines[i + 1:] else len(lines)
            code(lines[i + 1:j], 10)
            i = j + 1
            continue
        if line.startswith("# "):
            doc.add_heading(line[2:], 0)
        elif line.startswith("## "):
            doc.add_heading(line[3:], 1)
        elif line.startswith("### "):
            doc.add_heading(line[4:], 2)
        elif re.match(r"^\s*- ", line):
            level = (len(line) - len(line.lstrip())) // 2
            inline(doc.add_paragraph(style="List Bullet 2" if level else "List Bullet"),
                   line.strip()[2:])
        elif re.match(r"^\d+\. ", line):
            # số ghi thẳng vào chữ: style "List Number" của python-docx đánh số nối tiếp qua mọi mục
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6)
            p.paragraph_format.first_line_indent = Cm(-0.6)
            inline(p, line)
        elif line.strip() and line.strip() != "---":
            inline(doc.add_paragraph(), line)
        i += 1


def image(n, name, caption):
    path = SHOT / name
    assert path.exists(), path
    doc.add_picture(str(path), width=Cm(17))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = cap.add_run("Hình %d. %s" % (n, caption))
    run.italic = True
    run.font.size = Pt(11)


def log(title, path, first=None, last=None):
    lines = (EV / path).read_text(encoding="utf-8").splitlines()[first:last]
    code([line[:110] for line in lines], 8)
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = cap.add_run("%s (evidence/week2/%s)" % (title, path))
    run.italic = True
    run.font.size = Pt(11)


markdown(SOURCE)

doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
doc.add_heading("PHỤ LỤC — ẢNH VÀ LOG MINH CHỨNG", 1)
doc.add_paragraph("Chạy ngày 17/12/2026 trên AWS Academy Learner Lab, Account ID 471211072836, "
                  "Region us-east-1, stack serverless-online-exam-dev. Giờ UTC và commit ghi "
                  "trên từng ảnh/log. Ảnh gốc: evidence/week2/screenshots/.")

doc.add_heading("Yêu cầu (1): httpMethod của 4 route GET, deploy.sh + verify.sh, output stack", 2)
shots = [
    ("13-get-A-validator-blocks.png",
     "Integration GET: deploy.sh bị bộ kiểm tra (quy tắc 12) chặn, 4 lỗi, exit 1"),
    ("14-get-B-integration-is-GET.png",
     "Tạm bỏ bộ kiểm tra trên bản sao ở lab: API Gateway xác nhận 4 route là AWS_PROXY GET"),
    ("15-get-B-integration-tests-500.png", "Test tích hợp với integration GET: 7 failed, các route GET trả 500"),
    ("16-get-B2-verify-fails-500.png", "4 route GET trả 500 Internal server error; verify.sh 12 passed / 2 failed"),
    ("17-post-C-deploy-verify-14of14.png", "Trả về POST: deploy.sh All checks passed, 4 route GET trả 401, verify.sh 14/14"),
    ("18-post-C-stack-outputs.png", "Output stack sau khi trả về POST (UPDATE_COMPLETE)"),
]
for n, (name, caption) in enumerate(shots, 1):
    image(n, name, caption)

doc.add_heading("Yêu cầu (2): log chạy bộ lỗi cố ý", 2)
log("Log 1. Mutation test: baseline PASS, 7/7 lỗi bị phát hiện", "02-mutation-test.txt")

doc.add_heading("Yêu cầu (3): triển khai, kiểm thử từng thành phần, đo tải 200 user", 2)
shots = [
    ("01-deploy-stack-outputs.png", "Deploy lần đầu: output stack"),
    ("02-integration-tests.png", "Test tích hợp: 13 passed, 1 skipped"),
    ("03-components-s3-dynamodb-lambda.png", "S3 (file CSV), DynamoDB, Lambda reserved concurrency"),
    ("04-verify-sqs-alarms.png", "verify.sh 14/14, SQS/DLQ rỗng, 12 CloudWatch alarm"),
    ("11-load-test-u200-final.png", "Đo tải 200 user, 5 phút: 5.249 request, p95 200 ms, 250 bài nộp, 250 bài chấm"),
    ("12-after-load-sqs-dlq-alarms-lambda.png", "Sau đo tải: SQS/DLQ = 0, Lambda Errors = 0, 126 throttle = 126 lỗi 500"),
]
for n, (name, caption) in enumerate(shots, 7):
    image(n, name, caption)

doc.save(OUT)
print("wrote", OUT, "with", len(doc.inline_shapes), "images")
