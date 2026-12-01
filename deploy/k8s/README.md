# Triển khai DS03 lên Kubernetes

Bộ cấu hình này triển khai frontend, User, Driver, Pricing, Trip, Matching,
Redis, Kafka và 5 cụm PostgreSQL. Strimzi quản lý Kafka, CloudNativePG quản
lý PostgreSQL và Ingress NGINX đưa request web vào frontend. Payment và
Notification hiện có giao kèo Kafka để tích hợp tiếp. Để chạy trên máy cá
nhân, xem [README Docker Compose](../README.md).

Các ví dụ bên dưới dùng **Bash trên Ubuntu 24.04/Linux**, chạy từ thư mục gốc
repo. Script `.sh` gọi Python 3 và chỉ dùng thư viện chuẩn; không cần PowerShell
hoặc PyYAML để build/render. Các script `.ps1` vẫn được giữ cho máy Windows.

Máy thực hiện bước build cần Docker và Buildx. Máy render và triển khai cần
Python 3, kubectl và Helm. Có thể build trên máy riêng hoặc CI rồi push image
lên registry để các worker kéo image.

## Kiến trúc và điều kiện

- Operator ở namespace riêng: `cnpg-system`, `strimzi-system`.
- Workload, Kafka, PostgreSQL và Secret ở `rhds`. Cùng namespace giúp dùng trực
  tiếp Secret do operator sinh; không cần sao chép mật khẩu/CA sang namespace khác.
- Mọi Service nghiệp vụ, DB, Kafka và Redis đều chỉ dùng mạng nội bộ.
- Ingress NGINX nhận HTTPS, chuyển vào frontend Nginx. Frontend Nginx giữ nguyên đường dẫn
  `/backend/{user|driver|pricing|trip}/...` mà frontend hiện dùng.
- CNI cần hỗ trợ NetworkPolicy. Backend HTTP chỉ nhận từ frontend; Driver gRPC
  chỉ nhận từ Trip/Matching; User gRPC nhận từ Driver; Pricing gRPC nhận từ Trip.
- Cần CSI StorageClass có dynamic provisioning, hỗ trợ quyền ghi qua `fsGroup`
  và phù hợp việc gắn lại volume khi Pod chuyển node. Không dùng hostPath để giả
  lập HA giữa các VM. Kiểm tra topology/zone và `WaitForFirstConsumer` của storage.
- Các image ứng dụng phải có trên registry mà mọi worker truy cập được.
  Nếu registry private, tạo registry Secret trong namespace ứng dụng rồi truyền
  `--image-pull-secret <tên-secret>` cho Render; không commit registry credentials.

Manifest dùng API Strimzi `kafka.strimzi.io/v1`, Kafka 4.3.1 và CloudNativePG v1.
Bộ schema kiểm tra được ghim theo Strimzi 1.3.1, CloudNativePG 1.30.2,
và Kubernetes 1.34. Ingress dùng API chuẩn `networking.k8s.io/v1`.
Xác nhận phiên bản Kubernetes của cụm trước
khi cài operator; CloudNativePG 1.30 hỗ trợ Kubernetes 1.34–1.36.

## Chọn profile

| Thành phần | `dev` | `lab` | `ha` |
| --- | --- | --- | --- |
| Mỗi cụm PostgreSQL | 1 instance | 3 instance, ưu tiên khác worker | 3 instance, tách worker |
| Kafka | 1 node kiêm broker và controller | 3 controller + 3 broker, ưu tiên khác worker trong mỗi pool | 3 controller + 3 broker, tách worker trong mỗi pool |
| Topic | 3 partition, RF 1, min ISR 1 | 3 partition, RF 3, min ISR 2 | 3 partition, RF 3, min ISR 2 |
| User, Driver, Pricing, Trip, frontend | 1 replica | 2 replica, có PDB | 2 replica, có PDB |
| Matching | 1 replica, Recreate | 1 replica, Recreate | 1 replica, Recreate |
| Redis, token refresher | 1 replica mỗi workload | 1 replica mỗi workload | 1 replica mỗi workload |

PostgreSQL ở `lab` và `ha` chờ ít nhất một standby đồng bộ xác nhận.
Ghi dữ liệu có thể chờ khi mất standby đủ điều kiện.

`ha` cần ít nhất 3 worker có thể schedule workload và đủ tài nguyên. Một control
plane còn taint `NoSchedule` không được tính là worker khả dụng. Chỉ riêng
15 PostgreSQL Pod và 6 Kafka Pod đã request khoảng 8 GiB RAM; cộng ứng dụng,
operator, hệ thống và khoảng trống cho rollout thường cần nhiều hơn đáng kể.
Đây là cấu hình bắt đầu để đo tải, không phải cam kết capacity.

Nếu cụm có **1 controller + 2 worker**, dùng `--profile lab`. Profile này kế thừa
`ha`, giữ 3 PostgreSQL instance/cụm, 3 Kafka controller, 3 broker, RF=3 và min ISR=2,
nhưng đổi anti-affinity thành `preferred` để nhiều replica có thể cùng worker.
Nó không mở taint của control plane và không bảo đảm HA khi mất một worker.
Vẫn cần đủ CPU/RAM và storage cho tất cả Pod. Muốn cách ly replica theo node
như profile `ha`, thêm worker thứ ba.

Chọn profile trước khi tạo cụm dữ liệu. Để chuyển Kafka đang có dữ liệu từ
`dev` sang một profile nhiều node, lập kế hoạch migration và phân bổ lại
bản sao topic theo phiên bản Strimzi đang chạy.

`lab` chỉ nới scheduling so với `ha`, giữ nguyên tên resource, vai trò, số replica
và PVC. Nó phù hợp xử lý trường hợp `ha` đang Pending trên cụm chỉ có 2 worker;
không cần chuyển cụm Kafka đó sang `dev` hoặc xóa dữ liệu.

Matching dùng session advisory lock độc quyền trên DB nên chưa bật HPA hoặc
nhiều replica. Trip cũng có worker giữ session advisory lock: giữ kết nối trực
tiếp DB; không đặt transaction-mode PgBouncer trước các kết nối này.

## 1. Xác nhận cụm và cài operator

Chạy từ thư mục gốc repo. Các lệnh trong tài liệu sẽ thay đổi cụm hiện tại;
script Render chỉ tạo file và không kết nối Kubernetes API.

```bash
kubectl config current-context
kubectl version
kubectl get nodes
kubectl get storageclass
kubectl apply -f deploy/k8s/platform/namespace.yaml
```

Nếu cụm đã có operator phù hợp thì dùng operator hiện có. Nếu chưa:

```bash
kubectl apply --server-side -f https://raw.githubusercontent.com/cloudnative-pg/cloudnative-pg/release-1.30/releases/cnpg-1.30.2.yaml
kubectl -n cnpg-system rollout status deployment/cnpg-controller-manager --timeout=300s

helm repo add strimzi https://strimzi.io/charts/
helm repo update
helm upgrade --install strimzi strimzi/strimzi-kafka-operator --version 1.3.1 --namespace strimzi-system --create-namespace --values deploy/k8s/platform/strimzi-values.yaml --wait --timeout 5m

kubectl wait --for=condition=Established crd/clusters.postgresql.cnpg.io --timeout=120s
kubectl wait --for=condition=Established crd/kafkas.kafka.strimzi.io --timeout=120s
```

Nếu đổi namespace khỏi `rhds`, sửa cả `watchNamespaces` trong Helm values trước
khi cài Strimzi. Không cài hai operator cùng quản lý một Kafka resource.

Sử dụng Ingress NGINX Controller đã có trên cụm. Lấy tên IngressClass bằng
`kubectl get ingressclass`; thông thường là `nginx`. Controller cần hoạt động
và có đường nhận traffic HTTP/HTTPS từ bên ngoài trước bước mở HTTPS.

## 2. Build và push image

Registry của nhóm là **`docker.io/luongngocvu`** trên Docker Hub. Đăng nhập trước
khi push image. Tag phải mới cho mỗi lần thay code; không tái dùng một tag đang
chạy vì manifest dùng `imagePullPolicy: IfNotPresent`.

```bash
docker buildx version
docker login docker.io --username luongngocvu

bash deploy/k8s/scripts/build-images.sh \
  --registry docker.io/luongngocvu \
  --tag k8s-001 \
  --push
```

Script build 7 image từ Dockerfile có sẵn. Mặc định `linux/amd64`; đổi
`--platform linux/arm64` nếu worker ARM. Với cụm khác kiến trúc hỗn hợp, dùng
buildx builder hỗ trợ multi-platform và truyền `--platform linux/amd64,linux/arm64`
cùng `--push`. Bỏ `--push` để chỉ build/load vào Docker của máy build; các worker
khác chưa truy cập được image đó cho tới khi bạn push lên registry.

Registry mặc định của cả script Bash/Python và PowerShell là
`docker.io/luongngocvu`; vẫn có thể ghi đè bằng `--registry`/`-Registry`.

## 3. Render cấu hình cho cụm

Lấy tên StorageClass và IngressClass thực tế trước. Ví dụ dùng `lab` cho
cụm có một control plane và hai worker:

```bash
kubectl get storageclass
kubectl get ingressclass

PROFILE=lab
RENDER_DIR="deploy/k8s/.rendered/$PROFILE"

bash deploy/k8s/scripts/render.sh \
  --registry docker.io/luongngocvu \
  --tag k8s-001 \
  --profile "$PROFILE" \
  --storage-class YOUR_STORAGE_CLASS \
  --domain ride.example.com \
  --ingress-class nginx
```

Thay StorageClass, domain và IngressClass bằng giá trị thực tế. Dùng cùng
registry và tag đã build ở bước 2. Đặt `PROFILE=dev` cho cụm cài thử nhỏ hoặc
`PROFILE=ha` khi đáp ứng các điều kiện trên. Bỏ `--storage-class` nếu dùng
StorageClass mặc định của cụm. Chọn StorageClass trước khi tạo PVC.

Luồng truy cập sau khi triển khai:

```text
Trình duyệt → Ingress NGINX → frontend:80
                              ├─ /                      → giao diện
                              ├─ /backend/user/...      → user-service:8082
                              ├─ /backend/driver/...    → driver-service:8081
                              ├─ /backend/pricing/...   → pricing-service:8083
                              └─ /backend/trip/...      → trip-service:8080
```

Ingress chuyển toàn bộ đường dẫn `/` vào frontend và giữ nguyên URI; frontend
Nginx xử lý proxy `/backend/...`. Không thêm annotation `rewrite-target` cho
Ingress này. `--domain` được dùng cho cả host routing và TLS; bước 5 tạo Secret
`rhds-web-tls` trong cùng namespace. Render chỉ sinh file, chưa mở endpoint.

`--image-pull-secret` áp dụng cho Deployment và migration Job, gồm cả token refresher.
Secret phải tồn tại trong namespace đó trước khi các Pod bắt đầu pull image.

Kết quả nằm trong `$RENDER_DIR`.

- `infra.yaml`: PostgreSQL, Kafka, đủ 9 topic, Kafka users, Redis và token refresher.
- `migrations.yaml`: SQL ConfigMap và 5 migration Jobs.
- `apps.yaml`: ứng dụng, Services, probes và NetworkPolicies.
- `edge.yaml`: Ingress NGINX, host/domain, TLS và redirect HTTP sang HTTPS.

Các file render được ignore trong Git. Script dùng `LoadRestrictionsNone` vì
ConfigMap đọc SQL/Nginx từ chính các file chuẩn của repo ở thư mục khác; chỉ
render từ checkout bạn tin cậy.

Có thể kiểm tra offline trước khi dùng Kubernetes API:

```bash
# Nếu máy chưa có Python/venv: sudo apt install python3 python3-venv
python3 -m venv deploy/k8s/.rendered/validation-venv
deploy/k8s/.rendered/validation-venv/bin/python -m pip install -r deploy/k8s/requirements-validation.txt
deploy/k8s/.rendered/validation-venv/bin/python deploy/k8s/scripts/validate.py --download-schemas --profile "$PROFILE"
```

Lần đầu cần Internet để tải schema chính thức. Những lần sau dùng cache.
Kiểm tra offline không thay thế admission/CEL, quyền RBAC hoặc khả năng cấp PVC
trên cụm thật. Có thể chạy `kubectl apply --dry-run=server -f <file>` từng giai
đoạn sau khi CRD tương ứng đã được cài.

## 4. Tạo Secret và triển khai theo thứ tự

Dùng `RENDER_DIR` ở bước 3. Khi mở terminal khác, đặt lại biến này về đúng
thư mục render của profile đã chọn.

```bash
bash deploy/k8s/scripts/new-secrets.sh
kubectl apply -f "$RENDER_DIR/infra.yaml"
kubectl -n rhds wait --for=condition=Ready clusters.postgresql.cnpg.io --all --timeout=900s
kubectl -n rhds wait --for=condition=Ready kafka/rhds-kafka --timeout=900s
kubectl -n rhds wait --for=condition=Ready kafkatopics.kafka.strimzi.io --all --timeout=300s
kubectl -n rhds wait --for=condition=Ready kafkausers.kafka.strimzi.io --all --timeout=300s
kubectl -n rhds rollout status deployment/service-token-refresher --timeout=300s

kubectl apply -f "$RENDER_DIR/migrations.yaml"
kubectl -n rhds wait --for=condition=Complete job/user-schema-v1 job/driver-schema-v1 job/pricing-schema-v1 job/trip-schema-v1 job/matching-schema-v1 --timeout=900s

kubectl apply -f "$RENDER_DIR/apps.yaml"
kubectl -n rhds rollout status deployment/user-service --timeout=600s
kubectl -n rhds rollout status deployment/driver-service --timeout=600s
kubectl -n rhds rollout status deployment/pricing-service --timeout=600s
kubectl -n rhds rollout status deployment/trip-service --timeout=600s
kubectl -n rhds rollout status deployment/matching-service --timeout=600s
kubectl -n rhds rollout status deployment/frontend --timeout=300s
```

Chỉ chuyển sang bước sau khi lệnh trước thành công. Nếu bước chờ `Ready` hoặc
`Complete` hết thời gian, dùng `kubectl describe` và `kubectl logs` để
kiểm tra tài nguyên tương ứng trước khi tiếp tục.

CloudNativePG tự tạo password riêng và Secret `<service>-pg-app` cho mỗi DB;
ứng dụng kết nối `<service>-pg-rw` với TLS `verify-full` và CA của cụm đó.
Không dùng account postgres/superuser trong ứng dụng. JWT Secret được sinh ngẫu
nhiên và giữ nguyên nếu chạy lại New-Secrets. Không có mật khẩu thật trong Git.

User dùng DDL riêng và `ddl-auto=validate`; các service khác cũng không tự sửa
schema lúc startup. Trip Job chỉ lấy phần schema từ SQL cũ, bỏ chuyến mẫu.
Matching chạy `python -m matching init-db` bằng Job riêng.

Các Job `*-schema-v1` phục vụ bootstrap ban đầu. Khi nâng schema, tạo migration
mới và tăng tên/version Job; đổi ConfigMap của Job đã hoàn thành không làm nó
chạy lại. `create_all` của Matching cũng không tự ALTER bảng đã có; cần viết
migration khi thêm/thay cột.

## 5. Mở HTTPS và kiểm tra

Tạo certificate hợp lệ cho domain và Secret ở namespace ứng dụng, ví dụ từ
certificate do nhóm quản lý hoặc cert-manager:

```bash
kubectl -n rhds create secret tls rhds-web-tls --cert=fullchain.pem --key=privkey.pem
kubectl apply -f "$RENDER_DIR/edge.yaml"
kubectl -n rhds get ingress rhds-web
kubectl -n rhds describe ingress rhds-web
```

Trỏ DNS domain tới địa chỉ bên ngoài của Ingress NGINX Controller. Với cụm VM,
địa chỉ này tùy cách controller đang được expose (LoadBalancer hoặc NodePort).
HTTPS cần thiết để trình duyệt cho phép GPS của driver trên domain từ xa.
Trước khi mở Ingress, có thể thử trên máy local:

```bash
kubectl -n rhds port-forward service/frontend 5173:80
```

Mở [localhost:5173](http://localhost:5173/). Database Kubernetes mới khởi
tạo schema riêng. Đăng ký tài khoản trên môi trường đang thử hoặc lập kế
hoạch dump/restore khi cần chuyển dữ liệu. Dùng tài khoản quản trị đã được cấp
vai trò để duyệt hồ sơ tài xế.

Kiểm tra: đăng ký/đăng nhập → tạo driver và xe → admin duyệt → driver bật nhận
chuyến/GPS → passenger đặt → driver nhận/đến/bắt đầu/hoàn thành. Kiểm tra thêm
driver online muộn trong thời hạn tìm 10 phút, hủy và đặt lại cùng hành trình,
restart Matching/Trip, và theo dõi outbox/inbox cùng consumer lag.

## Khắc phục lỗi bootstrap trên cụm 1 controller + 2 worker

Ba lỗi có thể xuất hiện đồng thời:

| Triệu chứng | Nguyên nhân | Hướng xử lý |
|---|---|---|
| Initdb `ImagePullBackOff`, báo PostgreSQL `17.12: not found` | Tag thiếu flavor/OS | Bản sửa dùng `ghcr.io/cloudnative-pg/postgresql:17.12-standard-trixie` cho cả 5 cụm |
| Token refresher pull `ghcr.io/my-team/rhds/service-auth` | Đã apply file render mẫu/cũ | Render lại với `docker.io/luongngocvu`, rồi apply lại infra |
| Kafka `Pending`, báo taint và anti-affinity | HA cần 3 worker, thực tế chỉ có 2 worker khả dụng | Dùng `lab` hoặc bổ sung worker thứ ba |

Đồng bộ bản code đã sửa sang máy triển khai trước. File `.rendered/` bị ignore
trong Git nên không tự đổi theo source; phải render lại. Không xóa PVC hoặc
đổi sang profile `dev` để chữa các lỗi này.

Trên máy build có Docker/Buildx, xác nhận image của nhóm có thể truy cập:

```bash
docker buildx imagetools inspect docker.io/luongngocvu/service-auth:k8s-001
```

Nếu image chưa được push, build/push từ thư mục gốc repo trên máy build:

```bash
docker login docker.io --username luongngocvu
docker buildx build --platform linux/amd64 \
  --tag docker.io/luongngocvu/service-auth:k8s-001 \
  --file deploy/local-auth/Dockerfile --push deploy/local-auth
```

Nếu repository private, bảo đảm đã có imagePullSecret trong `rhds` và truyền
`--image-pull-secret <tên-secret>` khi render.

Trên controller, giữ nguyên StorageClass đã dùng cho PVC hiện có:

```bash
STORAGE_CLASS="$(kubectl -n rhds get pvc driver-pg-1 -o jsonpath='{.spec.storageClassName}')"
bash deploy/k8s/scripts/render.sh \
  --registry docker.io/luongngocvu --tag k8s-001 --profile lab \
  --storage-class "$STORAGE_CLASS" --domain YOUR_DOMAIN --ingress-class nginx

kubectl apply -f deploy/k8s/.rendered/lab/infra.yaml
kubectl -n rhds get clusters.postgresql.cnpg.io \
  -o custom-columns=NAME:.metadata.name,IMAGE:.spec.imageName,INSTANCES:.spec.instances
kubectl -n rhds get deployment service-token-refresher \
  -o jsonpath='{.spec.template.spec.containers[0].image}'
```

Thay `YOUR_DOMAIN` và tag bằng giá trị thực tế đã dùng. Profile `lab` giữ nguyên
Kafka node pools và số replica đang chạy; chỉ giảm ràng buộc phân bố theo node.

Job initdb đã tạo có thể vẫn tham chiếu image sai vì Pod template của Job là
immutable. Sau khi Cluster đã nhận image mới, chỉ tạo lại những Job còn mang
đúng tag sai sau đây; giữ nguyên PVC:

```bash
for service in user driver pricing trip matching; do
  job="$service-pg-1-initdb"
  if ! image="$(kubectl -n rhds get job "$job" --ignore-not-found \
    -o jsonpath='{.spec.template.spec.containers[0].image}')"; then
    break
  fi
  if [ "$image" = 'ghcr.io/cloudnative-pg/postgresql:17.12' ]; then
    kubectl -n rhds delete job "$job" || break
  fi
done
```

CloudNativePG sẽ reconcile lại bootstrap. Theo dõi đến khi infra sẵn sàng rồi
mới chạy migration và ứng dụng:

```bash
kubectl -n rhds get pods -o wide
kubectl -n rhds get events --sort-by=.lastTimestamp
kubectl -n rhds wait --for=condition=Ready clusters.postgresql.cnpg.io --all --timeout=900s
kubectl -n rhds wait --for=condition=Ready kafka/rhds-kafka --timeout=900s
kubectl -n rhds rollout status deployment/service-token-refresher --timeout=300s
```

Sau đó tiếp tục bước 4 với đường dẫn `.rendered/lab/migrations.yaml` và
`.rendered/lab/apps.yaml`. Nếu có Pod Pending mới, đọc event mới nhất để phân
biệt thiếu tài nguyên, volume topology hay ràng buộc scheduling còn lại.

### Kafka chưa sẵn sàng

```bash
kubectl -n rhds get kafka,kafkanodepool,kafkatopic,kafkauser
kubectl -n rhds get pods -l strimzi.io/cluster=rhds-kafka -o wide
kubectl -n rhds get pvc
kubectl -n rhds get events --sort-by=.lastTimestamp
```

Với Pod `Pending`, dùng `kubectl -n rhds describe pod TEN_POD` để đọc lý do
scheduling và sự kiện gắn volume. Với Pod khởi động lại, dùng
`kubectl -n rhds logs TEN_POD --previous` để đọc log lần chạy trước. Ở
`lab` và `ha`, phân vùng cần ít nhất hai bản sao đồng bộ để nhận ghi với
`acks=all`. Tiếp tục migration và rollout sau khi các bước chờ ở mục 4
đều thành công.

## Giới hạn cần biết

- Token refresher là cơ chế dành cho cụm đồ án, tái sử dụng RS256 contract đang
  có. Một Pod giữ private key trong PVC, gia hạn token mỗi 60 giây và chỉ có
  quyền PATCH 3 Secret đã khai báo. Backend mount cả thư mục Secret để nhận
  cập nhật; không dùng subPath cho token. Không xóa PVC signing key khi rollout.
  Nếu chủ động đổi signing key/issuer, restart Driver sau khi Secret được cập nhật.
- Kafka và PostgreSQL có TLS. HTTP/gRPC giữa các backend vẫn dùng mạng nội bộ
  với NetworkPolicy; đây chưa phải cấu hình mTLS hay identity service cho production.
  Matching giữ `DEMO_MODE=true` để dùng token-file với Driver plaintext theo code.
- Password DB/Kafka và JWT lấy qua environment chỉ thay đổi khi Pod được tạo lại;
  khi chủ động rotate các Secret này, rollout service liên quan. Token Driver
  được đọc từ file nên tự nhận bản gia hạn, không cần rollout mỗi phút.
- `ha` tăng replica cho DB/Kafka, nhưng Redis, token refresher và Matching vẫn
  một instance. PDB hỗ trợ bảo trì tự nguyện, không bảo đảm chống mọi sự cố node.
- Chưa cấu hình object storage backup/PITR vì chưa có bucket/credentials của cụm.
  Phải bổ sung Barman Cloud Plugin, lịch backup và kiểm thử restore trước khi
  lưu dữ liệu cần bảo toàn. Replication không thay thế backup.
- Leaflet/OpenStreetMap và các API Photon, Nominatim, OSRM vẫn gọi bên ngoài;
  cụm và trình duyệt cần DNS/Internet. Chưa triển khai các nhà cung cấp bản đồ
  thành workload tự host.
- NetworkPolicy cần CNI thực thi; nếu CNI không hỗ trợ thì các policy không tạo
  ra giới hạn truy cập thực tế. Không mở NodePort/LoadBalancer cho DB hoặc gRPC.

Tài liệu chính thức: [Strimzi](https://strimzi.io/docs/operators/1.3.1/deploying),
[CloudNativePG](https://cloudnative-pg.io/docs/1.30/),
[Ingress NGINX TLS](https://kubernetes.github.io/ingress-nginx/user-guide/tls/).
