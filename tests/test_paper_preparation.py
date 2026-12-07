import json
from pathlib import Path
import unittest
from src.analytics import Engine, InputError
from src.data import DB
from src.query import parse_rule


@unittest.skipUnless(DB.exists(), 'Prepare real dataset first')
class QueryStressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = Engine()
        cls.context = cls.engine.validate({})

    def test_explicit_stress_suite(self):
        cases = json.loads(Path('evaluation/query_stress_cases.json').read_text())
        for case in cases:
            with self.subTest(question=case['question']):
                if case.get('expected_error'):
                    with self.assertRaises(InputError):
                        self.engine.validate(parse_rule(case['question'], self.context))
                else:
                    actual = self.engine.validate(parse_rule(case['question'], self.context))
                    for key, expected in case['expected'].items():
                        self.assertEqual(actual[key], expected)

    def test_multiple_weather_or_unsupported_condition_needs_clarification(self):
        for question in ['2016年1月昌平PM2.5与温度和风速相关性',
                         '2016年1月昌平PM2.5均值仅统计周末',
                         '2016年1月昌平PM2.5最高小时浓度']:
            with self.subTest(question=question), self.assertRaises(InputError):
                self.engine.validate(parse_rule(question, self.context))


class RankPrecisionTests(unittest.TestCase):
    def test_daily_mean_float_noise_preserves_ties(self):
        from src.analytics import spearman
        expected = 0.8660254037844387
        self.assertAlmostEqual(spearman([(0.1+0.2, 1), (0.3, 2), (0.6, 3)]), expected, places=14)
        self.assertIsNone(spearman([(0.1+0.2, 1), (0.3, 2), (0.3, 3)]))


@unittest.skipUnless(DB.exists(), 'Prepare real dataset first')
class ModelTraceTests(unittest.TestCase):
    def test_incomplete_model_plan_rejected_and_trace_preserved(self):
        from src.query import parse_question
        from unittest.mock import patch
        from io import BytesIO
        engine = Engine()
        trace = {}
        payload = json.dumps({'message': {'content': json.dumps({'plan': {'metric': 'PM10'}})}}).encode()
        with patch.dict('os.environ', {'OLLAMA_MODEL': 'mock-model'}), patch('src.query.open_local', return_value=BytesIO(payload)), self.assertRaises(InputError):
            parse_question('2016年1月昌平PM10均值', engine.validate({}), engine, trace=trace)
        self.assertIn('raw_model_content', trace)
        self.assertIn('messages', trace['request'])
        self.assertNotIn('validated_plan', trace)
