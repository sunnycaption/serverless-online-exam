# BÁO CÁO TUẦN 3

**Sinh viên:** Lê Thị Thanh Thúy — **MSSV:** 24110059
**Nhóm:** Capstone (1 thành viên) — **Vai trò:** Team Leader
**Đề tài:** Serverless Online Multiple-Choice Exam Platform
**Tuần:** 3/4 — *Integration, security, monitoring (CloudWatch), automation/IaC.*
**Kho mã nguồn:** https://github.com/sunnycaption/serverless-online-exam

## 1. ĐÃ LÀM ĐƯỢC NHỮNG GÌ TRONG TUẦN 3

Khi quá tải, hệ thống giờ trả 429 thay vì lỗi 500, kể cả ở mức 1.000 người dùng. Các việc khác thầy giao trong nhận xét tuần 2 em cũng đã làm, chỉ phần chi phí chưa trọn vì AWS chưa cập nhật đủ Billing của ngày 23/12.

Em chạy trên Learner Lab từ tối 23/12 đến sáng 24/12/2026 (giờ Việt Nam), tài khoản `471211072836`, region `us-east-1`. Em đo tải ba lần vì hai lần đầu đều lộ ra lỗi phải sửa. Số liệu dưới đây là của lần cuối, trừ chỗ em ghi rõ.

### 1.1. Sửa lỗi 500 khi quá tải

Em đặt giới hạn riêng cho ba route bắt đầu thi, nộp bài và xem kết quả. Mỗi route hiện được 40 request mỗi giây, cộng lại vẫn thấp hơn mức Lambda chịu được. Làm vậy vẫn còn lỗi 500 (lần đo đầu, mức 1.000 người dùng có 322 lỗi), vì AWS không cam kết chặn đúng ngưỡng. Em sửa thêm phản hồi của API Gateway để request bị Lambda từ chối nhận 429, kèm thời gian chờ trước khi gửi lại. Đo lại cả ba mức thì không còn lỗi 500 nào (Hình 1 và Hình 4).

Nhược điểm là khi có hàm hỏng thật, client cũng nhận 429, nên em thêm một alarm riêng (mục 1.4).

### 1.2. Đo tải ở mức 200, 500 và 1.000 người dùng

Mỗi mức chạy 5 phút và không bài nộp nào bị mất. Hầu hết bài được chấm xong trong vòng 3 giây, bài chậm nhất mất 13 giây. Tệp `stats.csv` của locust và số CloudWatch nằm trong `evidence/week3/after/` để thầy đối chiếu. CloudWatch vẫn ghi `5XXError` khác 0 (Hình 10) vì nó đếm cả những lần Lambda hết chỗ, dù client chỉ nhận 429.

Learner Lab chỉ cho 10 Lambda chạy cùng lúc, mà ở lần đo đầu hệ thống của em đã chạy tới 15. Em chia lại cho tổng đúng bằng 10, lần cuối dùng nhiều nhất 7 (Hình 5). Với mức này em ước tính phục vụ được khoảng 800 người làm bài liên tục, nếu chấp nhận 1% request phải gửi lại. Riêng phút đầu, khi 1.000 người cùng vào, khoảng 42% request bị từ chối và client phải gửi lại.

### 1.3. Viết lại test 429

Test cũ gửi request lần lượt nên không chạm tới giới hạn và bị bỏ qua. Test mới gửi song song, và cả 14 test tích hợp trên API thật đều đạt (Hình 2).

### 1.4. Cảnh báo qua email

Email nhận cảnh báo đã xác nhận xong và thư thật đã tới (Hình 7 và Hình 8). Ở mọi mức tải, alarm về request bị Lambda từ chối đều đã gửi thông báo (Hình 6).

Alarm mới `lambda-errors` theo dõi cả 5 hàm. Em cố ý làm hỏng hàm reports để thử: lần đầu alarm không báo, em chỉnh lại thì chưa tới một phút đã có cảnh báo.

### 1.5. Bảo mật

Trên API thật, em thử request thiếu token, token bị sửa hoặc hết hạn, dữ liệu đăng ký sai, rồi thử cho sinh viên tạo đề, xem kết quả của người khác và tự gán quyền admin. Tất cả đều bị từ chối. Trong 12 endpoint chỉ đăng ký và đăng nhập là không cần token.

### 1.6. Chi phí

Lần đo cuối tốn khoảng 0,25 USD cho hơn 9.500 bài thi. Hoá đơn từ 17/12 đến 23/12 là 1,31 USD (Hình 9), khoảng hai phần ba là tiền CloudWatch, vì alarm và dashboard tính tiền cả những ngày không ai dùng. Nếu mỗi tháng có 1.000 sinh viên thi, mỗi người một lần, em ước tính tốn 4,30 USD; 10.000 sinh viên cũng chỉ 4,71 USD (cách tính ở `docs/cost-estimation.md`).

## 2. CÁC LỖI ĐÃ PHÁT HIỆN VÀ SỬA

1. Bài nộp không được chấm vì kết nối từ hàng đợi sang hàm chấm bài bị tắt sau phiên lab tuần 2, làm 400 bài nằm chờ. Giờ `deploy.sh` luôn bật lại kết nối này.
2. Script kiểm tra in `[FAIL]` cho lỗi trên mà vẫn kết luận là không có lỗi. Giờ nó đếm đủ mọi mục.
3. Hàm chấm bài không theo kịp 1.000 người dùng ở lần đo thứ hai vì chỉ còn 2 Lambda. Em tăng bộ nhớ và cho nó chấm nhiều bài hơn trong mỗi lượt.
4. Request chậm nhất ở mức 200 người dùng mất hơn 4 giây do Lambda khởi động chậm. Em nạp sẵn thư viện và thêm bộ nhớ, giờ còn hơn 1 giây.
5. Khi sửa phản hồi 429, lúc đầu em chọn sai loại lỗi của API Gateway nên client vẫn nhận 500. Đọc nội dung lỗi AWS trả về em mới tìm ra đúng loại.
6. Alarm `lambda-errors` bỏ sót lần thử đầu dù CloudWatch có ghi lỗi. Em cho nó xét 5 phút gần nhất thay vì 1 phút.
7. Lúc deploy em vấp ba lỗi nhỏ: đường dẫn route thiếu dấu `/` ở đầu, tham số cũ bị giữ lại, template vượt 51.200 byte nên phải gửi qua S3.
8. Bộ đo dùng lại lượt thi cũ, lẫn số CloudWatch giữa các lần đo và tính cả thời gian tự chờ vào thời gian chấm. Mô hình tải thiếu thời gian chờ giữa các bước, mô hình chi phí thiếu tiền dashboard. Em đã sửa hết và đính chính kết luận cũ ở mục 4.

## 3. NHỮNG VIỆC CHƯA LÀM ĐƯỢC TRONG TUẦN 3

Hai việc đầu còn dở, bốn việc sau em không làm được trong phạm vi đề tài.

1. Billing của ngày 23/12 mới ghi 0,37 USD, chưa gồm hết các lần đo tải, vì AWS cập nhật chậm khoảng 24 giờ.
2. Chưa có ảnh thư báo ALARM, mới có thư báo trở lại bình thường (OK).
3. Phục vụ 1.000 người vào thi cùng lúc mà không ai phải gửi lại, vì chỉ có 10 Lambda. Đăng nhập cũng vậy: hàm auth có một Lambda, nếu 200 sinh viên đăng nhập trong cùng một phút thì gần một nửa số lượt phải gửi lại.
4. Phân biệt hàm hỏng với hàm hết chỗ ngay tại API Gateway, vì AWS xếp cả hai vào cùng một loại lỗi.
5. Giữ sẵn Lambda (provisioned concurrency) để khỏi khởi động chậm, vì vẫn tính vào mức 10 và tốn khoảng 54 USD mỗi tháng.
6. Để thầy chạy lại đúng lần đo của em, vì Learner Lab gắn với tài khoản của em. Thầy có thể tính lại từ số liệu gốc bằng các lệnh ở mục 8.

## 4. KẾT QUẢ PHÂN TÍCH

Bốn ý cuối là phần em đính chính các báo cáo trước.

1. Mọi lỗi 500 ở lần đo đầu đều do Lambda từ chối request, không hàm nào bị lỗi: số lỗi phía client bằng đúng số lần từ chối trên CloudWatch (Hình 3). Lần cuối cũng khớp, riêng mức 1.000 người dùng lệch 13 request vì locust không đếm những request còn dở lúc nó dừng.
2. Thời gian phản hồi p95 khoảng 0,2 giây, chủ yếu do mở kết nối HTTPS mới (mất thêm 127 ms). Lambda chỉ cần 24 ms.
3. Tuần 2 em viết request bị từ chối lúc bắt đầu là do cold start. Tuần này em làm ấm trước mà số bị từ chối gần như không đổi. Lý do thật là quá nhiều người vào trong cùng một giây.
4. Tuần 2 em viết số request thấp hơn mô hình là do đề chỉ cho thi một lần. Thật ra mô hình bỏ sót thời gian chờ giữa các bước nên tính một lượt thi mất 22 giây, thực tế là 56 giây. Mô hình sửa lại lệch nhiều nhất 4,5%, không tính lần đo thứ hai vì mô hình không có hàng đợi chấm bài.
5. Thời gian chấm 17,7 giây ở tuần 2 tính cả lúc bộ đo tự chờ. Tuần này em lấy theo giờ server ghi, p95 chỉ từ 1 đến 3 giây.
6. Tuần 1 em viết chỉ REST API mới có throttling, thật ra HTTP API cũng có. Em vẫn giữ REST API vì HTTP API không cho sửa phản hồi lỗi, mà mục 1.1 cần đúng tính năng đó.

## 5. SỐ GIỜ LÀM VIỆC TUẦN 3

1. Đặt throttle theo route, viết lại test 429: **1,5 giờ**
2. Triển khai lên Learner Lab, kiểm thử và sửa lỗi: **2,0 giờ**
3. Đo tải ba lần, lấy số CloudWatch và chi phí: **2,5 giờ**
4. Đăng ký email SNS, kiểm tra cảnh báo: **0,5 giờ**
5. Soát lại số liệu, sửa lỗi 500, hàm chấm bài và mô hình tải: **2,0 giờ**
6. Chụp minh chứng và viết báo cáo: **1,5 giờ**

## 6. KHAI BÁO SỬ DỤNG AI

Em có dùng Claude (Anthropic) trong tuần này.

Phạm vi AI hỗ trợ: viết và sửa mã nguồn, kịch bản kiểm thử, cấu hình hạ tầng, mô hình tính toán; gõ lệnh triển khai, kiểm thử, đo tải và lấy số liệu trên Learner Lab qua trình duyệt của em khi em cho phép; phân tích số liệu và soạn báo cáo.

Phần em tự làm: đăng nhập AWS Academy, nhập và giữ credential, xác nhận email SNS, chụp thư cảnh báo, chọn hướng xử lý lỗi 500, ghi số giờ làm việc và chỉnh sửa báo cáo. Khai báo chi tiết ở `docs/ai-assistance.md`.

## 7. KẾ HOẠCH TUẦN 4

Em đọc lại Billing của ngày 23/12 khi AWS đã cập nhật đủ rồi so với 0,72 USD tính được cho ba lần đo. Sau đó em kiểm thử tổng thể, dọn tài nguyên trên AWS, viết báo cáo cuối và quay video demo.

## 8. CÁCH KIỂM CHỨNG LẠI (không cần tài khoản AWS)

Các lệnh dưới đây tính lại số liệu từ tệp gốc. Em đã chạy thử trên Learner Lab, từ một bản clone mới:

```
git clone https://github.com/sunnycaption/serverless-online-exam
cd serverless-online-exam
python load-tests/analyze_results.py evidence/week3/after   # lần đo cuối
python load-tests/analyze_results.py evidence/week3/load    # lần đo đầu
python load-tests/concurrency_model.py --compare            # mô hình so với số đo
python scripts/measured_cost.py evidence/week3/after        # chi phí lần đo cuối
# Ba lệnh sau cần Python 3.10 trở lên (trên Learner Lab là python3.11)
# và: pip install -r requirements-dev.txt
python infra/validate_template.py
python infra/mutation_test.py
python -m pytest tests/unit -q
```

## PHỤ LỤC A — COMMIT VÀ MINH CHỨNG

Các tệp nằm trong `evidence/week3/`: `load/` là lần đo đầu, `after/run2/` là lần thứ hai, `after/` là lần cuối. Đầu mỗi log chạy trên AWS có Account ID, Region, giờ UTC và commit. Bảng số liệu đầy đủ của cả ba lần ở `docs/load-test-plan.md`, mục 7.

- Khai báo AI trong báo cáo: `4d2f3d2`.
- Giới hạn của route và phản hồi 429: `4088c13`, `b52f6b7`, `afba5e6`, `d7ffc9c`. Log ở `after/04-burst.txt`, lần sửa sai ở `after/wrong-response-type/`.
- Đo tải 500 và 1.000 người dùng: `4d2f3d2` (lần đầu), `5465937` (hai lần sau). Số liệu lần cuối là các tệp `u500-warm-*` và `u1000-warm-*` trong `after/`.
- Chia lại Lambda, hàm chấm bài, thời gian khởi động: `71250d9`, `dac74a6`, `29e6658`.
- Test 429 gửi song song: `566e0d3`, `4088c13`. Log ở `after/05-integration-tests.txt`.
- Email SNS và các alarm: `c61b632`, `643c064`, `6b8f403`, `31d69f6`. Log ở `after/17-alarms.txt` và `after/alarm-fix/`.
- Token hết hạn bị từ chối: `f2ff3f4`. Log ở `after/06-expired-token.txt`.
- Chi phí: `f2ca87d`, `762bc90`, `f2ff3f4`. Log ở `after/19-billing.txt`.
- Lỗi bài không được chấm và lỗi khi deploy: `68072de`, `4088c13`, `0eb1482`, `363e852`. Log ở `before-trigger-fix/02-verify.txt`.
- Lỗi của bộ công cụ đo: `4088c13`, `9056900`, `2ae824b`, `65ec12f`, `bf99a11`.

## PHỤ LỤC B — ẢNH MINH CHỨNG

![Hình 1. Gửi dồn 120 request: lần đầu còn lỗi 500, lần cuối chỉ còn 401 và 429](../evidence/week3/after/screenshots/01-burst-run1-run3.png)

![Hình 2. 14 test tích hợp đều đạt, token hết hạn bị từ chối](../evidence/week3/after/screenshots/02-tests-expired-token.png)

![Hình 3. Lần đo đầu: tổng lỗi 5XX bằng tổng số request bị Lambda từ chối ở cả ba mức](../evidence/week3/screenshots/04-per-minute-crop.png)

![Hình 4. Kết quả lần đo cuối, không còn lỗi 500](../evidence/week3/after/screenshots/03-load-analysis.png)

![Hình 5. Số Lambda chạy cùng lúc của cả tài khoản và thời gian khởi động](../evidence/week3/after/screenshots/04-lambda-peak-start-up.png)

![Hình 6. Các alarm chuyển trạng thái và gửi thông báo tới SNS](../evidence/week3/after/screenshots/05-alarms.png)

![Hình 7. Email SNS đã xác nhận, cảnh báo thử gửi thành công](../evidence/week3/screenshots/08-sns-confirmed-crop.png)

![Hình 8. Thư SNS nhận trên điện thoại, báo alarm trở lại trạng thái OK](../evidence/week3/screenshots/09-email-alarm-ok.png)

![Hình 9. Chi phí trên Cost Explorer và chi phí tính từ số đo của lần cuối](../evidence/week3/after/screenshots/06-billing-measured-cost.png)

![Hình 10. Dashboard CloudWatch trong lần đo cuối](../evidence/week3/after/screenshots/07-dashboard.png)
