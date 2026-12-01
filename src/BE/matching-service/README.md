# Matching Service

Matching là dịch vụ Python tìm và giữ chỗ tài xế. Dịch vụ nhận yêu cầu từ Trip
qua Kafka, gọi Driver qua gRPC rồi xuất kết quả tìm kiếm. Trip quản lý trạng
thái lời mời và xác nhận giữ chỗ khi tài xế chấp nhận. HTTP của Matching
phục vụ kiểm tra sức khỏe.

## Chọn môi trường chạy

| Nhu cầu | Cách chạy |
| --- | --- |
| Thử toàn bộ luồng với Driver, Trip, User và Pricing thật | [Docker Compose từ thư mục gốc](../../../deploy/README.md). |
| Thử riêng Matching bằng PostgreSQL, Kafka và Driver gRPC giả lập | [Chạy Matching độc lập](#chạy-matching-độc-lập). |
| Chạy trên Kubernetes | [Hướng dẫn Kubernetes](../../../deploy/k8s/README.md). |

Matching dùng PostgreSQL để lưu inbox, kết quả và thao tác đang chờ. Chạy
một instance trên mỗi DB. Session advisory lock ngăn worker thứ hai sử dụng
cùng DB và cần một kết nối giữ nguyên phiên. Trên Kubernetes, Deployment dùng
một replica và chiến lược `Recreate`.

## Luồng tìm và giữ chỗ

1. Nhận `TripRequested` trên `ds03.trip.events.v1` với consumer group
   `matching-v1`. Ghi vào `matching_inbox` trước khi commit offset.
2. Worker kiểm tra JSON Schema, chống lặp theo `event_id` và lưu đầu việc theo
   `attempt_id`. Một chuyến có thể có nhiều lần tìm khi lời mời hết hạn hoặc
   tài xế từ chối.
3. Gọi `FindNearbyDrivers` trong bán kính 5 km, tối đa 20 ứng viên. Driver kiểm
   tra hồ sơ đã duyệt, phương tiện, hiện diện và vị trí còn mới. Khi hết ứng
   viên, Matching lên lịch tìm lại sau khoảng 5 giây, giới hạn bởi
   `search_deadline` của yêu cầu. Trip mặc định cấp 600 giây cho cả chuyến.
4. Lưu tài xế và khóa idempotency trước khi gọi `ReserveDriver` với thời hạn
   giữ chỗ 30 giây. Nếu mất phản hồi, Matching retry cùng thao tác và cùng khóa
   cho đến khi xác định được kết quả.
5. Ghi trạng thái cùng bản ghi outbox trong một giao dịch. Publisher gửi
   `DriverReserved` hoặc `MatchingFailed` lên `ds03.matching.events.v1` với khóa
   `trip_id`; đánh dấu đã phát sau khi Kafka xác nhận.

Khi nhận `MatchingCancelled`, Matching ghi dấu hủy để xử lý cả trường hợp
thông điệp hủy đến trước yêu cầu. Nếu giữ chỗ còn ở `HELD`, Matching gọi
`ReleaseReservation`. Khi giữ chỗ đã `CONFIRMED`, Trip chịu trách nhiệm
giải phóng qua Saga của chuyến. Trip cũng xử lý kết quả giữ chỗ đến muộn.

Lỗi xử lý inbox được thử lại theo lịch 1, 5, 15, 30 và 60 giây trước khi chuyển
sang `ds03.trip.events.v1.dlq.matching-v1`. Với lệnh giữ chỗ chưa rõ kết quả,
Matching tiếp tục đối soát riêng. Sau sáu ngày chưa xác định được kết quả,
workflow sang `NEEDS_REVIEW` và readiness trả 503.

## Chạy Matching độc lập

Cần Python 3.12 và Docker Compose v2. Từ thư mục gốc repo, vào
`src/BE/matching-service`. Lệnh dưới đây dùng PowerShell. Trên Linux hoặc macOS,
dùng `python3 -m venv .venv`, `cp .env.example .env` và `.venv/bin/python`.
Chép file mẫu nếu chưa có `.env`; giữ cấu hình hiện có nếu đã thiết lập.

```powershell
cd src/BE/matching-service
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe scripts/generate_proto.py
docker compose -f docker-compose.dev.yml up -d --wait
.\.venv\Scripts\python.exe -m matching init-db
.\.venv\Scripts\python.exe scripts/create_topics.py
```

Profile mock trong [`.env.example`](.env.example) dùng `DEMO_MODE=true`.
Cổng mặc định là PostgreSQL `5544` (database `matching_db`), Kafka `19092`,
mock Driver `50052` và Matching health `8084`. Dừng stack Compose chính hoặc
chọn cổng khác nếu `5544` hay `8084` đang được dùng.

Mở hai terminal trong thư mục Matching. Chạy mock ở terminal thứ nhất và
worker Matching ở terminal thứ hai.

```powershell
# Terminal 1
.\.venv\Scripts\python.exe scripts/mock_driver.py

# Terminal 2
.\.venv\Scripts\python.exe -m matching run
```

Kiểm tra và chạy demo từ terminal thứ ba.

```powershell
Invoke-RestMethod http://localhost:8084/internal/matching/health/live
Invoke-RestMethod http://localhost:8084/internal/matching/health/ready
.\.venv\Scripts\python.exe scripts/demo.py success
```

Liveness kiểm tra worker còn chạy. Readiness kiểm tra thêm DB, topic Kafka,
kết nối Driver, khả năng đọc token theo cấu hình và các đầu việc cần can thiệp.
Mock dùng gRPC plaintext và lưu reservation trong `mock-driver.sqlite3`.

| Tham số của `scripts/demo.py` | Kết quả cần quan sát |
| --- | --- |
| `success` | Có `DriverReserved` với giữ chỗ `HELD`. |
| `duplicate` | Gửi cùng sự kiện hai lần, chỉ có một kết quả nghiệp vụ. |
| `no-driver` | Tìm lại trong hạn 12 giây của fixture rồi trả `MatchingFailed`. |
| `cancel-before` | Hủy trước khi tìm, attempt chuyển `CANCELLED`. |
| `cancel-after` | Hủy sau khi giữ chỗ, reservation của mock chuyển `RELEASED`. |
| `expired` | Yêu cầu hết hạn, phát `MatchingFailed` với `DEADLINE_EXCEEDED`. |

Đợi giữ chỗ cũ hết hạn hoặc được giải phóng trước khi chạy lại kịch bản dùng cùng
tài xế. Để thử mất phản hồi sau khi Driver đã giữ chỗ, dừng mock rồi chạy lại
với `$env:MOCK_LOSE_RESERVE_RESPONSE = 'true'` trong terminal mock. Gửi
`success` mới và kiểm tra Matching phục hồi đúng reservation. Sau bài test,
bỏ biến bằng `Remove-Item Env:MOCK_LOSE_RESERVE_RESPONSE`.

```sh
docker compose -f docker-compose.dev.yml exec postgres psql -U matching -d matching_db
```

```sql
SELECT attempt_id, trip_id, state, driver_id, retries, last_error
FROM matching_attempts;

SELECT id, payload->>'event_type' AS event_type, payload->>'aggregate_id' AS trip_id, published
FROM matching_outbox
ORDER BY id;
```

Dừng hai process bằng Ctrl+C rồi chạy `docker compose -f docker-compose.dev.yml down`.
Lệnh này giữ các volume. `init-db` chỉ tạo bảng còn thiếu. Thay đổi cấu trúc
bảng đã tồn tại cần migration riêng.

## Cấu hình tích hợp Driver thật

Stack Compose chính và Kubernetes gắn token qua `MATCHING_DRIVER_TOKEN_FILE`.
Driver xác minh token RS256 có audience `driver-service` và scope
`driver:match`. Các deployment hiện để `DEMO_MODE=true` và `DRIVER_TLS=false`
để mở Driver gRPC plaintext trên mạng nội bộ. Khi token file được cấu hình,
Matching đọc và gửi Bearer token cùng `x-correlation-id`.

Cấu hình `DEMO_MODE=false` dành cho môi trường đã có issuer tương thích tại
`USER_TOKEN_URL`, Driver gRPC TLS và Kafka TLS. User Service trong repo cấp
JWT cho phiên người dùng. Stack hiện tại cấp token dịch vụ bằng workload
riêng, nên làm theo cấu hình của môi trường đang dùng.

| Biến | Vai trò |
| --- | --- |
| `DATABASE_URL` | URL PostgreSQL của Matching, driver `postgresql+psycopg`. |
| `KAFKA_BOOTSTRAP_SERVERS` | Listener Kafka mà process truy cập được. Trong Compose chính là `kafka:29092`. |
| `TRIP_TOPIC`, `MATCHING_TOPIC`, `CONSUMER_GROUP` | Topic đầu vào, đầu ra và consumer group. |
| `DRIVER_GRPC_TARGET`, `DRIVER_TLS`, `DRIVER_CA_FILE` | Địa chỉ Driver, chế độ TLS và CA khi cần. |
| `KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_*`, `KAFKA_CA_FILE` | Xác thực và TLS của Kafka. |
| `HEALTH_HOST`, `HEALTH_PORT` | Địa chỉ HTTP cho liveness và readiness. |

## Mã nguồn và kiểm thử

| Đường dẫn | Vai trò |
| --- | --- |
| [matching/config.py](matching/config.py) | Nạp cấu hình và kiểm tra các điều kiện kết nối. |
| [matching/contracts.py](matching/contracts.py) | Xác thực sự kiện bằng JSON Schema. |
| [matching/db.py](matching/db.py) | Bảng SQLAlchemy và advisory lock. |
| [matching/driver.py](matching/driver.py) | gRPC client, metadata và ánh xạ lỗi Driver. |
| [matching/workflow.py](matching/workflow.py) | Tìm, giữ chỗ, hủy, retry và phục hồi. |
| [matching/runtime.py](matching/runtime.py) | Kafka consumer, worker và publisher. |
| [matching/__main__.py](matching/__main__.py) | Lệnh `init-db`, `run` và health endpoints. |
| [scripts/generate_proto.py](scripts/generate_proto.py) | Sinh stub từ protobuf chung của [DS03](../../../ds03-api-contracts-v1/README.md). |
| [tests/](tests/) | Kiểm thử workflow, health và gRPC với mock. |

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Các bài test workflow dùng SQLite tạm và gRPC loopback. Để kiểm tra
PostgreSQL, Kafka và tích hợp Java/Python, dùng runner của
[stack đầy đủ](../../../deploy/README.md#kiểm-thử-tích-hợp).
