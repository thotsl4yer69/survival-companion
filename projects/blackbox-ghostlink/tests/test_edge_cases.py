"""Validation, privacy and failure-path tests beyond the default API happy path."""
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app
from radio_bridge import RadioWorker


class HttpEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.host=app.Blackbox(Path(cls.tmp.name)/'test.sqlite3',token='123456789012345678901234567890',node_key='node12345678')
        cls.server=app.Server(('127.0.0.1',0),cls.host)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.base='http://127.0.0.1:'+str(cls.server.server_address[1])

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join(2);cls.tmp.cleanup()

    def request(self,path,method='GET',payload=None,headers=None):
        hs={'Authorization':'Bearer 123456789012345678901234567890'}
        if headers:hs.update(headers)
        data=None if payload is None else json.dumps(payload).encode('utf-8')
        if data is not None:hs.setdefault('Content-Type','application/json')
        req=urllib.request.Request(self.base+path,method=method,data=data,headers=hs)
        try:
            with urllib.request.urlopen(req,timeout=3) as res:
                return res.status,json.loads(res.read()) if res.headers.get_content_type()=='application/json' else res.read()
        except urllib.error.HTTPError as exc:
            return exc.code,json.loads(exc.read())

    def test_release_requires_connected_serial_and_expires(self):
        status,created=self.request('/api/messages','POST',{'recipient':'broadcast','body':'fresh-only'})
        self.assertEqual(status,201)
        self.host.radio_enabled=True
        try:
            self.assertEqual(self.request('/api/messages/'+str(created['id'])+'/release','POST',{})[0],400)
            self.host.radio_state='serial-connected-not-range-tested'
            status,result=self.request('/api/messages/'+str(created['id'])+'/release','POST',{})
            self.assertEqual(status,200)
            self.assertTrue(result['queued_for_radio'])
            self.assertEqual(self.request('/api/status')[1]['pending_radio_messages'],1)
            self.host.store.execute('UPDATE messages SET released_at=? WHERE id=?',('2010-01-01T00:00:00Z',created['id']))
            self.assertIsNone(self.host.store.claim_radio_message())
            self.assertEqual(self.host.store.one('SELECT status FROM messages WHERE id=?',(created['id'],))['status'],'release-expired')
            self.assertGreater(self.request('/api/status')[1]['messages_needing_manual_review'],0)
        finally:
            self.host.radio_state='not-connected';self.host.radio_enabled=False

    def test_unconfigured_security_rejects_non_loopback_bind(self):
        no_token=app.Blackbox(Path(self.tmp.name)/'other.sqlite3',token='')
        with self.assertRaises(ValueError):app.serve(no_token,host='0.0.0.0',port=0)

    def test_static_security_headers(self):
        req=urllib.request.Request(self.base+'/app.js')
        with urllib.request.urlopen(req,timeout=3) as response:
            self.assertEqual(response.headers['X-Frame-Options'],'DENY')
            self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
            self.assertEqual(response.headers['Cache-Control'],'no-store')
            self.assertIn('frame-ancestors',response.headers['Content-Security-Policy'])

    def test_bad_note_body_and_patch_do_not_change_records(self):
        self.assertEqual(self.request('/api/notes','POST',{'title':'ok','body':''})[0],400)
        self.assertEqual(self.request('/api/supplies/999999','PATCH',{'quantity':1})[0],404)
        self.assertEqual(self.request('/api/checklist/999999','PATCH',{'checked':True})[0],404)

    def test_size_limit_rejects_large_json(self):
        status,_=self.request('/api/notes','POST',{'title':'A','body':'A'*66000})
        self.assertEqual(status,400)

    def test_unknown_route_and_bad_knowledge_search(self):
        self.assertEqual(self.request('/api/no-such-route')[0],404)
        self.assertEqual(self.request('/api/knowledge/search?q=%20%20%20')[1],[])

    def test_power_invalid_loads_and_unit(self):
        self.assertEqual(self.request('/api/power/estimate','POST',{'capacity_wh':100,'loads_w':'watts'})[0],400)
        self.assertEqual(self.request('/api/power/estimate','POST',{'capacity_wh':100,'loads_w':{'computer':True}})[0],400)

    def test_direct_radio_message_request_contract(self):
        from radio_bridge import RadioWorker
        self.host.store.execute("INSERT INTO messages(direction,sender,recipient,body,status,released_at) VALUES(?,?,?,?,?,?)",
                                ('outgoing','BLACKBOX','!12345678','direct hello','queued-for-radio',app.UTC()))
        class FakeRadio:
            def __init__(self):self.args=None
            def sendText(self,message,**kwargs):self.args=(message,kwargs);return {'id':922}
        radio=FakeRadio();worker=RadioWorker(self.host,interface_factory=lambda port:radio)
        worker.interface=radio;worker._send_next()
        self.assertEqual(radio.args[1]['destinationId'],'!12345678')
        self.assertTrue(radio.args[1]['wantAck'])
        self.assertEqual(self.host.store.one('SELECT status FROM messages WHERE body=?',('direct hello',))['status'],
                         'submitted-to-radio-unconfirmed')


class LocalAssistantTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.host=app.Blackbox(Path(self.tmp.name)/'test.sqlite3',model='an-installed-model-only')

    def tearDown(self):self.tmp.cleanup()

    def test_model_request_is_loopback_and_response_is_marked_uncertain(self):
        class Dummy:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,n):return json.dumps({'response':'Citation not found; verify locally'}).encode()
        def fake(request,timeout):
            self.assertEqual(request.full_url,'http://127.0.0.1:11434/api/generate')
            data=json.loads(request.data)
            self.assertEqual(data['model'],'an-installed-model-only')
            self.assertIn('Only cite',data['prompt'])
            return Dummy()
        class Opener:
            def open(self,request,timeout):return fake(request,timeout)
        original=urllib.request.build_opener
        def secure_opener(*handlers):
            self.assertTrue(any(isinstance(h,urllib.request.ProxyHandler) and not h.proxies for h in handlers))
            self.assertTrue(any(isinstance(h,urllib.request.HTTPRedirectHandler) and type(h) is not urllib.request.HTTPRedirectHandler for h in handlers))
            return Opener()
        with patch('urllib.request.build_opener',side_effect=secure_opener):
            result=self.host.assist('water',True)
        self.assertEqual(result['mode'],'local-ollama')
        self.assertIn('not verified',result['warning'])

    def test_numeric_and_utf8_input_bounds(self):
        with self.assertRaises(ValueError):app.safe_number(float('nan'),'charge')
        with self.assertRaises(ValueError):app.bad_text('X'*600,'label',100)
        with self.assertRaises(ValueError):app.bad_text('\x00','label',10)

class AssistantRegressionTests(unittest.TestCase):
    """0.4.1: plain questions find documents; thinking models get a budget and an honest result."""
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.host=app.Blackbox(Path(self.tmp.name)/'test.sqlite3',model='qwen3:4b')

    def tearDown(self):self.tmp.cleanup()

    def ask(self,reply,env=None,question='How do I make water safe to drink?'):
        seen={}
        class Dummy:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,n):return json.dumps(reply).encode()
        class Opener:
            def open(self,request,timeout):
                seen['body']=json.loads(request.data);seen['timeout']=timeout;seen['url']=request.full_url
                return Dummy()
        with patch.dict(os.environ,env or {},clear=False),patch('urllib.request.build_opener',return_value=Opener()):
            result=self.host.assist(question,True)
        return result,seen

    def test_plain_question_finds_the_water_document(self):
        for fts in (True,False):
            with self.subTest(fts=fts):
                self.host.store.fts=fts
                hits=self.host.store.search_knowledge('How do I make water safe to drink?')
                self.assertTrue(hits)
                self.assertEqual(hits[0]['slug'],'01-water')
        self.assertEqual(self.host.store.search_knowledge('xyzzy plugh frobnicate'),[])

    def test_stopword_only_and_long_questions(self):
        self.assertIsInstance(self.host.store.search_knowledge('how to'),list)
        self.host.store.search_knowledge('water '*80)           # assist() allows 500 characters; search must too

    def test_default_request(self):
        result,seen=self.ask({'response':'Boil it [01-water]','done_reason':'stop','eval_count':12})
        self.assertEqual(seen['url'],'http://127.0.0.1:11434/api/generate')
        self.assertEqual(seen['body']['options']['num_predict'],2048)
        self.assertEqual(seen['body']['options']['num_ctx'],8192)
        self.assertNotIn('think',seen['body'])
        self.assertEqual(seen['timeout'],600)
        self.assertLessEqual(seen['body']['prompt'].count('\n['),4)
        self.assertIn('[01-water]',seen['body']['prompt'])
        self.assertEqual(result['answer'],'Boil it [01-water]')
        self.assertNotIn('incomplete',result)
        self.assertEqual(result['tokens'],12)

    def test_settings_from_environment(self):
        env={'BLACKBOX_OLLAMA_NUM_PREDICT':'777','BLACKBOX_OLLAMA_NUM_CTX':'4096',
             'BLACKBOX_OLLAMA_TIMEOUT':'42','BLACKBOX_OLLAMA_THINK':'false'}
        _,seen=self.ask({'response':'ok','done_reason':'stop'},env)
        self.assertEqual((seen['body']['options']['num_predict'],seen['body']['options']['num_ctx']),(777,4096))
        self.assertEqual(seen['timeout'],42)
        self.assertIs(seen['body']['think'],False)
        _,seen=self.ask({'response':'ok'},{'BLACKBOX_OLLAMA_THINK':'high'})
        self.assertEqual(seen['body']['think'],'high')

    def test_invalid_settings_are_rejected(self):
        for env in ({'BLACKBOX_OLLAMA_NUM_PREDICT':'lots'},{'BLACKBOX_OLLAMA_NUM_PREDICT':'5'},
                    {'BLACKBOX_OLLAMA_TIMEOUT':'0'},{'BLACKBOX_OLLAMA_THINK':'maybe'}):
            with self.subTest(env=env),self.assertRaises(ValueError):
                self.ask({'response':'unused'},env)

    def test_budget_spent_thinking_is_reported_not_blank(self):
        result,_=self.ask({'response':'','thinking':'Hmm. '*300,'done_reason':'length','eval_count':2048})
        self.assertTrue(result['incomplete'])
        self.assertIn('BLACKBOX_OLLAMA_NUM_PREDICT',result['answer'])
        self.assertIn('2048',result['answer'])

    def test_inline_think_block_is_removed(self):
        result,_=self.ask({'response':'<think>long reasoning</think>\nBoil for one minute [01-water].','done_reason':'stop'})
        self.assertEqual(result['answer'],'Boil for one minute [01-water].')
        result,_=self.ask({'response':'<think>never closed','done_reason':'length','eval_count':9})
        self.assertTrue(result['incomplete'])

    def test_cut_off_answer_is_marked(self):
        result,_=self.ask({'response':'Boil for','done_reason':'length','eval_count':2048})
        self.assertTrue(result['incomplete'])
        self.assertTrue(result['answer'].startswith('Boil for'))
        self.assertIn('Cut off',result['answer'])


class OversizedBodyTests(unittest.TestCase):
    """0.4.1: an oversized body is drained, so the client gets the 400 (Windows reset the connection before)."""
    def test_large_body_gets_a_400(self):
        tmp=tempfile.TemporaryDirectory()
        host=app.Blackbox(Path(tmp.name)/'test.sqlite3')
        srv=app.Server(('127.0.0.1',0),host)
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        try:
            body=json.dumps({'title':'A','body':'A'*(app.MAX_DRAIN-200)}).encode()
            req=urllib.request.Request(f'http://127.0.0.1:{srv.server_address[1]}/api/notes',data=body,method='POST',
                                       headers={'Content-Type':'application/json'})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req,timeout=10)
            self.assertEqual(ctx.exception.code,400)
            self.assertIn('64 KiB',json.loads(ctx.exception.read())['error'])
        finally:
            srv.shutdown();srv.server_close();thread.join(2);tmp.cleanup()


if __name__=='__main__':unittest.main()
