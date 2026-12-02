"""현재 실행 환경만 확인하며 학습·모델 다운로드를 시작하지 않는다."""
import importlib.metadata
import json
import shutil
import subprocess
import sys
from pathlib import Path


def version(name):
    try: return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError: return None


def inspect_environment():
    info={'python':sys.version.split()[0], 'llamafactory':version('llamafactory'),
          'torch':version('torch'), 'cuda_available':False,
          'workspace_free_bytes':shutil.disk_usage(Path.cwd()).free}
    if shutil.which('nvidia-smi'):
        p=subprocess.run(['nvidia-smi','--query-gpu=name,memory.total,memory.free','--format=csv,noheader'],
                         text=True,capture_output=True,timeout=10)
        info['nvidia_smi'] = p.stdout.strip() if p.returncode == 0 else '실행 실패'
    else: info['nvidia_smi'] = '없음'
    try:
        import torch
        info['cuda_available']=bool(torch.cuda.is_available())
        info['torch_cuda_version']=torch.version.cuda
        if info['cuda_available']:
            info['gpu_count']=torch.cuda.device_count()
            info['gpu_name']=torch.cuda.get_device_name(0)
    except ImportError:
        info['torch_status']='미설치'
    return info

if __name__=='__main__': print(json.dumps(inspect_environment(),ensure_ascii=False,indent=2))
