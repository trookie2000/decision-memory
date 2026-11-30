"""A wrapper may change shape, never source text, uncertainty or request count."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from decision_memory.client import Config, ModelClient
from decision_memory.evaluation import digest
from decision_memory.grounded import (GroundedNeedsReview, PROMPT_HASH, REVIEW_KEYS,
                                     extract_grounded, grounded_prompt_hash, replay_wrapped_review)
from decision_memory.requirement_audit_run import AuditRun
from decision_memory.response_protocol import normalize_response, validate_normalization
from decision_memory.storage import save_result, validate_saved, result_digest
from http_fixture import completion, model_server
from test_grounded import context, proposed, reviewed


class ResponseProtocolTests(unittest.TestCase):
    def test_exact_single_wrapper_is_lossless_and_replayable(self):
        value={'response':reviewed()};before=copy.deepcopy(value)
        plain,proof=normalize_response(value,REVIEW_KEYS)
        self.assertEqual(plain,value['response'])
        validate_normalization(value,plain,proof,REVIEW_KEYS)
        plain['items'][0]['conclusion']['text']='changed'
        self.assertEqual(value,before)
        with self.assertRaises(ValueError):validate_normalization(value,plain,proof,REVIEW_KEYS)
        changed=copy.deepcopy(proof);changed['original_digest']='invented'
        with self.assertRaises(ValueError):validate_normalization(value,value['response'],changed,REVIEW_KEYS)

    def test_strings_null_nested_wrappers_missing_keys_and_extra_metadata_are_not_accepted(self):
        values=[{'response':None},{'response':'null'},{'response':json.dumps(reviewed())},
                {'response':[reviewed()]},{'response':{'response':reviewed()}},
                {'response':reviewed(),'status':'ok'},{'response':proposed()},
                {'response':{**reviewed(),'extra':'not declared'}}]
        for value in values:
            with self.subTest(value_type=type(value['response']).__name__):
                plain,record=normalize_response(value,REVIEW_KEYS)
                self.assertIsNone(record);self.assertEqual(plain,value)

    def test_real_http_wrappers_need_only_two_calls_and_keep_both_originals(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with model_server([(200,completion({'response':proposed()})),
                               (200,completion({'response':reviewed()}))]) as (url,requests):
                client=ModelClient(Config(endpoint=url,model='fixture',api_key_env='',retries=0))
                result=extract_grounded(context(),client,root/'audit')
            self.assertEqual(len(requests),2)
            state=json.loads((root/'audit/state.json').read_text())
            self.assertEqual(state['status'],'completed')
            for step in state['steps']:
                raw=json.loads((root/'audit'/step['response_file']).read_text())
                plain=json.loads((root/'audit'/step['normalized_response_file']).read_text())
                validate_normalization(raw,plain,step['protocol_normalization'],plain.keys())
            self.assertEqual(len(result['audit_run']['response_normalizations']),2)
            save_result(root/'prediction.json',result,sample=context())
            validate_saved(result,context())

    def test_wrapped_unsupported_review_is_still_held(self):
        final=reviewed();final['field_checks'][0]['status']='unsupported'
        with tempfile.TemporaryDirectory() as directory:
            with model_server([(200,completion(proposed())),(200,completion({'response':final}))]) as (url,requests):
                client=ModelClient(Config(endpoint=url,model='fixture',api_key_env='',retries=0))
                with self.assertRaises(GroundedNeedsReview):extract_grounded(context(),client,Path(directory)/'audit')
            self.assertEqual(len(requests),2)
            self.assertEqual(json.loads((Path(directory)/'audit/state.json').read_text())['status'],'needs_review')

    def test_structure_repair_cannot_erase_flags_inside_invalid_wrapper(self):
        bad=reviewed();bad['field_checks'][0]['status']='unsupported';bad['extra']='invalid'
        with tempfile.TemporaryDirectory() as directory:
            with model_server([(200,completion(proposed())),(200,completion({'response':bad})),
                               (200,completion(reviewed()))]) as (url,requests):
                client=ModelClient(Config(endpoint=url,model='fixture',api_key_env='',retries=0))
                with self.assertRaisesRegex(ValueError,'不能清除'):
                    extract_grounded(context(),client,Path(directory)/'audit')
            self.assertEqual(len(requests),3)

    def fixture_state(self,raw):
        config=Config(endpoint='http://localhost:1',model='fixture',api_key_env='',retries=0).public()
        return {'status':'failed','input_fingerprint':context().fingerprint,'input_file_hashes':context().file_hashes,
                'prompt_hash':PROMPT_HASH,'effective_config':config,'effective_config_digest':digest(config),
                'metrics':{'calls':1},'calls':[{'number':1,'transport_status':'received'}],
                'steps':[{'step':'review','response_file':'02-review-1.json',
                          'provider_execution':'response_received','call_numbers':[1]}]}

    def test_offline_replay_preserves_original_failure_and_rejects_semantic_or_proof_tampering(self):
        raw={'response':reviewed()};state=self.fixture_state(raw);before=copy.deepcopy(state)
        origin={'response_file':'02-review-1.json','response_digest':digest(raw)}
        result=replay_wrapped_review(context(),raw,state,origin)
        self.assertEqual(result['response_recovery']['new_model_calls'],0)
        self.assertEqual(state,before)
        with tempfile.TemporaryDirectory() as directory:
            save_result(Path(directory)/'recovered.json',result,sample=context())
            validate_saved(result,context())
            for target in ('original_response','normalization'):
                changed=copy.deepcopy(result)
                if target=='original_response':changed['response_recovery'][target]['response']['review_notes']=['forged']
                else:changed['response_recovery'][target]['normalized_digest']='invented'
                changed['result_digest']=result_digest(changed)
                with self.assertRaises(ValueError):validate_saved(changed,context())

    def test_replay_rejects_unknown_receipt_wrong_input_and_wrong_reply_binding(self):
        raw={'response':reviewed()};origin={'response_file':'02-review-1.json','response_digest':digest(raw)}
        for defect in ('unknown','input','digest'):
            state=self.fixture_state(raw);where=dict(origin)
            if defect=='unknown':state['calls'][0]['transport_status']='unknown'
            if defect=='input':state['input_fingerprint']='changed'
            if defect=='digest':where['response_digest']='changed'
            with self.subTest(defect=defect),self.assertRaises(ValueError):
                replay_wrapped_review(context(),raw,state,where)

    def test_replay_keeps_each_remote_strategy_signature_and_policy(self):
        raw = {'response': reviewed()}
        origin = {'response_file': '02-review-1.json', 'response_digest': digest(raw)}
        for strategy in ('evidence-first', 'witness-review'):
            with self.subTest(strategy=strategy), tempfile.TemporaryDirectory() as directory:
                state = self.fixture_state(raw)
                state['effective_config']['grounded_strategy'] = strategy
                state['effective_config_digest'] = digest(state['effective_config'])
                state['prompt_hash'] = grounded_prompt_hash(strategy)
                result = replay_wrapped_review(context(), raw, state, origin)
                save_result(Path(directory) / 'result.json', result, sample=context())
                validate_saved(result, context())
                self.assertEqual(result['prompt_hash'], grounded_prompt_hash(strategy))
                state['prompt_hash'] = PROMPT_HASH
                with self.assertRaisesRegex(ValueError, '提示或材料摘要'):
                    replay_wrapped_review(context(), raw, state, origin)

    def test_wrapper_normalization_precedes_scoped_repair_projection(self):
        raw = {'response': reviewed()}
        seen = []

        class Client:
            config = Config(endpoint='http://localhost:1', model='fixture', api_key_env='', retries=0)

            def __init__(self):
                self.calls = []

            def complete(self, *args, **kwargs):
                self.calls.append({'transport_status': 'received'})
                return copy.deepcopy(raw if len(self.calls) == 1 else {'response': {'additions': []}})

            def metrics(self):
                return {'calls': len(self.calls)}

        def validator(payload):
            if not seen:
                raise ValueError('scoped repair required')
            return payload

        def repair_plan(payload, error):
            self.assertEqual(payload, raw['response'])

            def project(selection):
                seen.append(selection)
                return payload

            return 'repair', 'select', project

        with tempfile.TemporaryDirectory() as directory:
            client = Client()
            run = AuditRun(Path(directory) / 'audit', context(), client, client.config.public())
            result = run.checked(2, 'review', 'system', 'input', validator,
                                 response_keys=REVIEW_KEYS, repair_plan=repair_plan)
            self.assertEqual(result, raw['response'])
            self.assertEqual(seen, [{'response': {'additions': []}}])
            self.assertIn('protocol_normalization', run.state['steps'][0])
            self.assertIn('applied_response_file', run.state['steps'][1])


if __name__=='__main__':unittest.main()
