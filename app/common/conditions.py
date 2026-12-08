"""정부24 지원조건(JA 코드)을 자격 필터용 컬럼으로 바꾼다."""

# (JA 코드, 값) 쌍 — 값 순서는 README 배열 값 순서
INCOME = (('JA0201', '0~50%'), ('JA0202', '51~75%'), ('JA0203', '76~100%'),
          ('JA0204', '101~200%'), ('JA0205', '200%초과'))
JOB = (('JA0313', '농업인'), ('JA0314', '어업인'), ('JA0315', '축산업인'), ('JA0316', '임업인'),
       ('JA0317', '초등학생'), ('JA0318', '중학생'), ('JA0319', '고등학생'), ('JA0320', '대학생'),
       ('JA0322', '해당없음'), ('JA0326', '직장인'), ('JA0327', '구직자'))
HOUSEHOLD = (('JA0401', '다문화가족'), ('JA0402', '북한이탈주민'), ('JA0403', '한부모가정'),
             ('JA0404', '1인가구'), ('JA0410', '해당없음'), ('JA0411', '다자녀가구'),
             ('JA0412', '무주택세대'), ('JA0413', '신규전입'), ('JA0414', '확대가족'))
SPECIAL = (('JA0328', '장애인'), ('JA0329', '국가보훈대상자'), ('JA0330', '질병/질환자'))
LIFE = (('JA0301', '예비부모/난임'), ('JA0302', '임산부'), ('JA0303', '출산/입양'))
BIZ_CODES = ('JA1101', 'JA1102', 'JA1103', 'JA1201', 'JA1202', 'JA1299')
CORP_CODES = ('JA2101', 'JA2102', 'JA2103', 'JA2201', 'JA2202', 'JA2203', 'JA2299')

INCOME_VALUES = tuple(v for _, v in INCOME)
JOB_VALUES = tuple(v for _, v in JOB)
HOUSEHOLD_VALUES = tuple(v for _, v in HOUSEHOLD)
SPECIAL_VALUES = tuple(v for _, v in SPECIAL)
LIFE_VALUES = tuple(v for _, v in LIFE)

CONDITION_COLUMNS = ('age_start', 'age_end', 'gender_target', 'income_targets', 'job_targets',
                     'hh_targets', 'special_targets', 'life_targets', 'business_only',
                     'personal_target', 'conditions_status')


def _yes(v):
    """'Y'(공백·대소문자 무시)나 True 만 참."""
    if v is True:
        return True
    return isinstance(v, str) and v.strip().upper() == 'Y'


def _age(v):
    """숫자 또는 숫자 문자열만 int, 나머지는 None."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else None  # nan·inf는 is_integer가 거짓
    try:
        return int(str(v).strip())
    except ValueError:
        pass
    try:
        f = float(str(v).strip())
    except ValueError:
        return None
    return int(f) if f.is_integer() else None


def _group(row, pairs):
    """일부만 Y면 값 목록, 전부 또는 없음이면 None(제한 없음)."""
    picked = [name for code, name in pairs if _yes(row.get(code))]
    return picked if 0 < len(picked) < len(pairs) else None


def _partial(row, codes):
    n = sum(_yes(row.get(c)) for c in codes)
    return 0 < n < len(codes)


def derive_conditions(conditions_raw, user_type):
    """JA 조건 행 목록과 user_type으로 CONDITION_COLUMNS 값을 계산한다."""
    rows = []
    for r in conditions_raw or []:
        if r not in rows:  # 같은 행이 반복되면 한 행으로 본다
            rows.append(r)
    n = len(rows)
    out = dict.fromkeys(CONDITION_COLUMNS)
    out['business_only'] = False
    out['personal_target'] = None if user_type is None else '개인' in user_type
    out['conditions_status'] = 'missing' if n == 0 else 'ambiguous' if n > 1 else 'ok'
    if n != 1:
        return out
    row = rows[0]
    male, female = _yes(row.get('JA0101')), _yes(row.get('JA0102'))
    out.update(
        age_start=_age(row.get('JA0110')),
        age_end=_age(row.get('JA0111')),
        gender_target='남' if male and not female else '여' if female and not male else None,
        income_targets=_group(row, INCOME),
        job_targets=_group(row, JOB),
        hh_targets=_group(row, HOUSEHOLD),
        special_targets=_group(row, SPECIAL),
        life_targets=_group(row, LIFE),
        business_only=_partial(row, BIZ_CODES) or _partial(row, CORP_CODES),
    )
    return out
