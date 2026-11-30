"""Finite local judge execution with durable receipts and no evaluation inputs."""
import json
import hashlib
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .client import ModelClient, ModelError, ModelOutputError
from .evaluation import digest
from .grounded import GroundedNeedsReview, extract_grounded
from .pipeline import STAGE_MODES, extract, first_request
from .requirements import RequirementSample, discover_requirements, load_requirement_manifest, read_requirement_manifest
from .run_report import render_result_html, render_run_html, render_run_markdown, render_unavailable_stage_html, sample_title
from .sources import STAGE_ORDER, discover_inputs, discover_samples, discovery_summary
from .storage import save_result, validate_saved, write_json, write_text


class RunBudgetExhausted(ModelError):
    pass


def load_run_samples(*, dataset=None, manifest=None, scope='stage', sample_id=None, requirement_id=None):
    if scope not in ('stage', 'requirement') or bool(dataset) == bool(manifest):
        raise ValueError('需要 dataset 或 manifest，且明确 scope')
    if manifest:
        if sample_id or requirement_id:
            raise ValueError('manifest 不同时接受数据集筛选编号')
        if scope == 'requirement':
            return [load_requirement_manifest(Path(manifest))]
        _, nodes = read_requirement_manifest(Path(manifest))
        return [sample for _, _, sample in nodes]
    if scope == 'requirement':
        if sample_id:
            raise ValueError('requirement scope 使用 requirement-id')
        return discover_requirements(Path(dataset), requirement_id)
    if requirement_id:
        raise ValueError('stage scope 使用 sample-id')
    return discover_samples(Path(dataset), sample_id)


def describe_run_inputs(*, dataset=None, scope='stage', sample_id=None, requirement_id=None):
    """How each file of the selected requirements was recognized; None for manifest inputs."""
    if not dataset:
        return None

    def selected(requirement):
        if scope == 'requirement' or sample_id is None:
            return requirement_id is None or requirement == requirement_id
        return any(sample_id == f'{requirement}-{stage}' for stage in STAGE_ORDER)
    summary = discovery_summary(discover_inputs(Path(dataset), selected))
    summary['skipped_requirements'] = [item['requirement'] for item in summary['requirements'] if item.get('error')]
    return summary


def _totals(clients):
    calls = [call for client in clients for call in client.calls]
    result = {'calls': len(calls), 'http_attempts': sum(c['http_attempts'] for c in calls),
              'seconds': round(sum(c['seconds'] for c in calls), 3)}
    for name in ('prompt_tokens', 'completion_tokens'):
        values = [c[name] for c in calls]
        result[name] = sum(values) if values and all(v is not None for v in values) else None
        result['known_' + name] = sum(v for v in values if v is not None)
    result['usage_complete'] = bool(calls) and all(c['prompt_tokens'] is not None and c['completion_tokens'] is not None for c in calls)
    prices = clients[0].config if clients else None
    cost = None
    if (prices and result['usage_complete'] and prices.input_price_per_million is not None
            and prices.output_price_per_million is not None):
        cost = (result['prompt_tokens'] * prices.input_price_per_million +
                result['completion_tokens'] * prices.output_price_per_million) / 1_000_000
    result.update(estimated_cost=cost, cost_unit=prices.cost_unit if cost is not None else None)
    return result


class ReceiptClient(ModelClient):
    def __init__(self, config, path, before, notify, *, max_seconds, progress=None):
        super().__init__(config)
        self.path, self.before, self.notify = path, before, notify
        self.started, self.max_seconds = time.monotonic(), max_seconds
        self.progress, self.step_label = progress, ''

    def audit_step(self, name, attempt):
        review = '合成' if self.config.grounded_strategy == 'evidence-first' else '复核'
        label = {'inventory': '清点证据', 'extract': '提取草稿', 'review': review,
                 'source-sweep': '独立扫描原文', 'reconcile': '定点复核', 'item-eligibility': '条目资格审查'}.get(name, name)
        self.step_label = f'修复 · {label}' if attempt > 1 else label
        self.progress.update('准备' + self.step_label)

    def complete(self, system, user, *, strict_json=False):
        self.before()
        remaining = self.max_seconds - (time.monotonic() - self.started)
        if remaining < 1:
            raise RunBudgetExhausted('样本达到总时限，停止启动请求')
        if len(system) + len(user) > self.config.max_input_chars:
            raise ModelError('输入超过 max_input_chars，尚未发送请求')
        self.headers()  # Validate environment before saving a started receipt.
        number = len(self.calls) + 1
        stem = self.path / f'{number:03d}'
        body = {'model': self.config.model, 'stream': self.config.stream, 'max_tokens': self.config.max_tokens,
                'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]}
        if self.config.json_mode:
            body['response_format'] = {'type': 'json_object'}
        if self.config.temperature is not None:
            body['temperature'] = self.config.temperature
        if self.config.reasoning_effort is not None:
            body['reasoning_effort'] = self.config.reasoning_effort
        request = {'body': body, 'body_sha256': hashlib.sha256(json.dumps(body).encode()).hexdigest(),
                   'strict_json': True, 'config': self.config.public()}
        write_json(stem.with_suffix('.request.json'), request)
        receipt = {'number': number, 'status': 'started', 'provider_execution': 'unknown',
                   'request_digest': digest(request), 'started_at': time.time()}
        write_json(stem.with_suffix('.receipt.json'), receipt)
        self.notify()
        requested = self.config
        self.config = replace(requested, timeout=min(requested.timeout, remaining), retries=0)
        try:
            if self.progress is not None:
                prefix = f'{self.step_label} · ' if self.step_label else ''
                self.progress.update(f'{prefix}请求 {number} · 等待回复')
            payload = super().complete(system, user, strict_json=True)
            write_json(stem.with_suffix('.response.json'), payload)
            receipt.update(status='received', provider_execution='response_received')
            return payload
        except BaseException as error:
            call = self.calls[-1] if len(self.calls) >= number else None
            unknown = bool(call and call.get('transport_status') == 'unknown')
            receipt.update(status='unknown' if unknown else 'failed',
                           provider_execution='unknown' if unknown else 'response_received' if call else 'not_sent')
            if isinstance(error, ModelOutputError):
                error.protocol_repair_allowed = False
                receipt['response_diagnostic'] = error.diagnostic
                if error.response_text is not None:
                    write_text(stem.with_suffix('.invalid-response.txt'), error.response_text)
            raise
        finally:
            self.config = requested
            receipt['finished_at'] = time.time()
            receipt['call'] = dict(self.calls[-1]) if len(self.calls) >= number else None
            write_json(stem.with_suffix('.receipt.json'), receipt, overwrite=True)
            if self.progress is not None:
                self.progress.update('本地校验回复' if receipt['status'] == 'received' else '整理调用回执')
            self.notify()


def execute_run(samples, config, output, *, scope='stage', mode='grounded', max_http_attempts=32,
                max_input_tokens=500_000, max_output_tokens=100_000, max_seconds=2700, progress=None, input_discovery=None):
    samples, output = list(samples), Path(output)
    if progress is not None:
        progress.update('检查输入和配置', total=len(samples))
    if not samples or scope not in ('stage', 'requirement') or mode not in STAGE_MODES:
        raise ValueError('输入、scope 或 mode 无效')
    if any(isinstance(sample, RequirementSample) != (scope == 'requirement') for sample in samples):
        raise ValueError('输入实际范围与 scope 不一致')
    if len({s.sample_id for s in samples}) != len(samples):
        raise ValueError('样本编号重复')
    ceiling = 64 if scope == 'stage' and mode == 'grounded' and config.grounded_strategy == 'stage-completion' else 32
    if type(max_http_attempts) is not int or not 1 <= max_http_attempts <= ceiling:
        raise ValueError(f'max_http_attempts 需要1至{ceiling}')
    for value, upper in ((max_input_tokens, 500_000), (max_output_tokens, 100_000), (max_seconds, 2700)):
        if type(value) is not int or not 1 <= value <= upper:
            raise ValueError('token 和时间预算超出允许范围')
    if output.exists():
        raise ValueError('输出目录已存在；先核对原回执，禁止自动覆盖或重发')
    effective = replace(config, retries=0)
    ModelClient(effective).headers()
    for sample in samples:
        system, user = first_request(sample, mode, config=config)
        if len(system) + len(user) > config.max_input_chars:
            raise ValueError('输入预检超过 max_input_chars，未发送请求')
    sample_titles = {sample.sample_id: sample_title(sample) for sample in samples}
    from .batch_gate import implementation_signature
    output.mkdir(parents=True, exist_ok=False)
    clients, started = [], time.monotonic()
    report = {'schema_version': 1, 'version': __version__, 'status': 'running', 'input_scope': scope, 'mode': mode,
              'created_at': datetime.now(timezone.utc).isoformat(), 'model': config.model,
              'requested_config': config.public(), 'effective_config': effective.public(),
              'implementation': implementation_signature(), 'transport_policy': 'no-auto-http-retry',
              'quality': {'human_review': 'pending', 'official_score': None, 'self_grading': False},
              'input_discovery': input_discovery,
              'limits': {'max_http_attempts': max_http_attempts, 'known_input_tokens': max_input_tokens,
                         'known_output_tokens': max_output_tokens, 'sample_seconds': max_seconds},
              'records': [{'sample_id': s.sample_id, 'stage': s.stage, 'status': 'not_started',
                           'input_fingerprint': s.fingerprint, 'input_file_hashes': s.file_hashes,
                           'nodes': list(s.nodes) if isinstance(s, RequirementSample) else []} for s in samples]}

    def persist():
        report['metrics'] = _totals(clients)
        report['succeeded'] = sum(r['status'] == 'success' for r in report['records'])
        report['review_pending'] = sum(r['status'] == 'published_with_review' for r in report['records'])
        report['published'] = report['succeeded'] + report['review_pending']
        report['failed'] = sum(r['status'] in ('failed', 'needs_review') for r in report['records'])
        report['wall_seconds'] = round(time.monotonic() - started, 3)
        write_json(output / 'report.json', report, overwrite=True)
        write_text(output / 'report.md', render_run_markdown(report), overwrite=True)
        write_text(output / 'report.html', render_run_html(report, sample_titles=sample_titles), overwrite=True)

    def before():
        totals = _totals(clients)
        if (totals['http_attempts'] >= max_http_attempts or totals['known_prompt_tokens'] >= max_input_tokens
                or totals['known_completion_tokens'] >= max_output_tokens):
            raise RunBudgetExhausted('达到调用或已知 token 预算，停止启动请求')

    try:
        persist()
        for index, (sample, row) in enumerate(zip(samples, report['records']), 1):
            folder = output / 'samples' / f'{index:03d}'
            if progress is not None:
                progress.update('准备模型输入', current=(index, sample.stage, sample.sample_id))
            row.update(status='running', started_at=time.time())
            sample_started = time.monotonic()
            client = ReceiptClient(effective, folder / 'calls', before, persist, max_seconds=max_seconds,
                                   progress=progress)
            clients.append(client)
            persist()
            stop = False
            try:
                before()
                if mode == 'grounded':
                    result = extract_grounded(sample, client, folder / 'audit',
                                              step_progress=client.audit_step if progress is not None else None,
                                              publish_partial=True)
                elif isinstance(sample, RequirementSample):
                    from .requirement_pipeline import extract_requirement
                    result = extract_requirement(sample, client, mode)
                else:
                    result = extract(sample, client, mode)
                if progress is not None:
                    progress.update('校验并保存结果')
                save_result(folder / 'result.json', result, sample=sample)
                validate_saved(result, sample)
                write_text(folder / 'result.html', render_result_html(result, sample))
                row.update(status='success', items=len(result['items']), open_questions=len(result['open_questions']),
                           result_digest=result['result_digest'])
                if review := result.get('publication_review'):
                    row.update(status='published_with_review', items_to_review=review['original_items'] - row['items'],
                               questions_to_review=review['original_questions'] - row['open_questions'])
                if prior := result.get('baseline_publication_review'):
                    row.update(status='published_with_review', items_to_review=len(prior['items_to_review']),
                               questions_to_review=len(prior['questions_to_review']))
                eligibility = result.get('item_eligibility', {})
                if eligibility.get('held'):
                    row.update(status='published_with_review', eligibility_to_review=len(eligibility['held']))
                if fallback := (result.get('reconcile_fallback') or eligibility.get('fallback_reason')):
                    key = 'eligibility_fallback' if eligibility else 'reconcile_fallback'
                    row.update(status='published_with_review', **{key: fallback})
                    if any(c.get('transport_status') == 'unknown' for c in client.calls):
                        report['status'], stop = 'unknown', True
                    elif eligibility.get('budget_exhausted'):
                        report['status'], stop = 'budget_exhausted', True
                    elif any(f'HTTP {code}' in fallback for code in (401, 402, 403)):
                        report.update(status='failed', stop_reason='authentication_or_billing')
                        stop = True
            except (ValueError, OSError, ModelError) as error:
                unknown = any(c.get('transport_status') == 'unknown' for c in client.calls)
                if unknown:
                    row['status'], report['status'], stop = 'unknown', 'unknown', True
                elif isinstance(error, RunBudgetExhausted):
                    row['status'], report['status'], stop = 'not_completed', 'budget_exhausted', True
                elif isinstance(error, GroundedNeedsReview):
                    row['status'] = 'needs_review'
                else:
                    row['status'] = 'failed'
                row['error'] = str(error)
                if any('HTTP ' + str(code) in str(error) for code in (401, 402, 403)):
                    report['stop_reason'], stop = 'authentication_or_billing', True
                if stop and report['status'] == 'running':
                    report['status'] = 'failed'
            finally:
                row['metrics'] = client.metrics()
                row['wall_seconds'] = round(time.monotonic() - sample_started, 3)
                persist()
            if progress is not None:
                progress.update('整理运行报告', processed=report['published'] + report['failed'])
            if stop:
                break
        if report['status'] == 'running':
            published = report['published']
            if published == len(samples):
                report['status'] = 'completed_with_review' if report['review_pending'] else 'completed'
            else:
                report['status'] = 'partial' if published else 'failed'
        for index, (sample, row) in enumerate(zip(samples, report['records']), 1):
            if row['status'] in ('success', 'published_with_review'):
                continue
            page = output / 'samples' / f'{index:03d}' / 'result.html'
            if page.exists():
                continue
            write_text(page, render_unavailable_stage_html(row, sample))
            row['report_available'] = True
        persist()
    except BaseException:
        report['status'] = 'interrupted'
        for row in report['records']:
            if row['status'] == 'running':
                row['status'] = 'interrupted'
        persist()
        raise
    return report
