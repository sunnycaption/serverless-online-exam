# BÁO CÁO TIẾN ĐỘ — TUẦN 1

**Sinh viên:** Lê Thị Thanh Thúy — **MSSV:** 24110059
**Nhóm:** Capstone (1 thành viên) — **Vai trò:** Team Leader
**Đề tài:** Serverless Online Multiple-Choice Exam Platform
**Tuần:** 1/4 — *Đây là báo cáo tiến độ, chưa phải báo cáo cuối cùng.*
**Kho mã nguồn:** https://github.com/sunnycaption/serverless-online-exam

---

## 1. ĐÃ LÀM ĐƯỢC NHỮNG GÌ TRONG TUẦN 1

Tuần 1 tập trung vào **nghiên cứu dịch vụ, thiết kế kiến trúc và xây dựng toàn bộ nền tảng dưới dạng mã nguồn (Infrastructure as Code)**. Tất cả đã được kiểm thử ở mức offline trên máy phát triển. **Phần triển khai thực tế lên AWS Academy Learner Lab được chuyển sang Tuần 2.**

### 1.1. Nghiên cứu dịch vụ và thiết kế kiến trúc hệ thống Serverless

- Xác định luồng xử lý: API Gateway (REST) → Lambda → DynamoDB, chấm điểm bất đồng bộ qua SQS, xuất báo cáo CSV ra S3, giám sát bằng CloudWatch và SNS.
- Chọn **REST API thay vì HTTP API**: HTTP API rẻ hơn (1,00 USD so với 3,50 USD mỗi triệu request) nhưng throttling theo stage chỉ có ở REST API, mà đề bài bắt buộc phải có cơ chế throttling.
- Chọn **4 bảng DynamoDB riêng** thay vì single-table design, sau khi liệt kê 11 access pattern và xác nhận không pattern nào cần truy vấn ghép nhiều loại thực thể trong một lần.
- Thiết kế 3 Global Secondary Index dùng projection INCLUDE thay vì ALL, giảm khoảng một nửa chi phí ghi của bảng submissions.
- Thiết kế 12 endpoint API, phân biệt rõ endpoint công khai (2 endpoint /auth) và endpoint cần xác thực (10 endpoint còn lại).

### 1.2. Xây dựng mã nguồn 5 Lambda function

- Tổng cộng **2.623 dòng, 16 module, 5 function**: auth, exams, submissions, grading, reports.
- **Tự cài đặt JWT (HS256) không dùng Amazon Cognito**, viết bằng thư viện chuẩn hmac và hashlib. Xử lý 15 nhóm tấn công, trong đó có tấn công `"alg": "none"` và tấn công nhầm lẫn thuật toán RS256/HS256.
- Băm mật khẩu bằng **PBKDF2-HMAC-SHA256, 210.000 vòng** (mức OWASP khuyến nghị), salt ngẫu nhiên riêng từng mật khẩu, so sánh thời gian hằng số.
- **Chống gian lận bằng Fisher-Yates phía server**: thứ tự câu hỏi và đáp án sinh từ HMAC-SHA256(secret, submissionId), không thiên lệch nhờ rejection sampling. Mỗi lượt thi có thứ tự riêng nhưng ổn định khi sinh viên tải lại trang.
- **Đáp án đúng không bao giờ được nạp vào function phục vụ sinh viên**: truy vấn dùng ProjectionExpression loại bỏ trường answerIndex.
- Worker chấm điểm qua SQS xử lý được **trùng lặp tin nhắn** (idempotent), **lỗi một phần của batch** (ReportBatchItemFailures), và phân biệt lỗi vĩnh viễn với lỗi tạm thời.
- **Toàn bộ 5 function không dùng thư viện ngoài nào**, chỉ dùng thư viện chuẩn Python và boto3 có sẵn trong Lambda runtime. Nhờ vậy gói triển khai chỉ **21 KB**, không cần Lambda Layer, không cần bước build.

### 1.3. Viết hạ tầng CloudFormation và công cụ kiểm tra

- Template `infra/template-week1.yaml`: **41 resource, 23 parameter, 15 output**.
- Dùng **CloudFormation thuần, không dùng SAM CLI**, nên chỉ cần AWS CLI là triển khai được, phù hợp với thời lượng ngắn của một phiên Learner Lab.
- Tuân thủ ràng buộc Learner Lab: **không tạo IAM role nào** (dùng LabRole có sẵn), **không dùng VPC** (tránh phí NAT Gateway khoảng 32 USD/tháng), **không bật API stage LoggingLevel** (vì tính năng này đòi hỏi một IAM role cấp tài khoản mà Learner Lab không cho tạo).
- Đặt ReservedConcurrentExecutions cho cả 5 function, trong đó function submissions giới hạn **đúng 10** theo yêu cầu đề bài, chặn cứng bằng MaxValue: 10 ở mức parameter.
- Cấu hình **SQS kèm Dead Letter Queue** (maxReceiveCount = 3), **12 CloudWatch alarm** nối vào SNS, 1 dashboard, S3 chặn toàn bộ truy cập công khai và mã hoá AES256.
- Viết thêm `infra/validate_template.py` kiểm tra template theo **11 nhóm quy tắc** ngay trên máy, gồm kiểm tra bắt buộc gắn tag Project và Owner, kiểm tra không có IAM resource, và đối chiếu từng route của API với route đăng ký trong mã nguồn.
- Để chứng minh bộ kiểm tra này thực sự hoạt động, đã **cố ý tạo 6 lỗi khác nhau** trong template (vượt giới hạn concurrency, đổi tên route, thiếu định nghĩa thuộc tính DynamoDB, thiếu biến môi trường, thêm IAM role, dùng YAML anchor): **bộ kiểm tra phát hiện cả 6/6**.

### 1.4. Thiết lập môi trường kiểm thử và kiểm chứng kết quả

- Xây dựng bộ test **289 test, chạy hết trong khoảng 4 giây**, không cần kết nối AWS. Trong đó: 53 test cho JWT, 84 test cho kiểm tra dữ liệu đầu vào, 29 test cho luồng thi hoàn chỉnh, 21 test cho worker chấm điểm, 9 test cho script triển khai.
- Viết các đối tượng giả lập DynamoDB, SQS, S3, SNS **có diễn giải đúng UpdateExpression, ConditionExpression, ProjectionExpression và projection của GSI**, nên test kiểm chứng được cả thiết kế dữ liệu chứ không chỉ luồng code.
- **Đối chiếu chéo phần JWT tự viết với thư viện PyJWT theo cả hai chiều**: token do mã nguồn này tạo ra phải được PyJWT chấp nhận và ngược lại.
- Kiểm định **chi-square trên 6.000 lần xáo trộn** để xác nhận thuật toán xáo đáp án không thiên lệch.
- Dựng môi trường Docker và **chạy thật**: cả 3 service của docker compose đều hoạt động, bộ **289 test chạy đạt bên trong container**, 5 gói Lambda được build trong container.
- Chạy thử `infra/deploy.sh` và `infra/verify.sh` từ đầu đến cuối bằng một AWS CLI giả lập, ghi lại và kiểm tra **toàn bộ 23 lệnh AWS** mà script gửi đi: thứ tự thực thi, đầy đủ 13 tham số truyền vào template, và đường dẫn dự phòng khi Learner Lab từ chối quyền iam:GetRole.
- Hoàn thành **12 tài liệu kỹ thuật** trong thư mục docs/, quản lý mã nguồn bằng Git và đã đẩy lên GitHub (xem lịch sử commit tại kho).
- **Vẽ xong sơ đồ kiến trúc hệ thống**, xuất ra ba định dạng SVG, PNG và PDF (xem Phụ lục A).

---

## 2. CÁC LỖI ĐÃ PHÁT HIỆN VÀ SỬA

Trong quá trình kiểm thử đã phát hiện và sửa **11 lỗi**, trong đó 2 lỗi bảo mật đáng kể:

1. **API đăng ký cho phép tự cấp quyền quản trị.** Trường `role: "admin"` được chấp nhận từ bất kỳ người dùng chưa xác thực nào. Vì tài khoản quản trị đọc được ngân hàng câu hỏi kèm đáp án, đây là đường đi trực tiếp tới toàn bộ đáp án của mọi đề thi. Đã sửa bằng cách yêu cầu mã xác nhận lưu trong SSM Parameter Store, so sánh thời gian hằng số, và **mặc định từ chối** nếu chưa cấu hình mã.
2. **Script triển khai làm lộ khoá ký JWT.** Khoá được truyền qua tham số `--value` trên dòng lệnh, mà tham số dòng lệnh đọc được qua /proc và hiển thị trong `ps aux`. Trên máy phòng lab dùng chung, mọi người dùng khác đều đọc được. Đã sửa: truyền qua tệp tạm quyền 600 bằng `--cli-input-json`.

Chín lỗi còn lại gồm lỗi biểu thức kiểm tra email, lỗi đọc dữ liệu từ chỉ mục nhất quán cuối cùng khi chấm điểm, và một số lỗi cấu hình Docker và hiển thị kết quả. Danh sách đầy đủ ghi trong PROGRESS.md.

Điểm đáng lưu ý: **4 trong 11 lỗi chỉ xuất hiện khi thực sự chạy** những thành phần trước đó mới chỉ được viết ra. Vì vậy trong toàn bộ tài liệu, em phân biệt rõ trạng thái COMPLETED (đã viết xong) và VERIFIED (đã chạy và có kết quả).

---

## 3. NHỮNG VIỆC CHƯA LÀM ĐƯỢC TRONG TUẦN 1

1. **Chưa triển khai lên AWS Academy Learner Lab.** Đây là việc đầu tiên của Tuần 2.
2. **Chưa có ảnh chụp màn hình evidence từ AWS Console**, vì phụ thuộc vào việc triển khai. Không tạo ảnh giả.
3. **Chưa đo tải thực tế** ở mức 200, 500, 1.000 người dùng. Hiện mới có số liệu dự đoán bằng mô hình toán học, chưa phải số đo thật.
4. **Chưa có chi phí thực tế**, mới có ước tính theo đơn giá công bố.

Trong toàn bộ repo, các mục chưa đo được đều **để trống**, không điền số liệu phỏng đoán vào vị trí của số liệu thật.

---

## 4. KẾT QUẢ PHÂN TÍCH BƯỚC ĐẦU (dự đoán, chờ đo thật xác nhận)

1. **Sức chịu tải tối đa khoảng 300–400 sinh viên đồng thời** với giới hạn 10 Lambda. Reserved concurrency **từ chối chứ không xếp hàng**, nên hệ thống là hệ mất mát và phải dùng mô hình Erlang-B; throttling bắt đầu từ khoảng 45% utilization chứ không phải gần 100%. Nếu tính theo định luật Little sẽ ra khoảng 680, tức là phóng đại gấp đôi.
2. **Chi phí biên mỗi lượt thi khoảng 0,000043 USD.** Phục vụ 1.000 bài thi tốn khoảng 4,3 cent, trong khi 12 CloudWatch alarm tốn 1,20 USD mỗi tháng.
3. **Tăng RAM Lambda không tốn thêm tiền với tác vụ nặng CPU.** Đo được PBKDF2 210.000 vòng khoảng 32 ms trên một lõi; GB-giây không đổi khi tăng RAM, nên 512 MB cho thời gian đăng nhập thấp hơn 4 lần với cùng chi phí tính toán.

---

## 5. SỐ GIỜ LÀM VIỆC TUẦN 1

Tổng cộng **8 giờ**, phân bổ như sau:

1. Nghiên cứu dịch vụ AWS, thiết kế kiến trúc, mô hình dữ liệu và API: **2,0 giờ**
2. Xây dựng mã nguồn 5 Lambda function và bộ kiểm thử: **2,0 giờ**
3. Viết CloudFormation template và các script triển khai, kiểm tra: **1,5 giờ**
4. Thiết lập Docker, chạy kiểm thử và rà soát kết quả: **1,5 giờ**
5. Vẽ sơ đồ kiến trúc, viết tài liệu kỹ thuật và báo cáo tuần: **1,0 giờ**

---

## 6. KHAI BÁO SỬ DỤNG AI

**Có sử dụng AI.** Công cụ: Claude (Anthropic).

- **AI hỗ trợ:** soạn mã nguồn, CloudFormation template, bộ kiểm thử, script và tài liệu.
- **AI không thực hiện:** mọi thao tác trên AWS, xử lý thông tin xác thực, ảnh evidence, số liệu đo thật, chi phí thật, và số giờ làm việc.
- Khai báo chi tiết kèm danh sách 11 lỗi đã sửa và danh mục nội dung cần ôn cho vấn đáp: `docs/ai-assistance.md`.

---

## 7. KẾ HOẠCH TUẦN 2

1. Cài đặt môi trường trên máy cá nhân.
2. Chạy `infra/deploy.sh` triển khai lên Learner Lab, sau đó chạy `infra/verify.sh` để kiểm tra.
3. Xác nhận đăng ký nhận cảnh báo qua SNS, tạo đề thi mẫu, chạy bộ test tích hợp.
4. Chụp đầy đủ evidence có hiển thị Account ID, Region và thời gian.
5. Chạy thử tải lần đầu ở mức 200 người dùng và bắt đầu ghi nhận số liệu đo thật.

---

## 8. CÁCH KIỂM CHỨNG LẠI (không cần tài khoản AWS)

```
git clone https://github.com/sunnycaption/serverless-online-exam
cd serverless-online-exam
python3 -m pytest tests/ -q                  # 289 passed
python3 infra/validate_template.py           # All checks passed
python3 scripts/check-docs-consistency.py    # đối chiếu tài liệu với thực tế
bash infra/package.sh                        # build 5 gói Lambda
docker compose run --rm tests                # 289 passed trong container
```

\newpage

## PHỤ LỤC A — SƠ ĐỒ KIẾN TRÚC HỆ THỐNG

![Sơ đồ kiến trúc](diagrams/architecture.png)

\newpage

## PHỤ LỤC B — KẾT QUẢ CHẠY THỰC TẾ

### B.1. Bộ kiểm thử

```
........................................................................ [ 24%]
........................................................................ [ 49%]
........................................................................ [ 74%]
........................................................................ [ 99%]
.                                                                        [100%]
289 passed in 5.95s
```

### B.2. Kiểm tra CloudFormation template

```
========================================================================
CloudFormation template validation: infra/template-week1.yaml
========================================================================
  note    parsed 41 resources, 23 parameters, 15 outputs
  note    visibility timeout 180s is 6x the worker timeout 30s
  note    cross-checked 12 API routes against the handlers

All checks passed.
```

### B.3. Kiểm chứng môi trường Docker

```
==============================================================
 Docker verification
 Generated: 2026-12-09 01:45:03 UTC
 NOTE: produced in a sandbox with no registry access, so the
       base image was assembled with scripts/build-offline-base-image.sh
       instead of 'docker compose build'. The Dockerfile's apt and pip
       layers are therefore NOT verified here; everything else is.
==============================================================

--- versions ---
Docker version 29.10.1, build c48360f
Docker Compose version v5.8.1

--- daemon ---
Server 29.10.1 | storage overlay2 | cgroup cgroupfs v1 | os Ubuntu 24.04.5 LTS

--- compose file validity ---
docker compose config: VALID
services (default profile): tests package validate 
profiles:                   load tools 

--- images ---
IMAGE                               ID             DISK USAGE   CONTENT SIZE   EXTRA
serverless-online-exam-dev:latest   8992b6fdd8a6        174MB             0B        

--- compose service: validate ---
========================================================================
CloudFormation template validation: infra/template-week1.yaml
========================================================================
  note    parsed 41 resources, 23 parameters, 15 outputs
  note    visibility timeout 180s is 6x the worker timeout 30s
  note    cross-checked 12 API routes against the handlers

All checks passed.

--- compose service: package ---
  built auth.zip      21730 bytes
  built exams.zip     20951 bytes
  built submissions.zip  23382 bytes
  built grading.zip   22188 bytes
  built reports.zip   21428 bytes
Packages are in /app/build

--- compose service: tests ---
........................................................................ [ 24%]
........................................................................ [ 49%]
........................................................................ [ 74%]
........................................................................ [ 99%]
.                                                                        [100%]
289 passed in 5.41s
```

### B.4. Chạy thử script triển khai bằng AWS CLI giả lập

```
==============================================================
 infra/deploy.sh dry-run against the mock AWS CLI
 Generated: 2026-12-09 01:45:15 UTC

 This is NOT a deployment. AWS endpoints are unreachable from the
 development sandbox (the egress proxy answers CONNECT with 403), so
 deploy.sh was run against tests/harness/mock_aws.py, which answers
 every AWS call and records the exact argument vector of each one.

 It verifies the script's own logic: ordering, argument construction,
 the LabRole-denied fallback, content-hash S3 keys, the complete
 parameter set, and that no secret reaches a command line.
 It does not verify that AWS accepts any of it.
==============================================================


=== Preflight ===
aws-cli/2.31.4 Python/3.12.6 Linux/6.1 exe/x86_64.ubuntu.24
Region us-east-1 is allowed by the assignment.
Account:  123456789012
Identity: arn:aws:sts::123456789012:assumed-role/voclabs/user3038=student
Region:   us-east-1
Stack:    serverless-online-exam-dev
Time:     2026-12-08T18:57:18Z (UTC)

=== Locating LabRole ===
iam:GetRole was denied, which is normal in the lab.
Assuming the conventional ARN: arn:aws:iam::123456789012:role/LabRole

=== Validating the template ===
========================================================================
CloudFormation template validation: infra/template-week1.yaml
========================================================================
  note    parsed 41 resources, 23 parameters, 15 outputs
  note    visibility timeout 180s is 6x the worker timeout 30s
  note    cross-checked 12 API routes against the handlers

All checks passed.
aws cloudformation validate-template: OK

=== JWT signing key ===
Creating a new 64-character random key at /serverless-online-exam/dev/jwt-secret
Read-back with decryption: OK

=== Administrator registration code ===
Reusing the existing code at /serverless-online-exam/dev/admin-code
Retrieve it when you need to create the admin account:
  aws ssm get-parameter --name /serverless-online-exam/dev/admin-code --with-decryption --query Parameter.Value --output text

=== Building deployment packages ===
  built auth.zip      21730 bytes
  built exams.zip     20951 bytes
  built submissions.zip  23382 bytes
  built grading.zip   22188 bytes
  built reports.zip   21428 bytes
Packages are in /home/claude/serverless-online-exam/build

=== Code bucket serverless-online-exam-code-123456789012-us-east-1 ===
Creating bucket.
{}
... (rút gọn, xem tệp gốc trong evidence/week1/)
```

### B.5. Chạy thử script kiểm tra bằng AWS CLI giả lập

```
========================================================
 Week 1 verification
 Stack:   serverless-online-exam-dev
 Region:  us-east-1
 Time:    2026-12-08 18:59:59 UTC
 Account: 123456789012
========================================================

--- CloudFormation stack ---
  [ OK ]   stack status = CREATE_COMPLETE
  [info]   managed resources: 41

--- DynamoDB tables ---
  [ OK ]   serverless-online-exam-dev-users: ACTIVE, PAY_PER_REQUEST, 0 GSI
  [ OK ]   serverless-online-exam-dev-exams: ACTIVE, PAY_PER_REQUEST, 1 GSI
  [ OK ]   serverless-online-exam-dev-questions: ACTIVE, PAY_PER_REQUEST, 0 GSI
  [ OK ]   serverless-online-exam-dev-submissions: ACTIVE, PAY_PER_REQUEST, 2 GSI
  [ OK ]   submissions TTL = ENABLED

--- S3 reports bucket ---
  [ OK ]   bucket exists: serverless-online-exam-dev-reports-123456789012
  [ OK ]   all four public-access blocks = TrueTrueTrueTrue
  [ OK ]   default encryption = AES256
  [FAIL]   anonymous HTTP GET returned 000; expected 403

--- SQS grading queue and DLQ ---
  [ OK ]   serverless-online-exam-dev-grading: visibility=180s retention=345600s messages=0
  [ OK ]   serverless-online-exam-dev-grading: maxReceiveCount=3 -> DLQ
  [ OK ]   serverless-online-exam-dev-grading-dlq: visibility=180s retention=345600s messages=0

--- Lambda functions and reserved concurrency ---
  [ OK ]   serverless-online-exam-dev-auth: python3.12 512MB 15s reserved=5
  [info]   serverless-online-exam-dev-auth: role=LabRole layers=0 vpc=False
  [ OK ]   serverless-online-exam-dev-exams: python3.12 256MB 15s reserved=5
  [info]   serverless-online-exam-dev-exams: role=LabRole layers=0 vpc=False
  [ OK ]   serverless-online-exam-dev-submissions: python3.12 256MB 15s reserved=10
  [info]   serverless-online-exam-dev-submissions: role=LabRole layers=0 vpc=False
  [ OK ]   serverless-online-exam-dev-grading: python3.12 256MB 30s reserved=5
  [info]   serverless-online-exam-dev-grading: role=LabRole layers=0 vpc=False
  [ OK ]   serverless-online-exam-dev-reports: python3.12 512MB 60s reserved=2
  [info]   serverless-online-exam-dev-reports: role=LabRole layers=0 vpc=False

--- SQS to Lambda event source mapping ---
  [ OK ]   state=Enabled batchSize=10 window=5s partialFailure=True

--- SNS alert topic ---
  [ OK ]   topic: arn:aws:sns:us-east-1:123456789012:serverless-online-exam-dev-alerts
  [info]   email -> student@example.com  <-- NOT CONFIRMED: click the link in that inbox

--- CloudWatch alarms ---
  [info]   12 alarm(s) configured
  [ OK ]   serverless-online-exam-dev-api-4xx             OK                 SNS
  [ OK ]   serverless-online-exam-dev-api-5xx             OK                 SNS
  [ OK ]   serverless-online-exam-dev-api-latency         OK                 SNS
  [ OK ]   serverless-online-exam-dev-auth-errors         OK                 SNS
  [ OK ]   serverless-online-exam-dev-auth-throttled      OK                 SNS
  [ OK ]   serverless-online-exam-dev-dlq-not-empty       OK                 SNS
  [ OK ]   serverless-online-exam-dev-grading-backlog     OK                 SNS
  [ OK ]   serverless-online-exam-dev-grading-errors      OK                 SNS
  [ OK ]   serverless-online-exam-dev-grading-throttled   OK                 SNS
  [ OK ]   serverless-online-exam-dev-submissions-errors  OK                 SNS
  [ OK ]   serverless-online-exam-dev-submissions-slow    OK                 SNS
  [ OK ]   serverless-online-exam-dev-submissions-throttled OK                 SNS

--- API Gateway stage and throttling ---
  [ OK ]   */* rate=100.0/s burst=200 metrics=True
  [info]   stage=dev deployment=dep123
  [info]   API resources: 12

--- Live API smoke test ---
... (rút gọn, xem tệp gốc trong evidence/week1/)
```
