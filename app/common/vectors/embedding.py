"""CPU 다국어 임베딩. LLM 생성 모델이 아니며 실제 모델을 지연 로딩한다."""
import os
from functools import lru_cache

MODEL_ID = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
DIMENSIONS = 384

class Embedder:
    def __init__(self):
        from fastembed import TextEmbedding
        from tokenizers import Tokenizer
        self.model = TextEmbedding(model_name=MODEL_ID, cache_dir=os.getenv('FASTEMBED_CACHE_PATH', '.fastembed_cache'), threads=2, cuda=False)
        # 분리용 토크나이저만 제한을 해제한다. 검색·임베딩용 토크나이저는 그대로 둔다.
        self.split_tokenizer = Tokenizer.from_str(self.model.model.tokenizer.to_str())
        self.split_tokenizer.no_truncation()

    def chunks(self, text):
        """모델의 토크나이저로 100 토큰씩 분리해 128 토큰 제한을 피한다."""
        tokens = self.split_tokenizer.encode(text, add_special_tokens=False)
        offsets = tokens.offsets
        if not offsets: return []
        parts, start = [], 0
        while start < len(offsets):
            end = min(start + 100, len(offsets))
            part = text[offsets[start][0]:offsets[end - 1][1]].strip()
            if part: parts.append(part)
            if end == len(offsets): break
            start = end - 15
        return parts

    def embed(self, texts):
        return [v.tolist() for v in self.model.embed(texts, batch_size=16)]

@lru_cache(maxsize=1)
def get_embedder():
    return Embedder()
