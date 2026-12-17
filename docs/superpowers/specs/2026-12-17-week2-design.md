# Week 2 design: triển khai lên AWS, xử lý nhận xét của thầy

## Intent
Tuần 2 = "implement the core features on AWS and test each component", cộng 4 việc thầy giao
trong nhận xét tuần 1. Mục tiêu: báo cáo tuần 2 khớp từng con số với repo, có artifact cho mọi claim.

## Goals
1. Việc (1) httpMethod: **giữ POST** cho cả 12 integration (bắt buộc với `aws_proxy` Lambda),
   thêm quy tắc 12 vào `validate_template.py` để khoá điều này, có test, giải thích trong báo cáo.
2. Việc (2): script `infra/mutation_test.py` tự tạo 6 lỗi cố ý, chạy validator, ghi log vào
   `evidence/week2/mutation-test.txt`.
3. Việc (3): script `scripts/run-week2.sh` sinh viên chạy trên máy mình với Learner Lab:
   deploy → verify → test tích hợp từng thành phần → tải 200 user; mọi output lưu vào
   `evidence/week2/` kèm Account ID, Region, thời gian.
4. Việc (4): báo cáo tuần 2 có bảng commit hash cho từng hạng mục.

## Non-goals / anti-goals
- AI không chạy lệnh AWS, không xử lý credential, không bịa số đo/chi phí/ảnh/giờ làm
  (khớp khai báo AI tuần 1). Ô số liệu thật để `[ĐIỀN SAU KHI CHẠY]`.
- Không đổi httpMethod sang GET (sẽ làm 4 route GET trả 500).

## Approaches
- A (chọn): giữ POST + rule + test + giải thích có trích dẫn tài liệu AWS.
- B (loại): đổi sang GET theo nguyên văn — làm hỏng hệ thống khi deploy.

## Builder's calls
- Validator đọc template qua biến môi trường `CFN_TEMPLATE` (mặc định giữ nguyên) để mutation test
  chạy trên bản sao tạm, không động vào file thật.
- Báo cáo: `docs/bao-cao-tuan-2.md` + `bao-cao-tuan-2.docx` dựng bằng script sẵn có.
