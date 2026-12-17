# BÁO CÁO TIẾN ĐỘ — TUẦN 2

**Sinh viên:** Lê Thị Thanh Thúy — **MSSV:** 24110059
**Nhóm:** Capstone (1 thành viên) — **Vai trò:** Team Leader
**Đề tài:** Serverless Online Multiple-Choice Exam Platform
**Tuần:** 2/4 — *Implement the core features on AWS and test each component.*
**Kho mã nguồn:** https://github.com/sunnycaption/serverless-online-exam

---

## 1. ĐÃ LÀM ĐƯỢC NHỮNG GÌ TRONG TUẦN 2

Tuần 2 tập trung vào **xử lý 4 yêu cầu trong nhận xét tuần 1 của thầy, triển khai thật lên AWS Academy Learner Lab, kiểm thử từng thành phần và đo tải 200 người dùng**. Toàn bộ chạy ngày 17/12/2026 trên tài khoản `471211072836`, region `us-east-1`, stack `serverless-online-exam-dev`. Ảnh và log minh chứng nằm ở **Phụ lục** cuối báo cáo và trong thư mục `evidence/week2/`.

### 1.1. Yêu cầu (1): chuẩn hóa httpMethod của integration ở 4 route GET

- Em đã **thử đổi thật** integration của 4 route `GET /exams`, `GET /exams/{examId}`, `GET /results/{submissionId}`, `GET /reports/exams/{examId}/stats` sang `httpMethod: GET` rồi chạy `deploy.sh` + `verify.sh` trên Learner Lab:
  - Bộ kiểm tra template (quy tắc 12) **chặn ngay trước khi deploy** (Hình 1).
  - Khi tạm bỏ bộ kiểm tra để deploy bằng được, cả 4 route trả **500 Internal server error**, `verify.sh` chỉ đạt **12/14** (Hình 2–4).
  - Trả integration về POST: `deploy.sh` thành công, `verify.sh` đạt **14/14**, stack `UPDATE_COMPLETE` (Hình 5, ảnh output stack ở Hình 6).
- **Kết luận:** với Lambda proxy (`aws_proxy`), API Gateway gọi Lambda qua Invoke API, mà API này chỉ nhận POST. Tài liệu AWS ghi: "you must use the HTTP method of POST for the integration request". Cấu hình chuẩn là: **route giữ GET** (đúng REST), **integration là POST** cho cả 12 operation.
- Thêm **quy tắc thứ 12** vào `infra/validate_template.py` để không ai vô tình đổi lại, kèm test chứng minh validator từ chối integration GET. Commit `4bf2d09`; thử nghiệm trên lab ở commit `3837892`.
- Điều rút ra khi đo: `verify.sh` chạy **ngay** sau khi redeploy vẫn báo 14/14 vì stage chưa kịp nhận cấu hình mới; khoảng 3 phút sau lỗi 500 mới xuất hiện. Từ đó em luôn chờ 60 giây sau deploy rồi mới verify.

### 1.2. Yêu cầu (2): lưu log chạy bộ "lỗi cố ý"

- Viết `infra/mutation_test.py`: tạo từng lỗi trên **bản sao tạm** của template (không sửa template thật), chạy validator và đòi validator báo đúng lỗi đó.
- Gồm 6 lỗi của tuần 1 và 1 lỗi mới (integration GET). Kết quả trên Learner Lab: **baseline PASS, 7/7 lỗi bị phát hiện**, log ghi kèm Account ID, Region, giờ UTC và commit (Log 1 ở Phụ lục). Commit `4bf2d09` (script), `23bb31a` (log).

### 1.3. Yêu cầu (3): triển khai trên Learner Lab, evidence có Account ID/Region/giờ, đo tải 200 user

- Viết `scripts/run-week2.sh` chạy liền: validate → mutation test → deploy → verify → test tích hợp → đọc trạng thái từng thành phần → đo tải → lấy số liệu CloudWatch. **Đầu mỗi tệp log đều ghi Account ID, Region, Stack, giờ UTC và commit.** Commit `fe2a12d`, evidence ở `563a8ac`.
- Script kiểm tra credential trước mọi lệnh tạo tài nguyên, từ chối chạy nếu terminal đang dùng role của máy chủ Vocareum, và không bao giờ in mã quản trị ra màn hình.
- **Kết quả triển khai và kiểm thử từng thành phần** (Hình 7–10):
  - Deploy thành công trong khoảng 2 phút; `verify.sh` **14/14**.
  - Test tích hợp **13 passed, 1 skipped**: xác thực (401/409), phân quyền tạo đề, luồng bắt đầu thi → nộp bài → chấm điểm qua SQS → xem kết quả, chặn xem kết quả của người khác, xuất CSV ra S3.
  - Reserved concurrency đúng thiết kế (submissions 10); SQS và DLQ đều rỗng; cả 12 CloudWatch alarm ở trạng thái OK.
- **Đo tải 200 người dùng trong 5 phút** (Hình 11–12):
  - 5.249 request, độ trễ p50/p95/p99 = **120/200/300 ms**.
  - 302 lượt bắt đầu thi, **250 bài nộp, 250 bài được chấm**; thời gian chấm p95 = 17,7 s.
  - **Lambda không có lỗi nào (Errors = 0), DLQ = 0.** Chỉ có 126 lỗi 500 ở `/start` trong 9 giây đầu, **khớp đúng 126 lần Lambda submissions bị throttle** trên CloudWatch, lúc hàm còn cold start và đồng thời chạm trần 10/10.

### 1.4. Yêu cầu (4): commit hash theo từng hạng mục

- Mỗi mục ở trên đều ghi commit tương ứng. Các commit sửa lỗi phát sinh khi chạy trên lab được liệt kê ở mục 2. Lịch sử đầy đủ: `git log 4bf2d09^..HEAD`.

---

## 2. CÁC LỖI ĐÃ PHÁT HIỆN VÀ SỬA

Chạy thật trên Learner Lab làm lộ ra **6 nhóm lỗi** mà kiểm thử offline ở tuần 1 không bắt được:

1. **Bộ đo tải tự tạo "bão request".** User bị từ chối gửi lại ngay không chờ, sinh 106.176 request (gấp khoảng 8 lần mô hình). Sửa: chờ trước khi thử lại (`52319b8`).
2. **Bộ đo tải chạy nhầm profile.** `@tag("auth")` không loại profile chỉ-đăng-nhập, nên 100 trong 200 user chỉ spam login. Sửa: chỉ chạy profile `ExamTaker` (`74295a2`).
3. **Đếm nhầm "hết lượt thi" thành throttle.** Đề có `maxAttempts = 1`, nên 4.214 phản hồi 429 `ATTEMPT_LIMIT_REACHED` là đúng nghiệp vụ, không phải quá tải. Sửa cách đếm (`aed72e0`).
4. **Lấy số liệu CloudWatch lỗi với botocore cũ** của lab (`7397163`).
5. **Python 3.7 của lab bị segfault khi thoát** và script bỏ qua lỗi của bước seed. Sửa: cho chọn `LOAD_PYTHON`, dừng khi seed lỗi (`0cf5a33`, `52319b8`).
6. **Script không chạy được trên terminal lab** (Python 3.7, bash 4.3, role `runserver`): 5 commit sửa từ `6274427` đến `5ed8916`.

Hai lần đo tải đầu bị loại nhưng vẫn giữ log trong `evidence/week2/` vì chúng là bằng chứng cho lỗi 1 và 2.

---

## 3. NHỮNG VIỆC CHƯA LÀM ĐƯỢC TRONG TUẦN 2

1. **API trả 500 thay vì 429 khi Lambda bị throttle**, nên client không phân biệt được "quá tải, thử lại sau" với lỗi thật.
2. **Test throttling 429 bị bỏ qua**, vì 40 request gửi tuần tự chưa vượt ngưỡng stage 100 req/s.
3. **Chưa đăng ký email SNS**, nên chưa có ảnh email cảnh báo.
4. **Chưa đo tải ở mức 500 và 1.000 người dùng.**
5. **Chưa có chi phí thực tế** (Billing cập nhật chậm khoảng 24 giờ; thanh trạng thái lab hiển thị "Used $0 of $50").

---

## 4. KẾT QUẢ PHÂN TÍCH (số đo thật so với mô hình tuần 1)

1. **Mọi lỗi 5XX đều do throttle, không có lỗi code.** Ở cả 3 lần đo, số lỗi 500 của locust trùng khớp tuyệt đối với `Throttles` trên CloudWatch (lần chính thức: 126 = 126).
2. **Số request thấp hơn mô hình (5.249 so với 13.224)** vì mô hình tuần 1 giả định sinh viên thi lại liên tục, trong khi đề chỉ cho thi 1 lần. Cần cập nhật mô hình theo `maxAttempts`.
3. **Độ trễ p95 thực tế 200 ms, gần gấp đôi mô hình (108,6 ms)**, vì mô hình chưa tính thời gian qua API Gateway và mạng.
4. **Throttle dồn vào lúc khởi động** (9 giây đầu, cold start), sau đó hệ thống ổn định ở 17,5 req/s.

---

## 5. SỐ GIỜ LÀM VIỆC TUẦN 2

Tổng cộng **[ĐIỀN] giờ**, phân bổ như sau:

1. Rà soát nhận xét tuần 1, thử nghiệm httpMethod GET/POST: **[ĐIỀN] giờ**
2. Viết quy tắc 12, mutation runner và test: **[ĐIỀN] giờ**
3. Viết script chạy tuần 2, triển khai và kiểm thử trên Learner Lab: **[ĐIỀN] giờ**
4. Đo tải 200 user, sửa lỗi bộ đo tải, đọc số liệu CloudWatch: **[ĐIỀN] giờ**
5. Chụp minh chứng và viết báo cáo tuần: **[ĐIỀN] giờ**

---

## 6. KHAI BÁO SỬ DỤNG AI

**Có sử dụng AI.** Công cụ: Claude (Anthropic).

- **AI hỗ trợ:** phân tích nhận xét về httpMethod; viết quy tắc 12, `infra/mutation_test.py`, `scripts/run-week2.sh` và test; sửa lỗi bộ đo tải; soạn báo cáo và file minh chứng.
- **AI thao tác trên AWS theo yêu cầu của em:** gõ lệnh vào terminal Learner Lab qua trình duyệt (Chrome DevTools) để deploy, thử nghiệm GET/POST, chạy test, đo tải, lấy số liệu CloudWatch và chụp ảnh màn hình. Em tự đăng nhập AWS Academy, bấm Start Lab và tự dán credential; AI không gõ credential.
- **Em tự làm:** kiểm tra lại số liệu với log trong `evidence/week2/` và khai báo số giờ làm việc.

---

## 7. KẾ HOẠCH TUẦN 3

1. Đo tải ở mức 500 và 1.000 người dùng, đối chiếu với mô hình Erlang-B của tuần 1.
2. Đặt throttle của route thấp hơn trần Lambda để API trả 429 thay vì 500; viết lại test 429 gửi song song; cập nhật mô hình theo `maxAttempts`.
3. Đăng ký email SNS và chụp email cảnh báo.
4. Ghi nhận chi phí thực tế từ Billing / Cost Explorer và so với ước tính.

---

## 8. CÁCH KIỂM CHỨNG LẠI

```
python infra/validate_template.py          # 12 quy tắc, All checks passed
python infra/mutation_test.py              # 7/7 caught
python -m pytest tests/unit/test_validate_template.py -v
bash scripts/run-week2.sh                  # trên Learner Lab, cần credential
```
