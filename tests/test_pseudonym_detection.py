"""Occurrence fidelity and local restoration in a synthetic proposal."""

from unicodedata import normalize
import unittest

from colvia._copydesk.engine.copy_names import Name, RegisteredNames, compound_edge, key, word_pattern
from colvia.pseudonym_detection import contains_private, detect, label_for, private_pattern, rule_name
from colvia.pseudonym_limits import NAMES_COUNT
from colvia.pseudonym_result_names import UnresolvedReferences, references, restore_names


def project(text, **options):
    hits = detect(text, **options)
    parts, mapping = [], {}
    cursor = 0
    for hit in hits:
        if not cursor <= hit.start < hit.end <= len(text):
            raise AssertionError('invalid or overlapping offsets')
        parts.extend((text[cursor:hit.start], hit.replacement))
        cursor = hit.end
        if hit.reversible:
            value = text[hit.start:hit.end]
            if mapping.setdefault(hit.replacement, value) != value:
                raise AssertionError('ambiguous label')
    return ''.join(parts) + text[cursor:], mapping, hits


def restore(text, mapping, *, limit=65536, unknown=True):
    return restore_names(text, mapping, input_size=len(text.encode()), max_bytes=limit,
                         allow_unknown=unknown, correct_particles=False)


class DocumentDetection(unittest.TestCase):
    def test_decimal_masks_do_not_match_a_larger_number_quantity_version_or_host(self):
        from colvia.pseudonym_chat import prepare_question
        for lang, mask in (('ko', '〔가림〕'), ('en', '〔Masked〕')):
            for value in ('10', '1000', '47802', '00987654321', '123456789012', '001122334455667788'):
                ordinary = f'5{value}건 {value}0 tasks 0{value}0 v2.{value}.1'
                self.assertEqual(ordinary, prepare_question(ordinary, {}, lang, hidden=[value]))
                self.assertFalse(contains_private(ordinary, [value]))
                self.assertEqual(f'({mask}) {mask}는', prepare_question(
                    f'({value}) {value}는', {}, lang, hidden=[value]))
            ordinary = '10000건 web-1000 1000건 v1000 0.1000.4 1000:31 12,1000 １１０００'
            self.assertEqual(ordinary + ' ' + mask, prepare_question(
                ordinary + ' １０００', {}, lang, hidden=['1000']))
            self.assertEqual(mask + ' ' + mask, prepare_question(
                '1000 10000', {}, lang, hidden=['1000', '10000']))

    def test_numeric_assignment_does_not_absorb_an_unrelated_host(self):
        from colvia.pseudonym_chat import prepare_question
        for field in ('UID', 'OTP', '비밀번호'):
            text = f'{field}: 1000\n서버명: web-1000\nv2.1000.1'
            copy, mapping, hits = project(text)
            self.assertTrue(hits[0].locked and not hits[0].exception_allowed)
            self.assertEqual(['web-1000'], list(mapping.values()))
            self.assertEqual(2, len(hits))
            self.assertEqual(text.replace('1000', hits[0].replacement, 1).encode(),
                             restore(copy, mapping)[0])
            self.assertEqual(f'{hits[1].replacement}: {hits[0].replacement}', prepare_question(
                'web-1000: 1000', mapping, 'ko', hidden=['1000']))

    def test_numeric_limits_still_protect_embedded_secrets_and_cloud_accounts(self):
        from colvia.pseudonym_chat import prepare_question
        for value, text in (('123456789012', 'archive-123456789012-prod'),
                            ('5207', 'prefix5207suffix'), ('Sample7', 'prefixSample7suffix')):
            self.assertTrue(contains_private(text, [value]))
            self.assertNotIn(value, prepare_question(text, {}, 'en', hidden=[value]))
        self.assertFalse(contains_private('archive-1234567890123-prod', ['123456789012']))

    def test_only_jwt_shapes_and_failed_samples_are_private(self):
        token = 'eyJDemo.e30.NotSigned'
        samples = [token, 'fail99.void.bad', 'bad.sig.xx']
        source = f'{token}\nJWT 실패용 예시: {samples[1]}\nJWT failure sample: {samples[2]}'
        for lang in ('ko', 'en'):
            copy, mapping, hits = project(source, language=lang)
            self.assertEqual(samples, [source[h.start:h.end] for h in hits])
            self.assertTrue(all(h.locked and not h.exception_allowed for h in hits))
            self.assertFalse(mapping)
            self.assertTrue(all(value not in copy for value in samples))
            self.assertFalse(detect('JWT: header.payload.signature\nJWT 토큰은 30분 후 만료된다.', language=lang))
            self.assertEqual(['domain'], [h.kind for h in detect('alpha.example.invalid', language=lang)])

    def test_cloud_paths_split_at_numbers_and_never_restore_private_parts(self):
        account = '000001234567'
        secret, role, bucket = 'sandbox/demo-only', 'demo-reader', 'test-store/notes'
        text = (f'arn:aws:iam::{account}:role/{role}\n'
                f'arn:aws:secretsmanager:us-test-1:{account}:secret:{secret}\n'
                f'arn:aws:s3:::{bucket}\narchive-{account}-test')
        for lang in ('ko', 'en'):
            copy, mapping, hits = project(text, language=lang)
            self.assertEqual({role, bucket}, set(mapping.values()))
            self.assertEqual([account, account, secret, account],
                             [text[h.start:h.end] for h in hits if h.locked])
            self.assertTrue(all(not h.exception_allowed for h in hits))
            for value in (account, secret):
                self.assertNotIn(value, copy)
                self.assertNotIn(value.encode(), restore(copy, mapping)[0])
            for value in (role, bucket):
                self.assertNotIn(value, copy)
                self.assertIn(value.encode(), restore(copy, mapping)[0])

    def test_cloud_cues_are_required_for_unseen_numbers(self):
        for label in ('S3 버킷명: ', 'Bucket: ', '자원명: ', 'Resource name: ', 'aws-'):
            text = label + 'demo-000000123456-trial'
            copy, mapping, hits = project(text)
            self.assertNotIn('000000123456', copy)
            self.assertNotIn('000000123456', repr(mapping))
            self.assertTrue(any(h.locked and not h.exception_allowed for h in hits))
        self.assertFalse(detect('untagged-000000123456\naws-build-202502011230\n202501021530'))

    def test_links_stay_independent_across_cell_breaks(self):
        left, right = 'https://first.invalid/', 'https://second.invalid/path'
        for sep in (' ', '\xa0', '\n', '↵', '⏎', r'\n', ','):
            text = left + sep + right
            for kind in ('txt', 'pdf'):
                copy, mapping, hits = project(text, kind=kind)
                self.assertEqual([left, right], [text[h.start:h.end] for h in hits])
                self.assertEqual([left, right], list(mapping.values()))
                self.assertIn(sep, copy)
                self.assertEqual(text.encode(), restore(copy, mapping)[0])

    def test_legal_particle_does_not_make_an_extra_alias(self):
        for name, suffix in (('㈜물빛상점', '이'), ('(주)예시배', '가'), ('주식회사 겨울달', '은')):
            text = f'제안사: {name}\n{name}{suffix} 점검을 실시한다.'
            copy, mapping, hits = project(text)
            self.assertEqual([name, name], [text[h.start:h.end] for h in hits])
            self.assertEqual([name], list(mapping.values()))
            self.assertIn(hits[0].replacement+suffix, copy)
            self.assertEqual(text.encode(), restore(copy, mapping)[0])

    def test_short_private_identifier_stays_whole_in_aliases_and_questions(self):
        from colvia.pseudonym_chat import prepare_question
        for language, label, count in (('ko', '서버명', '100건을 처리한다.'),
                                        ('en', 'Host', 'Handle 100 records.')):
            text = f'UID: 10\nIP: 10.20.3.1\n{label}: web-10'
            copy, mapping, hits = project(text, language=language)
            self.assertEqual(['number', 'ip', 'host'], [h.kind for h in hits])
            self.assertTrue(hits[0].locked)
            self.assertEqual({'10.20.3.1', 'web-10'}, set(mapping.values()))
            mask = hits[0].replacement
            self.assertEqual(text.replace('UID: 10', 'UID: '+mask).encode(), restore(copy, mapping)[0])
            question = count + ' (10) web-10 10.20.3.1'
            self.assertEqual(count + ' (' + mask + ') ' + hits[2].replacement + ' ' + hits[1].replacement,
                             prepare_question(question, mapping, language, hidden=('10',)))

    def test_short_value_boundaries_are_shared_by_both_normalized_views(self):
        for value in ('10', '７８', '410', 'Ray', 'Éva', '해솔', '삼나무'):
            pattern = private_pattern([normalize('NFD', value)])
            for surrounding in (value, value + '을', '계정: ' + value, f'({value})'):
                self.assertTrue(contains_private(surrounding, pattern), surrounding)
            for surrounding in ('label-' + value, 'node_' + value, 'a.' + value, value + '.node',
                                value + '20', '더' + value, value + '보관', value + '-file'):
                self.assertFalse(contains_private(surrounding, pattern), surrounding)
        for other in ('10.10.0.1', '10,000건', '10:30', '2020/10/30', '１０.2'):
            self.assertFalse(contains_private(other, ('10',)), other)
        for hidden in ('5207', 'Sample9Key', '111122223333'):
            self.assertTrue(contains_private('prefix'+hidden+'suffix', (hidden,)))

    def test_confirmed_repetitions_and_context_only_suggestions(self):
        for label, name in (('Client', 'Drift Library'), ('회사명', '작은별공방'),
                            ('회사명', 'Drift Library'), ('Client', '작은별공방')):
            text = f'{name}\n{label}: {name}\n{name}에게'
            copy, mapping, hits = project(text)
            self.assertEqual(['repeated', 'field', 'repeated'], [h.rule for h in hits])
            self.assertTrue(all(h.reversible and not h.uncertain for h in hits))
            self.assertEqual([name], list(mapping.values()))
            self.assertEqual(text.encode(), restore(copy, mapping)[0])
        for text in ('가온솔 과장님께\n가온솔 정기회의',
                     'Chris Kiln will coordinate the project.\nChris Kiln starts today.'):
            hits = detect(text)
            self.assertEqual(1, len(hits))
            self.assertTrue(hits[0].uncertain)
        hits = detect('Company: Willow Tree\nWILLOW TREE')
        self.assertEqual([False, True], [h.uncertain for h in hits])

    def test_number_in_resources_is_never_in_the_restoration_map(self):
        number = '000000000000'
        key_id = 'a0000000-0000-0000-0000-000000000001'
        text = (f'arn:aws:kms:us-test-1:{number}:key/{key_id}\n'
                f's3://test-{number}/plan\nhttps://node.invalid/{number}/path\n'
                f'{number}.dkr.ecr.us-test-1.amazonaws.com/service/demo\n'
                f'계정 번호: {number}')
        for lang in ('ko', 'en'):
            copy, mapping, hits = project(text, language=lang)
            masked = [h for h in hits if h.locked]
            self.assertEqual([number] * 5, [text[h.start:h.end] for h in masked])
            self.assertFalse(any(h.exception_allowed or h.bulk_allowed for h in masked))
            self.assertIn(key_id, mapping.values())
            self.assertNotIn(number, copy)
            self.assertFalse(any(number in v for v in mapping.values()))
            self.assertEqual(text.replace(number, masked[0].replacement).encode(), restore(copy, mapping)[0])

    def test_explicit_identification_in_prose_and_repeated_cloud_numbers(self):
        text = ('주민등록번호: 0000001234567 (예시)\n'
                'test-bucket-000000000000\nAccount ID: 000000000000\n'
                'archive-000000000000-final\nuntagged-111111111111')
        copy, mapping, hits = project(text)
        self.assertFalse(mapping)
        self.assertEqual(4, len(hits))
        self.assertNotIn('0000001234567', copy)
        self.assertNotIn('000000000000', copy)
        self.assertIn('untagged-111111111111', copy)
        self.assertTrue(all(h.locked and not h.exception_allowed for h in hits))

    def test_secret_embedded_in_a_longer_alias_masks_it_in_either_order(self):
        rows = ['비밀번호: SampleOnly23', 's3://new-sampleonly23-alpha',
                'https://project.invalid/SampleOnly23/path']
        for text in ('\n'.join(rows), '\n'.join(reversed(rows))):
            copy, mapping, hits = project(text)
            self.assertEqual(3, len(hits))
            self.assertFalse(mapping)
            self.assertFalse(any(h.exception_allowed for h in hits))
            self.assertTrue(all(h.locked for h in hits))
            self.assertNotIn('sampleonly23', copy.casefold())
            self.assertNotIn('sampleonly23', restore(copy, mapping)[0].decode().casefold())

    def test_private_values_are_literal_even_after_normalization(self):
        hidden = ['연못 A+B', "O'Neil", 'sample.7', '5207', '']
        for source in (hidden, private_pattern(hidden), iter(hidden)):
            self.assertTrue(contains_private(normalize('NFD', '새연못\t Ａ＋Ｂ제출'), source))
        for value in ('X O’NEIL-２', 'sample.72', 'x５２０７z'):
            self.assertTrue(contains_private(value, hidden))
        for value in ('연못 AAAB', 'sampleX7', '520', 'O-Neil'):
            self.assertFalse(contains_private(value, hidden))
        self.assertIsNone(private_pattern(()))
        self.assertFalse(contains_private('name', None))

    def test_disclosure_policy_is_per_occurrence_and_never_bulk(self):
        text = ('주소: 시험시 가람구 빛길 30\n생년월일: 1994.03.04\n'
                '문의: own@example.invalid\n전화: 010-0000-0052\n'
                '사번: HR-8403\n계좌번호: 777-223-100022\n'
                '인증코드: EXAMPLE-23\n주민등록번호: 000000-1000000')
        copy, mapping, hits = project(text)
        self.assertFalse(mapping)
        self.assertEqual(8, len(hits))
        self.assertTrue(all(h.locked and not h.bulk_allowed for h in hits))
        self.assertEqual([True]*4 + [False]*4, [h.exception_allowed for h in hits])
        self.assertEqual(8, copy.count('〔가림〕'))
        for h in hits:
            self.assertNotIn(text[h.start:h.end], rule_name(h.rule))
            self.assertNotEqual(rule_name(h.rule, 'ko'), rule_name(h.rule, 'en'))
        for secret_label in ('비밀번호', '계정 번호', 'OTP', 'Account number'):
            conflict = '전화: 010-0000-0052\n' + secret_label + ': 010-0000-0052'
            matches = detect(conflict)
            self.assertEqual(2, len(matches))
            self.assertTrue(all(h.locked and not h.exception_allowed for h in matches))

    def test_typed_identifiers_keep_technical_terms_and_boundaries(self):
        text = ('버전 1.2.3.4 / Next.js / UTF-8\n'
                'DB 19c(192.0.2.11:8080)\n데이터베이스명/스키마: TEST42/PEACH\n'
                'test accounts(alpha_17, beta_21)\n서브넷명: apple-QA\n'
                'vpc-a1234bcd, igw-123abcde, sg-ffccaa99\n'
                '문서 번호: SHARE-23\nUser ID: user_004\n접근 키: DEMO_3107')
        copy, mapping, hits = project(text)
        self.assertEqual(['ip', 'database', 'schema', 'account', 'account', 'network',
                          'network', 'network', 'network', 'document', 'secret', 'secret'],
                         [h.kind for h in hits])
        self.assertIn('버전 1.2.3.4 / Next.js / UTF-8', copy)
        self.assertTrue(all(h.reversible and h.bulk_allowed for h in hits[:-2]))
        self.assertEqual(text.replace('user_004', '〔가림〕').replace('DEMO_3107', '〔가림〕').encode(),
                         restore(copy, mapping)[0])

    def test_word_boundaries_for_compound_names_on_both_sides(self):
        for connector in ('-', '‐', '‑', "'", '’', 'ʼ', '－'):
            text = f'Rey{connector}Mark Mark{connector}Rey Rey{connector}Mark에게 Ré{connector}Rey'
            self.assertTrue(compound_edge(text, 0, 3))
            self.assertTrue(compound_edge(text, 4, 8))
            self.assertFalse(word_pattern([key('Rey'), key('Mark'), key('Ré')]).search(key(text)))
        for spelling in ('Rey’s', "Rey's", 'Rey에게', 'Ｒｅｙ의'):
            self.assertEqual(key('Rey'), word_pattern([key('Rey')]).search(key(spelling))[0])
        text = 'Name: Rey\nRey-Mark Mark-Rey Rey‑Mark\nRey’s Rey에게\nReyna'
        copy, mapping, hits = project(text)
        self.assertEqual(3, len(hits))
        self.assertIn('Rey-Mark Mark-Rey Rey‑Mark', copy)
        self.assertEqual(text.encode(), restore(copy, mapping)[0])

    def test_password_policy_quoted_value_and_next_sentence(self):
        text = ('비밀번호는 안전한 해시로 저장한다.\nPasswords must be hashed using bcrypt.\n'
                '비밀번호: "Blue! Line 22"\n비밀번호: X7n$! 보안 요건을 확인한다.\n'
                'API key: TestSample. This value is temporary.')
        copy, mapping, hits = project(text)
        self.assertFalse(mapping)
        self.assertEqual(['Blue! Line 22', 'X7n$!', 'TestSample'], [text[h.start:h.end] for h in hits])
        self.assertTrue(all(h.locked for h in hits[:2]))
        # An ambiguous API key word is offered for local review.
        self.assertEqual((False, True, 'policy'), (hits[2].locked, hits[2].uncertain, hits[2].rule))
        self.assertIn('보안 요건을 확인한다.', copy)
        self.assertIn('This value is temporary.', copy)

    def test_codes_instructions_and_repeated_secrets_are_distinct(self):
        text = ('비밀번호: SampleOnly72\n같은 값 SampleOnly72 사용\n'
                '인증 코드: TEST-ONLY-4800\nOTP=971235\n계정 ID=observer_test_04\n'
                '인증 코드: 6자리 숫자\n인증 코드: 10분 후 만료\nverification code: 6 digits\n')
        copy, mapping, hits = project(text)
        self.assertEqual(['SampleOnly72', 'SampleOnly72', 'TEST-ONLY-4800', '971235', 'observer_test_04'],
                         [text[m.start:m.end] for m in hits])
        self.assertTrue(all(m.locked for m in hits))
        self.assertFalse(mapping)
        self.assertTrue(copy.endswith('인증 코드: 6자리 숫자\n인증 코드: 10분 후 만료\nverification code: 6 digits\n'))

    def test_address_full_building_and_email_assignment_delimiters(self):
        text = ('배송 주소: 가상별시 꿈빛구 여름로 123번길 4-2\n'
                '이메일=mail=drop@sky.invalid\nemail=night.shift@sky.invalid\n설명은 그대로')
        copy, mapping, hits = project(text)
        self.assertEqual('배송 주소: 〔가림〕\n이메일=〔가림〕\nemail=〔가림〕\n설명은 그대로', copy)
        self.assertFalse(mapping)
        self.assertEqual(3, len(hits))

    def test_last_affiliate_particle_in_prose_and_literal_label(self):
        text = '계열사인 푸른구름운송이 납품한다.\n계열사인 구름바다가 납품한다.\n계열사: 은하놀이'
        copy, mapping, hits = project(text)
        self.assertEqual(['푸른구름운송', '구름바다', '은하놀이'], [text[m.start:m.end] for m in hits])
        self.assertEqual(3, len(mapping))
        self.assertIn('⟧이 납품한다.', copy)
        self.assertIn('⟧가 납품한다.', copy)

    def test_qualified_secret_fields_and_numbered_machines(self):
        text = ('| 구분 | 확인 결과 |\n|---|---|\n'
                '| 테스트용 연동 API 키 | DUMMY_ONLY_8547 |\n'
                '| 실습용 인증 코드 | `123654` |\n'
                '| 유지 기준 | 응답은 2초 이내 |\n'
                '담당 서버 `space-batch-17`에서 점검. space-batch-17 재점검.\n'
                '`SEC-01`과 `UTF-8` 표기, `ISO-27001` 지침은 유지')
        copy, mapping, hits = project(text, kind='md')
        self.assertEqual(['DUMMY_ONLY_8547','123654','space-batch-17','space-batch-17'],
                         [text[h.start:h.end] for h in hits])
        self.assertEqual([True,True,False,False], [h.locked for h in hits])
        self.assertEqual(['space-batch-17'],list(mapping.values()))
        self.assertIn('`〔가림〕`',copy)
        self.assertIn('응답은 2초 이내',copy)

    def test_qualified_secret_phrases_do_not_leak_one_word_at_a_time(self):
        text = ('| 연락용 비밀번호 | "One Two Three" |\n'
                '| 테스트용 인증 코드 | 123 456 789 |\n'
                '| 테스트용 암호 | 영문과 숫자를 12자리 이상 사용 |')
        copy, mapping, hits = project(text,kind='md')
        self.assertFalse(mapping)
        self.assertEqual(['"One Two Three"', '123 456 789'],[text[m.start:m.end] for m in hits])
        self.assertTrue(all(m.locked for m in hits))
        self.assertIn('영문과 숫자를 12자리 이상 사용',copy)

    def test_floor_room_address_keeps_postposition(self):
        text = '예시시 가상구 시험로 31, 5층 회의실로 보내 주세요.'
        copy, mapping, _ = project(text)
        self.assertFalse(mapping)
        self.assertEqual('〔가림〕로 보내 주세요.',copy)

    def test_pdf_soft_wraps_never_rewrite_text_outside_a_span(self):
        text = ('업무를 반드\n시 유지\n서비스 계정 ID:\n001234567890, SID:\nEXAMPLEDB\n'
                'API 키 접두사:\nSIM_1234...\n호스트(node-\nsvc.test.invalid)\n'
                '경로 s3://example-\ntrial-bucket 및 https://repo.invalid/slate-\napp.git\n'
                '## 원본 2쪽\n문장 끝-\nExample 단어')
        copy, mapping, hits = project(text, kind='pdf')
        self.assertEqual(['001234567890', 'EXAMPLEDB', 'SIM_1234...', 'node-\nsvc.test.invalid',
                          's3://example-\ntrial-bucket', 'https://repo.invalid/slate-\napp.git'],
                         [text[h.start:h.end] for h in hits])
        self.assertEqual([False, True, False, True, True, True], [h.reversible for h in hits])
        self.assertIn('반드\n시 유지', copy)
        self.assertTrue(copy.endswith('## 원본 2쪽\n문장 끝-\nExample 단어'))
        self.assertEqual(restore(copy,mapping)[0].decode(),
                         text.replace('001234567890','〔가림〕').replace('SIM_1234...','〔가림〕'))

    def test_pdf_labels_do_not_skip_page_or_section_boundaries(self):
        text = '계정 ID:\n\n2026\nSID:\n## 원본 2쪽\nEXAMPLEDB\n버전 3-\n5단계'
        self.assertEqual((),detect(text,kind='pdf'))
        self.assertEqual((),detect('SID:\nEXAMPLEDB',kind='txt'))

    def test_local_aliases_and_nonrestorable_values(self):
        original = (
            '# 달빛누리원 ☁️\n발주기관: 달빛누리원 (대표이사 송하늘)\n'
            '계열사인 (주)초록시범, 해봄유통과의 협력\n사내 그룹웨어(반딧길)\n'
            '담당자: 우가람 팀장\n담당자 이메일 자동 발송\n문의: demo@example.invalid\n'
            '주소: 가상특별시 새빛구 하늘로 88, 가상빌딩 3층 기획팀\n'
            '계정 번호: 444444444444   전화: 010-0000-0012\n'
            '달빛누리원은 반딧길의 결과를 3회 확인한다.')
        copy, mapping, hits = project(original)
        self.assertEqual(
            '# ⟦기관 A⟧ ☁️\n발주기관: ⟦기관 A⟧ (대표이사 ⟦사람 A⟧)\n'
            '계열사인 ⟦기관 B⟧, ⟦기관 C⟧과의 협력\n사내 그룹웨어(⟦시스템 A⟧)\n'
            '담당자: ⟦사람 B⟧ 팀장\n담당자 이메일 자동 발송\n문의: 〔가림〕\n'
            '주소: 〔가림〕 기획팀\n계정 번호: 〔가림〕   전화: 〔가림〕\n'
            '⟦기관 A⟧은 ⟦시스템 A⟧의 결과를 3회 확인한다.', copy)
        self.assertEqual(['email', 'address', 'number', 'phone'], [s.kind for s in hits if s.locked])
        self.assertEqual(6, len(mapping))
        expected = original
        for raw in ('demo@example.invalid', '가상특별시 새빛구 하늘로 88, 가상빌딩 3층',
                    '444444444444', '010-0000-0012'):
            expected = expected.replace(raw, '〔가림〕')
            self.assertNotIn(raw, mapping.values())
        self.assertEqual(expected.encode(), restore(copy, mapping)[0])

    def test_technical_units_and_overlapping_spans(self):
        site = 'https://repo.sample.invalid/path/project.git'
        original = (
            '도메인: portal.sample.invalid\n서버(worker-node-01, IP: 192.0.2.10:443)\n'
            '네트워크 198.51.100.0/24 IPv6: 2001:db8::a/64\n'
            'DB(SID: SAMPLE01, 스키마: HR, 계정(svc_demo), UID 3300)\n'
            '키: vendor-test.pem, 버킷: s3://fixture-bucket\n'
            f'[{site}]({site})\nChrome 120에서 HR을 확인한다.')
        copy, mapping, hits = project(original)
        self.assertEqual(
            '도메인: ⟦도메인 A⟧\n서버(⟦호스트 A⟧, IP: ⟦IP A⟧:443)\n'
            '네트워크 ⟦대역 A⟧ IPv6: ⟦대역 B⟧\n'
            'DB(SID: ⟦DB 식별자 A⟧, 스키마: ⟦스키마 A⟧, 계정(⟦계정 A⟧), UID 〔가림〕)\n'
            '키: ⟦키 파일 A⟧, 버킷: ⟦버킷 A⟧\n'
            '[⟦저장소 A⟧](⟦저장소 A⟧)\nChrome 120에서 ⟦스키마 A⟧을 확인한다.', copy)
        self.assertEqual(1, sum(hit.locked for hit in hits))
        self.assertEqual(original.replace('3300', '〔가림〕').encode(), restore(copy, mapping)[0])

    def test_role_names_with_title_and_narrative_boundaries(self):
        text = (
            '주관기관은 새싹시범회입니다. 총괄 한미리 책임연구원에게 전달한다.\n'
            '주관사: 여름시범사\nPM: 윤샘\n내부 프로젝트명은 봄소풍으로 정한다.\n'
            '새싹시범회의 안내를 따른다. 봄소풍과 함께 검토한다.')
        copy, mapping, hits = project(text)
        self.assertEqual(
            '주관기관은 ⟦기관 A⟧입니다. 총괄 ⟦사람 A⟧ 책임연구원에게 전달한다.\n'
            '주관사: ⟦기관 B⟧\nPM: ⟦사람 B⟧\n내부 프로젝트명은 ⟦시스템 A⟧으로 정한다.\n'
            '⟦기관 A⟧의 안내를 따른다. ⟦시스템 A⟧과 함께 검토한다.', copy)
        self.assertTrue(all(d.reversible and not d.locked for d in hits))
        self.assertEqual(text.encode(), restore(copy, mapping)[0])

    def test_english_owner_and_lead_with_untouched_line_boundaries(self):
        text = ('Owner: Test Vendor\nPL: Pat Sample\nNetwork access requires TLS 1.3.\n'
                'Test\nVendor\nTest Vendor')
        copy, mapping, hits = project(text, language='en')
        self.assertEqual(
            'Owner: ⟦Organization A⟧\nPL: ⟦Person A⟧\nNetwork access requires TLS 1.3.\n'
            'Test\nVendor\n⟦Organization A⟧', copy)
        self.assertEqual(['organization', 'person', 'organization'], [d.kind for d in hits])
        self.assertEqual(text.encode(), restore(copy, mapping)[0])

    def test_role_without_identity_and_numeric_requirements_remain_visible(self):
        for sentence in ('발주사는 사업 범위를 통지한다.', '주관사는 서면으로 공고해야 한다.',
                         '사업 계정 2개와 운영자 3명을 지정한다.', 'PM: 미배정',
                         '총괄 담당자 정보', 'Owner: Not Assigned', '계열사: 없음'):
            with self.subTest(sentence=sentence):
                self.assertEqual((), detect(sentence))

    def test_markdown_delimiters_stay_outside_contact_masks(self):
        for mark in ('**', '_', '~~', chr(96), chr(96)*2):
            with self.subTest(mark=mark):
                raw = f'연락처 {mark}contact@sample.invalid{mark}의 확인'
                copy, mapping, hits = project(raw, kind='md')
                self.assertEqual(f'연락처 {mark}〔가림〕{mark}의 확인', copy)
                self.assertEqual({}, mapping)
                self.assertTrue(hits[0].locked)

    def test_irreversible_queries_and_accounts(self):
        raw = ('안내 https://example.invalid/path?note=demo@example.invalid\n'
               '키 접두사: example_prefix_123...\n전화: 01000000012, 02.000.0012')
        copy, mapping, hits = project(raw)
        self.assertEqual('안내 〔가림〕\n키 접두사: 〔가림〕\n전화: 〔가림〕, 〔가림〕', copy)
        self.assertTrue(all(h.locked for h in hits))
        self.assertEqual({}, mapping)

    def test_csv_assignments_and_plain_security_policy(self):
        copy, mapping, hits = project('비밀번호,API 키\nSample7!x,Demo9!abc\n', kind='csv')
        self.assertEqual('비밀번호,API 키\n〔가림〕,〔가림〕\n', copy)
        self.assertTrue(all(h.locked for h in hits))
        self.assertEqual({}, mapping)
        for rule in ('비밀번호: 영문·숫자 12자', '비밀번호: 최소 9자, 분기마다 변경',
                     '접근 토큰: 24시간', '비밀번호 최소 9자', '접근 토큰 1시간 후 만료',
                     '발주기관: 미기재', '시스템 API 적용, Project ID 등록',
                     '팀장 연락처 등록', '2029년 1월 5일, 500,000원 (부가세 포함)'):
            with self.subTest(rule=rule):
                self.assertEqual((), detect(rule))

    def test_a_marker_inside_a_private_value_cannot_exempt_the_value(self):
        for marker in ('⟦이름 A⟧', '⟦기관 B·bbbbbbbbbbbb⟧', '⟦Key file AA·0123456789ab⟧'):
            for value in (marker + ' SampleOnly98', 'SampleOnly98' + marker,
                          'box@example.invalid ' + marker, marker + ' 010-0000-0012'):
                with self.subTest(value=value):
                    source = f'비밀번호: "{value}"\n시스템 API와 {marker} 확인'
                    start = source.index(marker)
                    for protected in ((), ((start, start+len(marker)),)):
                        copy, mapping, hits = project(source, protected=protected)
                        self.assertEqual(f'비밀번호: "〔가림〕"\n시스템 API와 {marker} 확인', copy)
                        self.assertEqual({}, mapping)
                        self.assertEqual(1, len(hits))
                        self.assertTrue(hits[0].locked)
                        self.assertEqual(value, source[hits[0].start:hits[0].end])
            self.assertEqual((), detect(f'비밀번호: "{marker}"\n시스템 API와 {marker} 확인'))

    def test_private_value_takes_precedence_over_an_overlapping_selection(self):
        for raw in ('box@example.invalid', '010-0000-0012', 'UID 1999'):
            with self.subTest(raw=raw):
                copy, mapping, hits = project(raw, protected=((0, len(raw)),))
                self.assertEqual('UID 〔가림〕' if raw.startswith('UID') else '〔가림〕', copy)
                self.assertEqual({}, mapping)
                self.assertTrue(hits[0].locked)

    def test_reserved_labels_and_source_coordinates(self):
        original = '⟦기관 A⟧\n발주기관: 봄가상원\n봄가상원에 전달\n봄가상원'
        first = original.index('봄가상원')
        copy, mapping, hits = project(
            original, reserved=('⟦기관 B⟧',), protected=((first, first+4),))
        self.assertEqual('⟦기관 A⟧\n발주기관: 봄가상원\n⟦기관 C⟧에 전달\n⟦기관 C⟧', copy)
        self.assertEqual({'⟦기관 C⟧': '봄가상원'}, mapping)
        self.assertTrue(all(original[h.start:h.end] == '봄가상원' for h in hits))
        with self.assertRaises(ValueError):
            detect(original, protected=((-1, 20),))

    def test_distinct_spellings_can_be_restored_without_rewriting_the_original(self):
        text = '발주처: 푸른시범회\n' + normalize('NFD', '푸른시범회의 업무') + '\n푸른시범회는 2회 검토한다.'
        copy, mapping, hits = project(text, language='en')
        self.assertEqual(3, len(hits))
        self.assertEqual({'⟦Organization A⟧', '⟦Organization B⟧'}, set(mapping))
        self.assertEqual(text.encode(), restore(copy, mapping)[0])

    def test_name_limit_masks_the_overflow_without_losing_a_known_repetition(self):
        text = '\n'.join('site%d.example.invalid' % i for i in range(NAMES_COUNT+1))
        copy, mapping, hits = project(text + '\nsite0.example.invalid')
        self.assertEqual(NAMES_COUNT, len(mapping))
        self.assertEqual(NAMES_COUNT+2, len(hits))
        self.assertTrue(hits[-2].uncertain)
        self.assertFalse(hits[-2].reversible)
        self.assertTrue(copy.endswith('〔가림〕\n⟦도메인 A⟧'))
        self.assertEqual('⟦이름 AA⟧', label_for('name', 27))


class ExactRestoration(unittest.TestCase):
    def test_short_legacy_spelling_does_not_block_longer_word(self):
        names = RegisteredNames([Name('HR', 'Department A'), Name('가상', '기관 A')])
        self.assertEqual('Chrome Department A 기관 A은 가상은행',
                         names.replace('Chrome HR 가상은 가상은행', 'here'))
        self.assertIsNone(word_pattern([key('HR')]).search(key('Chrome')))
        self.assertIsNone(word_pattern([key('가상')]).search(key('가상은행')))

    def test_unknown_nested_and_partial_aliases_are_preserved_and_located(self):
        mapping = {'⟦기관 A⟧': '해빛', '⟦기관 AA⟧': '달빛'}
        unknown = ('⟦기관 A-1⟧', '⟦기관 B⟧', '⟦⟦기관 A⟧⟧', '⟦기관  A⟧', '⟦기관 A')
        text = '기관 A ⟦기관 AA⟧ ⟦기관 A⟧ ' + ','.join(unknown)
        expected = ('기관 A 달빛 해빛 ' + ','.join(unknown)).encode()
        actual, size, notes = restore(text, mapping)
        self.assertEqual((expected, len(expected)), (actual, size))
        self.assertEqual(unknown, tuple(text[ref.start:ref.end] for ref in notes))
        self.assertTrue(all(not ref.resolved for ref in notes))
        with self.assertRaises(UnresolvedReferences):
            restore(text, mapping, unknown=False)
        self.assertEqual((None, size, ()), restore(text, mapping, limit=size-1))

    def test_plain_words_and_replaced_values_are_never_looked_up_again(self):
        mapping = {'⟦시스템 A⟧': '⟦사람 Z⟧', '⟦사람 Z⟧': '하람'}
        text = '시스템 API ⟦시스템 A⟧은 ⟦사람 Z⟧의 시스템'
        self.assertEqual(2, len(tuple(references(text, mapping))))
        self.assertEqual('시스템 API ⟦사람 Z⟧은 하람의 시스템'.encode(), restore(text, mapping)[0])
