#!/usr/bin/env python3
"""Dựng docs/minh-chung-tuan-2.docx: ảnh và log minh chứng cho 4 yêu cầu của thầy.

Chạy:  python scripts/build-minh-chung-word.py      (cần python-docx)
"""
import pathlib
import subprocess

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

ROOT = pathlib.Path(__file__).resolve().parent.parent
EV = ROOT / "evidence" / "week2"
SHOT = EV / "screenshots"
OUT = ROOT / "docs" / "minh-chung-tuan-2.docx"

doc = Document()
doc.styles["Normal"].font.name = "Times New Roman"
doc.styles["Normal"].font.size = Pt(12)
for section in doc.sections:
    section.left_margin = section.right_margin = Cm(2)


def para(text, bold=False):
    run = doc.add_paragraph().add_run(text)
    run.bold = bold


def image(name, caption):
    path = SHOT / name
    assert path.exists(), path
    doc.add_picture(str(path), width=Cm(17))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = cap.add_run("%s  (evidence/week2/screenshots/%s)" % (caption, name))
    run.italic = True
    run.font.size = Pt(10)


def log(path, first=None, last=None):
    lines = (EV / path).read_text(encoding="utf-8").splitlines()[first:last]
    p = doc.add_paragraph()
    run = p.add_run("\n".join(line[:110] for line in lines))
    run.font.name = "Consolas"
    run.font.size = Pt(8)
    cap = doc.add_paragraph().add_run("Log: evidence/week2/%s" % path)
    cap.italic = True
    cap.font.size = Pt(10)


doc.add_heading("MINH CHỨNG TUẦN 2 — CÁC YÊU CẦU TỪ NHẬN XÉT TUẦN 1", 0)
para("Sinh viên: Lê Thị Thanh Thúy — MSSV: 24110059")
para("Đề tài: Serverless Online Multiple-Choice Exam Platform")
para("Kho mã nguồn: https://github.com/sunnycaption/serverless-online-exam")
para("Môi trường: AWS Academy Learner Lab, Account ID 471211072836, Region us-east-1, "
     "stack serverless-online-exam-dev, ngày 17/12/2026 (giờ UTC ghi trên từng ảnh/log).")

doc.add_heading("Yêu cầu (1): chuẩn hóa integration httpMethod của 4 route GET, "
                "chạy deploy.sh + verify.sh, nộp ảnh output stack", 1)
para("Em đã đổi integration của 4 route GET /exams, GET /exams/{examId}, "
     "GET /results/{submissionId}, GET /reports/exams/{examId}/stats sang httpMethod: GET "
     "và chạy thật trên Learner Lab, sau đó trả về POST. Kết quả từng bước:")
image("13-get-A-validator-blocks.png",
      "Hình 1. Bước A: integration GET, deploy.sh bị validator (quy tắc 12) chặn, 4 lỗi, exit 1")
image("14-get-B-integration-is-GET.png",
      "Hình 2. Bước B: tạm bỏ validator trên bản sao ở lab; API Gateway xác nhận 4 route là AWS_PROXY GET")
image("15-get-B-integration-tests-500.png",
      "Hình 3. Bước B: test tích hợp 7 failed — các route GET trả 500")
image("16-get-B2-verify-fails-500.png",
      "Hình 4. Bước B2: curl 4 route GET → 500 Internal server error; verify.sh 12 passed / 2 failed")
image("17-post-C-deploy-verify-14of14.png",
      "Hình 5. Bước C: trả về POST, deploy.sh 'All checks passed', 4 route GET → 401, verify.sh 14/14")
image("18-post-C-stack-outputs.png",
      "Hình 6. Bước C: output stack (UPDATE_COMPLETE, Account 471211072836, us-east-1)")
para("Kết luận: với Lambda proxy (aws_proxy), API Gateway gọi Lambda qua Invoke API chỉ nhận POST "
     "(tài liệu AWS: \"you must use the HTTP method of POST for the integration request\"). "
     "Cấu hình chuẩn là: route giữ GET (chuẩn REST), integration httpMethod là POST cho cả 12 "
     "operation. Quy tắc 12 của validator khóa điều này lại.", bold=True)

doc.add_heading("Yêu cầu (2): lưu log chạy 6 lỗi cố ý vào evidence/", 1)
para("infra/mutation_test.py tạo từng lỗi trên bản sao tạm của template (6 lỗi tuần 1 + 1 lỗi "
     "integration GET) và đòi validator phát hiện. Kết quả chạy trên Learner Lab: baseline PASS, 7/7.")
log("02-mutation-test.txt")

doc.add_heading("Yêu cầu (3): evidence có Account ID, Region, thời gian; đo tải 200 user", 1)
image("01-deploy-stack-outputs.png", "Hình 7. Deploy lần đầu: output stack")
image("02-integration-tests.png", "Hình 8. Test tích hợp: 13 passed, 1 skipped")
image("03-components-s3-dynamodb-lambda.png", "Hình 9. Trạng thái S3, DynamoDB, Lambda reserved concurrency")
image("04-verify-sqs-alarms.png", "Hình 10. verify.sh, SQS/DLQ và 12 CloudWatch alarm")
image("11-load-test-u200-final.png",
      "Hình 11. Đo tải 200 user, 5 phút: 5.249 request, p50/p95/p99 = 120/200/300 ms, 250 bài nộp, 250 bài chấm")
image("12-after-load-sqs-dlq-alarms-lambda.png",
      "Hình 12. Sau đo tải: SQS/DLQ = 0, Lambda Errors = 0, submissions throttle 126 = 126 lỗi 500")
log("08-load-test-u200.txt", 0, 8)

doc.add_heading("Yêu cầu (4): commit hash theo từng hạng mục", 1)
commits = subprocess.run(["git", "log", "--reverse", "--format=%h|%ad|%s", "--date=short",
                          "4bf2d09^..HEAD"], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout.strip().splitlines()
table = doc.add_table(rows=1, cols=3)
table.style = "Table Grid"
for cell, text in zip(table.rows[0].cells, ("Commit", "Ngày", "Nội dung")):
    cell.text = text
for line in commits:
    for cell, text in zip(table.add_row().cells, line.split("|", 2)):
        cell.text = text
para("Đối chiếu chi tiết hạng mục ↔ commit: docs/bao-cao-tuan-2.md, mục 1.3.")

doc.save(OUT)
print("wrote", OUT, "with", len(doc.inline_shapes), "images and", len(commits), "commits")
