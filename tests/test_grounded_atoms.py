import unittest

from decision_memory.grounded_atoms import V14_ATOM_POLICY, atoms, present


class CapacityEvidenceTests(unittest.TestCase):
    def test_compact_spaced_and_exact_byte_equivalents(self):
        for claim, quote in (('80 MB', '归档上限80MB。'), ('80MB', '归档上限 80\u00a0MB。'),
                             ('1 GiB', '容量 1,024MiB。'), ('0.75 MiB', '空间预算768 KiB。'),
                             ('2 MB', '最多 2,000,000 字节。'), ('80 MB', 'Up to 80 MB per file.')):
            with self.subTest(claim=claim, quote=quote):
                amount, = atoms(claim)
                self.assertTrue(present(amount, quote))
        second, = atoms('100 MB')
        self.assertTrue(present(second, '分别限制 80 MB,100 MB。'))

    def test_a_size_does_not_match_a_different_unit_type_or_larger_quantity(self):
        amount, = atoms('80 MB')
        for quote in ('80 MiB', '180 MB', '80', '80 人', '80Mb', '80 MB/s', '80MB／秒',
                      '80 MB per second', '80 MB/10 秒', '80 MB per 5 seconds', '80 MB 每 2 秒',
                      '1 / 80 MB', 'quota_80MB', '/archive/80MB', '80MB.txt', 'file#80MB'):
            with self.subTest(quote=quote):
                self.assertFalse(present(amount, quote))

    def test_compact_capacity_does_not_prove_an_ordinary_count(self):
        count, = atoms('仅接受 80 条记录。')
        self.assertFalse(present(count, '归档上限80MB。'))
        self.assertEqual(present(count, '归档上限 80 MB。'),
                         present(count, '归档上限 80 MB。', policy=V14_ATOM_POLICY))
        self.assertTrue(present(count, '允许保存 80 条记录。'))

    def test_two_explicit_storage_budgets_are_checked_individually(self):
        budgets = atoms('512MiB/8MiB')
        self.assertEqual([value['text'] for value in budgets], ['512MiB', '8MiB'])
        self.assertTrue(present(budgets[0], '预算 512 MiB / 8 MiB。'))
        self.assertTrue(present(budgets[1], '预算 512 MiB / 8 MiB。'))
        self.assertFalse(present(budgets[1], '预算 512 MiB / 8 MB。'))

    def test_threshold_increment_uses_the_unique_explicit_base_in_its_field(self):
        base, increment = atoms('阈值为 64 MiB，阈值加 1 字节即拒绝。')
        self.assertTrue(present(base, '67,108,864 字节通过。'))
        self.assertTrue(present(increment, '67,108,865 字节拒绝。'))
        self.assertFalse(present(increment, '67,108,866 字节拒绝。'))
        self.assertFalse(present(increment, '表头留 1 字节。'))
        self.assertTrue(present(increment, '阈值加 1 字节值应当拒绝。'))
        conflicting = atoms('阈值为 64 MiB，也曾用阈值为 65 MiB。阈值加 1 字节即拒绝。')[-1]
        self.assertFalse(present(conflicting, '67,108,865 字节拒绝。'))
        unrelated = atoms('文件上限为 64 MiB，缓存上限加 1 字节即拒绝。')[-1]
        self.assertFalse(present(unrelated, '67,108,865 字节拒绝。'))

    def test_same_written_size_can_be_an_absolute_amount_and_an_increment(self):
        header, increment = atoms('表头占用 1 字节，阈值加 1 字节即拒绝。')
        self.assertTrue(present(header, '表头占用 1 字节。'))
        self.assertFalse(present(increment, '表头占用 1 字节。'))


class DurationEvidenceTests(unittest.TestCase):
    def test_ranges_can_share_the_upper_duration_unit(self):
        for claim, source in [('20 秒', '片段先按 20 到 90 秒的时长送审。'),
                              ('20 秒', 'Keep clips between 20–90s.'),
                              ('90 秒', 'Keep clips from 20-90s.'),
                              ('90 秒', 'Wait 1.5 to 2.5 minutes.'),
                              ('3 个工作日', '使用 3 至 5 个工作日。')]:
            with self.subTest(claim=claim, source=source):
                amount, = atoms(claim)
                self.assertTrue(present(amount, source))

    def test_range_does_not_take_a_unit_from_unrelated_or_partial_values(self):
        amount, = atoms('20 秒')
        for source in ('20 个片段在 90 秒内提交。', '先选 20 个片段，再等 90 秒。',
                       '检查码为 120–190 秒。', '取值为 -20 到 90 秒。',
                       '进度为 1 / 20 到 90 秒。', '第 20 到 90 秒标记试听。',
                       '范围为 20 到 90 个工作日。', '离线 20 到 90。'):
            with self.subTest(source=source):
                self.assertFalse(present(amount, source))

    def test_predicted_range_binds_both_ends_as_durations(self):
        lower = next(row for row in atoms('允许 20 人参加，在 20 至 90 秒内完成。')
                     if 'time-seconds:20' in row['keys'])
        self.assertIn('time-seconds:20', lower['keys'])
        self.assertTrue(present(lower, '最低时长为 20 秒。'))
        self.assertFalse(present(lower, '允许 20 位评审。'))

    def test_shift_log_does_not_introduce_a_next_day_requirement(self):
        self.assertEqual(atoms('班次日志以确认事件为准。'), [])
        self.assertEqual(atoms('依次日志归档。'), [])
        self.assertEqual(atoms('次日归档班次日志。'), [
            {'text': '次日', 'keys': ['relative-calendar-day:next']},
        ])

    def test_week_duration_does_not_match_the_start_of_a_compound_word(self):
        week, = atoms('保留一个周。')
        self.assertIn('time-seconds:604800', week['keys'])
        for source in ('同一个周转箱可能有多次扫码。', '已完成三个周期。', '有 1 个周报待看。'):
            with self.subTest(source=source):
                self.assertEqual(atoms(source), [])
                self.assertFalse(present(week, source))
        for source in ('一个周以后归档。', '最近 1 周内入库。', '在一周期间保留记录。', '等待 7 天。'):
            with self.subTest(source=source):
                self.assertTrue(present(week, source))

    def test_spelled_english_units_support_the_same_chinese_duration(self):
        for claim, source in [('21 天', 'Available for 21 calendar days after closure.'),
                              ('120 分钟', 'Entries remain visible for 2 hours.'),
                              ('14 天', 'The temporary hold is 2 weeks.')]:
            with self.subTest(claim=claim, source=source):
                self.assertTrue(present(atoms(claim)[0], source))

    def test_a_bare_number_or_business_day_cannot_supply_a_calendar_duration(self):
        duration, = atoms('21 天')
        for source in ('21 business days', '21 hours', '21 completed packets', '21 business days or later'):
            with self.subTest(source=source):
                self.assertFalse(present(duration, source))

    def test_written_durations_match_compound_units_and_equivalent_hours(self):
        pairs = [('七天', 'This is a seven-calendar-day minimum.'),
                 ('二十四小时', 'The notice has a one-day validity period.'),
                 ('72 小时', 'Apply the three-calendar-day cutoff.'),
                 ('四天', 'A ninety-six-hour window starts at approval.')]
        for claim, source in pairs:
            with self.subTest(claim=claim, source=source):
                found = atoms(claim)
                self.assertEqual(len(found), 1)
                self.assertTrue(present(found[0], source))

    def test_written_duration_does_not_accept_business_days_or_a_number_suffix(self):
        found = atoms('七天')
        self.assertEqual(len(found), 1)
        for source in ('seven business days', 'seven approvals', 'one hundred and seven days', '一百零七天'):
            with self.subTest(source=source):
                self.assertFalse(present(found[0], source))

    def test_workday_durations_share_a_count_without_becoming_elapsed_time(self):
        for claim in ('三个工作日', '3 个工作日', 'three-business-day', '3 working days'):
            with self.subTest(claim=claim):
                found = atoms(claim)
                self.assertEqual(len(found), 1)
                self.assertIn('business-days:3', found[0]['keys'])
                self.assertTrue(present(found[0], 'Allow three workdays on the office calendar.'))
                for source in ('3 days', '72 hours', '3 applications', 'four working days'):
                    self.assertFalse(present(found[0], source))
        self.assertFalse(present(atoms('72 小时')[0], 'two hundred and three business days'))

    def test_workday_binding_rejects_a_fraction_decimal_suffix_and_negative_count(self):
        duration, = atoms('三个工作日')
        for source in ('1 / 3 个工作日', '二点三个工作日', '1 point three working days', '−3 working days'):
            with self.subTest(source=source):
                self.assertFalse(present(duration, source))

    def test_explicit_elapsed_hours_and_natural_days_bind_without_borrowing_workdays(self):
        for claim in ('72 小时', '3个自然日', '七十二个连续小时'):
            with self.subTest(claim=claim):
                found = atoms(claim)
                self.assertEqual(len(found), 1)
                self.assertTrue(present(found[0], 'Close exactly 72 elapsed hours before the launch.'))
                self.assertFalse(present(found[0], 'Three business days on the local calendar.'))

    def test_next_workday_is_a_relative_anchor_not_a_one_day_duration(self):
        found = atoms('从下一个工作日开门时起算')
        self.assertEqual(len(found), 1)
        self.assertIn('relative-business-day:next', found[0]['keys'])
        self.assertTrue(present(found[0], 'Start at opening on the next business day.'))
        self.assertFalse(present(found[0], 'Allow one business day.'))
        self.assertTrue(present(atoms('尚剩下一个工作日')[0], 'Allow one business day.'))

    def test_business_hours_use_their_own_unit_and_support_chinese_counts(self):
        found = atoms('批准后两个工作小时内')
        self.assertEqual(len(found), 1)
        self.assertTrue(present(found[0], 'within two business hours of approval'))
        self.assertFalse(present(found[0], 'within two elapsed hours of approval'))
        self.assertFalse(present(found[0], 'within two business days of approval'))

    def test_relative_calendar_day_does_not_create_an_elapsed_duration(self):
        anchor, = atoms('下一个自然日开门')
        self.assertEqual(anchor['keys'], ['relative-calendar-day:next'])
        self.assertTrue(present(anchor, 'at the next calendar day'))
        duration, = atoms('一个自然日')
        self.assertFalse(present(duration, '下一个自然日开门'))

    def test_unquantified_business_day_does_not_supply_duration(self):
        duration, = atoms('一个工作日内')
        self.assertFalse(present(duration, 'Start at opening on a business day.'))
        self.assertTrue(present(duration, 'Complete the form within a business day.'))

    def test_half_and_mixed_working_durations_have_exact_typed_values(self):
        for claim, quote, key in [('半个工作日', 'Allow half a workday.', 'business-days:0.5'),
                                  ('一个半工作小时', 'Allow one and a half business hours.', 'business-hours:1.5')]:
            with self.subTest(claim=claim):
                duration, = atoms(claim)
                self.assertIn(key, duration['keys'])
                self.assertTrue(present(duration, quote))
        duration, = atoms('一个工作小时')
        self.assertFalse(present(duration, 'Allow half a business hour.'))

    def test_common_relative_day_spellings_keep_the_direction_and_day_type(self):
        for claim in ('次一工作日开门', '次工作日开门', '下一工作日开门'):
            with self.subTest(claim=claim):
                anchor, = atoms(claim)
                self.assertEqual(anchor['keys'], ['relative-business-day:next'])
                self.assertTrue(present(anchor, 'Open the next workday.'))
                self.assertFalse(present(anchor, 'Open the previous workday.'))
        anchor, = atoms('同一工作日内处理')
        self.assertTrue(present(anchor, 'Process on the same business day.'))
        self.assertFalse(present(anchor, 'Process within one business day.'))

    def test_fraction_suffix_is_not_a_whole_workday_count(self):
        duration, = atoms('三个工作日')
        for quote in ('Allow 1 ⁄ 3 working days.', '保留三分之三个工作日'):
            with self.subTest(quote=quote):
                self.assertFalse(present(duration, quote))

    def test_changing_to_another_date_does_not_imply_a_day_of_delay(self):
        date, = atoms('可调整到另一天')
        self.assertEqual(date['keys'], ['relative-calendar-day:another'])
        self.assertTrue(present(date, 'Move the booking to another day.'))
        self.assertFalse(present(date, 'Wait one day before confirming.'))
        duration, = atoms('等待一天')
        self.assertFalse(present(duration, '可调整到另一天'))

    def test_relative_date_supports_local_day_and_preserves_direction(self):
        previous, = atoms('上一本地自然日')
        self.assertTrue(present(previous, 'Use the previous local calendar day.'))
        self.assertFalse(present(previous, 'Use the next local calendar day.'))
        following, = atoms('次日归档')
        self.assertTrue(present(following, 'Archive the following day.'))

    def test_advance_notice_and_each_occurrence_do_not_become_relative_dates(self):
        duration, = atoms('需要至少提前一天提交预约')
        self.assertTrue(present(duration, 'Submit the booking at least one day in advance.'))
        self.assertEqual(atoms('每次日终汇总必须保留'), [])

    def test_actual_rescheduling_language_binds_the_new_date(self):
        anchor, = atoms('改期到另一天')
        self.assertTrue(present(anchor, 'Reschedule the booking for another day.'))
        self.assertTrue(present(anchor, 'Choose another day for the booking.'))
        self.assertFalse(present(anchor, 'Keep the existing booking for another day.'))

    def test_singular_article_in_english_duration_supports_one_unit(self):
        hour, = atoms('约一个小时之前')
        self.assertTrue(present(hour, 'The technicians start about an hour ahead of setup.'))
        self.assertFalse(present(hour, 'The technicians start half an hour ahead of setup.'))
        minute, = atoms('一分钟内')
        self.assertTrue(present(minute, 'Finish in a minute.'))
        self.assertFalse(present(minute, 'Finish within a working hour.'))
