# Triển khai Ride Hailing lên Kubernetes

Bộ cấu hình này triển khai frontend, User, Driver, Pricing, Trip, Matching,
Redis, Kafka và 5 cụm PostgreSQL. Kafka dùng Strimzi; PostgreSQL dùng
CloudNativePG. Chưa có Payment Service hoặc Notification Service trong repo;
topic cho chúng vẫn được tạo, nhưng thanh toán thật chưa được xử lý.

Các ví dụ bên dưới dùng **Bash trên Ubuntu 24.04/Linux**, chạy từ thư mục gốc
repo. Script `.sh` gọi Python 3 và chỉ dùng thư viện chuẩn; không cần PowerShell
hoặc PyYAML để build/render. Các script `.ps1` vẫn được giữ cho máy Windows.

Máy thực hiện bước build cần Docker và Buildx; máy render/triển khai cần Python 3,
kubectl và Helm. Có thể build trên máy riêng hoặc CI rồi push image lên registry,
không bắt buộc cài Docker lên tất cả worker Kubernetes.

## Kiến trúc và yêu cầu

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

| Thành phần | `dev` | `ha` |
|---|---|---|
| Mỗi cụm PostgreSQL | 1 instance | 3 instance, tách worker |
| Kafka | 1 broker/controller | 3 controller + 3 broker, tách worker trong mỗi pool |
| Topic | 3 partition, RF=1, min ISR=1 | 3 partition, RF=3, min ISR=2 |
| User/Driver/Pricing/Trip/FE | 1 replica | 2 replica, có PDB |
| Matching | 1 replica, Recreate | 1 replica, Recreate |
| Redis/token refresher | 1 replica | 1 replica |

PostgreSQL ở profile `ha` chờ xác nhận từ ít nhất 1 synchronous standby.
Nếu không còn standby đáp ứng, ghi sẽ chờ để ưu tiên độ bền dữ liệu.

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

Chọn profile trước khi tạo cụm dữ liệu. Hai profile phục vụ khởi tạo mới;
không apply `ha` đè lên Kafka `dev` đang có dữ liệu để coi đó là một quy trình
nâng cấp. Chuyển node roles và tăng topic replication factor cần kế hoạch
migration/reassignment riêng theo phiên bản Strimzi đang chạy.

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

## 3. Render theo thông số cụm với Ingress NGINX

Lấy tên StorageClass và IngressClass thực tế trước:

```bash
kubectl get storageclass
kubectl get ingressclass

bash deploy/k8s/scripts/render.sh \
  --registry docker.io/luongngocvu \
  --tag k8s-001 \
  --profile ha \
  --storage-class YOUR_STORAGE_CLASS \
  --domain ride.example.com \
  --ingress-class nginx
```

Registry đã điền theo Docker Hub của nhóm; ví dụ image là
`docker.io/luongngocvu/user-service:k8s-001`. Thay StorageClass và domain bằng giá
trị thực tế. Nếu IngressClass của
cụm có tên khác `nginx`, truyền tên đó qua `--ingress-class`. Dùng
cùng registry/tag đã build ở bước 2. Đổi `--profile dev` để thử với ít tài nguyên.
Với 1 controller bị taint và 2 worker, dùng `--profile lab`; file được sinh trong
`deploy/k8s/.rendered/lab/`.
Bỏ `--storage-class` nếu muốn dùng
StorageClass mặc định của cụm. StorageClass phải được chọn trước khi tạo PVC;
không sửa storageClass của PVC đã có bằng cách apply lại.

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

Kết quả nằm trong `deploy/k8s/.rendered/ha/`:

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
deploy/k8s/.rendered/validation-venv/bin/python deploy/k8s/scripts/validate.py --download-schemas --profile ha
```

Lần đầu cần Internet để tải schema chính thức. Những lần sau dùng cache.
Kiểm tra offline không thay thế admission/CEL, quyền RBAC hoặc khả năng cấp PVC
trên cụm thật. Có thể chạy `kubectl apply --dry-run=server -f <file>` từng giai
đoạn sau khi CRD tương ứng đã được cài.

## 4. Tạo Secret và triển khai theo thứ tự

```bash
bash deploy/k8s/scripts/new-secrets.sh
kubectl apply -f deploy/k8s/.rendered/ha/infra.yaml
kubectl -n rhds wait --for=condition=Ready clusters.postgresql.cnpg.io --all --timeout=900s
kubectl -n rhds wait --for=condition=Ready kafka/rhds-kafka --timeout=900s
kubectl -n rhds wait --for=condition=Ready kafkatopics.kafka.strimzi.io --all --timeout=300s
kubectl -n rhds wait --for=condition=Ready kafkausers.kafka.strimzi.io --all --timeout=300s
kubectl -n rhds rollout status deployment/service-token-refresher --timeout=300s

kubectl apply -f deploy/k8s/.rendered/ha/migrations.yaml
kubectl -n rhds wait --for=condition=Complete job/user-schema-v1 job/driver-schema-v1 job/pricing-schema-v1 job/trip-schema-v1 job/matching-schema-v1 --timeout=900s

kubectl apply -f deploy/k8s/.rendered/ha/apps.yaml
kubectl -n rhds rollout status deployment/user-service --timeout=600s
kubectl -n rhds rollout status deployment/driver-service --timeout=600s
kubectl -n rhds rollout status deployment/pricing-service --timeout=600s
kubectl -n rhds rollout status deployment/trip-service --timeout=600s
kubectl -n rhds rollout status deployment/matching-service --timeout=600s
kubectl -n rhds rollout status deployment/frontend --timeout=300s
```

Chỉ chuyển sang bước sau khi lệnh trước thành công. Nếu dùng `dev`, đổi đường
dẫn `.rendered/ha` thành `.rendered/dev`; nếu dùng `lab`, đổi thành `.rendered/lab`.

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
kubectl apply -f deploy/k8s/.rendered/ha/edge.yaml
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

Mở `http://localhost:5173`. Database Kubernetes mới không tự chứa các tài khoản
demo trong Docker hoặc dữ liệu Supabase. Đăng ký tài khoản mới hoặc lập kế hoạch
dump/restore dữ liệu trước khi chuyển môi trường; không tự động chuyển DB cũ.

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

### KafkaNodePool đã preferred nhưng Kafka Pod vẫn Pending

Nếu NodePool đã có `preferredDuringSchedulingIgnoredDuringExecution` và
`observedGeneration` đã cập nhật, nhưng Events vẫn báo
`didn't satisfy existing pods anti-affinity rules`, các Pod đang chạy có thể còn
giữ rule `required` từ cấu hình HA cũ. Scheduler vẫn xét hard anti-affinity của
Pod đang tồn tại; chỉ đổi NodePool chưa loại bỏ rule trên những Pod cũ.

Kiểm tra affinity thực tế và template mà Strimzi dùng để tạo lại Pod:

```bash
kubectl -n rhds get pods -l strimzi.io/name=rhds-kafka-kafka \
  -o jsonpath='{range .items[*]}{.metadata.name}{" => "}{.spec.affinity.podAntiAffinity}{"\n"}{end}'

kubectl -n rhds get strimzipodset \
  rhds-kafka-kafka-brokers rhds-kafka-kafka-nodes \
  -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{range .spec.pods[*]}{.metadata.name}{" => "}{.spec.affinity.podAntiAffinity}{"\n"}{end}{end}'
```

Chỉ thực hiện phục hồi dưới đây khi template của cả hai PodSet đã là
`preferred`, không còn `required`, và cụm đang bootstrap, chưa phục vụ nghiệp vụ.
Nếu template vẫn cũ, xem log Strimzi trước; không tự chỉnh spec của StrimziPodSet:

```bash
kubectl -n strimzi-system logs deployment/strimzi-cluster-operator --tail=150
```

Tình huống cụ thể có broker `0`, `1` Running, `2` Pending và controller `3`, `4`
Running, `5` Pending: tạo lại một broker đang giữ hard rule trước:

```bash
kubectl -n rhds delete pod rhds-kafka-kafka-brokers-0
kubectl -n rhds get pods -l strimzi.io/pool-name=kafka-brokers -w
```

StrimziPodSet controller tạo lại Pod cùng tên từ template mới và dùng PVC cũ.
Kiểm tra lại affinity trên Pod thực tế sau khi scheduler xếp lịch. Pod `2` vốn
Pending từ trước có thể vẫn mang `required`: nó chiếm node vừa được giải phóng
và lại chặn broker `0` mới dù template của PodSet đã là `preferred`.

Trong đúng trường hợp broker `0` đã `preferred`, broker `1` và `2` còn `required`,
và broker `0` bị Events báo `existing pods anti-affinity`, cần tạo lại broker `2`
để nó cũng nhận template mới. Bước này dành cho bootstrap chưa phục vụ nghiệp vụ,
giữ nguyên PVC và không tạo lại broker `1` cùng lúc:

```bash
kubectl -n rhds delete pod rhds-kafka-kafka-brokers-2
kubectl -n rhds get pods -l strimzi.io/pool-name=kafka-brokers -o wide
```

Nếu broker `2` đang CrashLoopBackOff, lấy log `--previous` trước khi tạo lại để
giữ bằng chứng. `Exit Code: 1` cùng lỗi
`waiting for the controller to acknowledge that we are caught up` xác định bước
startup bị lỗi là đồng bộ/đăng ký với controller. Nó chưa đủ để kết luận nguyên
nhân gốc là quorum, mạng, DNS hay TLS.

Nếu broker đã được schedule nhưng vẫn crash hoặc chưa Ready, lấy trạng thái và
log controller trước khi quyết định restart controller:

```bash
kubectl -n rhds get pods -l strimzi.io/name=rhds-kafka-kafka -o wide
kubectl -n rhds logs rhds-kafka-kafka-nodes-3 -c kafka --tail=150
kubectl -n rhds logs rhds-kafka-kafka-nodes-4 -c kafka --tail=150
```

Không chờ vô hạn broker Ready khi controller chưa hoạt động đúng. Đồng thời
không tự xóa thêm Pod đang chạy khi chưa xác nhận trạng thái controller và
affinity hiện tại. Các bước này là kiểm tra từng trạng thái, không phải chuỗi
lệnh để xóa liên tiếp mọi broker/controller.

Nếu đã kiểm tra controller và xác nhận controller `5` vẫn bị scheduling chặn
bởi hard anti-affinity của controller `3`, trong khi template mới đã `preferred`,
có thể tạo lại riêng controller `3` trong giai đoạn bootstrap:

```bash
kubectl -n rhds delete pod rhds-kafka-kafka-nodes-3
kubectl -n rhds get pods -l strimzi.io/pool-name=kafka-nodes -w
```

Đang chỉ có 2/3 controller hoạt động nên việc tạo lại một controller có thể làm
Kafka tạm thời mất quorum cho tới khi Pod trở lại. Đây là bước phục hồi bootstrap,
không phải quy trình bảo trì không gián đoạn cho hệ thống đang phục vụ người dùng.
Không xóa đồng thời controller `3` và `4`. Chờ cả `3`, `4`, `5` Ready; nếu không
phục hồi thì kiểm tra Pod/log operator trước mọi thao tác tiếp theo.

Khi các Pod đã Ready, chờ Strimzi hoàn tất reconciliation và tạo topic/user:

```bash
kubectl -n rhds wait --for=condition=Ready kafka/rhds-kafka --timeout=900s
kubectl -n rhds wait --for=condition=Ready kafkatopics.kafka.strimzi.io --all --timeout=300s
kubectl -n rhds wait --for=condition=Ready kafkausers.kafka.strimzi.io --all --timeout=300s
```

Đối với cụm đã có lưu lượng/dữ liệu quan trọng, cần quy trình bảo trì riêng;
Strimzi hỗ trợ yêu cầu rolling update bằng annotation trên từng Pod.
Tham khảo [quy tắc affinity Kubernetes](https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/)
và [manual rolling update của Strimzi](https://strimzi.io/docs/operators/1.3.1/deploying#proc-manual-rolling-update-pods-str).

## Cập nhật chữ ký RSA cho reservation gRPC

Build và push bằng cùng một tag mới cho `service-auth`, `driver-service`,
`matching-service` và `trip-service`. Nếu dùng script build và render cho toàn
bộ stack, truyền cùng tag mới vào cả hai script. Giữ profile và StorageClass
đang chạy trên cụm.

Apply `infra.yaml` rồi chờ `deployment/service-token-refresher` rollout xong.
Refresher dùng PVC hiện có để giữ khóa bền, sinh một cặp RSA riêng cho mỗi caller
và cập nhật ba Secret hiện có. Driver nhận hai public key. Matching và Trip
mount private key tương ứng ở `/run/service-token/idempotency-private.pem`.

Khi nâng cấp cụm đang chạy, thay image của Driver trước để nó nhận được cả
key cũ và key đã ký trong giai đoạn chuyển đổi. Ví dụ với tag `k8s-002`:

```bash
kubectl -n rhds set image deployment/driver-service \
  driver=docker.io/luongngocvu/driver-service:k8s-002
kubectl -n rhds rollout status deployment/driver-service --timeout=600s
```

Sau đó apply `apps.yaml` vừa render để cập nhật Matching, Trip và bật
`DRIVER_GRPC_REQUIRE_SIGNED_IDEMPOTENCY` trên Driver. Nếu cụm đang có lưu lượng,
thực hiện bước này trong thời gian bảo trì vì các Pod cũ có thể còn gửi UUID
thuần trong lúc rollout. Với cụm mới, triển khai theo thứ tự ở bước 4.

Các operation đang dở tiếp tục ký cùng UUID đã lưu. Driver vẫn dùng UUID đó
để tìm kết quả trong `driver_idempotency`, vì vậy không cần sửa DB hoặc xóa PVC.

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
