# AKS 배포 (8개 Pod)

| # | Pod | 이미지 (Dockerfile 단계) | 비고 |
|---|---|---|---|
| 1 | n8n | `doloop-n8n` (공식 n8n 버전 고정 + 워크플로) | 매일 09:00 수집 호출. 공개하지 않음 |
| 2 | 공고 수집 (`ingestion`) | `doloop-collector` | 1개 유지 |
| 3 | 작업 큐 (`job-queue`) | `redis:7-alpine` + `doloop-relay` | 전달기는 사이드카 |
| 4 | 문서 처리 Worker | `doloop-worker` | 큐가 밀리면 늘림 |
| 5 | FastAPI (`api`) | `doloop-fastapi` | 유일한 외부 공개(애플리케이션 라우팅) |
| 6 | LangGraph RAG | `doloop-langgraph` | |
| 7 | 지원사업 DB | Azure Database for PostgreSQL 유연한 서버 | |
| 8 | 벡터 DB | Azure Database for PostgreSQL 유연한 서버 + pgvector | |

| 파일 | 내용 |
|---|---|
| `config.yaml` | 비밀이 아닌 설정(DB 주소 등) |
| `keyvault.yaml` | Key Vault → k8s Secret 동기화, ServiceAccount `doloop` |
| `pods.yaml` | 6개 Deployment, Service, Ingress |
| `db-init-job.yaml` | DB 스키마 초기화(배포 전 1회) |

아래 명령은 Azure CLI(`az`)와 `kubectl` 기준입니다. 변수는 한 번 정해 두고 같은 셸에서 이어서 실행합니다.

```bash
RG=doloop-rg; LOC=koreacentral; AKS=doloop-aks
KV=doloop-kv-$RANDOM            # Key Vault 이름은 Azure 전체에서 고유해야 한다
PG_PROGRAM=doloop-program-$RANDOM; PG_VECTOR=doloop-vector-$RANDOM
```

## 1. 이미지

GitHub Actions(`.github/workflows/ci.yml`)가 main에 들어온 커밋을 Docker Hub `muan0114/doloop-*`에 `:latest`와 `:<커밋 SHA>`로 올립니다. `kustomization.yaml`과 `db-init-job.yaml`이 이 주소를 씁니다. 따로 빌드할 필요가 없습니다.

- 운영에서는 `:latest` 대신 SHA 태그를 씁니다: `cd k8s && kustomize edit set image doloop-fastapi=docker.io/muan0114/doloop-fastapi:<sha>` (6개 모두).
- Docker Hub 저장소가 비공개라면 `imagePullSecrets`가 필요합니다. Azure Container Registry(ACR)로 옮길 때는 `az acr import`로 가져와 `az aks update --attach-acr <ACR>`로 붙이고, `newName`만 `<ACR>.azurecr.io/doloop-*`로 바꿉니다.

## 2. AKS와 Key Vault

```bash
az group create -n $RG -l $LOC
# 제어 영역은 Free 티어(무료), 노드 VM은 과금된다. worker·langgraph가 임베딩 모델을 메모리에 올리므로 8GB 노드 2대부터 시작한다.
az aks create -g $RG -n $AKS --tier free --node-count 2 --node-vm-size Standard_B2ms \
  --enable-oidc-issuer --enable-workload-identity \
  --enable-addons azure-keyvault-secrets-provider --enable-app-routing --generate-ssh-keys
az aks get-credentials -g $RG -n $AKS

az keyvault create -g $RG -n $KV -l $LOC --enable-rbac-authorization true
KV_ID=$(az keyvault show -n $KV --query id -o tsv)
# 내 계정이 비밀값을 넣을 수 있게 한다
az role assignment create --role "Key Vault Secrets Officer" --assignee $(az ad signed-in-user show --query id -o tsv) --scope $KV_ID

# Pod가 Key Vault를 읽을 관리 ID. ServiceAccount default/doloop 토큰으로만 쓸 수 있게 페더레이션한다.
az identity create -g $RG -n doloop-pods
CLIENT_ID=$(az identity show -g $RG -n doloop-pods --query clientId -o tsv)
az role assignment create --role "Key Vault Secrets User" --assignee-object-id $(az identity show -g $RG -n doloop-pods --query principalId -o tsv) \
  --assignee-principal-type ServicePrincipal --scope $KV_ID
az identity federated-credential create -g $RG --identity-name doloop-pods --name doloop-sa \
  --issuer $(az aks show -g $RG -n $AKS --query oidcIssuerProfile.issuerUrl -o tsv) \
  --subject system:serviceaccount:default:doloop --audience api://AzureADTokenExchange

# keyvault.yaml의 CHANGE-ME를 채운다(이름·ID일 뿐 비밀값은 아니다)
sed -i "s/CHANGE-ME-identity-client-id/$CLIENT_ID/; s/CHANGE-ME-keyvault-name/$KV/; s/CHANGE-ME-tenant-id/$(az account show --query tenantId -o tsv)/" k8s/keyvault.yaml
```

비밀값은 Key Vault에만 넣습니다. 채팅·파일·셸 기록에 남지 않게 `read -s`로 입력받습니다. 이름의 `_`는 `-`로 씁니다.

```bash
read -rsp 'program DB 비밀번호: ' PROGRAM_PW; echo
read -rsp 'vector DB 비밀번호: ' VECTOR_PW; echo
az keyvault secret set --vault-name $KV -n PROGRAM-DB-PASSWORD --value "$PROGRAM_PW" -o none
az keyvault secret set --vault-name $KV -n VECTOR-DB-PASSWORD --value "$VECTOR_PW" -o none
read -rsp '정부24 서비스키: ' V; echo; az keyvault secret set --vault-name $KV -n GOV24-SERVICE-KEY --value "$V" -o none
# 선택: Google 로그인(GOOGLE-CLIENT-ID, GOOGLE-CLIENT-SECRET), 외부 LLM(OPENAI-API-KEY)
# 넣었다면 pods.yaml의 api/langgraph에서 kv-google/kv-openai 주석 두 줄씩을 푼다.
```

Key Vault 값을 바꾸면 Pod를 재시작해야 반영됩니다(재시작 때 볼륨을 다시 마운트하며 Secret이 갱신됨): `kubectl rollout restart deploy`.

## 3. DB (유연한 서버 2대)

자세한 내용은 [azure-db/README.md](../azure-db/README.md)에 있습니다. 위에서 입력한 비밀번호를 그대로 관리자 비밀번호로 씁니다.

```bash
# 클러스터가 밖으로 나갈 때 쓰는 공용 IP만 DB 방화벽에서 허용한다
AKS_IP=$(az network public-ip show --ids $(az aks show -g $RG -n $AKS --query 'networkProfile.loadBalancerProfile.effectiveOutboundIPs[0].id' -o tsv) --query ipAddress -o tsv)
az postgres flexible-server create -g $RG -n $PG_PROGRAM -l $LOC --version 16 --tier Burstable --sku-name Standard_B1ms \
  --storage-size 32 --admin-user welfare --admin-password "$PROGRAM_PW" --database-name welfare --public-access $AKS_IP
az postgres flexible-server create -g $RG -n $PG_VECTOR -l $LOC --version 16 --tier Burstable --sku-name Standard_B1ms \
  --storage-size 32 --admin-user documents --admin-password "$VECTOR_PW" --database-name documents --public-access $AKS_IP
# pgvector는 허용 목록에 넣어야 CREATE EXTENSION vector가 된다
az postgres flexible-server parameter set -g $RG -s $PG_VECTOR -n azure.extensions --value VECTOR
unset PROGRAM_PW VECTOR_PW
sed -i "s/CHANGE-ME-program/$PG_PROGRAM/; s/CHANGE-ME-vector/$PG_VECTOR/" k8s/config.yaml
```

## 4. 도메인과 HTTPS

외부 공개는 애플리케이션 라우팅 애드온(관리형 NGINX)이 맡습니다. 인증서는 Key Vault에 두고 애드온이 가져옵니다.

```bash
# 인증서 가져오기(PFX). 또는 Key Vault에서 직접 발급한다.
az keyvault certificate import --vault-name $KV -n doloop-tls -f cert.pfx
az aks approuting update -g $RG -n $AKS --enable-kv --attach-kv $KV_ID
az keyvault certificate show --vault-name $KV -n doloop-tls --query id -o tsv   # pods.yaml 어노테이션에 넣는다
```

- `pods.yaml` Ingress의 `CHANGE-ME.example.com`(2곳)과 `CHANGE-ME-keyvault-certificate-uri`, `config.yaml`의 `GOOGLE_REDIRECT_URI`를 채웁니다.
- Google 로그인을 쓰면 Google Cloud 콘솔의 승인된 리디렉션 URI도 같은 주소로 바꿉니다.
- 배포 후 `kubectl get ingress api`의 ADDRESS(공용 IP)를 도메인 DNS의 A 레코드로 등록합니다.
- 도메인 없이 잠깐 확인만 할 때는 port-forward(6절)를 씁니다. HTTP로 공개하면 `SESSION_COOKIE_SECURE: "true"` 때문에 로그인이 유지되지 않습니다.

## 5. 배포

```bash
kubectl apply -f k8s/config.yaml -f k8s/keyvault.yaml
kubectl apply -f k8s/db-init-job.yaml && kubectl wait --for=condition=complete job/db-init --timeout=300s
kubectl apply -k k8s/
kubectl get pods -w
```

db-init이 실패하면 `kubectl describe pod -l job-name=db-init`에서 Key Vault 마운트 오류(권한·이름)를, `kubectl logs job/db-init`에서 DB 접속 오류(방화벽·비밀번호·VECTOR 허용)를 봅니다.

Key Vault를 쓰지 않고 시험할 때는 `keyvault.yaml`을 빼고 Secret을 직접 만들어도 됩니다(Pod의 `kv-*` 볼륨과 `serviceAccountName`도 지워야 합니다).

```bash
kubectl create secret generic doloop-db --from-literal=PROGRAM_DB_PASSWORD='...' --from-literal=VECTOR_DB_PASSWORD='...'
kubectl create secret generic doloop-gov24 --from-literal=GOV24_SERVICE_KEY='...'
```

## 6. 운영 접속 (외부 비공개)
```bash
kubectl port-forward svc/api 3000:3000   # http://localhost:3000/#/admin
kubectl port-forward svc/n8n 5678:5678   # http://localhost:5678
# 처음 한 번 이미지 안의 워크플로를 가져온다(비활성 상태로 들어감, 수동 실행 확인 후 활성화)
kubectl exec deploy/n8n -- n8n import:workflow --input=/opt/doloop/workflows/gov24_collection_preview.json
```

## 7. 비용 줄이기

```bash
az aks stop -g $RG -n $AKS                              # 노드 VM 과금 중지 (start로 재개)
az postgres flexible-server stop -g $RG -n $PG_PROGRAM  # 최대 7일 뒤 자동으로 다시 켜진다
az postgres flexible-server stop -g $RG -n $PG_VECTOR
az group delete -n $RG                                  # 전부 삭제
```

## 8. 자동 배포 (GitHub Actions)

main에 커밋이 들어오면 `.github/workflows/ci.yml`이 테스트 → 이미지 6개를 `:<커밋 SHA>`로 Docker Hub에 올림 → AKS 배포까지 합니다. 배포 단계는 다음 순서입니다.

1. 비밀번호 없이 Azure에 로그인(OIDC)
2. Secrets 값으로 `CHANGE-ME`를 채움(실행 안에서만, 저장소 파일은 그대로)
3. `db-init` 실행
4. `kubectl apply -k`
5. 모든 Deployment가 새 이미지로 뜰 때까지 대기

아래 Secrets가 하나라도 없으면 배포 단계만 건너뛰고(알림만 남김) 이미지는 그대로 올라갑니다.

### Azure: GitHub가 로그인할 관리 ID

GitHub의 main 브랜치 실행만 이 ID를 쓸 수 있게 페더레이션합니다. 권한은 이 AKS 클러스터 접속 하나뿐입니다(Key Vault 값은 읽지 못함).

```bash
az identity create -g $RG -n doloop-github
az identity federated-credential create -g $RG --identity-name doloop-github --name github-main \
  --issuer https://token.actions.githubusercontent.com \
  --subject repo:MuAn0114/DoloopAgent:ref:refs/heads/main --audience api://AzureADTokenExchange
az role assignment create --role "Azure Kubernetes Service Cluster User Role" \
  --assignee-object-id $(az identity show -g $RG -n doloop-github --query principalId -o tsv) \
  --assignee-principal-type ServicePrincipal --scope $(az aks show -g $RG -n $AKS --query id -o tsv)
az identity show -g $RG -n doloop-github --query clientId -o tsv   # → AZURE_CLIENT_ID
```

### GitHub: Settings → Secrets and variables → Actions → **Secrets**

공개 저장소라 실행 로그를 누구나 볼 수 있습니다. 비밀이 아닌 값도 Variables가 아니라 Secrets에 넣어 로그에서 `***`로 가립니다.

| Secret | 값 | 얻는 곳 |
|---|---|---|
| `AZURE_CLIENT_ID` | GitHub용 관리 ID의 클라이언트 ID | 위 마지막 명령 |
| `AZURE_TENANT_ID` | 테넌트 ID | `az account show --query tenantId -o tsv` |
| `AZURE_SUBSCRIPTION_ID` | 구독 ID | `az account show --query id -o tsv` |
| `AKS_RESOURCE_GROUP` | 리소스 그룹 이름 | `$RG` |
| `AKS_CLUSTER_NAME` | AKS 이름 | `$AKS` |
| `KEYVAULT_NAME` | Key Vault 이름 | `$KV` |
| `POD_IDENTITY_CLIENT_ID` | Pod용 관리 ID(`doloop-pods`)의 클라이언트 ID | 2절 `$CLIENT_ID` |
| `PROGRAM_DB_SERVER` | 지원사업 DB 서버 이름(`.postgres...` 앞부분만) | `$PG_PROGRAM` |
| `VECTOR_DB_SERVER` | 벡터 DB 서버 이름 | `$PG_VECTOR` |
| `APP_DOMAIN` (선택) | 도메인. 없으면 Ingress를 만들지 않고 port-forward로만 접속 | |
| `TLS_CERT_URI` (`APP_DOMAIN`을 쓰면 필수) | Key Vault 인증서 ID | 4절 |

- **AKS를 멈췄을 때:** `az aks stop`으로 멈춰 두면 그동안의 배포는 실패로 표시됩니다. 오래 멈출 거라면 `AKS_CLUSTER_NAME` Secret을 지워 두면 건너뜁니다.
- **로그인 실패:** 로그인 단계에서 `No subscriptions found`가 나면 `doloop-github`에 리소스 그룹 범위의 `Reader` 역할을 추가합니다.
- **되돌리기:** Actions에서 이전 커밋의 실행을 다시 실행(Re-run)하거나, `kubectl rollout undo deploy/<이름>`을 씁니다.
