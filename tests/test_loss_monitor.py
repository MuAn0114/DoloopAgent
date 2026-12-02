"""실제 학습이나 GPU 없이 LlamaFactory 손실 기록 감시를 검증한다."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from training.loss_monitor import assess, read_metrics, render_svg


def line(value):
    return json.dumps(value, ensure_ascii=False) + '\n'


class LossMonitorTest(unittest.TestCase):
    def test_llamafactory_format_and_incomplete_last_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'trainer_log.jsonl'
            p.write_text(line({'current_steps': 1, 'loss': 0.9}) +
                         line({'current_steps': 2, 'loss': 0.5}) +
                         line({'current_steps': 2, 'eval_loss': 0.7}) +
                         line({'current_steps': 2, 'eval_loss': 0.7}) +
                         '{"current_steps":', encoding='utf-8')
            result = read_metrics(tmp)
            self.assertEqual(result['train'], [(1, 0.9), (2, 0.5)])
            self.assertEqual(result['validation'], [(2, 0.7)])
            self.assertEqual(result['invalid_lines'], 0)
            self.assertIn('3개 미만', assess(result['train'], result['validation']))

    def test_hf_state_zero_loss_and_invalid_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = {'log_history': [{'step': 1, 'loss': 0}, {'step': 2, 'loss': True},
                                     {'step': 3, 'eval_loss': float('nan')}, {'step': 4, 'eval_loss': 0.5}]}
            (Path(tmp)/'trainer_state.json').write_text(json.dumps(state), encoding='utf-8')
            result=read_metrics(tmp)
            self.assertEqual(result['source'], 'trainer_state.json')
            self.assertEqual(result['train'], [(1, 0.0)])
            self.assertEqual(result['validation'], [(4, 0.5)])

    def test_rising_validation_is_only_a_caution(self):
        train=[(1, 0.8), (2, 0.6), (3, 0.4)]
        self.assertIn('가능성', assess(train, [(1, 0.5), (2, 0.6), (3, 0.7)]))
        self.assertIn('없다고 판단할 수 없습니다', assess(train, [(1, 0.7), (2, 0.6), (3, 0.5)]))

    def test_svg_is_valid_even_when_losses_are_zero(self):
        svg=render_svg([(1,0.0)],[(1,0.0)])
        root=ET.fromstring(svg)
        self.assertTrue(root.tag.endswith('svg'))
        self.assertIn('validation loss', svg)

    def test_follow_reads_later_validation_and_stops_without_changing_log(self):
        script = Path(__file__).resolve().parents[1]/'training/loss_monitor.py'
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)/'run';run.mkdir()
            log = run/'trainer_log.jsonl'
            log.write_text(line({'current_steps': 1, 'loss': 0.8}), encoding='utf-8')
            chart=Path(tmp)/'graph.svg'
            process=subprocess.Popen([sys.executable, '-u', str(script), '--run-dir', str(run),
                                      '--follow', '--interval', '1', '--svg', str(chart)],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                deadline=time.monotonic()+8
                while time.monotonic()<deadline and not chart.exists():
                    time.sleep(0.05)
                self.assertTrue(chart.exists())
                with log.open('a', encoding='utf-8') as f:
                    f.write(line({'current_steps': 1, 'eval_loss': 0.6}))
                while time.monotonic()<deadline:
                    if 'validation loss' in chart.read_text(encoding='utf-8') and '<circle' in chart.read_text(encoding='utf-8'):
                        if chart.read_text(encoding='utf-8').count('<circle') >= 2: break
                    time.sleep(0.05)
                self.assertGreaterEqual(chart.read_text(encoding='utf-8').count('<circle'), 2)
                process.send_signal(signal.SIGINT)
                stdout, stderr=process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, stderr)
                self.assertIn('최근 검증 손실: 단계 1 = 0.600000', stdout)
                self.assertEqual(len(log.read_text(encoding='utf-8').splitlines()), 2)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()

if __name__ == '__main__':
    unittest.main()
