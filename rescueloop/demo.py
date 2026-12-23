"""Deterministic synthetic transport for local demos/tests only."""
from datetime import datetime,timezone
import threading
from .tms import TMSError
class Demo:
    def __init__(self):
        self.data={};self.writes={};self.calls=[];self.lock=threading.Lock()
    def client(self,key):
        return DemoClient(self,key)
    def add(self,key,awb,reason,lang="en",brand="Demo Studio",city="Chennai"):
        row={"ndr_id":"NDR-"+awb,"awb":awb,"brand":brand,"reason_code":reason,
             "attempt_no":1,"attempted_at":datetime.now(timezone.utc).isoformat(),"payment_mode":"COD",
             "cod_amount":799,"customer":{"preferred_language":lang,"phone":"demo-"+awb},"address":{"city":city}}
        self.data[(key,awb)]=row;return row
class DemoClient:
    def __init__(self,demo,key):self.demo,self.key=demo,key
    def ndr(self,awb):
        try:return self.demo.data[self.key,awb]
        except KeyError:raise TMSError(404,False)
    def shipment(self,awb):return {"status":"NDR","opted_out":False}
    def events(self):return (r for (k,a),r in self.demo.data.items() if k==self.key)
    def serviceable(self,pin):return len(pin)==6 and pin[0] not in "09"
    def write(self,awb,kind,payload,idem):
        with self.demo.lock:
            self.demo.calls.append((awb,kind,payload,idem))
            return self.demo.writes.setdefault(idem,{"status":{"reattempt":"REATTEMPT_SCHEDULED","address_update":"ADDRESS_UPDATED","prepaid":"PREPAID","rto":"RTO","opt_out":"OPTED_OUT"}[kind]})
