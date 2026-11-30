"""Versioned stage literals bind to complete, case-sensitive source tokens."""
import unittest

from decision_memory.evaluation import digest
from decision_memory.field_grounding import (
    LEGACY_SYMBOLS, LITERAL_POLICY_V2, LITERAL_POLICY_V3, stage_symbol_present, stage_symbols,
    validate_literal_grounding,
)


def compiled(text, *quotes):
    return {'memory_index': [{'knowledge_key': 'archive'}], 'items': [{
        'conclusion': {'text': text, 'evidence': [
            {'source_id': f'A{index}', 'quote': quote} for index, quote in enumerate(quotes, 1)]},
        'reason': {'text': '未说明', 'evidence': []},
        'boundary': {'text': '未说明', 'evidence': []},
    }]}


class StageLiteralTests(unittest.TestCase):
    def test_sigil_is_retained_and_requires_the_complete_case_sensitive_identifier(self):
        self.assertEqual(stage_symbols('开启 `$cacheBlob`。'), ['$cacheBlob'])
        self.assertTrue(stage_symbol_present('$cacheBlob', '设置（$cacheBlob）。'))
        for quote in ('cacheBlob', '$cacheBlobLegacy', '$CacheBlob', '$$cacheBlob', 'x$cacheBlob'):
            with self.subTest(quote=quote):
                self.assertFalse(stage_symbol_present('$cacheBlob', quote))

    def test_complete_paths_include_templates_suffixes_and_directory_slashes(self):
        for path in ('/archive/<environment>/<kind>/<sha256>.json', '<region>/<name>.json',
                     '/status/{job_id}.json', '/status/{job_id}/inspect', './archive/',
                     'archive/', '@org/dashboard-kit'):
            with self.subTest(path=path):
                self.assertEqual(stage_symbols(f'路径（{path}.）'), [path])
                self.assertTrue(stage_symbol_present(path, f'路径 `{path}`。'))

    def test_paths_require_the_same_complete_literal_in_the_quote(self):
        for path, wrong in (
            ('/status/{job_id}.json', '/status/{job_id}'),
            ('/status/{job_id}.json', '/status/{jobId}.json'),
            ('/status/{job_id}.json', '/status/{job_id.json'),
            ('/status/{job_id}.json', '/status/{job_id}.json.bak'),
            ('/status/{job_id}.json', '/status/{job_id}.json}'),
            ('/status/{job_id}.json', '/STATUS/{job_id}.json'),
            ('/archive/<kind>/data', '/archive/<kind/data'),
            ('/archive/<kind>/data', 'prefix/archive/<kind>/data'),
            ('archive/', 'archive'),
            ('archive/', 'archive/data'),
            ('archive/', 'archive/<data'),
            ('archive/', 'archive/*'),
            ('@org/dashboard-kit', '@org/dashboard-kit-extra'),
        ):
            with self.subTest(path=path, wrong=wrong):
                self.assertFalse(stage_symbol_present(path, f'路径 `{wrong}`。'))

    def test_byte_quantities_have_no_path_or_unit_bindings(self):
        for text in ('限制 200 MiB/8 MiB。', '限制 1.5 GiB / 512 MiB。', '限制 8MiB。',
                     '限制 240/12 MiB。', '限制 18 / 9 GiB。'):
            with self.subTest(text=text):
                self.assertEqual(stage_symbols(text), [])
        self.assertEqual(stage_symbols('实际文件 `MiB/8`。'), ['MiB/8'])
        self.assertTrue(stage_symbol_present('MiB/8', '实际文件 (MiB/8).'))
        self.assertFalse(stage_symbol_present('MiB/8', '使用 200 MiB/8 MiB。'))

    def test_v3_byte_labels_in_prose_do_not_require_a_code_binding(self):
        statement = '界面写 100 MB，程序按 100 MiB（104,857,600 字节）判断，显示单位 MB 与实际单位 MiB 不同。'
        value = compiled(statement, '界面按 100 MB 显示，代码按 100 MiB（104,857,600 字节）判断。')
        with self.assertRaisesRegex(ValueError, 'archive.conclusion: MiB'):
            validate_literal_grounding(value, policy=LITERAL_POLICY_V2)
        policy = LITERAL_POLICY_V3
        proof = validate_literal_grounding(value, policy=policy)
        self.assertEqual(proof['fields'][0]['symbols'], [])
        self.assertEqual(proof['policy_digest'], digest(policy))
        self.assertEqual(stage_symbols('`GiB`（二进制单位）；KiB (binary unit)。', policy=policy), [])

    def test_v3_preserves_byte_spellings_in_explicit_code_literals(self):
        policy = LITERAL_POLICY_V3
        statement = '调用 MiB(size)，读取 $MiB、config.MiB、codec::MiB，最后写入 /archive/MiB/data 和 MiB/8。'
        self.assertEqual(stage_symbols(statement, policy=policy),
                         ['$MiB', '/archive/MiB/data', 'MiB', 'MiB/8', 'codec::MiB', 'config.MiB'])
        self.assertFalse(stage_symbol_present('MiB', '单位用 MiB，限额 10 MiB。', policy=policy))
        self.assertTrue(stage_symbol_present('MiB', '调用 `MiB(size)`。', policy=policy))
        with self.assertRaisesRegex(ValueError, 'archive.conclusion: MiB'):
            validate_literal_grounding(compiled('调用 MiB(size)。', '单位用 MiB。'), policy=policy)

    def test_v2_still_binds_bare_byte_labels_for_existing_results(self):
        self.assertEqual(digest(LITERAL_POLICY_V2), '0c0dd6c7a432576d35c52e8a29b8d7d4b6c2ac480fb8c510bbd9364cfd27593d')
        self.assertEqual(stage_symbols('真实单位 MiB。'), ['MiB'])
        self.assertTrue(stage_symbol_present('MiB', '真实单位 MiB。'))

    def test_explicit_ellipsis_path_requires_an_exact_cited_absolute_suffix(self):
        abbreviated = '.../report-items/{reportId}/render'
        full = '/svc/v1/report-items/{reportId}/render'
        statement = f'调用 GET {abbreviated} 与 POST …/refresh。'
        self.assertEqual(stage_symbols(statement), [abbreviated, '…/refresh'])
        proof = validate_literal_grounding(compiled(statement, f'GET {full}', 'POST /svc/v1/refresh'),
                                           policy=LITERAL_POLICY_V2)
        self.assertEqual(proof['fields'][0]['symbols'], [
            {'symbol': abbreviated, 'source_ids': ['A1']}, {'symbol': '…/refresh', 'source_ids': ['A2']},
        ])
        for wrong in ('/svc/v1/wrong-report-items/{reportId}/render', '/svc/v1/report-items/{id}/render',
                      f'{full}/extra', full.lstrip('/'), abbreviated):
            with self.subTest(wrong=wrong):
                self.assertFalse(stage_symbol_present(abbreviated, f'GET {wrong}'))
        self.assertFalse(stage_symbol_present('/report-items/{reportId}/render', full))

    def test_bare_method_name_matches_exact_final_http_route_segment(self):
        endpoint = 'renderReportPreview'
        route = f'/svc/v1/reports/{endpoint}'
        self.assertTrue(stage_symbol_present(endpoint, f'调用 POST `{route}`。'))
        self.assertTrue(stage_symbol_present(endpoint, f'DELETE {route}.'))
        for wrong in (route, f'READ {route}', f'XPOST {route}', f'POST {route}/child',
                      f'POST {route}Legacy', f'POST {route}.html', 'POST /svc/other',
                      f'POST .../reports/{endpoint}', f'POST /svc/reports/{{{endpoint}}}'):
            with self.subTest(wrong=wrong):
                self.assertFalse(stage_symbol_present(endpoint, wrong))

    def test_generic_prose_before_a_slash_does_not_create_a_directory_binding(self):
        self.assertEqual(stage_symbols('记录 ID/名称或 id/名称，接收 HTTP/JSON 请求。'), [])
        self.assertEqual(stage_symbols('目录是 /api/ID/。目录 `id/`保存数据。'), ['/api/ID/', 'id/'])

    def test_only_standalone_mysql_spellings_share_a_binding(self):
        self.assertEqual(stage_symbols('使用 mysql。'), ['mysql'])
        self.assertTrue(stage_symbol_present('MySQL', '后端（mysql）。'))
        self.assertTrue(stage_symbol_present('mysql', '后端是 MySQL.'))
        for quote in ('MYSQL', 'mysqlDriver', 'mysql-client', 'managed-mysql', 'db.mysql',
                      'mysql.port', 'mysql::open', 'db#mysql', '/data/mysql', '$mysql',
                      'mysql://host', 'mysql:3306', 'mysql@8', '<mysql>', '${mysql}',
                      r'bin\mysql', 'mysql()', 'mysql[8]'):
            with self.subTest(quote=quote):
                self.assertFalse(stage_symbol_present('MySQL', quote))

    def test_other_code_symbols_keep_exact_case_and_component_boundaries(self):
        self.assertTrue(stage_symbol_present('cacheBlob', '调用 cacheBlob()。'))
        self.assertTrue(stage_symbol_present('config.cacheBlob', '使用 config.cacheBlob.'))
        for symbol, wrong in (('cacheBlob', 'CacheBlob'), ('cacheBlob', 'precacheBlob'),
                              ('cacheBlob', 'cacheBlobLegacy'), ('cacheBlob', '$cacheBlob'),
                              ('config.cacheBlob', 'outer.config.cacheBlob'),
                              ('config.cacheBlob', 'config.cacheBlob.child')):
            with self.subTest(symbol=symbol, wrong=wrong):
                self.assertFalse(stage_symbol_present(symbol, wrong))

    def test_bare_identifier_uses_a_whole_stage_token(self):
        for quote in ('config.cacheBlob', 'cacheBlob.child', '/tmp/cacheBlob', '/cacheBlob',
                      '${cacheBlob}', r'bin\cacheBlob', 'cacheBlob-child', 'prior-cacheBlob'):
            with self.subTest(quote=quote):
                self.assertFalse(stage_symbol_present('cacheBlob', quote))
        self.assertTrue(stage_symbol_present('cacheBlob', '执行（cacheBlob()）。'))
        self.assertTrue(stage_symbol_present('cacheBlob', '触发 cacheBlob.'))
        self.assertEqual(stage_symbols('读取 ${cacheBlob}。'), [])

    def test_legacy_matching_keeps_recorded_bare_identifier_bindings(self):
        value = compiled('调用 cacheBlob。', '调用 config.cacheBlob。')
        legacy = validate_literal_grounding(value)
        self.assertEqual(legacy['fields'][0]['symbols'], [{'symbol': 'cacheBlob', 'source_ids': ['A1']}])
        with self.assertRaisesRegex(ValueError, r'archive\.conclusion.*cacheBlob'):
            validate_literal_grounding(value, policy=LITERAL_POLICY_V2)

    def test_opt_in_proof_records_the_version_bindings_and_input(self):
        value = compiled('用 $cacheBlob 记录 MySQL。', '记录 mysql。', '记录 $cacheBlob。')
        proof = validate_literal_grounding(value, policy=LITERAL_POLICY_V2)
        self.assertEqual(proof['policy'], 'source-symbols-v2')
        self.assertEqual(proof['policy_digest'], digest(LITERAL_POLICY_V2))
        self.assertEqual(proof['input_digest'], digest(value))
        self.assertEqual(proof['fields'][0], {'knowledge_key': 'archive', 'field': 'conclusion', 'symbols': [
            {'symbol': '$cacheBlob', 'source_ids': ['A2']}, {'symbol': 'MySQL', 'source_ids': ['A1']},
        ]})

    def test_false_or_empty_quote_cannot_supply_a_binding(self):
        for value in (compiled('使用 /archive/<kind>/data'),
                      compiled('使用 /archive/<kind>/data', '/archive/<kind/data'),
                      compiled('设置 $cacheBlob', '$otherBlob')):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, r'archive\.conclusion'):
                validate_literal_grounding(value, policy=LITERAL_POLICY_V2)

    def test_default_and_legacy_proofs_retain_their_policy_identity(self):
        value = compiled('调用 cacheBlob。', '调用 cacheBlob。')
        for options, policy_digest in (
            ({}, '270f88d13409cb44334d595d5a52bae8a03c8c5183f7c8e245eaf47e521a4a54'),
            ({'pattern': LEGACY_SYMBOLS}, 'c941e2bd482e13466907bdc515dc638846fa2e3b8321dfaa568556b31c203eca'),
        ):
            with self.subTest(options=options):
                proof = validate_literal_grounding(value, **options)
                self.assertEqual(proof['policy'], 'source-symbols-v1')
                self.assertEqual(proof['policy_digest'], policy_digest)
                self.assertEqual(proof['fields'][0]['symbols'], [{'symbol': 'cacheBlob', 'source_ids': ['A1']}])


if __name__ == '__main__':
    unittest.main()
