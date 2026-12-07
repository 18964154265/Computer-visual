import json
from pathlib import Path
import os
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

from src.analytics import Engine
from src.data import DB
from src.server import handler_for


@unittest.skipUnless(DB.exists(),'Prepare dataset first')
class CloudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.engines=[Engine(DB,Path(cls.temp.name)/str(i)) for i in range(2)]
        cls.servers=[ThreadingHTTPServer(('127.0.0.1',0),handler_for(e,public=True)) for e in cls.engines]
        cls.threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in cls.servers]
        for t in cls.threads:t.start()

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers:s.shutdown();s.server_close()
        for t in cls.threads:t.join()
        cls.temp.cleanup()

    def request(self,path,data=None,instance=0,headers=None):
        request=urllib.request.Request(f'http://127.0.0.1:{self.servers[instance].server_port}'+path,
            data=json.dumps(data).encode() if data is not None else None,
            headers={'Content-Type':'application/json','Host':'air-lens.example',**(headers or {})})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request) as r:
                return r.status,r.headers,r.read()
        except urllib.error.HTTPError as e:return e.code,e.headers,e.read()

    def result(self):
        code,_,blob=self.request('/api/analyze',{'stations':['Changping']})
        self.assertEqual(code,200)
        return json.loads(blob)

    def manifest(self,result):
        return {'id':result['evidence_id'],**{k:result[k] for k in ['plan','dataset_sha256','engine_sha256','result_sha256']}}

    def test_public_host_and_origin_and_no_remote_model(self):
        with patch.dict(os.environ,{'LLM_API_KEY':'must-not-use','LLM_API_BASE_URL':'https://example.test','LLM_MODEL':'test'},clear=True), \
             patch('src.query.urllib.request.urlopen') as remote:
            code,_,blob=self.request('/api/meta')
            self.assertEqual(code,200)
            self.assertEqual(json.loads(blob)['parser_mode'],'规则解析（公开演示）')
            code,_,blob=self.request('/api/query',{'question':'2016年1月昌平PM2.5均值'})
            self.assertEqual(code,200)
            self.assertIn('公开演示',json.loads(blob)['parser_mode'])
            remote.assert_not_called()
        self.assertEqual(self.request('/api/meta',headers={'Origin':'https://evil.example'})[0],403)
        self.assertEqual(self.request('/api/meta',headers={'Origin':'https://air-lens.example'})[0],200)

    def test_no_snapshot_write_and_cross_instance_replay(self):
        with patch.object(self.engines[0],'analyze',wraps=self.engines[0].analyze) as call:
            result=self.result()
            self.assertFalse(call.call_args.kwargs['save'])
        self.assertEqual(len(result['result_sha256']),64)
        self.assertFalse(any(Path(self.temp.name).rglob('*.json')))
        code,_,blob=self.request('/api/replay',self.manifest(result),instance=1)
        self.assertEqual(code,200)
        self.assertTrue(json.loads(blob)['consistent'])

    def test_tampering_and_old_versions_do_not_replay_as_consistent(self):
        manifest=self.manifest(self.result())
        code,_,blob=self.request('/api/replay',dict(manifest,result_sha256='0'*64),instance=1)
        self.assertEqual(code,200);self.assertFalse(json.loads(blob)['consistent'])
        for changed in [dict(manifest,dataset_sha256='old'),dict(manifest,engine_sha256='old'),
                        dict(manifest,plan=dict(manifest['plan'],metric='O3')),{'id':manifest['id']}]:
            with self.subTest(keys=list(changed)):
                self.assertEqual(self.request('/api/replay',changed,instance=1)[0],400)

    def test_cross_instance_evidence_and_csv(self):
        result=self.result()
        query=urllib.parse.urlencode({'id':result['evidence_id'],'plan':json.dumps(result['plan'])})
        code,_,blob=self.request('/api/evidence/'+result['evidence_id']+'?'+query,instance=1)
        self.assertEqual(code,200);self.assertEqual(json.loads(blob),result)
        code,headers,blob=self.request('/api/export?'+query,instance=1)
        self.assertEqual(code,200);self.assertIn('text/csv',headers['Content-Type'])
        self.assertIn(result['evidence_id'].encode(),blob)
        self.assertEqual(self.request('/api/export?id='+result['evidence_id'])[0],400)

    def test_cloud_date_clarification_and_consent(self):
        question={'question':'昌平PM2.5平均值','context':{'start':'2016-02-01','end_exclusive':'2016-03-01'}}
        code,_,blob=self.request('/api/query',question)
        self.assertEqual(code,400);self.assertEqual(json.loads(blob)['code'],'date_required')
        code,_,blob=self.request('/api/query',dict(question,use_current_range=True))
        self.assertEqual(code,200);result=json.loads(blob)['result']
        self.assertEqual(result['plan']['start'],'2016-02-01')
        self.assertEqual(result['plan']['end_exclusive'],'2016-03-01')
        self.assertIn('result_sha256',result)

    def test_vercel_rewrite_route(self):
        from api.index import handler
        h=object.__new__(handler)
        h.path='/api/index?route=meta';self.assertTrue(h.route());self.assertEqual(h.path,'/api/meta')
        h.path='/api/index?route=export&id=abc';self.assertTrue(h.route());self.assertEqual(h.path,'/api/export?id=abc')
        h.send=lambda status,value:setattr(h,'status',status)
        h.path='/api/index?route=../../.env';self.assertFalse(h.route());self.assertEqual(h.status,404)
