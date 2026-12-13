# EKS 배포 (8개 Pod)

| # | Pod | 이미지 (Dockerfile 단계) | 비고 |
|---|---|---|---|
| 1 | n8n | `doloop-n8n` (공식 n8n 버전 고정 + 워크플로) | 매일 09:00 수집 호출. 공개하지 않음 |
| 2 | 공고 수집 (`ingestion`) | `doloop-collector` | 1개 유지 |
| 3 | 작업 큐 (`job-queue`) | `redis:7-alpine` + `doloop-relay` | 전달기는 사이드카 |
| 4 | 문서 처리 Worker | `doloop-worker` | 큐가 밀리면 늘림 |
| 5 | FastAPI (`api`) | `doloop-fastapi` | 유일한 외부 공개(ALB) |
| 6 | LangGraph RAG | `doloop-langgraph` | |
| 7 | 지원사업 DB | RDS PostgreSQL | |
| 8 | 벡터 DB | RDS PostgreSQL + pgvector | |

## 1. 이미지 빌드·ECR 업로드
```bash
ECR=123456789012.dkr.ecr.ap-northeast-2.amazonaws.com
TAG=$(git rev-parse --short HEAD)
aws ecr get-login-password | docker login --username AWS --password-stdin $ECR
for t in n8n collector relay worker fastapi langgraph; do
  aws ecr describe-repositories --repository-names doloop-$t >/dev/null 2>&1 || aws ecr create-repository --repository-name doloop-$t
  docker build --target $t -t $ECR/doloop-$t:$TAG . && docker push $ECR/doloop-$t:$TAG
done
```
`k8s/kustomization.yaml`과 `k8s/db-init-job.yaml`의 ECR 주소·태그를 위 값으로 바꾼다.

## 2. RDS와 설정
- 지원사업 DB, 벡터 DB를 RDS PostgreSQL로 만들고 EKS 노드에서 5432로 접근 가능하게 보안 그룹을 연다.
- 벡터 DB는 초기화 때 `CREATE EXTENSION vector`를 실행하므로 RDS 마스터 계정(또는 `rds_superuser` 권한)으로 연결한다.
- `k8s/config.yaml`의 `CHANGE-ME` 값(RDS 엔드포인트)과 `pods.yaml`의 ACM 인증서 ARN을 채운다.
- RDS 생성·SSL·DB별 초기화 절차는 [rds/README.md](../rds/README.md)에 있다.

Secret은 파일로 저장하지 않고 직접 만든다. 각 Pod는 필요한 것만 받는다.
```bash
kubectl create secret generic doloop-db --from-literal=PROGRAM_DB_PASSWORD='...' --from-literal=VECTOR_DB_PASSWORD='...'
kubectl create secret generic doloop-gov24 --from-literal=GOV24_SERVICE_KEY='...'
kubectl create secret generic doloop-openai --from-literal=OPENAI_API_KEY='...'   # MODEL_PROVIDER=disabled면 생략 가능
kubectl create secret generic doloop-google --from-literal=GOOGLE_CLIENT_ID='...' --from-literal=GOOGLE_CLIENT_SECRET='...'   # Google 로그인을 쓸 때만
```

## 3. 배포
```bash
kubectl apply -f k8s/config.yaml
kubectl apply -f k8s/db-init-job.yaml && kubectl wait --for=condition=complete job/db-init --timeout=180s
kubectl apply -k k8s/
```

## 4. 운영 접속 (외부 비공개)
```bash
kubectl port-forward svc/api 3000:3000   # http://localhost:3000/#/admin
kubectl port-forward svc/n8n 5678:5678   # http://localhost:5678
# 처음 한 번 이미지 안의 워크플로를 가져온다(비활성 상태로 들어감, 수동 실행 확인 후 활성화)
kubectl exec deploy/n8n -- n8n import:workflow --input=/opt/doloop/workflows/gov24_collection_preview.json
```
