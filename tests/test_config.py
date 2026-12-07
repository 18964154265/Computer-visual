import io
import json
import os
from pathlib import Path
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
from src.config import load_env, api_config, parser_mode
from src.analytics import Engine, InputError
from src.data import DB
from src.query import parse_question


class ConfigTests(unittest.TestCase):
    def test_env_literal_no_execution_or_override(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'.env';p.write_text('LLM_API_KEY="test-key"\nLLM_MODEL=example\nOTHER=ignored\nLLM_API_BASE_URL=https://example.test/v1\n')
            target={'LLM_MODEL':'existing'};load_env(p,target)
            self.assertEqual(target['LLM_MODEL'],'existing')
            self.assertEqual(target['LLM_API_KEY'],'test-key')
            self.assertNotIn('OTHER',target)

    def test_endpoint_and_incomplete_config(self):
        with patch.dict(os.environ,{'LLM_API_BASE_URL':'https://example.test/v1','LLM_API_KEY':'test-key','LLM_MODEL':'test-model'},clear=True):
            self.assertEqual(api_config()['endpoint'],'https://example.test/v1/chat/completions')
            self.assertNotIn('test-key',parser_mode())
        with patch.dict(os.environ,{'LLM_API_BASE_URL':'https://example.test/v1'},clear=True):
            with self.assertRaises(InputError):api_config()
        with patch.dict(os.environ,{},clear=True):self.assertIsNone(api_config())

    @unittest.skipUnless(DB.exists(),'Prepare dataset first')
    def test_compatible_api_response_and_secret_not_in_trace(self):
        engine=Engine();plan=engine.validate({});trace={}
        response=io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps({'plan':plan})}}]}).encode())
        settings={'LLM_API_BASE_URL':'https://example.test/v1','LLM_API_KEY':'private-test-value','LLM_MODEL':'test-model'}
        with patch.dict(os.environ,settings,clear=True),patch('src.query.urllib.request.urlopen',return_value=response) as call:
            actual,mode=parse_question('当前范围PM2.5均值',plan,engine,trace)
        self.assertEqual(actual,plan);self.assertIn('API 模型',mode)
        self.assertEqual(call.call_args[0][0].get_header('Authorization'),'Bearer private-test-value')
        self.assertNotIn('private-test-value',json.dumps(trace))

    @unittest.skipUnless(DB.exists(),'Prepare dataset first')
    def test_model_failures_keep_stage_without_credentials(self):
        engine=Engine();context=engine.validate({})
        settings={'LLM_API_BASE_URL':'https://example.test/v1','LLM_API_KEY':'private-test-value','LLM_MODEL':'test-model'}
        for content,outcome in [('not JSON','invalid_json'),
                                (json.dumps({'clarification':'Choose a date'}),'model_clarification'),
                                (json.dumps({'plan':{'metric':'PM2.5'}}),'invalid_plan')]:
            with self.subTest(outcome=outcome):
                trace={}
                response=io.BytesIO(json.dumps({'model':'response-model','choices':[{'message':{'content':content},'finish_reason':'stop'}]}).encode())
                with patch.dict(os.environ,settings,clear=True),patch('src.query.urllib.request.urlopen',return_value=response):
                    with self.assertRaises(InputError):parse_question('当前范围PM2.5均值',context,engine,trace)
                self.assertEqual(trace['outcome'],outcome)
                self.assertEqual(trace['response_model'],'response-model')
                self.assertGreaterEqual(trace['response_ms'],0)
                self.assertNotIn('private-test-value',json.dumps(trace))

    @unittest.skipUnless(DB.exists(),'Prepare dataset first')
    def test_guard_does_not_invoke_model_and_http_errors_are_redacted(self):
        engine=Engine();context=engine.validate({});trace={}
        with patch('src.query.urllib.request.urlopen') as call:
            with self.assertRaises(InputError):parse_question('预测明天PM2.5',context,engine,trace)
            call.assert_not_called()
        self.assertEqual(trace['outcome'],'guard_rejected')
        settings={'LLM_API_BASE_URL':'https://example.test/v1','LLM_API_KEY':'private-test-value','LLM_MODEL':'test-model'}
        error=urllib.error.HTTPError('https://example.test/private-test-value',401,'private-test-value',{},None)
        trace={}
        with patch.dict(os.environ,settings,clear=True),patch('src.query.urllib.request.urlopen',side_effect=error):
            with self.assertRaises(InputError):parse_question('当前范围PM2.5均值',context,engine,trace)
        self.assertEqual(trace['outcome'],'transport_error')
        self.assertEqual(trace['http_status'],401)
        self.assertNotIn('private-test-value',json.dumps(trace))
