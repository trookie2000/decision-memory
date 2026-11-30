"""Check the interactive run command with an offline model transport."""
import io
import json
import os
import re
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from decision_memory.cli import main
from decision_memory.storage import read_json

from http_fixture import completion
from test_grounded import proposed, reviewed
from test_judge_run import dataset


class Terminal(io.StringIO):
    def __init__(self):
        super().__init__()
        self.waited_a_second = threading.Event()

    def isatty(self):
        return True

    def fileno(self):
        return 2

    def write(self, content):
        size = super().write(content)
        if re.search(r'00:00:0[1-9].*等待回复', content):
            self.waited_a_second.set()
        return size

    def last_update(self):
        return self.getvalue().rsplit('\r', 1)[-1]


class RunProgressTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.package = self.root / 'input.zip'
        dataset(self.package)

    def run_command(self, output, stderr, responses, *, strategy='draft-review', limit=32, on_first_request=None):
        config = self.root / 'model.toml'
        config.write_text('[model]\nendpoint="http://127.0.0.1:1/chat/completions"\n'
                          f'model="fixture"\napi_key_env=""\ngrounded_strategy="{strategy}"\n', encoding='utf-8')
        stdout = io.StringIO()
        requests, pending = [], iter(responses)

        def exchange(opener, request, timeout, *, stream, strict_json):
            requests.append(json.loads(request.data))
            if len(requests) == 1 and on_first_request is not None:
                on_first_request()
            reply = next(pending)
            if isinstance(reply, BaseException):
                raise reply
            return json.dumps(completion(reply)).encode()

        with redirect_stdout(stdout), redirect_stderr(stderr), patch('decision_memory.client.deadline_exchange', exchange):
            code = main(['run', '--dataset', str(self.package), '--scope', 'stage', '--config', str(config),
                         '--output', str(output), '--max-http-attempts', str(limit)])
        return code, stdout.getvalue(), requests

    def test_timer_advances_while_http_is_waiting_and_steps_follow_the_audit(self):
        terminal = Terminal()
        topic = {'topic': '详情缓存', 'rule': ['D00002'], 'reason': [], 'boundary': [], 'history': []}
        inventory = {'topics': [topic]}
        wrong_inventory = {'topics': [{**topic, 'rule': ['D99999']}]}
        replies = [wrong_inventory, inventory, reviewed(), inventory, reviewed()]
        saw_tick = []
        code, printed, requests = self.run_command(self.root / 'interactive', terminal, replies,
            strategy='evidence-first', on_first_request=lambda: saw_tick.append(terminal.waited_a_second.wait(3)))

        self.assertEqual(code, 0, printed or terminal.getvalue())
        self.assertEqual(json.loads(printed)['succeeded'], 2)
        transcript = terminal.getvalue()
        self.assertRegex(transcript, r'阶段 0/2 .*1/2 .*清点证据.*请求 1.*等待回复')
        self.assertEqual(saw_tick, [True])
        self.assertRegex(transcript, r'修复.*清点证据.*请求 2.*等待回复')
        self.assertRegex(transcript, r'阶段 1/2 .*2/2 .*合成.*等待回复')
        self.assertRegex(terminal.last_update(), r'\[=+\] 阶段 2/2 .*完成\n$')

        redirected = io.StringIO()
        plain_code, plain_printed, plain_requests = self.run_command(self.root / 'redirected', redirected,
            replies, strategy='evidence-first')
        self.assertEqual(plain_code, 0)
        self.assertEqual(redirected.getvalue(), '')
        self.assertEqual(requests, plain_requests)
        self.assertEqual(json.loads(plain_printed)['metrics']['http_attempts'], 5)

    def test_stop_messages_keep_unfinished_stages_out_of_the_processed_count(self):
        cases = (
            ('budget_exhausted', [proposed()], 1, '预算已用完', '阶段 0/2', 1),
            ('unknown', [TimeoutError()], 32, '模型执行状态未知', '阶段 0/2', 1),
            ('failed', ['{', '{'], 32, '运行失败', '阶段 2/2', 2),
        )
        for status, replies, limit, label, count, calls in cases:
            with self.subTest(status=status):
                terminal = Terminal()
                code, printed, requests = self.run_command(self.root / status, terminal, replies, limit=limit)
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(printed)['status'], status)
                self.assertEqual(len(requests), calls)
                self.assertIn(count, terminal.last_update())
                self.assertIn(label, terminal.last_update())
                self.assertTrue(terminal.last_update().endswith('\n'))
                self.assertIn('提取草稿', terminal.getvalue())
                self.assertNotIn('请求 2', terminal.getvalue())

    def test_interrupt_leaves_a_finished_terminal_line_and_durable_receipt(self):
        terminal = Terminal()
        output = self.root / 'interrupted'
        code, printed, requests = self.run_command(output, terminal, [KeyboardInterrupt()])
        self.assertEqual(code, 130)
        self.assertEqual(printed, '')
        self.assertEqual(len(requests), 1)
        report = read_json(output / 'report.json')
        self.assertEqual(report['status'], 'interrupted')
        self.assertEqual([row['status'] for row in report['records']], ['interrupted', 'not_started'])
        self.assertEqual(read_json(output / 'samples/001/calls/001.receipt.json')['provider_execution'], 'unknown')
        self.assertIn('阶段 0/2', terminal.last_update())
        self.assertIn('已中断', terminal.last_update())
        self.assertTrue(terminal.last_update().endswith('\n'))

    def test_interrupt_during_initial_report_has_a_terminal_report_state(self):
        from decision_memory.judge_run import write_text

        output = self.root / 'interrupted-before-request'
        interrupted = False

        def stop_once(path, text, *, overwrite=False):
            nonlocal interrupted
            if path.name == 'report.md' and not interrupted:
                interrupted = True
                raise KeyboardInterrupt()
            write_text(path, text, overwrite=overwrite)

        with patch('decision_memory.judge_run.write_text', stop_once):
            code, _, requests = self.run_command(output, Terminal(), [])
        self.assertEqual(code, 130)
        self.assertEqual(requests, [])
        self.assertEqual(read_json(output / 'report.json')['status'], 'interrupted')
        self.assertTrue((output / 'report.html').is_file())

    def test_narrow_terminal_prioritizes_current_step_and_final_status(self):
        terminal = Terminal()
        with patch('decision_memory.run_progress.os.get_terminal_size', return_value=os.terminal_size((65, 24))):
            self.run_command(self.root / 'narrow', terminal, [proposed(), TimeoutError()])
        self.assertRegex(terminal.getvalue(), r'技术设计.*复核.*请求 2.*等待回复')

        terminal = Terminal()
        with patch('decision_memory.run_progress.os.get_terminal_size', return_value=os.terminal_size((40, 24))):
            self.run_command(self.root / 'very-narrow', terminal, [TimeoutError()])
        self.assertIn('模型执行状态未知，停止运行', terminal.last_update())
