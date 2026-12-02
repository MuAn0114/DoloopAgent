"""LlamaFactory 학습 기록을 읽어 손실 추세를 표시한다. 학습 파일을 수정하지 않는다."""
import argparse
import json
import math
import sys
import time
from pathlib import Path


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) and value >= 0 else None


def _points(logs):
    """같은 단계의 최종 로그를 사용한다. train_loss 전체 평균은 step loss와 섞지 않는다."""
    train, validation = {}, {}
    for row in logs:
        if not isinstance(row, dict):
            continue
        step = row.get('current_steps', row.get('step'))
        if isinstance(step, bool) or not isinstance(step, int) or step < 0:
            continue
        for target, key in ((train, 'loss'), (validation, 'eval_loss')):
            value = _number(row.get(key))
            if value is not None:
                target[step] = value
    return sorted(train.items()), sorted(validation.items())


def read_metrics(run_dir):
    """진행 중에는 JSONL을, 없으면 학습 종료 후 trainer_state를 읽는다."""
    run_dir = Path(run_dir)
    log_file = run_dir / 'trainer_log.jsonl'
    state_file = run_dir / 'trainer_state.json'
    if log_file.is_file():
        try:
            content = log_file.read_text(encoding='utf-8')
        except (OSError, UnicodeError):
            return {'status': 'unreadable', 'message': '학습 로그를 읽을 수 없습니다.'}
        logs, invalid = [], 0
        lines = content.splitlines()
        for index, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                logs.append(json.loads(line))
            except json.JSONDecodeError:
                # 기록 중인 마지막 줄은 아직 완성되지 않았을 수 있다.
                if index != len(lines) - 1 or content.endswith('\n'):
                    invalid += 1
        train, validation = _points(logs)
        if train or validation:
            return {'status': 'ok', 'source': 'trainer_log.jsonl', 'train': train,
                    'validation': validation, 'invalid_lines': invalid}
    if state_file.is_file():
        try:
            data = json.loads(state_file.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or not isinstance(data.get('log_history', []), list):
                raise ValueError('잘못된 상태 파일')
            train, validation = _points(data.get('log_history', []))
            if train or validation:
                return {'status': 'ok', 'source': 'trainer_state.json', 'train': train,
                        'validation': validation, 'invalid_lines': 0}
        except (OSError, UnicodeError, ValueError):
            return {'status': 'unreadable', 'message': '학습 상태 파일을 읽을 수 없습니다.'}
    return {'status': 'waiting', 'message': '아직 읽을 수 있는 손실 기록이 없습니다. 경로와 학습 진행 상태를 확인하세요.'}


def assess(train, validation):
    """단순한 변화 관찰만 한다. 과적합 확정·자동 중지는 하지 않는다."""
    if len(validation) < 3:
        return '검증 기록이 3개 미만이라 추세를 판단하기 어렵습니다.'
    recent = validation[-3:]
    if recent[0][1] < recent[1][1] < recent[2][1]:
        early = [v for step, v in train if step <= recent[0][0]]
        late = [v for step, v in train if step <= recent[2][0]]
        if early and late and late[-1] < early[-1]:
            return '최근 검증 손실이 연속 상승하고 학습 손실은 하락했습니다. 과적합 가능성을 확인하세요. 확정은 아닙니다.'
        return '최근 검증 손실이 연속 상승했습니다. 학습 기록과 평가 데이터도 함께 확인하세요.'
    return '최근 검증 손실에 연속 상승은 보이지 않습니다. 이 결과만으로 과적합이 없다고 판단할 수 없습니다.'


def format_report(result):
    if result['status'] != 'ok':
        return result['message']
    train, validation = result['train'], result['validation']
    lines = [f"기록: {result['source']}", f'학습 손실 기록: {len(train)}개 | 검증 손실 기록: {len(validation)}개']
    if train:
        lines.append(f'최근 학습 손실: 단계 {train[-1][0]} = {train[-1][1]:.6f}')
    if validation:
        lines.append(f'최근 검증 손실: 단계 {validation[-1][0]} = {validation[-1][1]:.6f}')
        lines.append('검증 단계별 손실: ' + ', '.join(f'{step}: {value:.6f}' for step, value in validation[-10:]))
    if result['invalid_lines']:
        lines.append(f"읽지 못한 완료 로그 줄: {result['invalid_lines']}개")
    lines.append('추세: ' + assess(train, validation))
    lines.append('참고: 손실은 정확도가 아니며 학습과 검증 손실은 측정 조건이 다를 수 있습니다.')
    return '\n'.join(lines)


def render_svg(train, validation):
    """외부 패키지 없이 독립적인 SVG 그래프를 만든다."""
    points = train + validation
    max_step = max([step for step, _ in points] + [1])
    max_loss = max([value for _, value in points] + [0.0]) * 1.08 or 1.0
    left, top, width, height = 75, 35, 680, 290
    x = lambda step: left + step / max_step * width
    y = lambda value: top + height - value / max_loss * height
    def path(series):
        return ' '.join(f'{x(s):.2f},{y(v):.2f}' for s, v in series)
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="390" viewBox="0 0 800 390">',
        '<rect width="800" height="390" fill="white"/>',
        '<text x="75" y="22" font-family="sans-serif" font-size="15">Training and validation loss (not accuracy)</text>',
        f'<path d="M {left} {top} V {top+height} H {left+width}" fill="none" stroke="#334155"/>',
    ]
    for index in range(5):
        value = max_loss * index / 4
        ypos = y(value)
        parts.append(f'<line x1="{left}" x2="{left+width}" y1="{ypos:.2f}" y2="{ypos:.2f}" stroke="#e2e8f0"/>')
        parts.append(f'<text x="8" y="{ypos+4:.2f}" font-family="sans-serif" font-size="11">{value:.4g}</text>')
    for series, color in ((train, '#2563eb'), (validation, '#dc2626')):
        if series:
            parts.append(f'<polyline points="{path(series)}" fill="none" stroke="{color}" stroke-width="2"/>')
            parts.extend(f'<circle cx="{x(s):.2f}" cy="{y(v):.2f}" r="3" fill="{color}"/>' for s,v in series)
    parts += [
        f'<text x="{left}" y="{top+height+20}" font-family="sans-serif" font-size="11">0</text>',
        f'<text x="{left+width-20}" y="{top+height+20}" font-family="sans-serif" font-size="11">{max_step}</text>',
        '<text x="350" y="380" font-family="sans-serif" font-size="12">training step</text>',
        '<text x="480" y="365" fill="#2563eb" font-family="sans-serif" font-size="12">● train loss</text>',
        '<text x="600" y="365" fill="#dc2626" font-family="sans-serif" font-size="12">● validation loss</text>',
        '</svg>',
    ]
    return '\n'.join(parts) + '\n'


def main():
    parser = argparse.ArgumentParser(description='LlamaFactory 학습·검증 손실 확인')
    parser.add_argument('--run-dir', required=True, help='trainer_log.jsonl 또는 trainer_state.json이 있는 학습 결과 폴더')
    parser.add_argument('--follow', action='store_true', help='Ctrl+C까지 새 기록을 확인')
    parser.add_argument('--interval', type=float, default=2.0, help='실시간 확인 간격(초, 1~60)')
    parser.add_argument('--svg', help='생성할 새 SVG 그래프 경로. 기존 파일은 덮어쓰지 않음')
    args = parser.parse_args()
    if not 1 <= args.interval <= 60:
        parser.error('--interval은 1~60이어야 합니다.')
    svg_path = Path(args.svg) if args.svg else None
    if svg_path and svg_path.exists():
        parser.error('SVG 파일이 이미 있습니다. 다른 파일 경로를 사용하세요.')
    last = None
    try:
        while True:
            result = read_metrics(args.run_dir)
            signature = json.dumps(result, sort_keys=True, ensure_ascii=False)
            if signature != last:
                print(format_report(result), flush=True)
                if svg_path and result['status'] == 'ok':
                    svg_path.parent.mkdir(parents=True, exist_ok=True)
                    svg_path.write_text(render_svg(result['train'], result['validation']), encoding='utf-8')
                    print('그래프:', svg_path, flush=True)
                last = signature
            if not args.follow:
                return 0 if result['status'] == 'ok' else 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print('\n모니터를 종료했습니다. 학습 프로세스에는 영향을 주지 않습니다.')
        return 0
    except OSError:
        print('오류: 그래프를 저장할 수 없습니다. 경로와 권한을 확인하세요.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
