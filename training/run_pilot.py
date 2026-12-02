"""GPU와 데이터 준비 상태를 검사한 뒤 20단계 이내 실험만 실행한다."""
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
import yaml
from training.preflight import inspect_environment
from training.validate import validate


def main():
    config_path=Path('training/configs/qwen25_lora_pilot.yaml')
    config=yaml.safe_load(config_path.read_text(encoding='utf-8'))
    if not 1 <= config.get('max_steps',0) <= 20:
        raise SystemExit('실험 실행기는 max_steps 1~20만 허용합니다. 설정을 확인하세요.')
    if not shutil.which('llamafactory-cli'):
        raise SystemExit('llamafactory-cli가 없습니다. 별도 학습 환경을 설치하세요.')
    environment=inspect_environment()
    if not environment['cuda_available']:
        raise SystemExit('현재 환경에서 PyTorch CUDA GPU를 사용할 수 없습니다. 학습하지 않았습니다.')
    dataset=validate('training/generated')
    output=Path(config['output_dir'])
    if output.exists() and any(output.iterdir()):
        raise SystemExit('기존 학습 결과를 덮어쓰지 않습니다. output_dir을 변경하세요.')
    import torch
    free_bytes,total_bytes=torch.cuda.mem_get_info()
    manifest={'status':'running','started_at_utc':datetime.now(timezone.utc).isoformat(),
              'environment':environment,'gpu_free_bytes':free_bytes,'gpu_total_bytes':total_bytes,
              'dataset':dataset,'model':config['model_name_or_path'],'model_revision':config['model_revision'],
              'lora_rank':config['lora_rank'],'max_steps':config['max_steps'],
              'checkpoint_path':str(output)}
    results=Path('training/results');results.mkdir(parents=True,exist_ok=True)
    manifest_path=results/('pilot-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    def save(): manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    save(); start=time.monotonic()
    try:
        result=subprocess.run(['llamafactory-cli','train',str(config_path)],check=False)
        manifest['exit_code']=result.returncode
        manifest['status']='completed' if result.returncode==0 else 'failed'
    except KeyboardInterrupt:
        manifest['status']='interrupted';manifest['exit_code']=130
    finally:
        manifest['elapsed_seconds']=round(time.monotonic()-start,2)
        manifest['ended_at_utc']=datetime.now(timezone.utc).isoformat();save()
    print('학습 실행 기록:',manifest_path)
    if manifest['status']!='completed': raise SystemExit(manifest['exit_code'])

if __name__=='__main__': main()
