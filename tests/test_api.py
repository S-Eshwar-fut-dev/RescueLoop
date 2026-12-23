import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
# Import once against an isolated data file.
tmp=tempfile.TemporaryDirectory()
os.environ["DB_PATH"]=str(Path(tmp.name)/"api.db")
os.environ["ENABLE_EVAL_API"]="true"
os.environ.pop("TMS_API_KEY",None)
os.environ.pop("OPS_TOKEN",None)
from fastapi.testclient import TestClient
from rescueloop import main
from rescueloop.demo import Demo

class API(unittest.TestCase):
    def test_contract_and_tenant_boundary(self):
        transport=Demo()
        transport.add("external-tenant","TEST-1","CUSTOMER_NOT_REACHABLE","en")
        original=main.SERVICE.client
        def factory(key):return original(key) if key==main.DEMO_KEY else transport.client(key)
        with TestClient(main.app) as c,patch.object(main.SERVICE,"client",factory):
            r=c.post("/api/eval/conversations",json={"awb":"TEST-1","tms_api_key":"external-tenant"})
            self.assertEqual(r.status_code,200);self.assertEqual(set(r.json()),{"conversation_id","messages"});id=r.json()["conversation_id"]
            self.assertEqual(c.get("/api/ops/conversations/"+id).status_code,404)
            r=c.post("/api/eval/conversations/"+id+"/messages",json={"text":"STOP"})
            self.assertEqual(r.status_code,200);self.assertEqual(set(r.json()),{"messages"})
            self.assertEqual(transport.calls[-1][1],"opt_out")
            self.assertEqual(c.post("/api/eval/conversations/"+id+"/messages",json={"text":"hi"}).json(),{"messages":[]})
            self.assertEqual(c.post("/api/eval/conversations",json={"awb":"TEST-1","tms_api_key":"wrong"}).status_code,404)
    def test_flag(self):
        with TestClient(main.app) as c,patch.object(main,"ENABLE_EVAL",False):
            self.assertEqual(c.post("/api/eval/conversations",json={"awb":"a","tms_api_key":"key"}).status_code,404)
    def test_ui_and_demo(self):
        with TestClient(main.app) as c:
            self.assertEqual(c.get("/").status_code,200)
            rows=c.get("/api/ops").json()["shipments"];self.assertTrue(rows)
            self.assertEqual(c.get("/chat/"+rows[0]["id"]).status_code,200)
            self.assertNotIn("key",c.get("/api/chat/"+rows[0]["id"]).json())
if __name__=="__main__":unittest.main()
