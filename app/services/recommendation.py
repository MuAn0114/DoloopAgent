"""사업 정보와 규칙 비교 결과를 응답용 추천 항목으로 조립한다."""

from app.domain.program import Program
from app.models import Profile, Recommendation
from app.services.eligibility import EligibilityEvaluator


class RecommendationService:
    """조건 비교기를 주입받아 여러 사업에 대한 결과를 생성한다."""
    def __init__(self, evaluator: EligibilityEvaluator):
        self.evaluator = evaluator

    def evaluate(self, profile: Profile, programs: list[Program]) -> list[Recommendation]:
        """사용자와 후보 목록을 받아 설명이 아직 비어 있는 추천 목록을 만든다."""
        results = []
        for p in programs:
            status, findings = self.evaluator.evaluate(profile, p)
            results.append(Recommendation(
                id=p.id, title=p.title, status=status, reasons=findings,
                benefit=p.benefit, apply_period=p.apply_period,
                source_url=p.source_url, collected_at=p.collected_at, updated_at=p.updated_at,
                freshness='확인 불가: 가상 데이터',
                missing_information=[f.field for f in findings if f.status == 'unknown'],
                explanation='',
            ))
        return results
