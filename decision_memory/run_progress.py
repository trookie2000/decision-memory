"""Live status for the interactive judge command's stderr."""
import os
import threading
import time
import unicodedata

from .sources import NODE_LABELS


OUTCOMES = {
    'completed': '完成',
    'completed_with_review': '出卷完成，有待复核项',
    'partial': '部分成功',
    'failed': '运行失败',
    'budget_exhausted': '预算已用完，停止运行',
    'unknown': '模型执行状态未知，停止运行',
}


def cell_width(character):
    if unicodedata.combining(character):
        return 0
    return 2 if unicodedata.east_asian_width(character) in ('F', 'W') else 1


def fit_line(text, columns):
    for index, character in enumerate(text):
        columns -= cell_width(character)
        if columns < 0:
            return text[:index]
    return text


class TerminalRunProgress:
    def __init__(self, stream, scope):
        self.stream = stream
        self.unit = '阶段' if scope == 'stage' else '需求'
        self.total, self.processed, self.position = None, 0, 0
        self.stage = ''
        self.sample_id, self.detail = '', '读取输入和配置'
        self.outcome = '运行结束'
        self.started = time.monotonic()
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.timer = threading.Thread(target=self.refresh, name='decision-memory-progress', daemon=True)

    def __enter__(self):
        self.draw()
        self.timer.start()
        return self

    def __exit__(self, error_type, error, traceback):
        self.stop.set()
        self.timer.join()
        if error_type is not None:
            self.outcome = '已中断（Ctrl-C）' if issubclass(error_type, KeyboardInterrupt) else '运行失败'
        self.detail = self.outcome
        self.draw(final=True)

    def update(self, detail, *, total=None, processed=None, current=None):
        with self.lock:
            if total is not None:
                self.total = total
            if processed is not None:
                self.processed = processed
            if current is not None:
                self.position, stage, sample_id = current
                label = '完整需求' if stage == 'requirement' else NODE_LABELS.get(stage, stage)
                self.stage = ''.join(character for character in label if character.isprintable())
                self.sample_id = ''.join(character for character in sample_id if character.isprintable())
            self.detail = detail
            self.draw()

    def finish(self, status, stop_reason=None):
        self.outcome = ('认证或计费失败，停止运行' if stop_reason == 'authentication_or_billing'
                        else OUTCOMES.get(status, '运行结束'))

    def refresh(self):
        while not self.stop.wait(1):
            with self.lock:
                self.draw()

    def draw(self, *, final=False):
        try:
            columns = os.get_terminal_size(self.stream.fileno()).columns or 80
        except (AttributeError, OSError, ValueError):
            columns = 80
        minutes, seconds = divmod(int(time.monotonic() - self.started), 60)
        hours, minutes = divmod(minutes, 60)
        total = self.total if self.total is not None else '?'
        elapsed = f'{hours:02}:{minutes:02}:{seconds:02}'
        ratio = f'{self.unit} {self.processed}/{total}'
        active = not final and self.total and 0 < self.position and self.processed < self.total
        current = f'{self.position}/{total} {self.stage} · {self.detail}' if active else self.detail
        choices = (f'{ratio} | {elapsed} | {current}', f'{current} | {elapsed}', current,
                   f'{self.detail} | {elapsed}')
        line = next((item for item in choices if fit_line(item, columns - 1) == item), self.detail)
        remaining = columns - 1 - sum(map(cell_width, line))
        width = min(12, remaining - 3)
        if width >= 3:
            filled = width * self.processed // self.total if self.total else 0
            bar = '=' * filled + '-' * (width - filled)
            line = f'[{bar}] {line}'
            remaining -= width + 3
        if active and 3 + sum(map(cell_width, self.sample_id)) <= remaining:
            line += f' | {self.sample_id}'
        try:
            self.stream.write('\r\x1b[2K' + fit_line(line, columns - 1) + ('\n' if final else ''))
            self.stream.flush()
        except (OSError, ValueError):
            # A terminal write must not prevent requests or receipt persistence.
            self.stop.set()
