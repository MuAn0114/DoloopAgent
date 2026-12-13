"""CPU 다국어 임베딩(multilingual-e5-small). LLM 생성 모델이 아니며 실제 모델을 지연 로딩한다."""
import os
from threading import Lock

MODEL_ID = 'intfloat/multilingual-e5-small'
DIMENSIONS = 384
CHUNK_TOKENS = 400
CHUNK_OVERLAP = 50
MAX_TOKENS = 512
PASSAGE_PREFIX = 'passage: '
QUERY_PREFIX = 'query: '


def split_tokens(offsets, text, size, overlap):
    """토큰 오프셋 기준으로 size 토큰씩, overlap 토큰을 겹쳐 글을 나눈다."""
    if size <= 0 or overlap >= size:
        raise ValueError('조각 크기는 양수이고 겹침은 크기보다 작아야 합니다.')
    if not offsets: return []
    parts, start = [], 0
    while start < len(offsets):
        end = min(start + size, len(offsets))
        part = text[offsets[start][0]:offsets[end - 1][1]].strip()
        if part: parts.append(part)
        if end == len(offsets): break
        start = end - overlap
    return parts


def register_model():
    """fastembed에 e5 모델을 한 번만 등록한다."""
    from fastembed import TextEmbedding
    from fastembed.common.model_description import ModelSource, PoolingType
    if any(m['model'] == MODEL_ID for m in TextEmbedding.list_supported_models()):
        return
    TextEmbedding.add_custom_model(model=MODEL_ID, pooling=PoolingType.MEAN, normalization=True,
                                   sources=ModelSource(hf=MODEL_ID), dim=DIMENSIONS, model_file='onnx/model.onnx')


class Embedder:
    def __init__(self, model=None):
        self.split_tokenizer = None
        if model is not None:
            self.model = model
            return
        from fastembed import TextEmbedding
        from tokenizers import Tokenizer
        register_model()
        self.model = TextEmbedding(model_name=MODEL_ID, cache_dir=os.getenv('FASTEMBED_CACHE_PATH', '.fastembed_cache'), threads=2, cuda=False)
        # 분리용 토크나이저만 제한을 해제한다. 검색·임베딩용 토크나이저는 그대로 둔다.
        self.split_tokenizer = Tokenizer.from_str(self.model.model.tokenizer.to_str())
        self.split_tokenizer.no_truncation()

    def chunks(self, text):
        """모델의 토크나이저로 400 토큰씩(50 토큰 겹침) 분리해 512 토큰 제한을 피한다."""
        tokens = self.split_tokenizer.encode(text, add_special_tokens=False)
        return split_tokens(tokens.offsets, text, CHUNK_TOKENS, CHUNK_OVERLAP)

    def _embed(self, texts):
        return [v.tolist() for v in self.model.embed(texts, batch_size=16)]

    def embed_passages(self, texts):
        return self._embed([PASSAGE_PREFIX + t for t in texts])

    def embed_query(self, text):
        return self._embed([QUERY_PREFIX + text])[0]

_embedder, _embedder_lock = None, Lock()


def get_embedder():
    """프로세스당 모델 하나. 첫 요청이 동시에 와도 모델(약 1.2GB)을 두 번 올리지 않도록 잠근다."""
    global _embedder
    with _embedder_lock:
        if _embedder is None:
            _embedder = Embedder()
        return _embedder
