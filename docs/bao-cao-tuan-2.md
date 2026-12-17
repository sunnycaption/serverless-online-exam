# BÁO CÁO TIẾN ĐỘ — TUẦN 2

**Sinh viên:** Lê Thị Thanh Thúy — **MSSV:** 24110059
**Đề tài:** Serverless Online Multiple-Choice Exam Platform
**Tuần:** 2/4 — Implement the core features on AWS and test each component
**Kho mã nguồn:** https://github.com/sunnycaption/serverless-online-exam

> Mọi số liệu trong báo cáo đọc từ các tệp trong `evidence/week2/` (chạy ngày 17/12/2026 trên Learner Lab), không có số phỏng đoán.

---

## 1. ĐÃ LÀM ĐƯỢC NHỮNG GÌ TRONG TUẦN 2

### 1.1. Xử lý 4 yêu cầu trong nhận xét tuần 1 của thầy

**(1) Chuẩn hóa httpMethod của integration ở 4 route GET, deploy.sh + verify.sh trên Learner Lab, ảnh output stack** — commit `4bf2d09` (quy tắc 12), evidence `evidence/week2/get-experiment/`

- Em đã **thử chuẩn hóa thật** 4 route `GET /exams`, `GET /exams/{examId}`, `GET /results/{submissionId}`, `GET /reports/exams/{examId}/stats` sang integration `httpMethod: GET` trên Learner Lab (tài khoản `471211072836`, `us-east-1`, ngày 17/12/2026), rồi đo kết quả:

| Bước | Cấu hình | Kết quả | Ảnh |
|---|---|---|---|
| A (14:52Z) | Integration GET, `deploy.sh` nguyên bản | Validator (quy tắc 12) chặn trước khi deploy: 4 lỗi, `deploy exit: 1` | `13-get-A-validator-blocks.png` |
| B (14:54Z) | Integration GET, tạm bỏ validator **chỉ trên bản sao ở lab** | Deploy thành công. API Gateway xác nhận 4 route có integration `AWS_PROXY GET` | `14-get-B-integration-is-GET.png` |
| B (14:58Z) | như trên | Test tích hợp: **7 failed, 7 passed**. Mọi lời gọi tới 4 route GET trả **500** | `15-get-B-integration-tests-500.png` |
| B2 (14:59Z) | như trên | curl 4 route GET → **500 `Internal server error`**, `POST /exams` → 401. `verify.sh`: **12 passed / 2 failed** | `16-get-B2-verify-fails-500.png` |
| C (15:00Z) | Trả về POST (`git checkout`), `deploy.sh` nguyên bản | Validator "All checks passed", deploy exit 0. 4 route GET → 401 (đúng). `verify.sh`: **14 passed / 0 failed** | `17-post-C-deploy-verify-14of14.png` |
| C (15:17Z) | như trên | Stack `UPDATE_COMPLETE`, bảng Outputs | `18-post-C-stack-outputs.png` |

- **Kết luận:** với Lambda proxy (`type: aws_proxy`), API Gateway gọi Lambda qua Lambda Invoke API, mà API này chỉ nhận POST. Tài liệu API Gateway (mục *Set up Lambda proxy integrations*) ghi: "you must use the HTTP method of POST for the integration request". Thử nghiệm trên đã xác nhận điều này: integration GET làm cả 4 route trả 500. Vì vậy cấu hình đúng sau khi chuẩn hóa là:
  - Phương thức của **route** (client gọi tới, `get:` trong OpenAPI): **GET** cho 4 route đọc dữ liệu, đúng chuẩn REST.
  - Phương thức của **integration** (API Gateway gọi Lambda, `httpMethod`): **POST** cho cả 12 operation.
- Để không ai vô tình đổi lại, em thêm **quy tắc thứ 12** vào `infra/validate_template.py`: mọi integration `aws_proxy` phải có `httpMethod: POST`. Test `tests/unit/test_validate_template.py::test_lambda_proxy_integration_with_get_is_rejected` chứng minh validator từ chối bản template có integration GET. Bước A ở trên cho thấy quy tắc này chặn đúng trên Learner Lab.
- **Lưu ý khi đo:** lần chạy `verify.sh` ngay sau deploy GET (14:54Z) vẫn báo 14/14 và 4 route trả 401. Lý do: stage vừa redeploy vài giây, cấu hình mới chưa có hiệu lực. Khoảng 3 phút sau thì 500 xuất hiện ổn định (bước B, B2). Vì vậy ở bước C em chờ 60 giây sau deploy rồi mới chạy verify. Log đủ cả hai lần: `B-verify-get.txt` và `B2-verify-get-settled.txt`.

**(2) Lưu log chạy bộ "lỗi cố ý" vào `evidence/`** — commit `4bf2d09` (script), `23bb31a` (log)

- Viết `infra/mutation_test.py`: tự tạo từng lỗi trên **bản sao tạm** của template (không sửa template thật), chạy validator rồi đòi validator phải báo đúng lỗi đó.
- Gồm 6 lỗi của tuần 1 và 1 lỗi mới (integration GET). Kết quả lưu trong `evidence/week2/mutation-test.txt`: **baseline PASS, 7/7 lỗi bị phát hiện**, ghi kèm thời gian UTC và commit hash.
- Nếu sau này template thay đổi khiến một lỗi không còn tạo ra được nữa, script sẽ báo FAIL thay vì âm thầm bỏ qua.
- Có test `test_every_deliberate_error_is_caught` kiểm tra script trả về 7/7 và file template thật không bị thay đổi sau khi chạy.

**(3) Triển khai trên Learner Lab, ảnh stack output, evidence có Account ID/Region/giờ, đo tải 200 user** — commit `fe2a12d` (script), `563a8ac` (evidence)

- Viết `scripts/run-week2.sh`: chạy liền các bước validate → mutation test → deploy → verify → test tích hợp → đọc trạng thái từng thành phần → đo tải 200 user → lấy số liệu CloudWatch.
- Mỗi bước ghi một tệp trong `evidence/week2/`. Đầu mỗi tệp có **Account ID `471211072836`, Region `us-east-1`, Stack, giờ UTC và commit hash**.
- Script kiểm tra công cụ và credential **trước** mọi lệnh tạo tài nguyên. Nếu terminal đang dùng role của máy chủ Vocareum (`runserver`) thay vì tài khoản lab, script từ chối chạy. Mã quản trị đọc từ SSM vào biến, không bao giờ được in ra.
- Ảnh Outputs của stack: `evidence/week2/screenshots/01-deploy-stack-outputs.png`.
- Kết quả: xem mục 1.2.

**(4) Commit hash cho từng hạng mục** — xem bảng ở mục 1.3.

### 1.2. Triển khai lên AWS Academy Learner Lab và kiểm thử từng thành phần

Chạy ngày 17/12/2026 trên tài khoản `471211072836`, region `us-east-1`, stack `serverless-online-exam-dev`.

| Hạng mục | Kết quả | Evidence |
|---|---|---|
| Deploy stack | Thành công, 13:34:01Z → 13:36:11Z (khoảng 2 phút), exit 0 | `03-deploy.txt`, `screenshots/01-deploy-stack-outputs.png` |
| verify.sh | **14 passed / 0 failed** | `04-verify.txt`, `screenshots/04-verify-sqs-alarms.png` |
| Auth: từ chối request không token, token sửa, token rác, sai mật khẩu (401), đăng ký trùng (409) | PASS | `05-integration-tests.txt` |
| Exams: sinh viên không được tạo đề; mã admin sai bị từ chối; không tự gán quyền admin được | PASS | `05-integration-tests.txt` |
| Submissions + Grading qua SQS: bắt đầu thi → nộp → có điểm (`test_full_exam_lifecycle`); không xem được kết quả của người khác | PASS | `05-integration-tests.txt` |
| Reports: xuất CSV ra S3 | PASS, file `reports/dev/ex_a2da…/results-2026-12-17T13-38-42Z.csv` (704 byte) | `06-component-state.txt`, `screenshots/03-components-s3-dynamodb-lambda.png` |
| SQS: hàng đợi chấm bài và DLQ | 0 / 0 sau test tích hợp, và vẫn 0 / 0 sau đo tải | `06-component-state.txt`, `screenshots/12-after-load-sqs-dlq-alarms-lambda.png` |
| Reserved concurrency | auth 5, exams 5, submissions 10, grading 5, reports 2 | `06-component-state.txt` |
| 12 CloudWatch alarm | Cả 12 OK sau test tích hợp. Sau đo tải, `api-4xx` chuyển ALARM (giải thích ở mục đo tải), 11 alarm còn lại OK | `06-…`, `screenshots/12-…` |
| SNS email | **Chưa có subscription** (lần chạy này không đặt `ALERT_EMAIL`) | `06-component-state.txt` |
| Throttling API trả 429 khi burst | **SKIPPED**: 40 request tuần tự chưa vượt ngưỡng stage 100 req/s | `05-integration-tests.txt` |
| Tổng test tích hợp | **13 passed, 1 skipped** trong 55,26 s | `05-integration-tests.txt`, `screenshots/02-integration-tests.png` |

**Đo tải 200 người dùng, 5 phút** — lần chạy chính thức là lần 3 (14:22:18Z, commit `74295a2`):

| Chỉ số | Giá trị đo | Mô hình tuần 1 (200 user) |
|---|---|---|
| Tổng request | 5.249 (17,5 req/s) | 13.224 (44,1 req/s) |
| Lượt bắt đầu thi / bài nộp / bài đã chấm | 302 / 250 / 250 | 2.900 / 2.843 / 2.749 |
| Lỗi thật | 126 lỗi 500 ở `/start`, tất cả trong 9 giây đầu (14:22:19Z–14:22:28Z) | — |
| Lambda submissions bị throttle (CloudWatch) | **126**, khớp đúng 126 lỗi 500 | 9 |
| Đồng thời cao nhất | submissions 10/10, grading 5/5 (chạm trần reserved concurrency) | 10 |
| Thời gian phản hồi p50 / p95 / p99 | 120 / 200 / 300 ms | 40,5 / 108,6 / 115,0 ms |
| Thời gian chấm (nộp → có điểm) p50 / p95 / max | 10,9 / 17,7 / 26,2 s, 0 lần quá hạn | — |
| Lỗi trong Lambda (Errors) / tin nhắn vào DLQ | 0 / 0 | — |

Evidence: `08-load-test-u200.txt` (cuối tệp có phần đối chiếu CloudWatch), `10-lambda-throttles-u200.txt`, `load-u200/` (CSV và báo cáo HTML của locust), `screenshots/11-load-test-u200-final.png`, `screenshots/12-after-load-sqs-dlq-alarms-lambda.png`.

Nhận xét:

- **Mọi lỗi 5XX đều do throttle, không có lỗi code.** Khi Lambda chạm trần reserved concurrency, API Gateway trả **500**, không phải 429. Số lỗi 500 trong locust trùng khớp tuyệt đối với `Throttles` trên CloudWatch ở cả 3 lần chạy (126 = 126; lần 2: 38 = 38 và 2.112 = 2.112; lần 1: 8.482 = 8.482 và 2.194 = 2.194).
- 126 lần throttle dồn vào 9 giây đầu, lúc locust tạo 20 user mỗi giây và hàm submissions còn cold start. Sau đó hệ thống ổn định.
- Số liệu lệch xa mô hình vì **mô hình tuần 1 giả định mỗi sinh viên thi lại liên tục**, trong khi đề có `maxAttempts = 1`. 250 token thi xong trong vài phút đầu. Sau đó 4.214 lần bấm `/start` nhận **429 `ATTEMPT_LIMIT_REACHED`** (hết lượt thi), không phải throttle: tải chỉ 17,5 req/s, thấp hơn nhiều so với ngưỡng stage 100 req/s. Locust lúc chạy đếm nhầm các phản hồi này thành "throttled" (80,28%); em đã sửa cách đếm ở commit `aed72e0`. Cũng chính 4.214 phản hồi 4XX này làm alarm `api-4xx` chuyển ALARM.
- Độ trễ p95 thực tế (200 ms) gần gấp đôi mô hình (108,6 ms), vì mô hình chưa tính thời gian qua API Gateway và mạng từ terminal lab.

**Hai lần chạy trước đó bị loại**, nhưng em vẫn giữ lại vì chúng chỉ ra lỗi của chính bộ đo tải:

| Lần | Thư mục | Vấn đề | Sửa ở commit |
|---|---|---|---|
| 1 (13:44Z) | `evidence/week2/u200-run1-retry-storm/` | User bị từ chối gửi lại ngay, không chờ (`interrupt(reschedule=True)`): 106.176 request, gấp khoảng 8 lần mô hình | `52319b8` |
| 2 (14:10Z) | `evidence/week2/u200-run2-split-login/` | `@tag("auth")` không loại profile `LoginOnly` khi chạy không có `--tags`, nên locust chia đôi: 100 người thi + 100 người chỉ spam login vào hàm auth (trần 5) → 2.112 lỗi 500 ở login | `74295a2` |

### 1.3. Bảng commit hash theo hạng mục

| Hạng mục | Commit |
|---|---|
| Quy tắc 12 (aws_proxy phải là POST), mutation runner, test | `4bf2d09` |
| Thử nghiệm integration GET → POST trên Learner Lab, ảnh 13–18, file Word minh chứng | commit chứa `evidence/week2/get-experiment/` |
| Log chạy 7 lỗi cố ý | `23bb31a` |
| Script chạy tuần 2 trên Learner Lab | `fe2a12d` |
| Bản nháp báo cáo tuần 2 | `019b8cc` |
| Cho script chạy được trên terminal Learner Lab (Python 3.7, bash 4.3, chặn role `runserver`) | `6274427`, `e9908da`, `9bfb811`, `4e28488`, `5ed8916` |
| Sửa lấy số liệu CloudWatch với botocore cũ | `7397163` |
| Sửa bộ đo tải: chờ trước khi thử lại; dừng khi seed lỗi | `52319b8` |
| Cho bước đo tải chọn Python (`LOAD_PYTHON`), vì Python 3.7 của lab segfault khi thoát | `0cf5a33` |
| Chỉ chạy profile `ExamTaker` khi đo tải | `74295a2` |
| Không đếm "hết lượt thi" là throttle | `aed72e0` |
| Evidence chạy trên Learner Lab (log, CSV, ảnh) | `563a8ac` |
| Báo cáo tuần 2 (bản này) | commit chứa file này (`git log -- docs/bao-cao-tuan-2.md`) |

---

## 2. NHỮNG VIỆC CHƯA LÀM ĐƯỢC TRONG TUẦN 2

- **API trả 500 thay vì 429 khi Lambda bị throttle.** Client không phân biệt được "hệ thống quá tải, thử lại sau" với lỗi thật. Hướng xử lý ở tuần 3: đặt throttle của stage/route thấp hơn trần của Lambda để API Gateway trả 429 trước, hoặc tăng reserved concurrency của submissions.
- **Test throttling 429 bị SKIPPED**, vì 40 request tuần tự không vượt được ngưỡng stage 100 req/s. Cần viết lại test để gửi song song.
- **Chưa đăng ký email SNS**, nên chưa có ảnh email cảnh báo.
- **Mô hình tuần 1 chưa tính `maxAttempts`**: cần cập nhật mô hình để so được với số đo.
- Lần đo chính thức (lần 3) không chạy bước `09-cloudwatch-metrics` riêng. Số liệu CloudWatch của lần này nằm ở cuối `08-load-test-u200.txt` và trong `10-lambda-throttles-u200.txt`.
- Chưa đo tải ở mức 500 và 1.000 người dùng, dự kiến làm ở tuần 3.
- Chưa có chi phí thực tế từ Billing, vì số liệu chi phí của AWS cập nhật chậm khoảng 24 giờ. Thanh trạng thái lab hiển thị "Used $0 of $50" tại thời điểm chạy.
- Bộ test của script triển khai (`tests/unit/test_deploy_script.py`, 8 test) chỉ chạy được trên Linux/WSL, không chạy được trên Git Bash của Windows. Nguyên nhân: Git Bash không có `zip`, và `python3` trên Windows chỉ là lệnh tắt trỏ tới Microsoft Store. Các test này lỗi từ trước tuần 2.

---

## 3. SỐ GIỜ LÀM VIỆC TUẦN 2

1. Rà soát nhận xét tuần 1, kiểm tra tài liệu API Gateway về httpMethod: [ĐIỀN] giờ
2. Viết quy tắc 12, mutation runner và test: [ĐIỀN] giờ
3. Viết script chạy tuần 2: [ĐIỀN] giờ
4. Triển khai lên Learner Lab, chạy test từng thành phần, chụp evidence: [ĐIỀN] giờ
5. Đo tải 200 user (3 lần), tìm và sửa lỗi bộ đo tải, đọc số liệu CloudWatch: [ĐIỀN] giờ
6. Viết báo cáo tuần: [ĐIỀN] giờ

---

## 4. KHAI BÁO SỬ DỤNG AI

**Có sử dụng AI.** Công cụ: Claude (Anthropic).

- **AI hỗ trợ:** phân tích nhận xét của thầy về httpMethod; viết quy tắc 12, `infra/mutation_test.py`, `scripts/run-week2.sh` và test; sửa các lỗi của bộ đo tải; viết báo cáo này.
- **AI thao tác trên AWS theo yêu cầu của em:** AI gõ lệnh (kể cả thử nghiệm integration GET rồi trả về POST) vào terminal Learner Lab qua trình duyệt (Chrome DevTools) để deploy, chạy test, đo tải, lấy số liệu CloudWatch và chụp ảnh màn hình terminal. Em tự đăng nhập AWS Academy, bấm Start Lab và tự dán credential của lab. AI không gõ credential.
- **Em tự làm:** kiểm tra lại số liệu trong báo cáo với log trong `evidence/week2/` và khai báo số giờ làm việc.

---

## 5. KẾ HOẠCH TUẦN 3

1. Đo tải ở mức 500 và 1.000 người dùng (`SWEEP=1 bash load-tests/run-load-test.sh`), đối chiếu với mô hình Erlang-B của tuần 1.
2. Xử lý việc API trả 500 khi Lambda bị throttle (route throttle thấp hơn trần Lambda), viết lại test 429 cho chạy song song, cập nhật mô hình theo `maxAttempts`.
3. Đăng ký email SNS và chụp email cảnh báo.
4. Ghi nhận chi phí thực tế từ Billing / Cost Explorer và so với ước tính.
5. Tiếp tục nêu commit hash cho từng hạng mục trong báo cáo.

---

## 6. CÁCH KIỂM CHỨNG LẠI

```bash
python infra/validate_template.py          # 12 quy tắc, All checks passed
python infra/mutation_test.py              # 7/7 caught
python -m pytest tests/unit/test_validate_template.py -v
bash scripts/run-week2.sh                  # trên WSL/Learner Lab, cần credential
LOAD_PYTHON=python3.11 bash scripts/run-week2.sh load   # terminal Learner Lab
```
