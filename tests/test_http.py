import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from src.analytics import Engine
from src.data import DB
from src.query import parse_question
from src.server import handler_for


@unittest.skipUnless(DB.exists(),'Run data preparation first')
class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.engine=Engine(DB,Path(cls.temp.name))
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(cls.engine))
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.base=f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join();cls.temp.cleanup()

    def request(self,path,data=None,headers=None):
        request=urllib.request.Request(self.base+path,data=json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json',**(headers or {})})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request) as r:return r.status,r.headers,r.read()
        except urllib.error.HTTPError as e:return e.code,e.headers,e.read()

    def test_static_and_metadata(self):
        for path in ['/','/app.js','/style.css','/assets/echarts.min.js','/api/meta']:
            self.assertEqual(self.request(path)[0],200)
        self.assertEqual(self.request('/../../AGENTS.md')[0],404)
        meta=json.loads(self.request('/api/meta')[2]);self.assertEqual(meta['rows'],420768)
        self.assertGreater(meta['display_max']['PM2.5'],0)

    def test_evidence_export_replay_and_records(self):
        status,_,blob=self.request('/api/analyze',{'stations':['Changping']})
        self.assertEqual(status,200);r=json.loads(blob);key=r['evidence_id']
        self.assertEqual(json.loads(self.request('/api/evidence/'+key)[2]),r)
        replay=json.loads(self.request('/api/replay',{'id':key})[2]);self.assertTrue(replay['consistent'])
        status,headers,csv=self.request('/api/export?id='+key)
        self.assertEqual(status,200);self.assertIn('text/csv',headers['Content-Type']);self.assertIn(key.encode(),csv)
        records=json.loads(self.request('/api/records',{'plan':r['plan'],'page':0,'limit':50})[2]);self.assertEqual(len(records['rows']),50)
        self.assertEqual(self.request('/api/records',{'limit':10000})[0],400)

    def test_invalid_and_cross_origin(self):
        self.assertEqual(self.request('/api/analyze',{'stations':['Mars']})[0],400)
        self.assertEqual(self.request('/api/analyze',{}, {'Origin':'https://other.example'})[0],403)
        self.assertEqual(self.request('/api/meta',headers={'Host':'evil.example'})[0],403)
        self.assertEqual(self.request('/api/no-such',{})[0],404)

    def test_query_returns_independent_snapshot(self):
        with patch.dict(os.environ,{'OLLAMA_MODEL':''}):
            status,_,blob=self.request('/api/query',{'question':'比较2016年1月奥体中心和昌平的PM2.5日均值'})
        self.assertEqual(status,200);r=json.loads(blob)
        self.assertEqual(len(r['result']['plan']['stations']),2)
        self.assertIn('未启用大模型',r['parser_mode'])
        self.assertIn('证据',json.dumps({'证据':r['result']['evidence_id']},ensure_ascii=False))

    def test_date_clarification_and_explicit_chart_range(self):
        context=self.engine.validate({'start':'2016-02-01','end_exclusive':'2016-03-01'})
        query={'question':'昌平PM2.5平均值','context':context}
        with patch.dict(os.environ,{},clear=True),patch.object(self.engine,'analyze',wraps=self.engine.analyze) as analyze:
            status,_,blob=self.request('/api/query',query)
            self.assertEqual(status,400);r=json.loads(blob)
            self.assertEqual(r['code'],'date_required')
            self.assertEqual(r['current_range'],{'start':'2016-02-01','end_exclusive':'2016-03-01'})
            analyze.assert_not_called()
            status,_,blob=self.request('/api/query',dict(query,use_current_range=True))
            self.assertEqual(status,200);r=json.loads(blob)
            self.assertEqual(r['result']['plan']['start'],'2016-02-01')
            self.assertEqual(r['result']['plan']['end_exclusive'],'2016-03-01')
            self.assertEqual(r['result']['plan']['stations'],['Changping'])
            self.assertEqual(analyze.call_count,1)
            self.assertEqual(self.request('/api/query',dict(query,use_current_range='false'))[0],400)

    def test_local_model_adapter_with_mock(self):
        context=self.engine.validate({})
        plan=dict(context,stations=['Changping'])
        from io import BytesIO
        payload=json.dumps({'message':{'content':json.dumps({'plan':plan})}}).encode()
        with patch.dict(os.environ,{'OLLAMA_MODEL':'fixture-model'}),patch('src.query.open_local',return_value=BytesIO(payload)):
            got,mode=parse_question('2016年1月昌平PM2.5均值',context,self.engine)
        self.assertEqual(got['stations'],['Changping']);self.assertIn('fixture-model',mode)
        bad=dict(plan,metric='SQL')
        payload=json.dumps({'message':{'content':json.dumps({'plan':bad})}}).encode()
        with patch.dict(os.environ,{'OLLAMA_MODEL':'fixture-model'}),patch('src.query.open_local',return_value=BytesIO(payload)),self.assertRaises(ValueError):
            parse_question('2016年1月昌平PM2.5均值',context,self.engine)

    def test_rule_english_weather_and_low_rank(self):
        from src.query import parse_rule, explanation
        context=self.engine.validate({})
        plan=self.engine.validate(parse_rule('2016年1月昌平PM2.5与TEMP相关性',context))
        self.assertEqual(plan['weather'],'TEMP')
        low=self.engine.validate(parse_rule('2016年1月所有站点PM2.5均值最低',context))
        self.assertEqual(low['operation'],'rank_low')
        answer=explanation(self.engine.analyze(low))
        self.assertIn('由低到高',answer)
        for name in ['广州站','Mars站']:
            with self.subTest(name=name),self.assertRaises(ValueError):
                parse_rule('2016年1月'+name+'PM2.5均值',context)
