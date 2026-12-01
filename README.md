# Hệ thống đặt xe DS03

Hệ thống đặt xe theo kiến trúc microservices. Hành khách chọn địa chỉ, xem tuyến
đường và báo giá, đặt chuyến rồi theo dõi trạng thái. Tài xế đăng ký hồ sơ và xe,
bật nhận chuyến sau khi được quản trị viên duyệt, sau đó nhận và hoàn thành chuyến.

## Chạy trên máy cá nhân

Cần Docker với Compose v2 và Docker daemon đang chạy. Từ thư mục gốc repo, chạy
các lệnh sau trong Bash hoặc PowerShell.

```sh
docker compose -f deploy/docker-compose.yml up -d --build
docker compose -f deploy/docker-compose.yml ps -a
```

Mở [ứng dụng đặt xe](http://localhost:5173/) để chạy luồng chính. Các init job như
`kafka-init` và `matching-init` kết thúc với mã 0 khi hoàn thành. Các ứng dụng và
dịch vụ hạ tầng tiếp tục chạy.

1. Tạo tài khoản hành khách và tài khoản tài xế.
2. Tài xế tạo hồ sơ và phương tiện. Dùng tài khoản quản trị của môi trường local
   để duyệt hồ sơ. Cách cấp quyền có trong [hướng dẫn Docker Compose](deploy/README.md).
3. Tài xế cho phép định vị và bật nhận chuyến. Hành khách chọn hai địa chỉ gần
   tài xế, chọn loại xe phù hợp rồi đặt chuyến.
4. Tài xế nhận lời mời, xác nhận đã đến điểm đón, bắt đầu và hoàn thành chuyến.
   Hành khách có thể đối chiếu trạng thái và giá trong lịch sử.

Khi cần đổi cổng hoặc cấu hình local, chép [deploy/.env.example](deploy/.env.example)
thành `deploy/.env` và truyền `--env-file deploy/.env` trước `-f` trong các lệnh Compose.

## Kiến trúc

| Thành phần | Trách nhiệm | Giao tiếp |
| --- | --- | --- |
| Frontend | Giao diện React cho hành khách, tài xế và quản trị | REST qua Nginx cùng origin |
| User | Tài khoản, vai trò, access token và phiên refresh | REST, gRPC cho Driver |
| Driver | Hồ sơ, phương tiện, vị trí và giữ chỗ tài xế | REST, gRPC cho Trip và Matching |
| Pricing | Địa chỉ, lộ trình, thời gian dự kiến và báo giá | REST, gRPC xác minh báo giá cho Trip |
| Trip | Vòng đời chuyến, thao tác Saga và trạng thái thanh toán | REST, gRPC, Kafka |
| Matching | Tìm tài xế, giữ chỗ và xử lý kết quả ghép chuyến | Kafka, Driver gRPC, HTTP health |

User, Driver, Pricing và Trip dùng Java/Spring Boot. Matching dùng Python. Mỗi
backend sở hữu một cơ sở dữ liệu PostgreSQL. Driver dùng Redis làm cache cho
hiện diện và vị trí. Leaflet hiển thị nền OpenStreetMap, Photon gợi ý địa chỉ,
Nominatim xử lý tra cứu và OSRM tính tuyến đường.

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant Trip
    participant Pricing
    participant Kafka
    participant Matching
    participant Driver
    FE->>Trip: Tạo chuyến bằng báo giá
    Trip->>Pricing: Xác minh báo giá qua gRPC
    Trip->>Kafka: TripRequested
    Kafka->>Matching: Nhận yêu cầu ghép
    Matching->>Driver: Tìm và giữ chỗ qua gRPC
    Matching->>Kafka: DriverReserved
    Kafka->>Trip: Nhận kết quả giữ chỗ
    FE->>Trip: Tài xế chấp nhận lời mời
    Trip->>Driver: ConfirmReservation
```

Trip dành tối đa 10 phút để tìm tài xế. Khi lần tìm trả về rỗng, Matching thử
lại sau khoảng 5 giây nếu còn thời gian. Trip cập nhật trạng thái lời mời,
Matching và Trip xử lý retry qua dữ liệu bền vững. Kafka có giao kèo cho thanh
toán và thông báo. Payment Service và Notification Service đang ở phạm vi
thiết kế, nên môi trường hiện tại xử lý thanh toán tới bước phát yêu cầu.

## Tài liệu theo công việc

| Công việc | Tài liệu |
| --- | --- |
| Cấu hình local, cổng, PostgreSQL, Kafka và kiểm thử tích hợp | [Docker Compose](deploy/README.md) |
| Triển khai với Strimzi, CloudNativePG và Ingress NGINX | [Kubernetes](deploy/k8s/README.md) |
| Phát triển frontend và chạy test trình duyệt | [Frontend](src/FE/README.md) |
| Chạy Matching riêng với mock hoặc trong stack thật | [Matching Service](src/BE/matching-service/README.md) |
| Đọc OpenAPI, protobuf, AsyncAPI và schema sự kiện | [Giao kèo DS03](ds03-api-contracts-v1/README.md) |
