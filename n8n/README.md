# n8n 정부24 수집 요청

`workflows/gov24_collection_preview.json`은 비활성이며 Asia/Seoul 오전 9시입니다. `COLLECTOR_URL` 환경변수로 공고 수집 서비스(Compose 기본 `http://ingestion:3001`)를 호출합니다. 환경변수 접근을 허용하므로 n8n 편집 권한을 제한하고 n8n에 비밀키를 주입하지 마세요. 이전 워크플로의 `ingestion:3000` 주소는 새 포트와 다릅니다.

기존 활성 워크플로를 사용자가 직접 중지하고 새 JSON을 가져와 수동 실행한 뒤 활성화하세요. `doloop-n8n` 이미지(Dockerfile의 `n8n` 단계)에는 이 JSON이 `/opt/doloop/workflows/`에 들어 있어 `docker compose exec n8n n8n import:workflow --input=/opt/doloop/workflows/gov24_collection_preview.json`으로 가져올 수 있습니다. 자동으로 가져오지는 않습니다. DB Outbox 등록과 Redis·Worker 처리 완료는 서로 다릅니다. 각 API는 페이지당 100건, 최대 200페이지까지 조회하며 `partial`은 일부 API·페이지가 빠졌다는 뜻입니다. 기존 n8n 볼륨과 예약은 코드 변경만으로 수정되지 않습니다. 상세 전환·롤백은 [안내](../docs/services-redis-outbox.md)를 확인하세요.
