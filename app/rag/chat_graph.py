"""채팅 추천 그래프: 조건 이해 -> 조건 병합 -> DB 검색 -> 답변. 프로그램 선택은 항상 JA 필터와 벡터 검색이 한다."""
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import Field, ValidationError

from app.common.profile_options import RecommendationProfile
from app.rag import chat_llm, chat_rules
from app.rag.errors import ConfigurationError, ModelUnavailableError
from app.rag.recommend_graph import build_search_query
from app.rag.search_graph import make_database_graph

MAX_RESULTS = 5
TOPIC_MAX = 100
GENERIC_QUERY = '지원 사업'


class ChatConditions(RecommendationProfile):
    topic: str | None = Field(default=None, max_length=TOPIC_MAX)


FIELDS = tuple(ChatConditions.model_fields)


class ChatState(TypedDict, total=False):
    messages: list
    conditions: dict
    changes: dict
    mode: str
    fallback: bool
    results: list
    reply: str


def sanitize(changes: dict) -> dict:
    """set/clear/topic 중 올바른 부분만 남긴다. 잘못된 값은 오류 없이 버린다."""
    changes = changes if isinstance(changes, dict) else {}
    raw_set = changes.get('set') if isinstance(changes.get('set'), dict) else {}
    valid = {}
    for field, value in raw_set.items():
        if field not in FIELDS or field == 'topic':
            continue
        try:
            ChatConditions.model_validate({field: value}, strict=True)
        except ValidationError:
            continue
        valid[field] = value
    raw_clear = changes.get('clear') if isinstance(changes.get('clear'), list) else []
    clear = [item for item in raw_clear if isinstance(item, str) and item in FIELDS]
    topic = changes.get('topic')
    topic = topic.strip()[:TOPIC_MAX].strip() if isinstance(topic, str) else None
    return {'set': valid, 'clear': clear, 'topic': topic or None}


def merge(conditions: dict, changes: dict) -> dict:
    merged = ChatConditions(**(conditions or {})).model_dump()
    for field in changes.get('clear', []):
        merged[field] = [] if field == 'interests' else None
    for field, value in changes.get('set', {}).items():
        if field == 'interests':
            merged[field] = list(dict.fromkeys([*merged.get('interests', []), *value]))[:10]
        else:
            merged[field] = value
    if changes.get('topic'):
        merged['topic'] = changes['topic']
    return merged


def _last_user_message(messages):
    for message in reversed(messages or []):
        if message.get('role') == 'user':
            return str(message.get('content') or '')
    return ''


def make_chat_graph(programs, vectors, embedder, model=None):
    search_graph = make_database_graph(programs, vectors, embedder)

    def understand(state):
        conditions = ChatConditions(**(state.get('conditions') or {})).model_dump()
        text = _last_user_message(state.get('messages'))
        if model is not None:
            try:
                changes = chat_llm.understand(model, text, conditions)
                return {'changes': sanitize(changes), 'mode': 'llm', 'fallback': False}
            except (ModelUnavailableError, ConfigurationError, ValueError):
                return {'changes': sanitize(chat_rules.extract(text)), 'mode': 'rules', 'fallback': True}
        return {'changes': sanitize(chat_rules.extract(text)), 'mode': 'rules', 'fallback': False}

    def apply(state):
        return {'conditions': merge(state.get('conditions') or {}, state['changes'])}

    def retrieve(state):
        conditions = state['conditions']
        profile = {key: value for key, value in conditions.items() if key != 'topic'}
        query = build_search_query(conditions.get('topic') or '', profile).strip() or GENERIC_QUERY
        out = search_graph.invoke({'query': query, 'profile': profile})
        return {'results': (out.get('results') or [])[:MAX_RESULTS]}

    def reply(state):
        conditions, results = state['conditions'], state['results']
        if not results:
            return {'reply': chat_rules.rules_reply(conditions, results)}
        if model is not None and state['mode'] == 'llm':
            try:
                text = chat_llm.write_reply(model, state.get('messages') or [], conditions, results)
            except (ModelUnavailableError, ConfigurationError, ValueError):
                return {'reply': chat_rules.rules_reply(conditions, results), 'mode': 'rules', 'fallback': True}
            if isinstance(text, str) and chat_llm.reply_ok(text, results):
                return {'reply': text.strip()}
        return {'reply': chat_rules.rules_reply(conditions, results)}

    graph = StateGraph(ChatState)
    for name, node in (('understand', understand), ('apply', apply), ('retrieve', retrieve), ('reply', reply)):
        graph.add_node(name, node)
    graph.add_edge(START, 'understand')
    graph.add_edge('understand', 'apply')
    graph.add_edge('apply', 'retrieve')
    graph.add_edge('retrieve', 'reply')
    graph.add_edge('reply', END)
    return graph.compile()
