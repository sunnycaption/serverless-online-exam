# BÁO CÁO TUẦN 3

**Sinh viên:** Lê Thị Thanh Thúy — **MSSV:** 24110059
**Nhóm:** Capstone (1 thành viên) — **Vai trò:** Team Leader
**Đề tài:** Serverless Online Multiple-Choice Exam Platform
**Tuần:** 3/4 — *Integration, security, monitoring (CloudWatch), automation/IaC.*
**Kho mã nguồn:** https://github.com/sunnycaption/serverless-online-exam

## 1. ĐÃ LÀM ĐƯỢC NHỮNG GÌ TRONG TUẦN 3

Tuần 3 tập trung vào các việc thầy giao trong nhận xét tuần 2: đặt throttle theo route, viết lại test 429, đo tải 500 và 1.000 người dùng, kiểm tra cảnh báo và ghi nhận chi phí. Em chạy ngày 23/12/2026 trên tài khoản `471211072836`, region `us-east-1`, stack `serverless-online-exam-dev`. Ảnh minh chứng ở Phụ lục, log và số liệu gốc ở `evidence/week3/`.

### 1.1. Đặt throttle của route thấp hơn trần Lambda

- Ba route dùng chung hàm submissions (`POST /exams/{examId}/start`, `POST /exams/{examId}/submit`, `GET /results/{submissionId}`) có giới hạn riêng: **25 req/s, burst 3 mỗi route**. Tổng burst là 9, nhỏ hơn 10 slot Lambda. Các route khác giữ giới hạn stage 100 req/s, burst 200 (Hình 1). Commit `4088c13`.
- Kết quả khi gửi 120 request, mỗi lúc 40 request song song:
  - Lambda **đã ấm** (2 đợt): 51 request nhận 429, **không có lỗi 500**.
  - Lambda **còn nguội** (đợt đầu): 55 request nhận 429, nhưng **vẫn lọt 30 lỗi 500**.
- Vậy yêu cầu "trả 429 thay vì 500" **mới đạt một phần**. Nguyên nhân và hướng xử lý ở mục 3 và 4.

### 1.2. Viết lại test 429 gửi song song

- Test cũ gửi 40 request tuần tự nên luôn bị bỏ qua. Test mới gửi 120 request song song, bắt buộc phải có 429 của API Gateway và không được có 500.
- Kết quả test tích hợp: **13 passed, 1 failed**. Test fail chính là test 429 này (67 lần 429, còn 6 lần 500). Em giữ nguyên kết quả fail, không nới điều kiện của test.

### 1.3. Đo tải 200, 500 và 1.000 người dùng

Mỗi mức chạy 5 phút, dùng đề thi mới để không bị hết lượt thi. Tệp `stats.csv` của locust và tệp JSON số liệu CloudWatch của từng mức nằm trong `evidence/week3/load/` để thầy đối chiếu.

| Chỉ số | 200 user | 500 user | 1.000 user |
|---|---|---|---|
| Tổng request | 3.330 | 8.383 | 17.183 |
| Bài nộp | 1.013 | 2.557 | 4.768 |
| Độ trễ p50 / p95 / p99 (ms) | 160 / 210 / 300 | 160 / 210 / 290 | 160 / 230 / 310 |
| Số lần nhận 429 | 0 | 367 | 1.882 |
| Lỗi 500 (locust) | 138 | 146 | 322 |
| Lambda Throttles (CloudWatch) | 138 | 146 | 322 |
| Lỗi 500 sau phút đầu | 0 | 0 | khoảng 1% |
| Lambda Errors / tin nhắn DLQ | 0 / 0 | 0 / 0 | 0 / 0 |
| Thời gian chấm p95 | 14,7 s | 14,6 s | 14,7 s |

- **Mức chịu tải bền vững: 500 người dùng đồng thời** (khoảng 27 req/s). Sau phút đầu, 4 phút còn lại không có lỗi nào, Lambda dùng 9–10 trên 10 slot (Hình 4).
- **Ở 1.000 người dùng** (khoảng 53 req/s) hệ thống vượt trần: Lambda luôn chạm 10/10 và khoảng 1% request bị lỗi 500 trong suốt thời gian đo.

### 1.4. Cảnh báo CloudWatch và SNS

- Alarm hoạt động thật trong lúc đo tải: `submissions-throttled`, `api-5xx` và `api-4xx` chuyển sang ALARM rồi tự về OK. CloudWatch ghi nhận đã gửi thông báo tới SNS topic `alerts` thành công (Hình 5).
- Đã đăng ký và xác nhận email nhận cảnh báo của SNS topic. Em kích thử alarm `submissions-throttled` bằng lệnh `set-alarm-state` lúc 14:10:28 UTC (Hình 8). Email cảnh báo đã tới hộp thư; Hình 9 là thư báo alarm trở lại trạng thái OK lúc 14:11:09 UTC. Lần đo tải diễn ra trước khi đăng ký email nên các cảnh báo lúc đó chỉ tới SNS topic.

### 1.5. Bảo mật: JWT và kiểm tra dữ liệu đầu vào

- Trên API thật: token bị sửa, token rác và request không token đều bị từ chối (401). Dữ liệu đăng ký sai bị từ chối (400). Tự gán quyền admin bị từ chối (403).
- Đã rà lại cả 12 endpoint: 10 endpoint yêu cầu token, 2 endpoint `/auth` công khai. Tất cả đều kiểm tra body hoặc tham số đường dẫn trước khi xử lý.

### 1.6. Chi phí

- **Ba lần đo tải tốn khoảng 0,22 USD** cho 8.343 bài thi, tức khoảng **0,000026 USD mỗi bài**. Số này tính từ mức sử dụng CloudWatch đo được nhân đơn giá AWS (`scripts/measured_cost.py`, commit `f2ca87d`).
- **Ước tính ở quy mô lớn hơn:** 10.000 bài khoảng 0,26 USD, 100.000 bài khoảng 2,63 USD, chưa gồm chi phí cố định.
- **Chi phí thật trên Billing** từ 17/12 đến 23/12, trước khi trừ tín dụng lab: **0,98 USD**, trong đó CloudWatch chiếm 0,83 USD (Hình 6). Số của ngày 23/12 chưa đầy đủ vì Billing cập nhật chậm khoảng 24 giờ.

## 2. CÁC LỖI ĐÃ PHÁT HIỆN VÀ SỬA

1. **Bài nộp không được chấm.** Kết nối từ SQS sang Lambda chấm bài bị tắt sau phiên lab tuần 2, làm 402 bài nằm chờ. CloudFormation không tự bật lại vì template không đổi. Sửa: `deploy.sh` luôn bật lại kết nối này (`68072de`).
2. **Script kiểm tra báo đạt dù có lỗi.** `verify.sh` có in `[FAIL]` cho lỗi trên nhưng không cộng vào tổng. Sửa: đếm đủ mọi mục, nay là 39 mục thay vì 14, kết quả **39/39** (`68072de`).
3. **Throttle theo route deploy bị lỗi** vì đường dẫn thiếu dấu `/` ở đầu. Sửa ở `4088c13`.
4. **Giá trị throttle mới không có tác dụng** vì lệnh `aws cloudformation deploy` giữ lại tham số cũ nếu không truyền rõ. Sửa ở `0eb1482`.
5. **Bộ đo tải dùng lại lượt thi và lẫn số liệu CloudWatch giữa các lần đo.** Sửa: mỗi mức dùng đề mới và lấy đúng khung giờ của mức đó (`4088c13`), ghi giờ theo UTC (`9056900`).

## 3. NHỮNG VIỆC CHƯA LÀM ĐƯỢC TRONG TUẦN 3

1. **Chưa loại bỏ hết lỗi 500 khi quá tải.** Vẫn còn lỗi 500 lúc Lambda khởi động nguội và ở mức 1.000 người dùng.
2. **Số Billing của ngày đo tải chưa đầy đủ**, cần xem lại sau 24 giờ.

## 4. KẾT QUẢ PHÂN TÍCH

1. **Mọi lỗi 500 đều do Lambda hết slot, không phải lỗi code.** Ở cả ba mức, số lỗi 500 bằng đúng số Lambda Throttles, còn Lambda Errors bằng 0.
2. **Khởi động nguội gây ra phần lớn lỗi 500.** Ở mức 200 và 500 người dùng, toàn bộ lỗi 500 nằm trong 10 giây đầu, khi thời gian xử lý trung bình cao hơn lúc ổn định.
3. **Throttle của API Gateway chỉ giới hạn tốc độ, không giới hạn số request chạy cùng lúc.** Ở 1.000 người dùng, tốc độ mỗi route vẫn dưới 25 req/s nên gần như không còn 429, nhưng các request đến trùng thời điểm vẫn làm đầy 10 slot.
4. **Mô hình Erlang-B của tuần 1 khá sát thực tế.** Với thời gian xử lý đo được (77 ms) và 53 req/s, mô hình dự đoán 0,64% request bị từ chối, đo được khoảng 1%.
5. **Chi phí cố định lớn hơn chi phí sử dụng.** Khi không ai dùng, hệ thống vẫn tốn khoảng 0,135 USD mỗi ngày, khớp với 12 alarm (1,20 USD/tháng) và 1 dashboard (3 USD/tháng). Mô hình chi phí tuần 1 đã bỏ sót dashboard.

## 5. SỐ GIỜ LÀM VIỆC TUẦN 3

1. Đặt throttle theo route, viết lại test 429: [ĐIỀN] giờ
2. Triển khai lên Learner Lab, tìm và sửa lỗi: [ĐIỀN] giờ
3. Đo tải 200/500/1.000 người dùng, đọc số liệu CloudWatch: [ĐIỀN] giờ
4. Tính chi phí, kiểm tra cảnh báo: [ĐIỀN] giờ
5. Chụp minh chứng và viết báo cáo: [ĐIỀN] giờ

## 6. KHAI BÁO SỬ DỤNG AI

**Có sử dụng AI.** Công cụ: Claude (Anthropic), qua Claude Code.

- **AI viết và sửa mã nguồn:** cấu hình throttle, test 429, bộ đo tải, `verify.sh`, `deploy.sh` và `scripts/measured_cost.py`.
- **AI thao tác trên AWS theo yêu cầu của em:** gõ lệnh vào terminal Learner Lab qua trình duyệt để deploy, chạy test, đo tải, lấy số liệu và chụp ảnh màn hình.
- **AI phân tích số liệu và soạn báo cáo này.**
- **Em tự làm:** đăng nhập AWS Academy, bật lab, dán credential, và khai báo số giờ làm việc. AI không gõ credential.

## 7. KẾ HOẠCH TUẦN 4

1. Xử lý phần lỗi 500 còn lại: cho API trả mã báo "hệ thống bận, thử lại sau" và cho client tự thử lại, rồi đo lại.
2. Cập nhật mô hình chi phí (thêm dashboard) và đối chiếu với Billing.
3. Kiểm thử tổng thể, quay video demo, dọn tài nguyên và viết báo cáo cuối.

## PHỤ LỤC — ẢNH MINH CHỨNG

![Hình 1. Output stack, throttle theo route, verify.sh 39/39, ba đợt burst và kết quả test tích hợp](../evidence/week3/screenshots/01-stack-throttle-verify-burst.png)

![Hình 2. Kết quả đo tải 200, 500 và 1.000 người dùng](../evidence/week3/screenshots/02-load-200-500-1000.png)

![Hình 3. Số liệu CloudWatch của mức 500 và 1.000 người dùng: Throttles bằng số lỗi 5XX](../evidence/week3/screenshots/03-cloudwatch-500-1000.png)

![Hình 4. Số liệu CloudWatch theo từng phút: mức 500 hết lỗi sau phút đầu, mức 1.000 còn khoảng 1%](../evidence/week3/screenshots/04-per-minute.png)

![Hình 5. Alarm chuyển trạng thái và gửi thông báo tới SNS trong lúc đo tải](../evidence/week3/screenshots/05-alarms-to-sns.png)

![Hình 6. Chi phí thật từ Cost Explorer và chi phí tính từ số đo](../evidence/week3/screenshots/06-billing-and-measured-cost.png)

![Hình 7. Hàng đợi chấm bài và DLQ đều về 0 sau khi đo tải](../evidence/week3/screenshots/07-queues-empty-after-sweep.png)

![Hình 8. Email SNS đã được xác nhận và cảnh báo thử gửi thành công](../evidence/week3/screenshots/08-sns-email-confirmed.png)

![Hình 9. Email SNS nhận được trên điện thoại: alarm submissions-throttled trở lại trạng thái OK](../evidence/week3/screenshots/09-email-alarm-ok.png)
