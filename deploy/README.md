# Môi trường local với Docker Compose

Chạy các lệnh từ thư mục gốc repo. Trên Windows, Docker Desktop cần dùng Linux
containers. Stack `rhds-local` gồm frontend, năm backend, PostgreSQL riêng cho
từng backend, Kafka và Redis.

```sh
docker compose -f deploy/docker-compose.yml up -d --build
docker compose -f deploy/docker-compose.yml ps -a
```

Mở [giao diện đặt xe](http://localhost:5173/) để thử luồng hoàn chỉnh. Mở
[trang thử nghiệm bản đồ](http://localhost:8083/maps/) để kiểm tra gợi ý địa
chỉ, tuyến đường và báo giá riêng ở Pricing. Job khởi tạo hoàn tất sẽ hiện
`Exited (0)`. Chờ các service có healthcheck đạt `healthy` trước khi thử luồng.

Dùng [Compose dev của Matching](../src/BE/matching-service/README.md) khi cần
chạy riêng dịch vụ đó. Nếu dùng cùng máy, chọn một stack hoặc đổi các cổng
host bị trùng. File legacy `docker-compose.infra.yml` hiện có lỗi cú pháp YAML
và nằm ngoài quy trình chạy ở tài liệu này.

## Cổng và cơ sở dữ liệu

Các cổng host dưới đây được bind vào loopback. Container gọi nhau bằng hostname
service và cổng nội bộ.

| Thành phần | HTTP trên localhost | gRPC trên localhost | PostgreSQL trên localhost |
| --- | --- | --- | --- |
| Frontend | 5173 | — | — |
| User | 8082 | 9090 | 5435, `rhds_user` |
| Driver | 8081 | 9091 | 5433, `rhds_driver` |
| Trip | 8080 | — | 5434, `rhds_trip` |
| Pricing | 8083 | 9093 | 5436, `rhds_pricing` |
| Matching | 8084, health | — | 5544, `matching_db` |

Kafka dùng `localhost:9092` từ máy host và `kafka:29092` trong Docker. Redis dùng
`localhost:6379` từ máy host và `redis:6379` trong Docker. Trong Docker, các
backend kết nối PostgreSQL qua `user-db`, `driver-db`, `trip-db`, `pricing-db`
hoặc `matching-db` với cổng 5432.

## Cấu hình và khởi tạo

Compose có giá trị mặc định cho local. Khi cần đổi cổng, mật khẩu hoặc
endpoint bản đồ, chép [`.env.example`](.env.example) thành `deploy/.env`.
Dùng `cp deploy/.env.example deploy/.env` trên Bash hoặc
`Copy-Item deploy/.env.example deploy/.env` trên PowerShell.

```sh
docker compose --env-file deploy/.env -f deploy/docker-compose.yml up -d --build
```

Dùng cùng tùy chọn `--env-file` cho `ps`, `logs` và các lệnh kiểm thử liên quan.
`JWT_SECRET` được chia sẻ giữa User, Driver, Trip và Pricing để xác minh token
người dùng. Mật khẩu của Matching đi vào URL SQLAlchemy, nên dùng ký tự an toàn
trong URL. Với volume Postgres đã khởi tạo, đổi biến môi trường cần đi kèm
đổi mật khẩu của tài khoản trong DB.

| Thành phần | Khởi tạo trong Compose |
| --- | --- |
| User | `user-schema-init` chạy [user-v2.sql](sql/user-v2.sql). Hibernate cập nhật các entity, gồm phiên refresh và dữ liệu chống lặp đăng ký. |
| Driver | Volume mới chạy [schema.sql](../scripts/sql/driver/schema.sql). Hibernate kiểm tra schema khi khởi động. |
| Trip | Volume mới chạy [tripdb_init.sql](../scripts/sql/tripdb_init.sql). `trip-schema-init` áp dụng [trip-v2.sql](sql/trip-v2.sql) trước khi Trip khởi động. |
| Pricing | `pricing-schema-init` áp dụng [pricing.sql](sql/pricing.sql), gồm báo giá và cache bản đồ. |
| Matching | `matching-init` chạy `python -m matching init-db` để tạo bảng còn thiếu. |
| Kafka | `kafka-volume-init` chuẩn bị quyền volume. `kafka-init` tạo bốn topic nghiệp vụ và năm DLQ. |

Schema init thông thường giữ lại dữ liệu trong các volume đã có.

## Tài khoản và luồng đặt chuyến

Đăng ký hai tài khoản riêng cho hành khách và tài xế. Để thử duyệt hồ sơ trên
stack local, đăng ký thêm một tài khoản hành khách dành riêng cho quản trị.
Người có quyền quản trị DB local có thể cấp vai trò `ADMIN` cho tài khoản đó.
Ví dụ dưới đây dùng email mẫu, hãy thay bằng email của tài khoản quản trị bạn
vừa đăng ký.

```sh
docker compose -f deploy/docker-compose.yml exec user-db psql -U postgres -d rhds_user
```

```sql
UPDATE public."user"
SET role = 'ADMIN'
WHERE email = 'admin-demo@example.invalid'
  AND role = 'PASSENGER'
  AND deleted_at IS NULL
RETURNING id, email, role;
```

Kiểm tra đúng một dòng được cập nhật, sau đó đăng xuất và đăng nhập lại để
nhận access token mang vai trò mới. Tài xế tạo hồ sơ và phương tiện, quản trị
viên duyệt hồ sơ rồi tài xế cho phép định vị và bật nhận chuyến.

Hành khách chọn địa chỉ từ gợi ý ở cả hai ô, chọn loại xe, xem báo giá và đặt
chuyến. `TripRequested` bắt đầu tìm kiếm, tối đa **10 phút**. Matching gọi
Driver tìm quanh điểm đón và phát `DriverReserved` sau khi giữ chỗ thành công.
Trip xác nhận reservation khi tài xế nhận lời mời. Nếu hủy hoặc hết hạn, các bước
bù trừ giải phóng giữ chỗ theo trạng thái hiện tại.

Với REST, gửi `Authorization: Bearer <access_token>`. User xoay refresh token
khi dùng và lưu bản băm của phiên trong DB. Khi retry một mutation, giữ nguyên
`Idempotency-Key` và body. Các action Trip trả `202` có thể được theo dõi qua
`GET /api/v1/operations/{id}`. Lấy `expected_version` của chuyến và mã lời mời
(`attempt_id`, `reservation_id`) hiện hành trước khi chấp nhận hoặc từ chối.

`local-service-tokens` cấp token dịch vụ RS256 cho Matching và Trip gọi Driver
gRPC. Kafka và kênh Driver gRPC của Compose dùng plaintext trên mạng local.

## Kafka và chẩn đoán

| Topic | Dữ liệu chính |
| --- | --- |
| `ds03.trip.events.v1` | Luồng Trip, gồm `TripRequested` và `MatchingCancelled` cho Matching. |
| `ds03.matching.events.v1` | `DriverReserved` và `MatchingFailed` cho Trip. |
| `ds03.payment.commands.v1` | `PaymentRequested`. |
| `ds03.payment.events.v1` | Kết quả thanh toán cho Trip, có fixture kiểm thử. |

Các topic local có ba partition, replication factor 1 và retention bảy ngày.
Danh sách năm DLQ nằm trong [docker-compose.yml](docker-compose.yml) và
[giao kèo Kafka](../ds03-api-contracts-v1/docs/KAFKA_EVENTS.md). Payment và
Notification hiện có giao kèo tích hợp. Xem `trip_id` và `correlation_id`
để nối log với bản ghi và sự kiện liên quan.

```sh
docker compose -f deploy/docker-compose.yml logs --tail 100 trip-service matching-service driver-service
docker compose -f deploy/docker-compose.yml exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:29092 --list
docker compose -f deploy/docker-compose.yml exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:29092 --describe --group matching-v1
```

## Bản đồ và báo giá

Leaflet hiển thị tile OpenStreetMap. Pricing dùng Photon cho gợi ý khi gõ,
Nominatim cho tìm kiếm chủ động hoặc tra cứu ngược và OSRM cho hình học tuyến,
khoảng cách và ETA. Mặc định OSRM dùng mô hình đường bộ cho cả ô tô và xe máy.
ETA được tính từ dữ liệu định tuyến. Báo giá có hiệu lực 120 giây và được
lưu trong PostgreSQL.

Pricing chia sẻ cache và giới hạn request nhà cung cấp qua DB giữa các
replica. Các biến `PHOTON_BASE_URL`, `NOMINATIM_BASE_URL`, `OSRM_BASE_URL` và
`OSRM_MOTORBIKE_BASE_URL` nằm trong [`.env.example`](.env.example). Khi nền
bản đồ trống, kiểm tra DNS và request HTTPS của `tile.openstreetmap.org` trong
trình duyệt. Khi tuyến đường hoặc báo giá lỗi, kiểm tra log Pricing và kết
nối từ container tới provider.

| API Pricing | Vai trò |
| --- | --- |
| `GET /api/v1/maps/suggestions?q=...` | Gợi ý địa chỉ từ Photon. |
| `GET /api/v1/maps/places?q=...` | Tìm địa điểm qua Nominatim. |
| `GET /api/v1/maps/reverse?latitude=...&longitude=...` | Gắn nhãn địa chỉ theo tọa độ. |
| `POST /api/v1/maps/route` | Tính khoảng cách, thời lượng và hình học tuyến. |
| `POST /api/v1/quotes` | Tạo báo giá dựa trên tuyến từ backend. |

Các API bản đồ yêu cầu access token. API tạo báo giá cần thêm
`Idempotency-Key`. GeoJSON dùng thứ tự `[longitude, latitude]`.

| Phản hồi | Cách xử lý ở client |
| --- | --- |
| `429 MAP_RATE_LIMITED` | Đợi theo `Retry-After` trước khi gửi lại truy vấn đang dùng. |
| `422 ROUTE_NOT_FOUND` | Kiểm tra hai điểm đã chọn và thử đổi sang vị trí gần đường hơn. |
| `503 MAP_PROVIDER_UNAVAILABLE` | Giữ thông tin người dùng đã nhập và cho phép thử lại sau. |

`NOMINATIM_COUNTRY_CODES` mặc định là `vn` cho tìm kiếm qua Photon và
Nominatim. `MAPS_AUTH_BASE_URL` là URL User API mà trình duyệt truy cập
được khi đăng nhập từ trang bản đồ riêng. `MAPS_USER_AGENT` định danh ứng
dụng khi Pricing gọi provider.

## Kiểm thử tích hợp

Chạy với Python 3.12 trong môi trường đã cài
[requirements.lock.txt](../src/BE/matching-service/requirements.lock.txt) của
Matching. Stack Compose local phải đang chạy. Nếu dùng cấu hình tùy chỉnh,
thêm `--env-file deploy/.env` vào lệnh Python. Chỉ chạy trên môi trường kiểm
thử vì runner tạo dữ liệu và mô phỏng gián đoạn dịch vụ.

```sh
python -u scripts/verify_backend_flow.py
python -u scripts/verify_maps_flow.py
```

- `verify_backend_flow.py` kiểm tra tài khoản, quyền, báo giá, đặt chuyến,
  reserve đồng thời, hủy, hoàn tất, retry, restart và DLQ. Báo cáo mặc định
  là `deploy/backend-flow-report.json`. Fixture Kafka, gRPC và SQL có nhãn
  riêng trong báo cáo.
- `verify_maps_flow.py` chạy các ca auth, cache, giới hạn truy cập provider,
  tuyến đường và báo giá với provider giả lập. Báo cáo mặc định là
  `deploy/maps-flow-report.json`. Nếu đổi cổng User, truyền
  `--user-url http://127.0.0.1:<cổng>`.
- [README frontend](../src/FE/README.md) hướng dẫn chạy test trình duyệt với
  fixture và chạy luồng thật cùng backend.

Để kiểm tra riêng giao diện `/maps/`, chạy từ gốc repo bằng PowerShell với
Pricing đang chạy và Edge đã cài. Script dùng Playwright đã cài theo lockfile
của frontend và dùng fixture cho API bản đồ.

```powershell
npm.cmd --prefix src/FE ci
$env:RHDS_PLAYWRIGHT_MODULE = Join-Path (Get-Location).Path 'src/FE/node_modules/playwright'
node scripts/verify_maps_ui.cjs
Remove-Item Env:RHDS_PLAYWRIGHT_MODULE
```

Đặt `RHDS_MAPS_URL` nếu Pricing chạy ở cổng khác.

## Dừng và chạy lại

```sh
docker compose -f deploy/docker-compose.yml down
```

`down` giữ các volume DB, Redis và Kafka. Dùng lại lệnh `up -d --build` khi
cập nhật mã. Các bước deploy lên cụm nằm trong [README Kubernetes](k8s/README.md).
