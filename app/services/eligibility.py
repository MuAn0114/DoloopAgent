"""사용자 프로필과 가상 공고를 규칙으로 비교한다."""

from typing import Literal
from app.domain.program import Program
from app.models import Finding, Profile

Status = Literal['match', 'unknown', 'mismatch']


class EligibilityEvaluator:
    """명시된 가상 조건만 비교한다. 실제 정책 자격 심사가 아니다."""
    def evaluate(self, profile: Profile, program: Program) -> tuple[Status, list[Finding]]:
        """프로필과 사업을 받아 전체 상태 및 항목별 근거를 반환한다."""
        findings: list[Finding] = []
        if program.age_min is None or program.age_max is None:
            findings.append(Finding(field='age', status='unknown', reason='공고 연령 조건이 불명확합니다.'))
        elif profile.age is None:
            findings.append(Finding(field='age', status='unknown', reason='사용자 나이가 필요합니다.'))
        else:
            ok = program.age_min <= profile.age <= program.age_max
            findings.append(Finding(field='age', status='match' if ok else 'mismatch', reason=f'가상 연령 조건 {program.age_min}~{program.age_max}세와 비교했습니다.'))

        if not program.regions:
            findings.append(Finding(field='region', status='unknown', reason='공고 지역 조건이 불명확합니다.'))
        elif '전국' in program.regions:
            findings.append(Finding(field='region', status='match', reason='가상 조건은 전국 대상입니다.'))
        elif not profile.region:
            findings.append(Finding(field='region', status='unknown', reason='사용자 지역이 필요합니다.'))
        else:
            findings.append(Finding(field='region', status='match' if profile.region in program.regions else 'mismatch', reason='가상 지역 조건을 정확히 비교했습니다.'))

        if program.employment_rule == 'unknown' or (program.employment_rule == 'required' and not program.employment_required):
            findings.append(Finding(field='employment', status='unknown', reason='공고 취업 상태 조건이 불명확합니다.'))
        elif program.employment_rule == 'none':
            findings.append(Finding(field='employment', status='match', reason='가상 공고에서 취업 상태 조건이 없다고 명시했습니다.'))
        elif not profile.employment:
            findings.append(Finding(field='employment', status='unknown', reason='사용자 취업 상태가 필요합니다.'))
        else:
            findings.append(Finding(field='employment', status='match' if profile.employment == program.employment_required else 'mismatch', reason='가상 취업 상태 조건을 정확히 비교했습니다.'))

        if program.income_rule == 'unknown':
            findings.append(Finding(field='income_band', status='unknown', reason='공고의 소득 조건이 불명확합니다.'))
        else:
            findings.append(Finding(field='income_band', status='match', reason='가상 공고에서 소득 조건이 없다고 명시했습니다.'))

        # 불일치가 우선이며, 불일치가 없어도 모르는 조건이 있으면 확정하지 않는다.
        statuses = {finding.status for finding in findings}
        overall: Status = 'mismatch' if 'mismatch' in statuses else 'unknown' if 'unknown' in statuses else 'match'
        return overall, findings
