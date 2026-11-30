from app.domain.program import Program
from app.models import Profile, Recommendation
from app.services.eligibility import EligibilityEvaluator


class RecommendationService:
    def __init__(self, evaluator: EligibilityEvaluator):
        self.evaluator = evaluator

    def evaluate(self, profile: Profile, programs: list[Program]) -> list[Recommendation]:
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
