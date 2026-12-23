# BÁO CÁO TIẾN ĐỘ — TUẦN 3

**Sinh viên:** Lê Thị Thanh Thúy — **MSSV:** 24110059
**Nhóm:** Capstone (1 thành viên) — **Vai trò:** Team Leader
**Đề tài:** Serverless Online Multiple-Choice Exam Platform
**Tuần:** 3/4 — *Integration, security, monitoring (CloudWatch), automation/IaC.*
**Kho mã nguồn:** https://github.com/sunnycaption/serverless-online-exam (nhánh `week3-root-fix`)

## 1. ĐÃ LÀM ĐƯỢC NHỮNG GÌ TRONG TUẦN 3

Tuần 3 em làm các việc thầy giao trong nhận xét tuần 2. Em triển khai và đo trên Learner Lab ngày 23/12/2026 (tài khoản `471211072836`, region `us-east-1`, stack `serverless-online-exam-dev`), sau đó soát lại số liệu gốc để tìm nguyên nhân của các lỗi 500 còn lại và sửa tiếp. Phần sửa tiếp ở mục 1.3 mới kiểm thử trên máy, **chưa chạy trên AWS**.

### 1.1. Kết quả theo từng yêu cầu của thầy

| Yêu cầu | Kết quả | Minh chứng | Commit |
|---|---|---|---|
| Thêm mục khai báo sử dụng AI vào báo cáo | Đạt | Mục 6 | `4d2f3d2` |
| Đo 500 và 1.000 user, nộp `stats.csv` và số CloudWatch | Đạt | `load/` | `4d2f3d2` |
| Throttle của route thấp hơn trần Lambda, API trả 429 thay vì 500 | Đạt một phần, vẫn còn lỗi 500 | Mục 1.2 và 1.3 | `4088c13`, `b52f6b7` |
| Viết lại test 429 gửi song song | Đã viết, test đang fail | `03-integration-tests.txt` | `566e0d3`, `4088c13` |
| Đăng ký email SNS | Đạt | Hình 8 và 9 | `c61b632`, `643c064` |
| Ghi nhận chi phí Billing | Đạt một phần, ngày 23/12 chưa đủ số | `12-billing.txt` | `4d2f3d2` |

Các tệp minh chứng nằm trong `evidence/week3/`, đầu mỗi log có Account ID, Region, giờ UTC và commit.

### 1.2. Throttle theo route và test 429

- Ba route dùng chung hàm submissions (`start`, `submit`, `results`) có giới hạn riêng 25 req/s, burst 3 mỗi route. Tổng burst là 9, nhỏ hơn 10 Lambda của hàm này (Hình 1, `4088c13`).
- Em gửi 3 đợt, mỗi đợt 120 request, mỗi lúc 40 request song song. Khi Lambda đã ấm, cả hai đợt đều có 51 request nhận 429 và không có lỗi 500. Khi Lambda còn nguội, 55 request nhận 429 nhưng vẫn lọt 30 lỗi 500.
- Test tích hợp đạt 13, fail 1. Test fail là test 429 mới: nó đòi không được có lỗi 500, nhưng kết quả là 67 lần 429 và 6 lần 500. Em giữ nguyên điều kiện của test.

### 1.3. Bản sửa lỗi 500 (chưa chạy trên AWS)

- Khi Lambda hết chỗ, API Gateway trả 500. Em đổi phản hồi này thành 429, mã `SERVER_BUSY`, kèm `Retry-After: 2` để client biết chờ rồi thử lại (`b52f6b7`). Tài liệu AWS không ghi lỗi này thuộc loại phản hồi nào của API Gateway, nên đây là việc đầu tiên em phải kiểm chứng khi bật lab.
- Learner Lab chỉ cho chạy 10 Lambda cùng lúc, trong khi cấu hình cũ cho phép 5 hàm chạy tổng cộng 27. Em chia lại: submissions 5, grading 2, auth 1, exams 1, reports 1. Validator nay báo lỗi nếu tổng vượt 10 (`71250d9`).
- Giới hạn của ba route đổi thành 20 req/s, burst 5 mỗi route. Tổng 60 req/s thấp hơn mức 5 Lambda xử lý được, khoảng 64 req/s (`65ec12f`).
- Request đầu tiên tới một Lambda mới mất tới 4,3 giây, vì `boto3` được nạp trong lúc xử lý request. Nay `boto3` và khoá JWT được nạp khi Lambda khởi động (`29e6658`).

### 1.4. Đo tải 200, 500 và 1.000 người dùng

Mỗi mức chạy 5 phút. Thư mục `evidence/week3/load/` có đủ `stats.csv` của locust và số liệu CloudWatch (JSON) đúng khung giờ của từng mức.

| Chỉ số | 200 user | 500 user | 1.000 user |
|---|---|---|---|
| Tổng request | 3.330 | 8.383 | 17.183 |
| Bài nộp (locust / SQS) | 1.013 / 1.013 | 2.557 / 2.560 | 4.768 / 4.770 |
| Độ trễ p50 / p95 / p99 (ms) | 160 / 210 / 300 | 160 / 210 / 290 | 160 / 230 / 310 |
| Số lần nhận 429 | 0 | 367 | 1.882 |
| Lỗi 500 (locust) | 138 | 146 | 322 |
| Throttles (CloudWatch) | 138 | 146 | 322 |
| Lỗi 500 sau phút đầu | 0 | 0 | 1,18% |
| Lambda Errors / DLQ | 0 / 0 | 0 / 0 | 0 / 0 |
| Bài chờ chấm lâu nhất | 10 giây | 6 giây | 4 giây |

- Với cấu hình này, **mức chịu tải bền vững là 500 người dùng đồng thời**, khoảng 27 req/s. Sau phút đầu không còn lỗi nào (Hình 4).
- Ở 1.000 người dùng, khoảng 54 req/s, hàm submissions luôn dùng hết 10 Lambda và 1,18% request sau phút đầu bị lỗi 500.
- Trong lần đo này hàm submissions dùng tới 10 Lambda và hàm grading tới 5, cộng lại có thể vượt mức 10 của Learner Lab. Cấu hình mới ở mục 1.3 chỉ dành 5 Lambda cho submissions, nên em phải đo lại mức chịu tải.
- Để thầy tiện đối chiếu: ở mức 1.000 user, `stats.csv` ghi 5.017 request nộp bài nhưng locust chỉ đếm 4.768 bài. Phần còn lại là 65 lần nhận 500, 9 lần nhận 429 và 175 lần nhận 409, vì bộ đo chỉ tạo 1.050 tài khoản nên đôi lúc hai người dùng ảo dùng chung một tài khoản. Hàng đợi nhiều hơn locust vài bài vì locust dừng khi vài request còn đang chạy.

### 1.5. Cảnh báo CloudWatch và SNS

- Trong lúc đo tải, ba alarm `submissions-throttled`, `api-5xx` và `api-4xx` chuyển sang ALARM rồi trở về OK. CloudWatch ghi nhận đã gửi thông báo tới SNS (Hình 5).
- Email nhận cảnh báo được xác nhận sau lần đo. Em kích thử alarm `submissions-throttled` bằng lệnh `set-alarm-state` lúc 14:10:28 UTC (Hình 8) và thư đã tới hộp thư. Hình 9 là thư báo trở về OK lúc 14:11:09 UTC.

### 1.6. Bảo mật

- Các test bảo mật trên API thật đều đạt. Token bị sửa, token rác và request không có token bị từ chối (401), dữ liệu đăng ký sai bị từ chối (400). Sinh viên tạo đề, xem kết quả của người khác hoặc tự gán quyền admin đều nhận 403.
- 10 trên 12 endpoint yêu cầu token, chỉ hai endpoint `/auth` là công khai. Cả 12 endpoint kiểm tra dữ liệu đầu vào trước khi xử lý.
- Token hết hạn mới được kiểm thử trên máy. Bước kiểm tra trên API thật nằm trong lần chạy lab sau.

### 1.7. Chi phí

- Ba lần đo tải tốn khoảng **0,22 USD** cho 8.343 bài thi, tức 0,000026 USD mỗi bài. Em lấy mức sử dụng CloudWatch đo được nhân với đơn giá AWS (`f2ca87d`).
- Billing từ 17/12 đến 23/12 là **0,98 USD**, trong đó CloudWatch 0,83 USD (Hình 6). Ngày không ai dùng, hệ thống vẫn tốn 0,1355 USD, đúng bằng tiền của 12 alarm và 1 dashboard.
- Ước tính mỗi tháng nếu mỗi sinh viên thi một lần: 1.000 sinh viên tốn 4,30 USD, 10.000 sinh viên 4,70 USD, 1.000.000 sinh viên 48,82 USD. Chi phí cố định chiếm 4,25 USD trong mỗi số này (`bf99a11`).

## 2. CÁC LỖI ĐÃ PHÁT HIỆN VÀ SỬA

Năm lỗi đầu lộ ra khi chạy trên Learner Lab. Ba lỗi sau nằm trong bộ công cụ đo, em tìm ra khi soát lại số liệu gốc.

1. **Bài nộp không được chấm.** Kết nối từ SQS sang hàm chấm bài bị tắt sau phiên lab tuần 2, làm 402 bài nằm chờ. CloudFormation không tự bật lại vì template không đổi. Nay `deploy.sh` luôn bật lại kết nối này (`68072de`).
2. **Script kiểm tra báo đạt dù có lỗi.** `verify.sh` in `[FAIL]` cho lỗi trên nhưng vẫn kết luận `Failed: 0` (`before-trigger-fix/02-verify.txt`). Nay nó đếm đủ 39 mục thay vì 14, kết quả 39/39 (`68072de`).
3. **Throttle theo route không deploy được** vì đường dẫn thiếu dấu `/` ở đầu (`4088c13`).
4. **Giá trị throttle mới không có tác dụng** vì `aws cloudformation deploy` giữ tham số cũ nếu không truyền rõ (`0eb1482`).
5. **Bộ đo dùng lại lượt thi và lẫn số CloudWatch giữa các lần đo.** Nay mỗi mức dùng đề mới và lấy đúng khung giờ của mức đó (`4088c13`, `9056900`).
6. **Bộ đo tính cả thời gian chờ của chính nó vào thời gian chấm** (`2ae824b`, mục 4).
7. **Mô hình tải thiếu thời gian chờ giữa các bước** (`65ec12f`, mục 4).
8. **Mô hình chi phí thiếu dashboard**, 3 USD mỗi tháng (`bf99a11`).

## 3. NHỮNG VIỆC CHƯA LÀM ĐƯỢC TRONG TUẦN 3

### 3.1. Chưa xong

1. Bản sửa ở mục 1.3 chưa chạy trên AWS, nên em chưa khẳng định được lỗi 500 đã hết.
2. Billing của ngày 23/12 mới ghi 0,04 USD vì AWS cập nhật chậm khoảng 24 giờ. Ba lần đo tải chưa nằm trong số này.
3. Chưa có ảnh thư báo ALARM, mới có ảnh thư báo OK.

### 3.2. Không làm được trong phạm vi đề tài

1. **Phục vụ 1.000 người cùng lúc bằng 10 Lambda.** Khi số request tới cùng một thời điểm nhiều hơn số Lambda, phần dư phải bị từ chối. Em chỉ làm cho hệ thống từ chối rõ ràng bằng 429 để client thử lại.
2. **Bỏ hết lỗi 500 chỉ bằng throttle của route.** AWS áp dụng giới hạn này theo kiểu best-effort. Ngày 23/12 em đặt burst 3 mà 20 request tới cùng lúc vẫn lọt hết tới Lambda. Vì vậy em phải sửa thêm phản hồi lỗi của API Gateway.
3. **Dùng provisioned concurrency.** Lambda giữ sẵn vẫn tính vào 10 Lambda của Learner Lab và tốn khoảng 27 USD mỗi tháng (10 Lambda 256 MB). Em thay bằng cách gửi request làm ấm trước khi đo. Khác biệt đã thấy ở mục 1.2: 30 lỗi 500 khi còn nguội, không có lỗi nào khi đã ấm.
4. **Để thầy chạy lại đúng lần đo của em.** Learner Lab gắn với tài khoản của em. Em thay bằng số liệu gốc và các lệnh ở mục 8, chạy được trên máy không có tài khoản AWS.

## 4. KẾT QUẢ PHÂN TÍCH

1. **Mọi lỗi 500 đều là request bị Lambda từ chối.** Ở cả ba mức, số lỗi 500 bằng đúng số Lambda Throttles, còn Lambda Errors bằng 0.
2. **Phần lớn lỗi 500 do nhiều người vào cùng lúc.** Tuần 2 em cho là do cold start. Ở mức 200 người dùng, bộ đo thả 20 người mỗi giây trong khi Lambda chỉ nhận 10. Số lỗi 500 trong 10 giây đầu lần lượt là 10, 20, 20, 20, 11, 10, 12, 12, 11, 12. Cold start chỉ góp khoảng 38 trong 138 lỗi. Theo mô hình, dù Lambda đã ấm sẵn thì vẫn có khoảng 100 request bị từ chối.
3. **Đính chính số request của tuần 2.** Em từng giải thích số request thấp hơn mô hình (5.249 so với 13.224) là do đề chỉ cho thi 1 lần. Giải thích đó sai: ngày 23/12 em cho thi 10 lần mà số request còn giảm xuống 3.330. Mô hình tuần 1 bỏ sót thời gian chờ giữa các bước, tính một lượt thi mất 22 giây trong khi thực tế là 56 giây. Mô hình mới có tính thời gian chờ, số lượt thi tối đa và độ trễ mạng. Nó khớp số request của cả 4 lần đo, lệch nhiều nhất 4,6%. Ở mức 200 người dùng, p95 của mô hình là 227 ms, đo được 210 ms (`65ec12f`).
4. **Đính chính thời gian chấm của tuần 2.** Con số p95 17,7 giây gồm cả 5 đến 15 giây bộ đo tự chờ trước khi hỏi kết quả, nên không phải thời gian chấm thật. Từ lần đo sau, bộ đo dùng giờ nộp và giờ chấm do server ghi (`2ae824b`).
5. **Đính chính lý do chọn REST API.** Báo cáo tuần 1 ghi chỉ REST API mới có throttling. Thật ra HTTP API cũng đặt được throttle theo route. Em vẫn giữ REST API vì HTTP API không cho sửa phản hồi lỗi của API Gateway, mà bản sửa ở mục 1.3 cần tính năng này.

## 5. SỐ GIỜ LÀM VIỆC TUẦN 3

Tổng cộng **[ĐIỀN] giờ**, phân bổ như sau:

1. Đặt throttle theo route, viết lại test 429: **[ĐIỀN] giờ**
2. Triển khai lên Learner Lab, kiểm thử và sửa lỗi: **[ĐIỀN] giờ**
3. Đo tải 200, 500, 1.000 người dùng, lấy số CloudWatch và chi phí: **[ĐIỀN] giờ**
4. Đăng ký email SNS, kiểm tra cảnh báo: **[ĐIỀN] giờ**
5. Soát lại số liệu, sửa lỗi 500 và mô hình tải: **[ĐIỀN] giờ**
6. Chụp minh chứng và viết báo cáo: **[ĐIỀN] giờ**

## 6. KHAI BÁO SỬ DỤNG AI

**Có sử dụng AI.** Công cụ: Claude (Anthropic), qua Claude Code.

- **AI viết, sửa và tự rà soát mã nguồn:** throttle và phản hồi 429, giới hạn Lambda, test, bộ đo tải, mô hình tải, mô hình chi phí và các script.
- **AI thao tác trên AWS khi em cho phép:** gõ lệnh vào terminal Learner Lab qua trình duyệt của em để triển khai, chạy test, đo tải, lấy số liệu và chụp ảnh màn hình. AI không gõ và không lưu credential.
- **AI phân tích số liệu và soạn báo cáo này.**
- **Em tự làm:** đăng nhập AWS Academy, bật lab, dán credential, xác nhận email SNS và chụp thư cảnh báo, chọn hướng sửa lỗi 500, khai báo số giờ làm việc.

Khai báo chi tiết: `docs/ai-assistance.md`.

## 7. KẾ HOẠCH TUẦN 4

1. Chạy bản sửa ở mục 1.3 trên Learner Lab, đo lại mức 200 (nguội và ấm), 500 và 1.000 người dùng, rồi so với dự đoán đã ghi trước khi đo (`evidence/week3/after/model-prediction.json`).
2. Ghi chi phí Billing của ngày 23/12 và so với 0,22 USD tính được.
3. Kiểm thử tổng thể và dọn tài nguyên trên AWS.
4. Viết báo cáo cuối và quay video demo.

## 8. CÁCH KIỂM CHỨNG LẠI (không cần tài khoản AWS)

```
git clone -b week3-root-fix https://github.com/sunnycaption/serverless-online-exam
cd serverless-online-exam
# Ba lệnh sau chỉ cần Python 3
python load-tests/analyze_results.py evidence/week3/load   # bảng ở mục 1.4
python load-tests/concurrency_model.py --compare           # mô hình và 4 lần đo
python scripts/measured_cost.py evidence/week3/load        # 0,2198 USD
# Ba lệnh sau cần: pip install -r requirements-dev.txt
python infra/validate_template.py                          # All checks passed
python infra/mutation_test.py                              # 8/8 caught
python -m pytest tests/unit -q                             # không có test fail
```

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
