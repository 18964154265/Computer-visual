import io
import json
import os
import unittest
from unittest.mock import patch

from src.analytics import Engine, InputError
from src.data import DB
from src.query import DateClarification, parse_question


@unittest.skipUnless(DB.exists(), 'Prepare dataset first')
class DateScopeTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.context = self.engine.validate({'start':'2016-02-01','end_exclusive':'2016-03-01'})

    def test_missing_date_stops_before_model(self):
        trace = {}
        with patch.dict(os.environ,{'OLLAMA_MODEL':'must-not-run'},clear=True), \
             patch('src.query.open_local') as call:
            with self.assertRaises(DateClarification):
                parse_question('昌平PM2.5平均值',self.context,self.engine,trace)
        call.assert_not_called()
        self.assertEqual(trace['outcome'],'date_clarification')
        self.assertNotIn('request',trace)

    def test_explicit_consent_or_current_scope_phrase(self):
        with patch.dict(os.environ,{},clear=True):
            for question,consent in [('昌平PM2.5平均值',True),
                                     ('当前范围昌平PM2.5平均值',False),
                                     ('当前图表范围昌平PM2.5平均值',False)]:
                with self.subTest(question=question):
                    plan,_ = parse_question(question,self.context,self.engine,use_current_range=consent)
                    self.assertEqual((plan['start'],plan['end_exclusive']),('2016-02-01','2016-03-01'))
                    self.assertEqual(plan['stations'],['Changping'])

    def test_explicit_date_wins_and_invalid_date_cannot_fall_back(self):
        with patch.dict(os.environ,{},clear=True):
            plan,_ = parse_question('2016年1月昌平PM2.5均值',self.context,self.engine,use_current_range=True)
            self.assertEqual((plan['start'],plan['end_exclusive']),('2016-01-01','2016-02-01'))
            for question in ['2016年2月30日昌平PM2.5均值','9999-12-31昌平PM2.5均值']:
                with self.subTest(question=question),self.assertRaises(InputError):
                    parse_question(question,self.context,self.engine,use_current_range=True)

    def test_consent_is_boolean_and_negated_scope_is_not_consent(self):
        for consent in [None,'true','false',1,{},[]]:
            with self.subTest(consent=consent),self.assertRaises(InputError):
                parse_question('昌平PM2.5平均值',self.context,self.engine,use_current_range=consent)
        with self.assertRaises(DateClarification):
            parse_question('不要使用当前范围，昌平PM2.5平均值',self.context,self.engine)

    def test_model_cannot_change_confirmed_dates(self):
        wrong = dict(self.context,start='2016-01-01',end_exclusive='2016-02-01',stations=['Changping'],operation='mean')
        payload = {'message':{'content':json.dumps({'plan':wrong})}}
        trace = {}
        with patch.dict(os.environ,{'OLLAMA_MODEL':'fixture'},clear=True), \
             patch('src.query.open_local',return_value=io.BytesIO(json.dumps(payload).encode())):
            with self.assertRaisesRegex(InputError,'日期范围不一致'):
                parse_question('昌平PM2.5平均值',self.context,self.engine,trace,use_current_range=True)
        self.assertEqual(trace['outcome'],'invalid_plan')
        self.assertNotIn('validated_plan',trace)

    def test_confirmed_model_query_retains_question_and_scope(self):
        expected = dict(self.context,stations=['Changping'],operation='mean')
        payload = {'message':{'content':json.dumps({'plan':expected})}}
        trace = {}
        with patch.dict(os.environ,{'OLLAMA_MODEL':'fixture'},clear=True), \
             patch('src.query.open_local',return_value=io.BytesIO(json.dumps(payload).encode())):
            got,_ = parse_question('昌平PM2.5平均值',self.context,self.engine,trace,use_current_range=True)
        self.assertEqual(got,expected)
        self.assertEqual(trace['request']['messages'][1]['content'],'昌平PM2.5平均值')
        self.assertEqual(trace['date_scope'],{'start':'2016-02-01','end_exclusive':'2016-03-01'})
