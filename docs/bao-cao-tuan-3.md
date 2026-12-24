# BÁO CÁO TIẾN ĐỘ — TUẦN 3

**Sinh viên:** Lê Thị Thanh Thúy — **MSSV:** 24110059
**Nhóm:** Capstone (1 thành viên) — **Vai trò:** Team Leader
**Đề tài:** Serverless Online Multiple-Choice Exam Platform
**Tuần:** 3/4 — *Integration, security, monitoring (CloudWatch), automation/IaC.*
**Kho mã nguồn:** https://github.com/sunnycaption/serverless-online-exam

## 1. ĐÃ LÀM ĐƯỢC NHỮNG GÌ TRONG TUẦN 3

Tuần 3 em làm các việc thầy giao trong nhận xét tuần 2. Ngày 23/12/2026 (giờ UTC) em triển khai và đo tải ba lần trên Learner Lab (tài khoản `471211072836`, region `us-east-1`, stack `serverless-online-exam-dev`). Lần 1 vẫn còn lỗi 500. Lần 2 hết lỗi 500 nhưng hàm chấm bài không theo kịp 1.000 người dùng. Em sửa tiếp rồi đo lần 3, và đây là số liệu chính của báo cáo.

### 1.1. Kết quả theo từng yêu cầu của thầy

| Yêu cầu | Kết quả | Minh chứng | Commit |
|---|---|---|---|
| Thêm mục khai báo sử dụng AI vào báo cáo | Đạt | Mục 6 | `4d2f3d2` |
| Đo 500 và 1.000 user, nộp `stats.csv` và số CloudWatch | Đạt | `load/` và `after/` | `4d2f3d2`, `5465937` |
| Throttle của route thấp hơn trần Lambda, API trả 429 thay vì 500 | Đạt | `after/04-burst.txt` | `4088c13`, `b52f6b7`, `afba5e6` |
| Viết lại test 429 gửi song song | Đạt, 14/14 test | `after/05-integration-tests.txt` | `566e0d3`, `4088c13` |
| Đăng ký email SNS | Đạt | Hình 7 và 8 | `c61b632`, `643c064` |
| Ghi nhận chi phí Billing | Đạt một phần, ngày 23/12 chưa đủ số | `after/19-billing.txt` | `f2ff3f4` |

Các tệp minh chứng nằm trong `evidence/week3/`: `load/` là lần 1, `after/run2/` là lần 2, `after/` là lần 3. Đầu mỗi log chạy trên AWS có Account ID, Region, giờ UTC và commit.

### 1.2. Throttle theo route và test 429

- Ba route dùng chung hàm submissions (`start`, `submit`, `results`) có giới hạn riêng, hiện là 40 req/s, burst 5 mỗi route (`4088c13`, `d7ffc9c`). Tổng 120 req/s thấp hơn mức tối đa mà 5 Lambda của hàm này xử lý được, khoảng 208 req/s nếu tính mỗi request 24 ms.
- Em gửi từng đợt 120 request không có token, mỗi lúc 40 request song song (Hình 1). Kết quả 401 nghĩa là Lambda đã xử lý request.

| Đợt gửi | 401 | 429 do giới hạn route | 429 do Lambda hết chỗ | Lỗi 500 |
|---|---|---|---|---|
| Lần 1, Lambda nguội | 35 | 55 | 0 | 30 |
| Lần 1, Lambda ấm, hai đợt | 69 và 69 | 51 và 51 | 0 | 0 |
| Lần 3, Lambda nguội | 7 | 35 | 78 | 0 |
| Lần 3, Lambda ấm, hai đợt | 69 và 79 | 31 và 29 | 20 và 12 | 0 |

- Test tích hợp đạt 14/14 (Hình 2), có cả test 429 gửi song song. Ở lần 1 test này fail vì còn 6 lỗi 500. Em giữ nguyên điều kiện của test.

### 1.3. Sửa lỗi 500

- Khi mọi Lambda đều bận, Lambda từ chối request và API Gateway báo cho client là lỗi 500. Throttle của route không chặn hết được vì AWS chỉ áp dụng theo kiểu best-effort. Em đổi phản hồi này thành 429, mã `SERVER_BUSY`, kèm `Retry-After: 2` để client biết chờ rồi gửi lại (`b52f6b7`).
- Tài liệu AWS không ghi lỗi này thuộc loại phản hồi nào, và loại em chọn ban đầu bị sai: triển khai lúc 16:21 UTC, 38 trên 120 request vẫn nhận 500. Nội dung lỗi trả về cho biết loại đúng là `INTEGRATION_FAILURE`. Em sửa lại thì hết lỗi 500 (`afba5e6`, minh chứng ở `after/wrong-response-type/`).
- Cách này có một nhược điểm. Hàm bị crash cũng thuộc loại trên, nên client nhận 429 thay vì 502, và API Gateway không tách được hai trường hợp. Em cố ý làm hỏng hàm reports để xác nhận điều đó, rồi thêm alarm `lambda-errors` theo dõi cả 5 hàm. Ở lần 3, alarm này lại bỏ sót chính lần thử đó, nhiều khả năng vì số lỗi tới CloudWatch sau khi phút ấy đã được xét. Em cho alarm xét 5 phút gần nhất thay vì 1 phút (`6b8f403`) rồi thử lại ngày 24/12: alarm báo sau 55 giây (`after/alarm-fix/`).
- Learner Lab quy định tối đa 10 Lambda chạy cùng lúc nhưng không tự chặn: cấu hình cũ cho phép 27, và ở lần 1 cả tài khoản đã chạy tới 15. Em chia lại: submissions 5, grading 2, auth, exams và reports mỗi hàm 1 (`71250d9`). Trong lần 3, cả tài khoản dùng nhiều nhất 7 Lambda (Hình 5). Sơ đồ kiến trúc trong `docs/diagrams/` đã được cập nhật.
- `boto3` và khoá JWT được nạp ngay khi Lambda khởi động (`29e6658`), và hàm submissions có 1.024 MB bộ nhớ thay vì 256 MB. Request chậm nhất ở mức 200 người dùng giảm từ 4,3 giây còn 1,2 giây.

### 1.4. Đo tải 200, 500 và 1.000 người dùng

Mỗi mức chạy 5 phút. Thư mục `evidence/week3/after/` có `stats.csv` của locust và số CloudWatch đúng khung giờ của từng mức (mức 1.000 là `u1000-warm-*_stats.csv` và `u1000-warm-*-cloudwatch.json`). Bảng dưới là lần 3 (Hình 4).

| Chỉ số | 200 user, nguội | 200 user, ấm | 500 user | 1.000 user |
|---|---|---|---|---|
| Tổng request | 3.321 | 3.287 | 8.347 | 17.088 |
| Bài nộp (locust / SQS) | 1.024 / 1.024 | 1.024 / 1.024 | 2.558 / 2.559 | 4.917 / 4.918 |
| Độ trễ p50 / p95 / p99 (ms) | 110 / 200 / 230 | 110 / 210 / 240 | 110 / 210 / 240 | 100 / 220 / 310 |
| 429 do giới hạn route | 0 | 0 | 127 | 1.056 |
| 429 do Lambda hết chỗ (locust / CloudWatch) | 142 / 142 | 135 / 135 | 347 / 347 | 521 / 534 |
| **Lỗi 500** | 0 | 0 | 0 | 0 |
| Bài nộp bị mất | 0 | 0 | 0 | 0 |
| Số Lambda cao nhất, cả tài khoản | 5 | 5 | 6 | 7 |
| Từ lúc nộp tới lúc chấm xong, p95 / lâu nhất | 3 / 13 giây | 2 / 7 giây | 2 / 11 giây | 1 / 3 giây |
| Lambda Errors / DLQ | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |

**Mức chịu tải với 10 Lambda.** Từ phút thứ hai, khi mọi người đã vào hết, 0% request bị từ chối ở 200 người dùng, 0,19% ở 500 (26,7 req/s) và 2,62% ở 1.000 (54,9 req/s). Nếu chấp nhận 1% request phải gửi lại, hệ thống phục vụ được khoảng 800 người dùng làm bài liên tục, tức hơn 40 req/s (cách tính ở `docs/load-test-plan.md`, mục 7). Riêng phút đầu, lúc mọi người cùng vào, tỉ lệ này là 20 đến 42%. Client gửi lại nên không mất bài nào.

Ba lần đo ở mức 1.000 người dùng (hai dòng đầu là số Lambda × bộ nhớ):

| Mức 1.000 user | Lần 1 | Lần 2 | Lần 3 |
|---|---|---|---|
| Hàm submissions | 10 × 256 MB | 5 × 1.024 MB | 5 × 1.024 MB |
| Hàm grading | 5 × 256 MB | 2 × 256 MB | 2 × 1.024 MB |
| Lỗi 500 | 322 | 0 | 0 |
| Số lần nhận 429 | 1.882 | 13.438 | 1.577 |
| Bài nộp | 4.768 | 3.450 | 4.917 |
| Tuổi bài cũ nhất trong hàng đợi | 4 giây | 45 giây | 1 giây |

- **Lần 2 lộ ra điểm nghẽn ở hàm chấm bài.** Em giảm hàm grading từ 5 xuống 2 Lambda để cả hệ thống nằm trong mức 10, nên nó chấm không kịp. Sinh viên phải hỏi kết quả nhiều lần và chạm giới hạn của route `results`. Em tăng bộ nhớ của hàm lên 1.024 MB và cho nhận tới 100 bài mỗi lượt thay vì 10 (`dac74a6`), rồi nâng giới hạn mỗi route từ 20 lên 40 req/s vì một request giờ chỉ mất 24 ms (`d7ffc9c`).
- CloudWatch vẫn đếm mỗi lần Lambda hết chỗ là một lỗi `5XXError` của API Gateway, dù client nhận 429. Vì vậy số `api_5XXError` trong tệp JSON bằng số Throttles, không phải số lỗi 500 mà người dùng thấy. Đoạn 5XX từ 17:40 đến 17:48 trên dashboard (Hình 10) cũng vậy: lúc đó script đang tạo 1.050 tài khoản, hàm auth có 1 Lambda nên từ chối 3.274 lần và script gửi lại (`after/24-5xx-before-the-load-tests.txt`).

### 1.5. Cảnh báo CloudWatch và SNS

- Trong lần 3, alarm `submissions-throttled` chuyển sang ALARM ở cả bốn mức tải (17:50, 17:57, 18:05 và 18:14 UTC), lần nào cũng gửi thông báo tới SNS (Hình 6). Lần thử hàm bị hỏng ngày 24/12, alarm `lambda-errors` cũng đã gửi thông báo.
- Email nhận cảnh báo đã được xác nhận. Em kích thử alarm `submissions-throttled` lúc 14:10:28 UTC (Hình 7) và thư đã tới hộp thư. Hình 8 là thư báo trở về OK lúc 14:11:09 UTC.

### 1.6. Bảo mật

- Các test bảo mật trên API thật đều đạt. Token bị sửa, token rác và request không có token bị từ chối (401), dữ liệu đăng ký sai bị từ chối (400). Sinh viên tạo đề, xem kết quả của người khác hoặc tự gán quyền admin đều nhận 403.
- Em gửi một token thật đã hết hạn (token chỉ có hiệu lực 1 giờ). API trả 401, mã `TOKEN_EXPIRED` (Hình 2, `after/06-expired-token.txt`).
- 10 trên 12 endpoint yêu cầu token, chỉ hai endpoint `/auth` là công khai. Cả 12 endpoint kiểm tra dữ liệu đầu vào trước khi xử lý.

### 1.7. Chi phí

- Lần 3 tốn khoảng **0,25 USD** cho 9.525 bài thi. Ba lần cộng lại là 0,72 USD. Em lấy mức sử dụng CloudWatch đo được nhân với đơn giá AWS (`f2ca87d`).
- Billing từ 17/12 đến 23/12 là **1,31 USD** (Hình 9), trong đó CloudWatch 0,88 USD (cộng từ `12-billing.txt` và `after/19-billing.txt`). Ngày không ai dùng, hệ thống vẫn tốn 0,1355 USD, đúng bằng tiền của 12 alarm và 1 dashboard.
- Ước tính mỗi tháng nếu mỗi sinh viên thi một lần: 1.000 sinh viên tốn 4,30 USD, 10.000 sinh viên 4,71 USD, 1.000.000 sinh viên 49,82 USD. Chi phí cố định chiếm 4,25 USD trong mỗi số này (`762bc90`).

## 2. CÁC LỖI ĐÃ PHÁT HIỆN VÀ SỬA

Mười lỗi đầu nằm trong hệ thống và lộ ra khi chạy trên Learner Lab. Bốn lỗi sau nằm trong bộ công cụ đo, em tìm ra khi soát lại số liệu gốc.

1. **Bài nộp không được chấm.** Kết nối từ SQS sang hàm chấm bài bị tắt sau phiên lab tuần 2, làm 400 bài nằm chờ (`before-trigger-fix/02-verify.txt`). CloudFormation không tự bật lại vì template không đổi. Nay `deploy.sh` luôn bật lại kết nối này (`68072de`).
2. **Script kiểm tra báo đạt dù có lỗi.** `verify.sh` in `[FAIL]` cho lỗi trên nhưng vẫn kết luận `Failed: 0` (`before-trigger-fix/02-verify.txt`). Nay nó đếm đủ mọi mục, lần 3 đạt 41/41 (`68072de`).
3. **Throttle theo route không deploy được** vì đường dẫn thiếu dấu `/` ở đầu (`4088c13`).
4. **Giá trị throttle mới không có tác dụng** vì `aws cloudformation deploy` giữ tham số cũ nếu không truyền rõ (`0eb1482`).
5. **Chọn sai loại phản hồi lỗi của API Gateway** nên client vẫn nhận 500 (`afba5e6`, mục 1.3).
6. **Hàm reports và exams không có alarm lỗi.** Khi em làm hỏng hàm reports, không có cảnh báo nào. Nay alarm `lambda-errors` theo dõi mọi hàm (`afba5e6`).
7. **Alarm bỏ sót một lần hàm bị hỏng**, dù CloudWatch có ghi lỗi đó. Nay cả 7 alarm đếm lỗi và throttle đều xét 5 phút gần nhất (`6b8f403`, mục 1.3).
8. **Mô tả của một alarm gây hiểu nhầm.** Alarm `api-5xx` báo cả khi client chỉ nhận 429. Em ghi rõ điều đó vào nội dung thư cảnh báo (`31d69f6`).
9. **Hàm chấm bài không theo kịp 1.000 người dùng** (`dac74a6`, mục 1.4).
10. **Template vượt 51.200 byte** nên AWS từ chối nhận trực tiếp. Nay `deploy.sh` gửi template qua S3 (`363e852`).
11. **Bộ đo dùng lại lượt thi và lẫn số CloudWatch giữa các lần đo.** Nay mỗi mức dùng đề mới và lấy đúng khung giờ của mức đó (`4088c13`, `9056900`).
12. **Bộ đo tính cả thời gian chờ của chính nó vào thời gian chấm** (`2ae824b`, mục 4).
13. **Mô hình tải thiếu thời gian chờ giữa các bước** (`65ec12f`, mục 4).
14. **Mô hình chi phí thiếu dashboard**, 3 USD mỗi tháng (`bf99a11`).

## 3. NHỮNG VIỆC CHƯA LÀM ĐƯỢC TRONG TUẦN 3

### 3.1. Chưa xong

1. Billing của ngày 23/12 mới ghi 0,37 USD vì AWS cập nhật chậm khoảng 24 giờ. Các lần đo tải chưa nằm hết trong số này.
2. Chưa có ảnh thư báo ALARM, mới có ảnh thư báo OK.

### 3.2. Không làm được trong phạm vi đề tài

1. **Phục vụ 1.000 người vào thi cùng một lúc bằng 10 Lambda.** Khi số request tới cùng một thời điểm nhiều hơn số Lambda, phần dư phải bị từ chối. Em chỉ làm cho hệ thống từ chối rõ ràng bằng 429 để client gửi lại. Đăng nhập cũng vậy: hàm auth chỉ còn 1 Lambda, nên nếu 200 sinh viên đăng nhập trong cùng một phút thì khoảng 45% số lượt phải gửi lại.
2. **Bỏ hết lỗi 500 chỉ bằng throttle của route.** AWS áp dụng giới hạn này theo kiểu best-effort. Ở mức 200 người dùng, mỗi giây có 20 request tới cùng lúc mà giới hạn burst 5 không chặn request nào: cả 142 request thừa lọt tới Lambda rồi mới bị từ chối. Vì vậy em phải sửa thêm phản hồi lỗi của API Gateway.
3. **Phân biệt hàm bị hỏng với hàm hết chỗ ngay tại API Gateway.** Mỗi loại lỗi chỉ đặt được một mã trả về, và hai trường hợp này cùng một loại. Em phân biệt bằng alarm `lambda-errors`.
4. **Dùng provisioned concurrency.** Lambda giữ sẵn vẫn tính vào 10 Lambda của Learner Lab và tốn khoảng 54 USD mỗi tháng (5 Lambda 1.024 MB). Em thay bằng cách gửi request làm ấm trước. Cách này có ích khi 40 request được gửi song song liên tục: Lambda từ chối 78 request khi nguội, còn 20 và 12 khi ấm (bảng ở mục 1.2).
5. **Để thầy chạy lại đúng lần đo của em.** Learner Lab gắn với tài khoản của em. Em thay bằng số liệu gốc và các lệnh ở mục 8, không cần tài khoản AWS. Em đã chạy thử cả bảy lệnh trên terminal Learner Lab, từ một bản clone mới (`after/23-recheck-on-lab.txt`).

## 4. KẾT QUẢ PHÂN TÍCH

1. **Mọi lỗi 500 ở lần 1 đều là request bị Lambda từ chối.** Ở cả ba mức, số lỗi 500 bằng đúng số Lambda Throttles (Hình 3), còn Lambda Errors bằng 0. Ở lần 3, số request nhận 429 `SERVER_BUSY` cũng khớp số Throttles ở hai mức 200 và 500 người dùng. Ở mức 1.000 là 521 so với 534, vì locust không đếm các request còn dở lúc nó dừng.
2. **Lambda từ chối request vì nhiều người vào cùng lúc, không phải vì cold start** như em viết ở tuần 2. Ở mức 200 người dùng, bộ đo thả 20 người mỗi giây trong 10 giây đầu, nhiều hơn số Lambda. Vì vậy làm ấm trước gần như không giúp được gì: Lambda từ chối 142 request khi nguội và 135 khi ấm.
3. **Độ trễ p95 khoảng 200 ms là do mở kết nối mới.** Lambda chỉ cần 24 ms cho mỗi request. Request đầu tiên của mỗi người dùng phải mở kết nối HTTPS, mất thêm 127 ms (`after/20-new-connection.txt`). Ở mức 200 người dùng các request này chiếm 6%, nên p95 rơi đúng vào nhóm đó.
4. **Đính chính số request của tuần 2.** Em từng giải thích số request thấp hơn mô hình (5.249 so với 13.224) là do đề chỉ cho thi 1 lần. Giải thích đó sai: ngày 23/12 em cho thi 10 lần mà số request còn giảm xuống 3.330. Mô hình tuần 1 bỏ sót thời gian chờ giữa các bước, tính một lượt thi mất 22 giây trong khi thực tế là 56 giây. Em đã sửa mô hình và so với cả 8 lần đo của ngày 17/12, lần 1 và lần 3: số request lệch nhiều nhất 4,5% (`65ec12f`). Lần 2 không so được vì mô hình không có hàng đợi chấm bài. Dự đoán em ghi lại trước lần 3 lệch nhiều nhất 2,7% về số request, nhưng sai về nơi từ chối: em nghĩ giới hạn route sẽ chặn phần dư ở mức 200 người dùng, thực tế là Lambda từ chối.
5. **Đính chính thời gian chấm của tuần 2.** Con số p95 17,7 giây gồm cả 5 đến 15 giây bộ đo tự chờ trước khi hỏi kết quả. Nay bộ đo dùng giờ nộp và giờ chấm do server ghi: p95 là 1 đến 3 giây ở lần 3 (`2ae824b`). Bài lâu nhất mất 13 giây vì Lambda nhận bài từ hàng đợi chậm. Riêng hàm chấm chạy lâu nhất chỉ 0,6 giây (`after/22-slow-grading.txt`).
6. **Đính chính lý do chọn REST API.** Báo cáo tuần 1 ghi chỉ REST API mới có throttling. Thật ra HTTP API cũng đặt được throttle theo route. Em vẫn giữ REST API vì HTTP API không cho sửa phản hồi lỗi của API Gateway, mà bản sửa ở mục 1.3 cần tính năng này.

## 5. SỐ GIỜ LÀM VIỆC TUẦN 3

Tổng cộng **[ĐIỀN] giờ**, phân bổ như sau:

1. Đặt throttle theo route, viết lại test 429: **[ĐIỀN] giờ**
2. Triển khai lên Learner Lab, kiểm thử và sửa lỗi: **[ĐIỀN] giờ**
3. Đo tải ba lần, lấy số CloudWatch và chi phí: **[ĐIỀN] giờ**
4. Đăng ký email SNS, kiểm tra cảnh báo: **[ĐIỀN] giờ**
5. Soát lại số liệu, sửa lỗi 500, hàm chấm bài và mô hình tải: **[ĐIỀN] giờ**
6. Chụp minh chứng và viết báo cáo: **[ĐIỀN] giờ**

## 6. KHAI BÁO SỬ DỤNG AI

**Có sử dụng AI.** Công cụ: Claude (Anthropic), qua Claude Code.

- **AI viết, sửa và tự rà soát mã nguồn:** throttle và phản hồi 429, giới hạn Lambda, hàm chấm bài, test, bộ đo tải, mô hình tải, mô hình chi phí và các script.
- **AI thao tác trên AWS khi em cho phép:** gõ lệnh vào terminal Learner Lab và AWS CloudShell qua trình duyệt của em để triển khai, chạy test, đo tải, lấy số liệu và chụp ảnh màn hình. AI cũng bật lại lab một lần khi phiên hết hạn (24/12) và tắt lab sau khi đo xong. AI không gõ và không lưu credential.
- **AI phân tích số liệu, chọn cấu hình theo số đo** (bộ nhớ, số Lambda mỗi hàm, giới hạn route, số bài mỗi lượt chấm) **và soạn báo cáo này.**
- **Em tự làm:** đăng nhập AWS Academy, bật lab các lần còn lại, dán credential, xác nhận email SNS và chụp thư cảnh báo, chọn hướng sửa lỗi 500, khai báo số giờ làm việc.

Khai báo chi tiết: `docs/ai-assistance.md`.

## 7. KẾ HOẠCH TUẦN 4

1. Ghi chi phí Billing của ngày 23/12 khi AWS cập nhật đủ, rồi so với 0,72 USD tính được cho ba lần đo.
2. Kiểm thử tổng thể và dọn tài nguyên trên AWS.
3. Viết báo cáo cuối và quay video demo.

## 8. CÁCH KIỂM CHỨNG LẠI (không cần tài khoản AWS)

```
git clone https://github.com/sunnycaption/serverless-online-exam
cd serverless-online-exam
# Bốn lệnh sau chỉ cần Python 3
python load-tests/analyze_results.py evidence/week3/after   # lần 3, bảng ở mục 1.4
python load-tests/analyze_results.py evidence/week3/load    # lần 1
python load-tests/concurrency_model.py --compare            # mô hình và 8 lần đo
python scripts/measured_cost.py evidence/week3/after        # total $0.2456
# Ba lệnh sau cần Python 3.10 trở lên (trên Learner Lab là python3.11) và:
#   pip install -r requirements-dev.txt
python infra/validate_template.py                           # All checks passed
python infra/mutation_test.py                               # 8/8 caught
python -m pytest tests/unit -q                              # không có test fail
```

## PHỤ LỤC — ẢNH MINH CHỨNG

![Hình 1. Ba đợt burst ở lần 1 (có lỗi 500) và lần 3 (chỉ còn 401 và 429)](../evidence/week3/after/screenshots/01-burst-run1-run3.png)

![Hình 2. Test tích hợp 14/14 và token hết hạn bị từ chối, lần 3](../evidence/week3/after/screenshots/02-tests-expired-token.png)

![Hình 3. CloudWatch theo từng phút ở lần 1: tổng 5XXError bằng tổng Lambda Throttles ở cả ba mức (138, 146 và 322)](../evidence/week3/screenshots/04-per-minute-crop.png)

![Hình 4. Kết quả đo tải lần 3: không còn lỗi 500](../evidence/week3/after/screenshots/03-load-analysis.png)

![Hình 5. Số Lambda cao nhất của cả tài khoản và thời gian khởi động Lambda](../evidence/week3/after/screenshots/04-lambda-peak-start-up.png)

![Hình 6. Alarm chuyển trạng thái và gửi thông báo tới SNS ở lần 3, và lần thử lại hàm bị hỏng ngày 24/12](../evidence/week3/after/screenshots/05-alarms.png)

![Hình 7. Email SNS đã được xác nhận và cảnh báo thử gửi thành công](../evidence/week3/screenshots/08-sns-confirmed-crop.png)

![Hình 8. Email SNS nhận được trên điện thoại: alarm submissions-throttled trở lại trạng thái OK](../evidence/week3/screenshots/09-email-alarm-ok.png)

![Hình 9. Chi phí từ Cost Explorer và chi phí tính từ số đo của lần 3](../evidence/week3/after/screenshots/06-billing-measured-cost.png)

![Hình 10. Dashboard CloudWatch của lần 3, từ 17:30 đến 18:25 UTC ngày 23/12 (địa chỉ email trên thanh tiêu đề đã được che)](../evidence/week3/after/screenshots/07-dashboard.png)
