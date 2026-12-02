"""모델의 일부 위험 문구만 차단한다. 사실 검증기나 자격 판정기가 아니다."""
import re

_CERTAINTY = re.compile(r'(?:신청|지원|자격|대상)[^.!?\n]{0,25}(?:가능합니다|가능해요|충족합니다|충족해요|해당합니다|확정입니다)')
_MISSING_TARGET = re.compile(r'(?:신청 대상|지원 대상|자격)[^.!?\n]{0,30}(?:제공되지 않았|없습니다|기재되어 있지 않)')

def guard_explanation(text, program):
    """대상 여부 확정 및 대상 원문 누락에 관한 일부 충돌 표현을 숨긴다."""
    target = program.get('target_description')
    if len(text) > 2000 or _CERTAINTY.search(text) or (target and _MISSING_TARGET.search(text)):
        return {'status': 'blocked', 'text': '모델 설명에서 확인이 필요한 표현이 발견되어 표시하지 않았습니다. 공식 원문을 확인하세요.'}
    return {'status': 'unverified', 'text': text}
