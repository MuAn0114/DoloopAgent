# 이전 모델 학습 자료

현재 `main`의 추천 서비스는 외부 LLM과 RAG를 사용하며, 자체 LLM 학습 스크립트는 실행하지 않습니다. 이전 LlamaFactory 학습 코드와 설정은 GitHub의 `archive/pre-rag-cleanup-20261204` 브랜치에 보관되어 있습니다.

사용자가 만든 `training/runs/`, `training/results/`, `training/generated/`, `.llama_env314/`는 Git에서 관리하지 않으며 삭제하거나 초기화하지 않았습니다. 다른 컴퓨터에서 브랜치를 갱신하기 전에 로컬 학습 파일과 직접 수정한 코드를 백업하세요.

기존 LoRA 어댑터는 보관 브랜치의 `models/qwen25-lora-continued-1000/`에 보존되어 있습니다. 현재 `main`의 RAG 앱은 이 어댑터를 불러오지 않으며 Docker 빌드 컨텍스트에도 포함하지 않습니다. 기존 환경에서 `main`을 갱신하면 Git이 추적하던 로컬 어댑터 파일이 제거될 수 있으므로 보관할 로컬 파일은 미리 별도로 백업하세요.

이전 학습 코드를 별도 폴더에서 확인하려면 기존 프로젝트를 변경하지 않고 보관 브랜치를 별도로 복제할 수 있습니다.

```bash
git clone --branch archive/pre-rag-cleanup-20261204 --single-branch https://github.com/MuAn0114/DoloopAgent.git welfare-agent-archive
```
