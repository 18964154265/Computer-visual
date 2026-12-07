import io
import json
import os
from pathlib import Path
import tempfile
import unittest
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
