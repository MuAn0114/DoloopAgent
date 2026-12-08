"""LLM 없이 쓰는 규칙 기반 조건 추출과 템플릿 답변."""
import re

from app.common.conditions import JOB_VALUES
from app.common.profile_options import INTERESTS, REGIONS
from app.rag.chat_llm import SENSITIVE

_AGE = re.compile(r'(?<!\d)(?:만\s*)?(\d{1,3})\s*(?:살|세)')
_TOPIC_MAX = 100
_STOPWORDS = {'찾아줘', '알려줘', '보여줘', '있어', '있나요', '뭐', '지원', '사업', '지원사업', '중', '이야',
              '인데', '고마워', '더', '좀', '사는'}
_PARTICLES = ('은', '는', '이', '가', '을', '를', '에', '의', '고')

# 키워드 -> [(항목, 값)]. 한 키워드가 여러 항목에 걸릴 수 있다.
_KEYWORDS: dict = {}


def _add(keywords, field, value):
    for keyword in keywords:
        _KEYWORDS.setdefault(keyword, []).append((field, value))


_add(('남자', '남성'), 'gender', '남')
_add(('여자', '여성'), 'gender', '여')
_add(('구직', '취준', '취업 준비', '백수'), 'job', '구직자')
_add(('직장 다니', '직장다니', '직장을 다니', '직장을 다녀', '직장에 다니', '직장에 다녀',
      '직장 다녀', '직장다녀', '회사원', '재직'), 'job', '직장인')
_add([name for name in JOB_VALUES if name != '해당없음'], 'job', None)
_add(('혼자 살아', '혼자 살', '1인가구', '1인 가구'), 'household', '1인가구')
_add(('한부모',), 'household', '한부모가정')
_add(('다자녀',), 'household', '다자녀가구')
_add(('무주택',), 'household', '무주택세대')
_add(('다문화',), 'household', '다문화가족')
_add(('북한이탈',), 'household', '북한이탈주민')
_add(('장애',), 'special', '장애인')
_add(('보훈',), 'special', '국가보훈대상자')
_add(('임신', '임산부'), 'life', '임산부')
_add(('출산', '입양'), 'life', '출산/입양')
_add(('난임',), 'life', '예비부모/난임')
_add(REGIONS, 'region', None)
_add(('주거', '월세', '전세'), 'interests', '주거·자립')
_add(('취업', '일자리', '창업'), 'interests', '고용·창업')
_add(('의료', '병원'), 'interests', '보건·의료')
_add(('교육', '학자금'), 'interests', '보육·교육')
_add(('생활비',), 'interests', '생활안정')
_add(('출산',), 'interests', '임신·출산')
_KEYWORD_ORDER = sorted(_KEYWORDS, key=len, reverse=True)


def extract(message: str) -> dict:
    """메시지에서 조건을 뽑는다. set에는 선택지 안의 값만 담는다."""
    text = message or ''
    found: dict = {}
    for match in _AGE.finditer(text):
        if 0 <= int(match.group(1)) <= 120:
            found['age'] = int(match.group(1))
            text = text[:match.start()] + ' ' + text[match.end():]
            break
    interests = []
    for keyword in _KEYWORD_ORDER:
        if keyword not in text:
            continue
        text = text.replace(keyword, ' ')
        for field, value in _KEYWORDS[keyword]:
            value = keyword if value is None else value
            if field == 'interests':
                if value in INTERESTS and value not in interests:
                    interests.append(value)
            else:
                found.setdefault(field, value)
    if interests:
        found['interests'] = interests
    words = []
    for token in re.sub(r'[^\w]', ' ', text).split():
        if token in _STOPWORDS:
            continue
        if len(token) >= 3 and token.endswith(_PARTICLES):
            token = token[:-1]
        if token and token not in _STOPWORDS:
            words.append(token)
    topic = ' '.join(words)[:_TOPIC_MAX].strip() or None
    return {'set': found, 'clear': [], 'topic': topic}


def condition_terms(conditions: dict) -> list:
    """조건 칩에 보일 라벨 목록."""
    terms = []
    if conditions.get('age') is not None:
        terms.append(f"{conditions['age']}세")
    for name in ('gender', 'job', 'household', 'income', 'special', 'life', 'region'):
        value = conditions.get(name)
        if value:
            terms.append({'남': '남성', '여': '여성'}.get(value, value) if name == 'gender' else value)
    terms.extend(conditions.get('interests') or [])
    if conditions.get('topic'):
        terms.append(f"“{conditions['topic']}”")
    return terms


def rules_reply(conditions: dict, results: list) -> str:
    """LLM 없이 만드는 짧은 답변."""
    if not results:
        return '조건에 맞는 사업이 없어요. 위의 조건 칩에서 하나를 지워 보세요.'
    # 소득·특수·생애 값은 답변 문장에 넣지 않는다. 답변은 대화 기록으로 다시 쓰일 수 있다.
    terms = condition_terms({key: value for key, value in conditions.items()
                             if key not in SENSITIVE})
    count = len(results)
    head = (f"{'·'.join(terms)} 조건으로 {count}개를 찾았어요." if terms
            else f'지원사업을 {count}개 찾았어요.')
    reply = f'{head} 아래 사업을 눌러 자세히 보세요.'
    if conditions.get('age') is None:
        reply += ' 나이를 알려주시면 더 정확히 골라 드릴게요.'
    elif not conditions.get('job'):
        reply += ' 직업(예: 구직자, 대학생)을 알려주시면 더 좁혀 볼게요.'
    elif not conditions.get('region'):
        reply += ' 사는 지역을 알려주시면 더 좁혀 볼게요.'
    return reply
