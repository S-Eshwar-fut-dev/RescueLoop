"""Opt-in smoke against an actual deployment + fresh NDRs in a dedicated test tenant.
Never prints the secret or raw customer data. It performs real sandbox mutations.
"""
import argparse,json,os,sys,urllib.request
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rescueloop.tms import TMS
def main():
    p=argparse.ArgumentParser();p.add_argument("--url",default="http://localhost:8080");args=p.parse_args()
    key=os.environ.get("SMOKE_TMS_KEY")
    if not key:raise SystemExit("Set SMOKE_TMS_KEY to a separate sandbox tenant's key")
    transport=TMS(key);url=args.url.rstrip("/")
    def post(path,obj):
        req=urllib.request.Request(url+path,data=json.dumps(obj).encode(),headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=120) as r:return json.load(r)
    today=datetime.now(ZoneInfo("Asia/Kolkata")).date()
    d=next(today+timedelta(days=i) for i in range(1,4) if (today+timedelta(days=i)).weekday()!=6)
    cases=[
        ("CUSTOMER_NOT_REACHABLE","en",f"{d} morning please","Yes, correct","reattempt"),
        ("ADDRESS_ISSUE","hi","पता गलत है। Flat 2, Ashok Street, landmark Park, पिनकोड 600020","हाँ, सही है","address"),
        ("COD_NOT_READY","hinglish","UPI link bhej do","Haan sahi hai","prepaid"),
        ("CUSTOMER_REFUSED","ta","இனி வேண்டாம், திருப்பி அனுப்புங்கள்.","ஆம், சரி","rto"),
        ("CUSTOMER_NOT_REACHABLE","en","STOP",None,"opt_out")
    ]
    all_ok=True
    for reason,lang,turn,confirm,kind in cases:
        try:
            fresh=transport.request("POST","/v1/sandbox/ndr",{"reason_code":reason,"language":"hi" if lang=="hinglish" else lang,"customer_name":"Synthetic smoke"})
            awb=fresh["awb"];start=post("/api/eval/conversations",{"awb":awb,"tms_api_key":key})
            cid=start["conversation_id"];assert isinstance(start["messages"],list)
            path="/api/eval/conversations/"+cid+"/messages"
            post(path,{"text":turn})
            if confirm:post(path,{"text":confirm})
            sh=transport.shipment(awb)
            expected={"reattempt":lambda:isinstance(sh.get("next_attempt"),dict) and sh["next_attempt"].get("date")==str(d) and sh["next_attempt"].get("slot")=="morning",
                      "address":lambda:sh["address"].get("line1")=="Flat 2, Ashok Street" and sh["address"].get("landmark")=="Park" and sh["address"].get("pincode")=="600020",
                      "prepaid":lambda:sh["payment_mode"] in ("PREPAID","PREPAID_PENDING"),
                      "rto":lambda:sh["status"]=="RTO_CONFIRMED","opt_out":lambda:sh["opted_out"] is True}
            ok=expected[kind]()
            if confirm:
                n=len(sh["timeline"]);post(path,{"text":confirm});ok=ok and len(transport.shipment(awb)["timeline"])==n
            else:ok=ok and post(path,{"text":"hello"})["messages"]==[]
            print(kind,"PASS" if ok else "FAIL",flush=True);all_ok &= ok
        except Exception as e:
            print(kind,"FAIL",type(e).__name__,flush=True);all_ok=False
    if not all_ok:raise SystemExit(1)
if __name__=="__main__":main()
