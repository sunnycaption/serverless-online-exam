# BÁO CÁO TIẾN ĐỘ — TUẦN 2

**Sinh viên:** Lê Thị Thanh Thúy — **MSSV:** 24110059
**Đề tài:** Serverless Online Multiple-Choice Exam Platform
**Tuần:** 2/4 — Implement the core features on AWS and test each component
**Kho mã nguồn:** https://github.com/sunnycaption/serverless-online-exam

> Các ô `[ĐIỀN SAU KHI CHẠY]` là số liệu chỉ có được khi chạy trên Learner Lab. Em điền bằng số đọc từ các tệp trong `evidence/week2/`, không điền số phỏng đoán.

---

## 1. ĐÃ LÀM ĐƯỢC NHỮNG GÌ TRONG TUẦN 2

### 1.1. Xử lý 4 yêu cầu trong nhận xét tuần 1 của thầy

**(1) httpMethod của integration ở 4 route GET: giữ POST, có giải thích và kiểm chứng** — commit `4bf2d09`

- Em đã kiểm tra lại và quyết định **không đổi sang GET**. Cả 12 operation đều dùng `type: aws_proxy`, tức là API Gateway gọi Lambda thông qua Lambda Invoke API, mà API này chỉ nhận phương thức POST. Tài liệu API Gateway (mục *Set up Lambda proxy integrations*) ghi rõ: "you must use the HTTP method of POST for the integration request".
- Cần phân biệt hai lớp phương thức:
  - Phương thức của **route**, tức là phương thức client gửi tới (`get:` trong OpenAPI): vẫn là GET cho 4 route `GET /exams`, `GET /exams/{examId}`, `GET /results/{submissionId}`, `GET /reports/exams/{examId}/stats`. Đây là lớp đúng chuẩn REST.
  - Phương thức của **integration**, tức là phương thức API Gateway dùng để gọi Lambda (`httpMethod`): bắt buộc là POST.
- Nếu đổi integration sang GET, CloudFormation vẫn tạo được stack, nhưng mọi request vào 4 route đó sẽ trả về lỗi 500.
- Để giữ đúng điều này về sau, em thêm **quy tắc thứ 12** vào `infra/validate_template.py`: mọi integration `aws_proxy` phải có `httpMethod: POST`. Có test `tests/unit/test_validate_template.py::test_lambda_proxy_integration_with_get_is_rejected` chứng minh validator từ chối bản template có integration GET.

**(2) Lưu log chạy bộ "lỗi cố ý" vào `evidence/`** — commit `4bf2d09` (script), `23bb31a` (log)

- Viết `infra/mutation_test.py`: tự tạo từng lỗi trên **bản sao tạm** của template (không sửa template thật), chạy validator rồi đòi validator phải báo đúng lỗi đó.
- Gồm 6 lỗi của tuần 1 và 1 lỗi mới (integration GET). Kết quả lưu trong `evidence/week2/mutation-test.txt`: **baseline PASS, 7/7 lỗi bị phát hiện**, ghi kèm thời gian UTC và commit hash.
- Nếu sau này template thay đổi khiến một lỗi không còn tạo ra được nữa, script sẽ báo FAIL thay vì âm thầm bỏ qua.
- Có test `test_every_deliberate_error_is_caught` kiểm tra script trả về 7/7 và file template thật không bị thay đổi sau khi chạy.

**(3) Triển khai, evidence và đo tải 200 user** — commit `fe2a12d`

- Viết `scripts/run-week2.sh`: chạy liền các bước validate → mutation test → deploy → verify → test tích hợp → đọc trạng thái từng thành phần → đo tải 200 user → lấy số liệu CloudWatch.
- Mỗi bước ghi một tệp trong `evidence/week2/` (01 đến 09). Đầu mỗi tệp có **Account ID, Region, Stack, giờ UTC và commit hash**.
- Script kiểm tra công cụ và credential **trước** mọi lệnh tạo tài nguyên. Mã quản trị đọc từ SSM vào biến và không bao giờ được in ra.
- Kết quả chạy trên Learner Lab: xem mục 1.2.

**(4) Commit hash cho từng hạng mục** — xem bảng ở mục 1.3.

### 1.2. Triển khai lên AWS Academy Learner Lab và kiểm thử từng thành phần

| Hạng mục | Kết quả | Evidence |
|---|---|---|
| Deploy stack `serverless-online-exam-dev` | [ĐIỀN SAU KHI CHẠY: CREATE_COMPLETE / thời gian deploy] | `evidence/week2/03-deploy.txt`, ảnh Outputs của stack |
| verify.sh | [ĐIỀN: số OK / số FAIL] | `04-verify.txt` |
| Auth: đăng ký, đăng nhập, từ chối token giả/hỏng | [ĐIỀN: pass/fail] | `05-integration-tests.txt` |
| Exams: tạo đề, xem đề, sinh viên không được tạo đề | [ĐIỀN] | `05-integration-tests.txt` |
| Submissions + Grading qua SQS: bắt đầu thi, nộp bài, có kết quả | [ĐIỀN] | `05-…`, hàng đợi và DLQ bằng 0 trong `06-component-state.txt` |
| Reports: xuất CSV ra S3 | [ĐIỀN: tên file CSV trong bucket] | `06-component-state.txt` |
| Throttling API: burst trả về 429 | [ĐIỀN] | `05-integration-tests.txt` |
| Reserved concurrency submissions = 10 | [ĐIỀN] | `06-component-state.txt` |
| SNS: xác nhận đăng ký email | [ĐIỀN: Confirmed / Pending] | `06-component-state.txt`, ảnh email |
| 12 CloudWatch alarm | [ĐIỀN: trạng thái OK / ALARM] | `06-component-state.txt` |
| Tổng số test tích hợp | [ĐIỀN: x passed / y skipped] | `05-integration-tests.txt` |

**Đo tải lần đầu, 200 người dùng, 5 phút:**

| Chỉ số | Giá trị đo |
|---|---|
| Tổng request / lỗi | [ĐIỀN] |
| Thời gian phản hồi p50 / p95 / p99 | [ĐIỀN] |
| Số lần Lambda submissions bị throttle (CloudWatch Throttles) | [ĐIỀN] |
| ConcurrentExecutions cao nhất | [ĐIỀN] |
| So với mô hình dự đoán tuần 1 (`load-tests/results/model-prediction.json`) | [ĐIỀN: khớp / lệch bao nhiêu] |

Evidence: `evidence/week2/08-load-test-u200.txt`, `cloudwatch-u200.json`, ảnh dashboard CloudWatch.

### 1.3. Bảng commit hash theo hạng mục

| Hạng mục | Commit |
|---|---|
| Quy tắc 12 (aws_proxy phải là POST), mutation runner, test | `4bf2d09` |
| Log chạy 7 lỗi cố ý | `23bb31a` |
| Script chạy tuần 2 trên Learner Lab | `fe2a12d` |
| Báo cáo tuần 2 | commit chứa file này (xem `git log -- docs/bao-cao-tuan-2.md`) |
| Evidence chạy trên Learner Lab | [ĐIỀN hash sau khi commit thư mục evidence/week2] |

---

## 2. NHỮNG VIỆC CHƯA LÀM ĐƯỢC TRONG TUẦN 2

- [ĐIỀN nếu có bước nào trong `scripts/run-week2.sh` thất bại, kèm tên tệp log.]
- Chưa đo tải ở mức 500 và 1.000 người dùng, dự kiến làm ở tuần 3.
- Chưa có chi phí thực tế từ Billing, vì số liệu chi phí của AWS cập nhật chậm khoảng 24 giờ.
- Bộ test của script triển khai (`tests/unit/test_deploy_script.py`, 8 test) chỉ chạy được trên Linux/WSL, không chạy được trên Git Bash của Windows. Nguyên nhân: Git Bash không có `zip`, và `python3` trên Windows chỉ là lệnh tắt trỏ tới Microsoft Store. Trong Docker/Linux, bộ test vẫn đạt như tuần 1.

---

## 3. SỐ GIỜ LÀM VIỆC TUẦN 2

1. Rà soát nhận xét tuần 1, kiểm tra tài liệu API Gateway về httpMethod: [ĐIỀN] giờ
2. Viết quy tắc 12, mutation runner và test: [ĐIỀN] giờ
3. Viết script chạy tuần 2: [ĐIỀN] giờ
4. Triển khai lên Learner Lab, chạy test từng thành phần, chụp evidence: [ĐIỀN] giờ
5. Đo tải 200 user, đọc số liệu CloudWatch: [ĐIỀN] giờ
6. Viết báo cáo tuần: [ĐIỀN] giờ

---

## 4. KHAI BÁO SỬ DỤNG AI

**Có sử dụng AI.** Công cụ: Claude (Anthropic).

- **AI hỗ trợ:** phân tích nhận xét của thầy về httpMethod, viết quy tắc 12, `infra/mutation_test.py`, `scripts/run-week2.sh`, test và bản nháp báo cáo này.
- **AI không thực hiện:** mọi thao tác trên AWS, xử lý thông tin xác thực, ảnh evidence, số liệu đo thật, chi phí thật, và số giờ làm việc. Các ô số liệu trong báo cáo do em tự điền từ log chạy thật.

---

## 5. KẾ HOẠCH TUẦN 3

1. Đo tải ở mức 500 và 1.000 người dùng (`SWEEP=1 bash load-tests/run-load-test.sh`), đối chiếu với mô hình Erlang-B của tuần 1.
2. Phân tích điểm nghẽn từ số liệu CloudWatch (throttle, độ trễ, độ sâu hàng đợi SQS).
3. Ghi nhận chi phí thực tế từ Billing / Cost Explorer và so với ước tính.
4. Tiếp tục nêu commit hash cho từng hạng mục trong báo cáo.

---

## 6. CÁCH KIỂM CHỨNG LẠI

```bash
python infra/validate_template.py          # 12 quy tắc, All checks passed
python infra/mutation_test.py              # 7/7 caught
python -m pytest tests/unit/test_validate_template.py -v
bash scripts/run-week2.sh                  # trên WSL/Learner Lab, cần credential
```
