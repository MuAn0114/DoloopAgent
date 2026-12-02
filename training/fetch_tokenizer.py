"""고정된 공개 토크나이저만 받아 데이터 길이 검증에 사용한다."""
import hashlib
import os
import tempfile
from pathlib import Path
from urllib.request import urlopen

REVISION = '989aa7980e4cf806f80c7fef2b1adb7bc71aa306'
URL = f'https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct/resolve/{REVISION}/tokenizer.json'
SHA256 = 'c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539'
TARGET = Path('.llama_cache/tokenizer.json')


def main():
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if TARGET.exists():
        if hashlib.sha256(TARGET.read_bytes()).hexdigest() != SHA256:
            raise ValueError('기존 토크나이저의 해시가 다릅니다. 파일을 확인하세요.')
        print(f'이미 검증된 파일: {TARGET}')
        return
    temp_path = None
    try:
        with urlopen(URL, timeout=60) as response, tempfile.NamedTemporaryFile(dir=TARGET.parent, delete=False) as out:
            temp_path = Path(out.name)
            digest = hashlib.sha256()
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > 20 * 1024 * 1024:
                    raise ValueError('토크나이저 파일 크기가 예상 범위를 초과했습니다.')
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != SHA256:
            raise ValueError('다운로드한 토크나이저의 해시가 다릅니다.')
        os.link(temp_path, TARGET)  # 동시에 생성된 기존 파일을 덮어쓰지 않는다.
        print(f'다운로드 및 해시 검증 완료: {TARGET}')
    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
