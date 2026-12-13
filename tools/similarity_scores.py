"""임베딩 유사도 점수 분포를 재서 임계값 후보를 뽑는다. 벡터 DB에 SELECT만 실행한다.

langgraph 컨테이너 안에서 실행한다(모델·벡터 DB 설정이 이미 있다). 이미지를 다시 만들 필요 없다:
    docker compose --profile automation exec -T langgraph python - < tools/similarity_scores.py
"""
from app.common.embedding.embedding import MODEL_ID, get_embedder
from app.common.vector_db.store import VectorStore

# 지원사업을 찾는 질문: 1위는 대체로 관련 사업이어야 한다(출력된 사업명으로 직접 확인).
RELATED = ['청년 월세 지원', '구직자 취업 지원금', '임산부 의료비 지원', '어르신 돌봄 서비스', '장애인 활동 지원',
           '저소득층 생계비', '출산 축하금', '대학생 학자금 대출', '농업인 영농 지원', '소상공인 창업 자금',
           '한부모 가정 양육비', '노인 일자리', '아동 수당', '주거 급여 신청', '에너지 바우처']
# 지원사업과 무관한 질문: 여기서 나온 1위 점수는 "엉뚱한데도 이 정도는 나온다"는 기준이다.
UNRELATED = ['오늘 서울 날씨 어때', '파이썬 리스트 정렬 방법', '김치찌개 맛있게 끓이는 법', '어제 축구 경기 결과',
             '아이폰 배터리 교체 비용', '고양이가 밥을 안 먹어요', '주식 차트 보는 법', '기타 코드 연습']


def best_by_program(hits):
    """한 사업의 여러 조각 중 가장 높은 점수만 남긴다(search_graph와 같은 방식)."""
    best = {}
    for hit in hits:
        score = float(hit['similarity'])
        if score > best.get(hit['source_id'], (-1.0, ''))[0]:
            best[hit['source_id']] = (score, hit['content'])
    return sorted(best.values(), key=lambda b: b[0], reverse=True)


def pct(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, int(p / 100 * len(values)))]


def title(content):
    return content.split('\n', 1)[0].removeprefix('사업명: ')[:30]


def measure(queries, embedder, vectors, limit):
    rows = []
    for query in queries:
        ranked = best_by_program(vectors.search(MODEL_ID, embedder.embed_query(query), limit))
        if ranked:
            rows.append((query, ranked))
    return rows


def main(limit=20000):
    embedder, vectors = get_embedder(), VectorStore()
    related, unrelated = measure(RELATED, embedder, vectors, limit), measure(UNRELATED, embedder, vectors, limit)
    if not related:
        print('벡터 DB가 비어 있습니다. 공고를 수집·임베딩한 뒤 다시 실행하세요.')
        return
    print(f'사업 수(질문당 비교 대상): {len(related[0][1])}\n')
    print('[관련 질문] 1위 / 10위 / 전체 중앙값 · 상위 3개 사업명 (관련 있는지 직접 확인)')
    for query, ranked in related:
        tenth = ranked[min(9, len(ranked) - 1)][0]
        top3 = ', '.join(f'{title(c)}({s:.3f})' for s, c in ranked[:3])
        print(f'  {query:<14} {ranked[0][0]:.3f} / {tenth:.3f} / {pct([s for s, _ in ranked], 50):.3f} · {top3}')
    print('\n[무관 질문] 1위 점수 · 1위 사업명')
    for query, ranked in unrelated:
        print(f'  {query:<14} {ranked[0][0]:.3f} · {title(ranked[0][1])}')

    related_top1 = [r[0][0] for _, r in related]
    related_top10 = [r[min(9, len(r) - 1)][0] for _, r in related]
    unrelated_top1 = [r[0][0] for _, r in unrelated]
    background = [pct([s for s, _ in r], 50) for _, r in related + unrelated]
    print('\n[요약]')
    print(f'  전체 사업 점수 중앙값(배경)  {min(background):.3f} ~ {max(background):.3f}')
    print(f'  무관 질문 1위                {min(unrelated_top1):.3f} ~ {max(unrelated_top1):.3f}')
    print(f'  관련 질문 10위               {min(related_top10):.3f} ~ {max(related_top10):.3f}')
    print(f'  관련 질문 1위                {min(related_top1):.3f} ~ {max(related_top1):.3f}')
    floor, related_low = max(unrelated_top1), min(related_top1)
    print('\n[임계값 후보]')
    print(f'  기본  {floor:.3f}  무관 질문 1위 최고점보다 높은 것만. 엉뚱한 질문이면 결과 0개')
    if floor < related_low:
        print(f'  엄격  {(floor + related_low) / 2:.3f}  기본과 관련 질문 1위 최저점의 가운데. 애매한 결과를 더 자름')
    else:
        print('  주의  무관 질문 1위가 관련 질문 1위보다 높은 경우가 있어, 점수만으로는 깔끔하게 나눌 수 없습니다.')

if __name__ == '__main__':
    main()
