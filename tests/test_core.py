import json,tempfile,threading,time,unittest,io
from pathlib import Path
from datetime import datetime,date
from zoneinfo import ZoneInfo
from unittest.mock import patch
from urllib.error import HTTPError
from rescueloop.service import Service
from rescueloop.store import Store
from rescueloop.demo import Demo
from rescueloop.tms import TMS,TMSError,Limit
from rescueloop.nlu import interpret

class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Store(Path(self.tmp.name)/"test.db")
        self.demo=Demo()
        self.clock=[datetime(2026,12,23,10,tzinfo=ZoneInfo("Asia/Kolkata")).timestamp()]
        self.svc=Service(self.db,self.demo.client,clock=lambda:self.clock[0],reminder=10,escalate=10)
    def tearDown(self):self.tmp.cleanup()
    def start(self,reason="CUSTOMER_NOT_REACHABLE",lang="en",awb="A",key="key"):
        return self.svc.ingest(key,self.demo.add(key,awb,reason,lang))["id"]
    def test_concurrent_confirmation(self):
        id=self.start()
        self.svc.send(id,"Tomorrow morning please")
        threads=[threading.Thread(target=self.svc.send,args=(id,"yes")) for _ in range(8)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(len(self.demo.calls),1)
        self.assertTrue(self.db.get(id)["verified"])
    def test_lost_write_restart_same_key(self):
        id=self.start()
        self.svc.send(id,"tomorrow morning")
        original=self.demo.client
        class Lost:
            def __init__(self,key):self.real=original(key)
            def serviceable(self,p):return True
            def write(self,*a):
                self.real.write(*a)
                raise TMSError(0,True,True)
        self.svc.client=Lost
        reply=self.svc.send(id,"yes")
        self.assertIn("not verified",reply[0]["text"])
        self.assertEqual(self.db.get(id)["status"],"ambiguous")
        action_id=self.demo.calls[0][3]
        # Emulate process restart with persisted data and encryption key.
        new=Service(Store(Path(self.tmp.name)/"test.db"),original,clock=lambda:self.clock[0])
        self.clock[0]+=60;new.tick()
        self.assertEqual(self.demo.calls[-1][3],action_id)
        self.assertEqual(len(self.demo.writes),1)
        self.assertEqual(new.db.get(id)["status"],"resolved")
    def test_invalid_pin_correction(self):
        id=self.start("ADDRESS_ISSUE","en")
        self.svc.send(id,"New address: 15 Lake Street, near station, pincode 12345")
        self.assertFalse(self.demo.calls)
        self.svc.send(id,"600020")
        self.svc.send(id,"yes")
        p=self.demo.calls[-1][2];self.assertEqual(p["line1"],"15 Lake Street");self.assertEqual(p["landmark"],"station");self.assertEqual(p["pincode"],"600020")
    def test_sunday_never_substituted(self):
        id=self.start();self.svc.send(id,"Sunday evening");self.svc.send(id,"yes")
        self.assertFalse(self.demo.calls)
        self.svc.send(id,"Saturday evening");self.svc.send(id,"yes")
        self.assertEqual(self.demo.calls[0][2]["date"],"2026-12-26")
    def test_takeover_stop(self):
        id=self.start();self.svc.takeover(id)
        self.assertEqual(self.svc.send(id,"Tomorrow morning"),[])
        self.svc.manual(id,"Hello, how may I help?")
        self.svc.send(id,"STOP")
        self.assertEqual(self.demo.calls[-1][1],"opt_out")
        self.assertEqual(self.svc.send(id,"hi"),[])
        with self.assertRaises(ValueError):self.svc.manual(id,"hello")
    def test_one_reminder(self):
        id=self.start()
        for _ in range(5):self.clock[0]+=11;self.svc.tick()
        events,_=self.db.detail(id)
        self.assertEqual(sum(e["type"]=="reminder" for e in events),1)
        self.assertEqual(self.db.get(id)["outcome"],"no_reply")
    def test_abuse_not_return(self):
        id=self.start();self.svc.send(id,"You are idiots, stop wasting my time")
        self.assertFalse(self.demo.calls);self.assertEqual(self.db.get(id)["status"],"closed_politely")
    def test_tenant_isolation(self):
        a=self.start(awb="same",key="a");b=self.start(awb="same",key="b")
        self.assertNotEqual(a,b);self.svc.send(a,"STOP")
        self.assertEqual(self.db.get(b)["status"],"active")
    def test_no_promise(self):
        id=self.start();self.svc.send(id,"discount or free delivery");self.svc.send(id,"yes")
        self.assertFalse(self.demo.calls)
    def test_native_script(self):
        for lang,txt,yes in [("hi","कल सुबह भेजो","हाँ सही है"),("ta","நாளை காலை வாருங்கள்","ஆம் சரி"),("hinglish","kal subah bhej do","haan sahi hai")]:
            id=self.start(lang=lang,awb=lang);reply=self.svc.send(id,txt)
            self.assertTrue(reply);self.svc.send(id,yes);self.assertEqual(self.db.get(id)["status"],"resolved")
    def test_encrypted_key(self):
        id=self.start(key="key-unique-secret");self.assertNotIn(b"key-unique-secret",Path(self.db.path).read_bytes())

class Transport(unittest.TestCase):
    def test_429_500_reuses_idempotency_key(self):
        calls=[]
        class Response:
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def read(self):return b'{"status":"REATTEMPT_SCHEDULED","next_attempt":{"date":"2026-12-24","slot":"morning"}}'
        def flaky(req,timeout):
            calls.append(req)
            if len(calls)==1:raise HTTPError(req.full_url,429,"rate",{"Retry-After":"1"},io.BytesIO())
            if len(calls)==2:raise HTTPError(req.full_url,500,"lost",{},io.BytesIO())
            return Response()
        sleeps=[]
        with patch("rescueloop.tms.urlopen",flaky):
            TMS("test",sleep=sleeps.append,limit=Limit(30,1)).write("a","reattempt",{"date":"2026-12-24","slot":"morning"},"stable")
        self.assertEqual([req.get_header("Idempotency-key") for req in calls],["stable"]*3)
        self.assertGreaterEqual(sleeps[0],1)
    def test_pages(self):
        c=TMS("test")
        with patch.object(c,"page",side_effect=[{"data":[1,2],"next_page":2},{"data":[3],"next_page":None}]):
            self.assertEqual(list(c.events()),[1,2,3])
    def test_limit(self):
        l=Limit(2,.05);t=time.monotonic();l.acquire();l.acquire();l.acquire();self.assertGreaterEqual(time.monotonic()-t,.045)

if __name__=="__main__":unittest.main()
