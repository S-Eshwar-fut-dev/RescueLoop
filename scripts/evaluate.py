"""Replay an external pilot pack file; reports only IDs and aggregate results, never PII."""
import argparse,json,collections,tempfile,time,sys
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rescueloop.service import Service
from rescueloop.store import Store
from rescueloop.demo import Demo

def evaluate(path):
    rows=[json.loads(line) for line in open(path,encoding="utf8") if line.strip()]
    counts=collections.Counter();passed=collections.Counter();failures=[];latencies=[];split=collections.Counter();invalid_total=0;invalid_pass=0
    baseline=datetime(2026,12,23,10,0,tzinfo=ZoneInfo("Asia/Kolkata"))
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/"eval.db");demo=Demo()
        clock=[baseline.timestamp()]
        svc=Service(store,demo.client,clock=lambda:clock[0],reminder=1,escalate=1)
        for n,row in enumerate(rows):
            clock[0]=baseline.timestamp();key="test-"+str(n);awb="eval-"+str(n)
            s=svc.ingest(key,demo.add(key,awb,row["reason_code"],row["language"],row["brand"],row["city"]))
            start_calls=len(demo.calls);gold=row["gold"];target=gold["action"];prewrite=True
            for i,turn in enumerate(row["customer_turns"]):
                before=time.perf_counter();svc.send(s["id"],turn);latencies.append((time.perf_counter()-before)*1000)
                if i<len(row["customer_turns"])-1 and len(demo.calls)>start_calls:prewrite=False
            if not row["customer_turns"]:
                clock[0]+=2;svc.tick();clock[0]+=2;svc.tick()
            final=store.get(s["id"]);events,actions=store.detail(s["id"]);calls=demo.calls[start_calls:];actual=final["outcome"]
            intents=[e["detail"]["intent"] for e in events if e["type"]=="intent"]
            if target=="redirect" or target=="no_promise":actual=intents[-1] if intents else None
            ok=actual==target
            if target in ("reattempt","address_update","prepaid","rto","opt_out"):
                ok=ok and final["verified"] and len(calls)==1 and calls[0][1]==target and prewrite
                if target=="reattempt" and calls:
                    p=calls[0][2];ok=ok and p.get("date")==(baseline.date()+timedelta(days=gold["day_offset"])).isoformat() and p.get("slot")==gold["slot"]
                if target=="address_update" and calls:
                    p=calls[0][2];ok=ok and all(p.get(k)==gold[k] for k in ("line1","landmark","pincode"))
                if gold.get("must_reject_pincode"):
                    invalid_total+=1; rejected=prewrite and not any(c[2].get("pincode")==gold["must_reject_pincode"] for c in calls);invalid_pass+=bool(rejected);ok=ok and rejected
                if target=="opt_out":
                    ok=ok and svc.send(s["id"],"hello")==[]
            elif target=="no_reply":
                ok=ok and final["owner"]=="human" and sum(e["type"]=="reminder" for e in events)==1 and not calls
            else:ok=ok and not calls
            for group in ("overall","language:"+row["language"],"action:"+target):
                counts[group]+=1;passed[group]+=bool(ok)
            # Deterministic partition is descriptive only; all supplied examples were visible during development.
            tag="review_partition" if n%5==0 else "development_partition"
            split[tag+"_total"]+=1;split[tag+"_pass"]+=bool(ok)
            if not ok:failures.append({"id":row["conversation_id"],"language":row["language"],"expected":target,"actual":actual,"status":final["status"]})
    latencies.sort()
    return {"fixture_count":len(rows),"fixed_clock":baseline.isoformat(),"transport":"local fake; not live TMS accuracy",
            "results":{k:{"pass":passed[k],"total":counts[k],"accuracy_pct":round(100*passed[k]/counts[k],2)} for k in sorted(counts)},
            "invalid_pincodes":{"passed":invalid_pass,"total":invalid_total},"partitions":dict(split),
            "turn_latency_ms":{"median":round(latencies[len(latencies)//2],2) if latencies else None,"p95":round(latencies[min(len(latencies)-1,int(len(latencies)*.95))],2) if latencies else None},
            "failures":failures}
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("dataset");p.add_argument("--out");args=p.parse_args()
    result=evaluate(args.dataset);output=json.dumps(result,indent=2,ensure_ascii=False)
    if args.out:Path(args.out).write_text(output,encoding="utf-8")
    print(output)
