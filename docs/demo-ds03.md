# Kịch bản demo DS03 — Hệ thống đặt xe microservices

Kịch bản đối chiếu mục 7 về DS03, trang 11–12, cùng yêu cầu kiểm thử tại mục 9
và trình bày tại mục 11 của `COURSE PROJECT SPECIFICATION.pdf`.

Mục tiêu là trình diễn chức năng trên frontend, giải thích cách các service phối
hợp và chứng minh xử lý đồng thời, lỗi và phục hồi.

## Phạm vi hiện tại

Nhóm có **5 business service**, đáp ứng yêu cầu tối thiểu 4 service:
User, Driver, Trip, Pricing và Matching. API Gateway không được tính là business service.

- Mỗi service có database riêng, không trực tiếp truy cập database của service khác.
- REST phục vụ frontend, gRPC cho lời gọi nội bộ và Kafka cho xử lý bất đồng bộ.
- Thanh toán hiện mới phát `PaymentRequested`; chưa có Payment Service xử lý
  để kết thúc thanh toán. Không trình bày trạng thái `PENDING` là thanh toán thành công.
- Frontend cập nhật lời mời và trạng thái chuyến bằng polling; chưa có
  Notification Service độc lập, hộp thông báo lưu bền hoặc push notification.
- Khoảng cách và ETA lấy từ OSRM; ETA chưa xét giao thông trực tiếp. Mô hình
  routing hiện dùng driving graph cho cả xe máy và ô tô.
- Chỉ giới thiệu Kubernetes là kết quả triển khai thực tế khi cụm đã có workload
  chạy và có thể trình diễn bằng chứng.

## 1. Phân vai và chuẩn bị

| Thành viên | Phần trình bày | Màn hình phụ trách |
|---|---|---|
| **Quyền** | User, Driver, xác thực, vị trí, reservation | Tài xế B và admin |
| **Khánh** | Trip, Pricing, Saga, Kafka topics | Hành khách C và màn hình Kafka/DB |
| **Lương** | Matching, tìm lại tài xế, retry, deduplication, phục hồi | Hành khách A và terminal Matching |

Chuẩn bị trước:

- Hai hành khách **A, C**, một tài xế **B**, một admin.
- Chỉ để **B đủ điều kiện nhận chuyến** trong khu vực thử nghiệm.
- Điểm đón cách vị trí B dưới **5 km**, chọn đúng loại xe B đang sử dụng.
- Giữ cửa sổ tài xế hiển thị để trình duyệt tiếp tục cập nhật GPS.
- Nếu mô phỏng GPS bằng DevTools, nói rõ đây là vị trí mô phỏng; các lời gọi
  mạng, dữ liệu backend và sự kiện Kafka vẫn được xử lý thực tế.
- Mở sẵn frontend, terminal log và công cụ xem DB/Kafka.
- Không để chuyến đang hoạt động từ lần chạy trước.
- Dùng tài khoản demo, không hiển thị token, mật khẩu hoặc private key trên màn hình.

Quote có hạn **120 giây**, lời mời giữ tài xế thường **30 giây**. Bấm đặt/nhận
trước rồi giải thích để tránh hết hạn trong lúc nói.

Đề gợi ý giới thiệu 3–5 phút, demo 7–10 phút và vấn đáp khoảng 5 phút.
Nhóm nên diễn tập demo chính khoảng 10 phút; phần giải thích sâu và bảng kiểm
thử dùng cho vấn đáp. Thời gian các cảnh bên dưới là ước lượng để điều chỉnh.

## 2. Mở đầu và giới thiệu kiến trúc — khoảng 3 phút

**Quyền nói:**

> Nhóm em triển khai đề tài DS03, xây dựng hệ thống đặt xe theo kiến trúc
> microservices. Hệ thống gồm User, Driver, Trip, Pricing và Matching, chạy thành
> các tiến trình độc lập và có database riêng.
>
> Em phụ trách User và Driver. User xử lý đăng ký, đăng nhập, phân vai hành
> khách/tài xế, access token và refresh token. Driver quản lý hồ sơ, phương tiện,
> trạng thái nhận chuyến, vị trí và cơ chế giữ chỗ tài xế.

**Khánh nói:**

> Em phụ trách Trip, Pricing và triển khai các topic Kafka.
>
> Trip quản lý vòng đời chuyến và điều phối các bước Saga. Pricing tính báo giá
> từ tuyến đường thực tế. Những lời gọi cần kết quả trực tiếp dùng gRPC; các bước
> xử lý nền giữa Trip và Matching dùng Kafka.
>
> Mỗi service chỉ thao tác database của mình. Ví dụ, Trip gọi Driver bằng gRPC
> để xác nhận giữ chỗ, thay vì cập nhật trực tiếp bảng reservation của Driver.

**Lương nói:**

> Em phụ trách Matching bằng Python. Service nhận yêu cầu tìm tài xế qua Kafka,
> gọi Driver để tìm ứng viên và giữ chỗ, sau đó phát kết quả về Kafka.
>
> Phần em tập trung là tìm lại khi chưa có tài xế, xử lý sự kiện trùng, retry
> khi lỗi mạng, lưu tiến trình để phục hồi và giải phóng giữ chỗ khi yêu cầu bị hủy.

Nếu demo trên Kubernetes, mở:

```bash
kubectl -n rhds get pods -o wide
kubectl -n rhds get services
```

**Khánh bổ sung:**

> Các service được định danh bằng Kubernetes Service DNS. Việc tìm địa chỉ
> service không phụ thuộc IP cố định của từng Pod.

## 3. Đăng nhập, hồ sơ và tài xế online — khoảng 1 phút

**Thao tác:** Quyền đăng nhập tài xế B, mở hồ sơ và xe; dùng admin duyệt hồ sơ
nếu trình diễn onboarding, sau đó bật nhận chuyến và cho phép GPS.

**Quyền nói:**

> Tài khoản có vai trò DRIVER chưa tự động đủ điều kiện nhận chuyến. Driver
> phải được admin phê duyệt, có phương tiện đang hoạt động và bật nhận chuyến.
>
> Frontend gửi vị trí và heartbeat về Driver Service. Khi tìm tài xế, backend
> kiểm tra cả trạng thái tài khoản, loại xe, độ mới của vị trí và heartbeat.
>
> Với xác thực, mật khẩu được lưu bằng BCrypt. Access token dùng để gọi API;
> refresh token được xoay vòng khi cấp phiên mới và được thu hồi khi đăng xuất.

**Chỉ vào trạng thái online trên giao diện:**

> Như vậy trạng thái nhận chuyến được kiểm tra ở backend, chứ không chỉ là một
> nút bật trên giao diện.

## 4. Tìm địa chỉ, báo giá và tạo chuyến — khoảng 1 phút

**Thao tác:** Lương dùng hành khách A nhập điểm đón, chọn kết quả gợi ý; nhập
điểm đến, chọn kết quả; chọn loại xe và xem giá.

**Khánh nói:**

> Frontend dùng Leaflet và OpenStreetMap để hiển thị bản đồ. Gợi ý khi nhập địa
> chỉ hiện gọi Photon; Nominatim phục vụ các API tìm địa chỉ hoặc reverse geocoding riêng.
>
> Pricing gọi OSRM để lấy khoảng cách và thời gian dự kiến theo tuyến đường.
> ETA hiện chưa xét giao thông trực tiếp.
>
> Báo giá được tính và lưu tại backend, có mã quote, phiên bản giá và thời hạn
> 120 giây. Client không được tự gửi số tiền phải trả.

**Lương bấm đặt chuyến ngay. Khánh nói tiếp:**

> Trip gọi GetQuote qua gRPC để kiểm tra báo giá và chủ sở hữu. Sau đó Trip lưu
> chuyến ở trạng thái SEARCHING, đồng thời ghi sự kiện TripRequested vào outbox
> trong cùng transaction.
>
> API trả về chuyến vừa tạo; việc tìm tài xế tiếp tục bất đồng bộ.

## 5. Matching và tài xế nhận chuyến — khoảng 1 phút

**Thao tác:** Khi tài xế B thấy lời mời, Quyền bấm nhận ngay.

**Lương nói:**

> Matching nhận TripRequested từ topic ds03.trip.events.v1.
>
> Service kiểm tra schema, chống xử lý trùng và lưu tiến trình. Sau đó gọi
> FindNearbyDrivers qua gRPC. Driver Service lọc tài xế phù hợp và trả danh sách
> theo khoảng cách.
>
> Với ứng viên được chọn, Matching gọi ReserveDriver. Tìm thấy tài xế chưa đồng
> nghĩa đã giữ được tài xế; chỉ khi giữ chỗ thành công Matching mới phát
> DriverReserved lên ds03.matching.events.v1.

**Quyền nói:**

> ReserveDriver tạo reservation ở trạng thái HELD. Driver Service kiểm tra lại
> điều kiện và ràng buộc một tài xế không có hai reservation đang hoạt động.
>
> Khi em bấm nhận chuyến, Trip gọi ConfirmReservation. Driver chuyển reservation
> sang CONFIRMED, rồi Trip mới chuyển chuyến sang ACCEPTED.

**Khánh bổ sung:**

> Frontend tài xế hiện đọc các chuyến được gán bằng polling. Lời mời hiển thị
> dựa trên trạng thái Trip đã lưu.

### Bảng giao tiếp để đưa lên slide

| Bước | Giao tiếp |
|---|---|
| Tạo chuyến | FE → Trip bằng REST |
| Kiểm tra giá | Trip → Pricing: `GetQuote` |
| Yêu cầu tìm xe | Trip → Kafka: `TripRequested` |
| Tìm và giữ tài xế | Matching → Driver: `FindNearbyDrivers`, `ReserveDriver` |
| Trả kết quả ghép | Matching → Kafka: `DriverReserved` |
| Xác minh và gán lời mời | Trip → Driver: `GetReservation`, `GetDriver` |
| Xác nhận nhận chuyến | Trip → Driver: `ConfirmReservation` |

## 6. Đến điểm đón, bắt đầu và hoàn thành — khoảng 1 phút

**Thao tác:** Quyền lần lượt bấm đến điểm đón, bắt đầu chuyến và hoàn thành.

**Khánh nói:**

> Trip quản lý các trạng thái ACCEPTED → ARRIVED → IN_PROGRESS → COMPLETED.
> Backend kiểm tra người thực hiện và trạng thái hiện tại, nên không thể gọi
> tùy ý để bỏ qua bước.
>
> Các thao tác dùng expected_version và được lưu thành operation. HTTP 202 thể
> hiện đã tiếp nhận thao tác; frontend tiếp tục đọc operation để biết kết quả cuối.
>
> Khi hoàn thành, Trip gọi CalculateFinalFare. Theo quy tắc hiện tại, giá cuối
> giữ bằng báo giá đã chấp nhận. Sau đó Trip phát TripCompleted, PaymentRequested
> và giải phóng reservation.

**Chỉ vào giá cuối và trạng thái thanh toán:**

> Phần thanh toán hiện dừng ở trạng thái chờ và command đã phát. Nhóm chưa có
> Payment Service xử lý kết quả, nên em chưa trình diễn đây là một giao dịch
> thanh toán thành công.

## 7. Hai hành khách tranh một tài xế — khoảng 1–2 phút

Đây là kịch bản bắt buộc của DS03. Bảo đảm B đã rảnh và không có chuyến cũ đang tìm.

**Thao tác:** Lương mở A, Khánh mở C. Cả hai lấy quote còn hạn, cùng chọn loại
xe B đang chạy và điểm đón gần B.

**Lương nói:**

> Bây giờ hai hành khách sẽ đặt gần như đồng thời, trong khi khu vực chỉ có một
> tài xế đủ điều kiện.

**Đếm “3–2–1”, cả hai bấm đặt. Quyền nhận ngay lời mời thắng.**

**Quyền nói:**

> Kết quả mong đợi là chỉ một chuyến giữ được B. Chuyến còn lại tiếp tục tìm kiếm.
>
> Driver Service bảo vệ điều kiện này bằng khóa khi reserve và unique index cho
> reservation đang hoạt động. Vì vậy tính đúng đắn không phụ thuộc việc frontend
> có chặn nút hay không.

**Khánh mở Driver DB**, chạy truy vấn chỉ đọc:

```sql
SELECT driver_id, COUNT(*) AS active_count
FROM driver_reservation
WHERE status = 'CONFIRMED'
   OR (status = 'HELD' AND expires_at > now())
GROUP BY driver_id
HAVING COUNT(*) > 1;
```

**Khánh nói:**

> Truy vấn này tìm tài xế đang có hơn một reservation hoạt động. Kết quả đúng là
> không có dòng nào. Đây là bằng chứng dữ liệu cho yêu cầu một tài xế không đồng
> thời nhận hai chuyến.

**Lương nói:**

> Chuyến chưa có tài xế không thất bại ngay. Matching tìm lại sau khoảng 5 giây,
> trong tổng thời hạn 10 phút của yêu cầu.

**Chuyển cảnh:** Hủy chuyến đang chờ trước khi giải phóng tài xế của chuyến thắng,
để tránh nó tự nhận lại B trong lúc chuyển cảnh. Giữ chuyến thắng ở `ACCEPTED`
để dùng cho cảnh Saga tiếp theo.

## 8. Saga và lỗi thứ nhất: Driver dừng khi cần release — khoảng 1–2 phút

Dùng chuyến thắng đang ở `ACCEPTED` từ cảnh trước.

**Quyền tạm dừng toàn bộ Driver Pod:**

```bash
kubectl -n rhds scale deployment/driver-service --replicas=0
kubectl -n rhds wait --for=delete pod -l app=driver-service --timeout=90s
```

**Thao tác:** Hành khách của chuyến thắng bấm hủy.

**Khánh nói:**

> Trip đã tiếp nhận yêu cầu hủy, nhưng Driver Service đang dừng nên chưa thể
> hoàn tất bước giải phóng reservation.
>
> Đây là tình huống transaction đi qua nhiều service. Nhóm dùng Saga: lưu trạng
> thái và bước cần thực hiện trong database của Trip, sau đó gọi service bên ngoài.
>
> Khi chưa gọi được Driver, bước release vẫn còn chờ để retry. Hệ thống không
> coi một timeout là bằng chứng rằng thao tác bên kia chắc chắn chưa xảy ra.

**Mở Trip DB:** Chỉ vào chuyến `CANCELLED` và operation tương ứng có
`step = RELEASE`, `status = PENDING`. Trip đã hủy nhưng operation chưa hoàn tất
cho tới khi giải phóng reservation thành công.

**Quyền khôi phục Driver:** Dùng số replica tương ứng profile đang chạy. Ví dụ HA:

```bash
kubectl -n rhds scale deployment/driver-service --replicas=2
kubectl -n rhds rollout status deployment/driver-service --timeout=180s
```

Với profile `dev`, khôi phục bằng `--replicas=1`.

**Quyền nói:**

> Sau khi Driver trở lại, Trip tiếp tục bước release. Reservation chuyển sang
> RELEASED, operation hoàn tất và tài xế được giải phóng.

**Lương bổ sung:**

> Matching chỉ được giải phóng giữ chỗ HELD thuộc quyền của mình. Reservation
> đã CONFIRMED thuộc luồng điều phối của Trip.

Đây là cảnh chứng minh Saga và compensating action bằng dữ liệu thực tế.

## 9. Lỗi thứ hai: Matching dừng nhưng yêu cầu không mất — khoảng 1–2 phút

Bảo đảm các chuyến trước đã kết thúc và tài xế cập nhật lại vị trí/heartbeat.

**Lương dừng Matching trước khi hành khách đặt:**

```bash
kubectl -n rhds scale deployment/matching-service --replicas=0
kubectl -n rhds wait --for=delete pod -l app=matching-service --timeout=90s
```

**Thao tác:** Hành khách lấy quote mới và đặt chuyến.

**Lương nói:**

> Matching đang dừng nhưng Trip vẫn tiếp nhận yêu cầu. Chuyến ở SEARCHING, và
> TripRequested được lưu, phát sang Kafka.
>
> Hai service tách rời qua message queue nên người dùng không phải tạo lại yêu
> cầu chỉ vì Matching tạm thời không hoạt động.

**Khánh chỉ sự kiện trên Kafka và chuyến trong Trip DB.**

**Lương khôi phục Matching:**

```bash
kubectl -n rhds scale deployment/matching-service --replicas=1
kubectl -n rhds rollout status deployment/matching-service --timeout=180s
```

**Lương nói:**

> Sau khi khởi động lại, Matching tiếp tục đọc thông điệp chưa xử lý và tìm tài
> xế cho đúng chuyến đã tạo.
>
> Nếu service dừng sau khi đã nhận sự kiện, tiến trình còn được lưu trong các
> bảng inbox và matching attempts để phục hồi.

**Quyền nhận lời mời khi nó xuất hiện. Lương chỉ lại mã chuyến:**

> Ở đây chúng em giữ nguyên trip_id; hành khách không bấm đặt lại.

Khôi phục trước khi hết budget tìm 10 phút. Nếu đã hết deadline, kết quả hợp lệ
là `NO_DRIVER`, không trình bày trường hợp đó là yêu cầu còn tiếp tục tìm vô hạn.

## 10. Chống trùng, retry, DLQ và correlation — màn hình bằng chứng

Chuẩn bị sẵn event và kết quả kiểm thử để không mất thời gian tìm khi demo.

**Khánh nói:**

> Nhóm triển khai 4 topic nghiệp vụ và 5 topic DLQ. Mỗi consumer có consumer
> group phù hợp.
>
> event_type cho biết loại sự kiện; topic là kênh chứa các sự kiện. Ví dụ
> TripRequested và MatchingCancelled cùng nằm trên topic ds03.trip.events.v1.
>
> Mỗi event có event_id, correlation_id và trip_id để đối chiếu luồng xử lý giữa
> các service.

**Lương nói:**

> Kafka có thể giao lại thông điệp. Matching ghi nhận event_id đã xử lý để tránh
> chạy nghiệp vụ lần nữa.
>
> Với gRPC, nếu ReserveDriver đã commit nhưng phản hồi bị mất, Matching retry
> bằng cùng idempotency key. Driver trả lại kết quả ban đầu, thay vì tạo
> reservation mới.
>
> Nếu tài xế đã từ chối và hệ thống bắt đầu một lần thử nghiệp vụ khác thì đó
> là một thao tác mới, không phải retry của lời gọi cũ.

**Chỉ vào trường hợp message sai hoặc xử lý thất bại đã được kiểm thử:**

> Thông điệp lỗi được retry với backoff. Khi vượt số lần retry xử lý inbox, nó
> được chuyển sang DLQ để điều tra. Việc tìm tài xế lại mỗi 5 giây là cơ chế
> riêng, chịu giới hạn deadline 10 phút.

### Topic và consumer cần nắm

| Topic | Producer hiện có | Consumer hiện có |
|---|---|---|
| `ds03.trip.events.v1` | Trip | Matching lọc `TripRequested`, `MatchingCancelled` |
| `ds03.matching.events.v1` | Matching | Trip xử lý `DriverReserved`, `MatchingFailed` |
| `ds03.payment.commands.v1` | Trip phát `PaymentRequested` | Chưa có Payment Service |
| `ds03.payment.events.v1` | Chưa có Payment Service phát kết quả nghiệp vụ | Trip đã có consumer xử lý kết quả |

Năm topic DLQ đã khai báo:

```text
ds03.trip.events.v1.dlq.matching-v1
ds03.trip.events.v1.dlq.notification-v1
ds03.matching.events.v1.dlq.trip-matching-v1
ds03.payment.commands.v1.dlq.payment-v1
ds03.payment.events.v1.dlq.trip-payment-v1
```

Có topic chưa đồng nghĩa service producer/consumer tương ứng đã được triển khai.
Tạo DLQ cho Payment/Notification là chuẩn bị hạ tầng và contract, không phải
bằng chứng hai service này đã xử lý nghiệp vụ.

## 11. Đoạn kết — mỗi thành viên một câu

**Quyền:**

> Phần User và Driver bảo đảm danh tính, phân quyền, điều kiện online và tính
> duy nhất của reservation tài xế.

**Khánh:**

> Phần Trip và Pricing bảo đảm vòng đời chuyến, giá có nguồn xác thực, lưu
> operation và điều phối Saga; Kafka hỗ trợ giao tiếp bất đồng bộ.

**Lương:**

> Phần Matching xử lý tìm và giữ tài xế, tìm lại trong thời hạn cho phép, chống
> xử lý trùng và tiếp tục sau khi service khởi động lại.

**Khánh chốt phạm vi:**

> Những phần nhóm cần hoàn thiện tiếp là xử lý thanh toán mô phỏng đến kết quả
> cuối, chức năng thông báo đầy đủ và các đánh giá tải có số liệu.

## 12. Bằng chứng kiểm thử để bám đủ đề

Đề yêu cầu tối thiểu **8 test chức năng, 2 test đồng thời, 2 test lỗi/phục hồi,
2 test bảo mật/dữ liệu sai và 1 thử nghiệm hiệu năng**.

| Nhóm kiểm thử | Kịch bản nên chuẩn bị |
|---|---|
| Chức năng | Đăng ký, đăng nhập, hồ sơ/xe, admin duyệt, online/vị trí, quote, đặt/ghép xe, nhận/hoàn thành |
| Đồng thời 1 | Hai hành khách tranh một tài xế — demo trực tiếp ở trên |
| Đồng thời 2 | Cùng một hành khách đặt từ hai cửa sổ gần đồng thời; chỉ một chuyến được tạo thành công |
| Lỗi 1 | Driver dừng khi Saga cần release, khởi động lại và hoàn tất |
| Lỗi 2 | Matching dừng, Kafka giữ yêu cầu, khởi động lại và xử lý tiếp |
| Bảo mật 1 | Đăng ký công khai với role ADMIN bị từ chối |
| Bảo mật 2 | Hành khách/tài xế khác gọi thao tác lên chuyến không thuộc mình bị từ chối |
| Hiệu năng | Tạo tải với nhiều hành khách; ghi latency, throughput, tỷ lệ lỗi và số trường hợp tài xế bị gán trùng |

Mỗi ca kiểm thử nên ghi trạng thái trước/sau, ID chuyến/operation/event,
correlation ID và ảnh hoặc kết quả DB/log liên quan. Với test đồng thời thứ hai,
chuẩn bị cả hai cửa sổ ở màn hình có quote còn hạn trước khi đồng thời bấm đặt.

**Chỉ trình bày số liệu hoặc tuyên bố một ca đã PASS khi có kết quả chạy và bằng
chứng tương ứng.** Kịch bản này là kế hoạch demo, không phải báo cáo xác nhận mọi
ca đã được chạy trên cụm của nhóm.

## 13. Mã nguồn và tài liệu để chuẩn bị vấn đáp

| Thành viên | Các file cần nắm |
|---|---|
| Quyền | `src/BE/user-service/src/main/java/com/threecats/userservice/auth/service/AuthServiceImpl.java`, `RefreshSessionService.java` cùng thư mục; `src/BE/driver-service/src/main/java/com/threecats/driverservice/driver/service/DriverReservationService.java` |
| Khánh | `src/BE/trip-service/src/main/java/com/threecats/tripservice/service/TripService.java`; `worker/SagaWorker.java`, `worker/OutboxPublisherWorker.java`, `consumer/TripKafkaConsumer.java` trong package Trip; `src/BE/pricing-service/src/main/java/com/threecats/pricingservice/service/PricingCalculator.java` |
| Lương | `src/BE/matching-service/matching/workflow.py`, `runtime.py`, `db.py`, `driver.py`, `contracts.py` |

Tài liệu tham chiếu trong repo:

- [Quy định giao tiếp và nghiệp vụ](../ds03-api-contracts-v1/docs/CONTRACT.md).
- [Danh sách sự kiện Kafka](../ds03-api-contracts-v1/docs/KAFKA_EVENTS.md).
- [Các kịch bản nghiệm thu contract](../ds03-api-contracts-v1/docs/ACCEPTANCE_TESTS.md).
- [Luồng frontend và giới hạn hiện tại](../src/FE/README.md).
- [Triển khai Kubernetes](../deploy/k8s/README.md).

Theo đề bài, mỗi thành viên cần hiểu kiến trúc chung, giải thích phần mình phụ
trách và có bằng chứng đóng góp trên GitHub.
