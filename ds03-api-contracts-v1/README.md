# Giao kèo tích hợp DS03 v1.0.0

Thư mục này chứa giao kèo thiết kế cho hệ thống đặt xe DS03. Nó mô tả REST,
gRPC, sự kiện Kafka và các kịch bản nghiệm thu. Để chạy ứng dụng hiện tại,
xem [Docker Compose](../deploy/README.md) hoặc [Kubernetes](../deploy/k8s/README.md).

## Tra cứu nhanh

| Nội dung | File hoặc thư mục |
| --- | --- |
| Quy tắc nghiệp vụ, phân quyền và trạng thái | [CONTRACT.md](docs/CONTRACT.md) |
| Danh sách REST và dịch vụ sở hữu | [REST_ENDPOINTS.md](docs/REST_ENDPOINTS.md) |
| OpenAPI 3.1 tổng hợp và từng dịch vụ | [openapi.yaml](rest/openapi.yaml), [rest/](rest/) |
| Kiểu dữ liệu và lời gọi gRPC | [proto/ds03/](proto/ds03/) |
| Topic, producer, consumer, envelope và DLQ | [KAFKA_EVENTS.md](docs/KAFKA_EVENTS.md) |
| AsyncAPI 3.0 và JSON Schema từng sự kiện | [kafka/](kafka/), [kafka/schemas/](kafka/schemas/) |
| Dữ liệu mẫu để đọc cấu trúc payload | [examples/](examples/) |
| Kịch bản nghiệm thu và kết quả kiểm tra cấu trúc | [ACCEPTANCE_TESTS.md](docs/ACCEPTANCE_TESTS.md), [VALIDATION.md](VALIDATION.md) |

## Đối chiếu với ứng dụng hiện tại

| Nội dung | Phạm vi triển khai |
| --- | --- |
| Identity | User Service đảm nhiệm tài khoản và JWT người dùng. Compose và Kubernetes cấp token nội bộ cho Driver bằng workload riêng. |
| Driver, Trip, Matching và Pricing | Là các backend đang chạy. Matching nhận Kafka, gọi Driver gRPC và cung cấp HTTP health. |
| Giá và địa chỉ | Pricing kiểm tra báo giá theo lộ trình OSRM. Gợi ý địa chỉ và bản đồ được bổ sung ở ứng dụng. |
| Payment và Notification | Có giao kèo và topic dùng cho tích hợp. Stack hiện tại chưa có hai dịch vụ riêng. |
| Dữ liệu | Mỗi backend có database riêng. Các ví dụ trong thư mục này mô tả payload, có thể cần thay UUID và thời hạn khi thử. |

Các cổng trong OpenAPI là cổng minh họa của giao kèo. Dùng bảng cổng của
[môi trường local](../deploy/README.md#cổng-và-cơ-sở-dữ-liệu) để gọi backend.
Cách gọi từ trình duyệt thông qua Nginx được ghi trong
[README frontend](../src/FE/README.md).

## Kiểm tra giao kèo

Chạy từ thư mục `ds03-api-contracts-v1` với Python đã được cài.

```sh
python -m pip install -r requirements-validation.txt
python scripts/validate.py
```

Script kiểm tra OpenAPI, JSON Schema, ví dụ sự kiện, tham chiếu nội bộ AsyncAPI
và khả năng biên dịch protobuf. Để kiểm tra AsyncAPI bằng parser riêng, chạy
thêm các lệnh sau với Node.js.

```sh
npm install --no-save @asyncapi/parser@3.6.3
node scripts/validate-asyncapi.cjs
```

Để kiểm tra hành vi khi các backend chạy cùng Kafka và PostgreSQL, dùng
[runner tích hợp](../deploy/README.md#kiểm-thử-tích-hợp).

## Sinh mã gRPC

Matching có script sinh mã Python từ proto `common` và `driver`. Chạy từ
thư mục gốc repo với môi trường Python của Matching đã cài
[requirements.lock.txt](../src/BE/matching-service/requirements.lock.txt).

```sh
python src/BE/matching-service/scripts/generate_proto.py
```

Script đặt stub dưới `src/BE/matching-service/generated/`. Với các proto
khác, đặt `proto/` làm import root khi gọi `grpc_tools.protoc`. Khi dùng Java,
build từ [Maven reactor](../src/BE/pom.xml) của backend để dùng cấu hình sinh mã
đã khai báo trong repo. Thay đổi giao kèo ở file `.proto` rồi sinh lại stub.

## Thay đổi giao kèo

- Review cùng các bên gửi và nhận trước khi đổi kiểu, ý nghĩa field hoặc enum.
- Cấp số field protobuf mới cho field mới. Đánh dấu `reserved` cho số và tên
  của field đã bỏ.
- Với thay đổi không tương thích, lập phiên bản REST, protobuf hoặc Kafka
  thích hợp. Cập nhật ví dụ và chạy lại các bộ kiểm tra liên quan.
- Dùng UUID, địa chỉ và credential mẫu trong ví dụ. Quản lý secret theo từng
  môi trường.
