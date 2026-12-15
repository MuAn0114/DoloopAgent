# 문서 Worker와 작업 큐

현재 문서 작업은 PostgreSQL에 상태와 Outbox를 저장하고 Redis로 전달하며 별도 Worker가 처리합니다. 기존 큐를 새 구조로 안전하게 전환하는 방법, 실패 복구, 백업과 롤백은 [서비스 분리·Redis Outbox 안내](services-redis-outbox.md)를 확인하세요.

기존 LoRA 모델은 현재 추천 서비스에서 사용하지 않습니다. 이전 학습 자료는 GitHub `archive/pre-rag-cleanup-20261204` 브랜치에 있습니다.
