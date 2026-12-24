# Thiết kế: sửa tận gốc lỗi 500 và đo lại tuần 3

Trạng thái: đã duyệt trong chat ngày 23/12/2026 (hướng B).

## Mục đích

Thầy yêu cầu API trả 429 thay vì 500 khi quá tải, đo 500/1.000 user có dữ liệu để đối chiếu, có
email SNS và chi phí Billing. Lần đo ngày 23/12 mới đạt một phần, và khi soát lại số liệu gốc thì
thấy bản báo cáo nháp có ba nhận định sai. Mục tiêu là sửa nguyên nhân thật rồi đo lại một lần.

## Căn cứ (đều lấy từ `evidence/week3/load/`)

- Mức 200 user: locust thả 20 người cùng lúc mỗi giây. Số lỗi 500 từng giây là
  10, 20, 20, 20, 11, 10, 12, 12, 11, 12. Có 10 slot nên mỗi giây luôn thừa 10 người, kể cả khi
  Lambda đã ấm. Khởi động nguội chỉ góp khoảng 38 trong 138 lỗi.
- Request đầu tiên của mỗi Lambda mất khoảng 4,2 giây vì `boto3` được nạp trong request
  (`src/common/aws.py`) với 256 MB, tức 1/7 vCPU.
- API Gateway không giữ đúng burst: đặt burst 3, 20 request cùng lúc vẫn lọt hết. AWS ghi giới hạn
  này là best-effort.
- "Thời gian chấm p95 14,7 giây" là thời gian locust chờ 5–15 giây giữa hai bước, không phải thời
  gian chấm.
- Mô hình tuần 1 bỏ sót thời gian chờ giữa các bước. Đây mới là lý do chính khiến số request thấp
  hơn mô hình, không phải `maxAttempts`.
- README của Learner Lab chỉ cho 10 Lambda chạy cùng lúc. Stack đang cho phép tổng 27.

## Mục tiêu

1. Khi Lambda hết chỗ, client nhận 429 kèm `Retry-After`, không nhận 500.
2. Tổng số Lambda chạy cùng lúc không bao giờ vượt 10, có kiểm tra tự động.
3. Lambda mới sẵn sàng nhanh hơn, và đo được khác biệt giữa có và không làm ấm trước.
4. Bộ đo báo đúng thời gian chấm thật và tách được hai loại 429.
5. Mô hình tải khớp số request của cả 4 lần đo trong phạm vi 5%, rồi dự đoán trước lần đo mới.
6. Tài liệu trong repo nói đúng thực tế, nhất là phần khai báo AI và nhật ký tuần.

## Không làm

- Không hứa phục vụ hết 1.000 user cùng lúc với 10 Lambda; chỉ từ chối rõ ràng.
- Không dùng provisioned concurrency: chiếm luôn suất trong 10 và tốn khoảng 27 USD/tháng.
- Không đưa bài nộp thẳng vào SQS (hướng C): phải viết lại luồng nộp bài.
- Không đổi cách locust thả người, để so sánh trước và sau được công bằng.
- Không nới test 429. Không điền số phỏng đoán vào chỗ của số đo.

## Các hướng đã cân nhắc

- A. Chỉ sửa chữ trong báo cáo: nhanh, nhưng yêu cầu 429 vẫn dở dang.
- **B. Sửa nguyên nhân rồi đo lại một lần (đã chọn).**
- C. API Gateway ghi thẳng vào SQS: chịu tải tốt nhất, quá lớn cho thời gian còn lại.

## Thiết kế

1. **429 thay cho 500.** Đổi gateway response `API_CONFIGURATION_ERROR` thành 429, mã
   `SERVER_BUSY`, `Retry-After: 2`. Lý do chọn loại này: lỗi đo được là 500, mà `INTEGRATION_FAILURE`
   mặc định là 504. Tài liệu AWS không nói rõ loại nào, nên việc đầu tiên trên lab là kiểm chứng.
   Đánh đổi: lỗi cấu hình integration cũng sẽ hiện thành 429. Hai chỗ vẫn bắt được: quy tắc 12 của
   validator và `verify.sh` (đòi đúng mã 401).
   **Kiểm chứng trên lab, 23/12, 16:21 UTC:** loại đúng là `INTEGRATION_FAILURE`. Hàm bị crash cũng
   thuộc loại này (trước là 502, nay là 429), nên alarm lỗi được mở rộng cho mọi hàm (`afba5e6`).
2. **Chia 10 Lambda:** submissions 5, grading 2, auth 1, exams 1, reports 1. Validator báo lỗi nếu
   tổng vượt 10. SQS chỉ được gọi tối đa 2 Lambda chấm bài cùng lúc để không đẩy bài vào DLQ.
3. **Rút ngắn thời gian giữ slot:** submissions 1.024 MB, auth 1.769 MB (1 vCPU); nạp `boto3` và
   khoá JWT lúc khởi động thay vì trong request đầu.
4. **Throttle route:** 20 req/s, burst 5 cho mỗi route start, submit, results. Tổng 60 req/s thấp
   hơn trần của 5 Lambda (ít nhất 64 req/s, với 78 ms mỗi request ở 256 MB). Ban đầu định đặt 12
   req/s và burst 2; mô hình cho thấy mức đó từ chối 25% request ở 200 user dù Lambda còn rảnh, và
   làm 1.000 user nộp được ít hơn 40% số bài.
5. **Bộ đo:** thời gian chấm lấy từ `submittedAt` và `gradedAt` của server; client nộp bài gặp 429
   thì chờ rồi thử lại; có tuỳ chọn làm ấm trước.
6. **`deploy.sh`** truyền các giá trị mặc định của template (CloudFormation giữ giá trị cũ nếu không
   truyền) và không xoá email SNS khi quên đặt `ALERT_EMAIL`.

## Ràng buộc

- Learner Lab: us-east-1, LabRole, tối đa 10 Lambda chạy cùng lúc, phiên 4 giờ.
- `python3` trên lab là 3.7; script chạy bằng `python3` phải tương thích.
- Sinh viên tự bật lab và dán credential. Không đưa email hay credential vào repo.
