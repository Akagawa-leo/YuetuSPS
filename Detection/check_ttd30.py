"""Join the Unity target labels, inference sources and stop archives and verify each day."""
from collections import Counter
import csv
import sys
from check_stage1 import ROOT,audit_run,audit_reports,read

root=ROOT/"TTD30v2"
expected={"C001":("yolo","crack",16),"CL-001":("ttd-sim","crack",22),"W001":("ttd-sim","seepage",30)}


def audit(partial=False, *, allow_temporal=False):
    path=(max(root.glob("Inspection/exp-*/summary.csv"),key=lambda p:p.stat().st_mtime_ns).parent
          if partial else audit_run(root,30))
    summary,obs,ev=audit_reports(path)
    ids={o["id"]:o for o in obs}
    targets={r["observation"]:r["target"] for r in ev if r["result"]=="hit"}
    archives={}
    counts=Counter()
    output=[]
    for d,day in enumerate(sorted(summary,key=lambda t:t["day"]),1):
        assert day["day"]==f"2026-01-{d:02d}"
        if d==1:
            assert day["status"]=="not_run"
            continue
        task=read(root/"tasks"/(day["task"]+".json"))
        assert task["experiment"]==path.name[4:]
        seen=set()
        for stop in task["stops"]:
            items=read(root/stop/"archive.json")["rows"]
            assert len(items)==1,stop
            item=items[0]
            oid=item["observation"]
            o=ids[oid]
            key=targets[oid]
            method,label,z=expected[key]
            assert key not in seen and item["confirmed"] and item["day"]==d,(stop,key,d)
            assert o["task"]==day["task"] and o["source"]=="Inference"
            if allow_temporal and key=="C001" and item["method"]=="v2-strict":
                method="v2-strict"
            assert (item["method"],item["label"])==(method,label) and abs(item["point"]["z"]-z)<1.5
            assert archives.setdefault(key,(item["archive"],o["archive"]))==(item["archive"],o["archive"])
            seen.add(key)
            counts[key]+=1
            output.append(dict(day=d,target=key,method=method,category=label,z_m=o["z_m"],confidence=o["confidence"],
                               stop=stop,archive=o["archive"],photo=o["photo"]))
        assert seen==set(expected)-({"W001"} if d==2 else set()),(d,seen)
    assert len(obs)==len(output)==len(targets)
    print(path.name, len(summary),counts)
    if not partial:
        assert counts=={"C001":29,"CL-001":29,"W001":28}
        assert len(set(archives.values()))==3
        with (path/"sources.csv").open("w",encoding="utf-8-sig",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=list(output[0]))
            writer.writeheader()
            writer.writerows(output)
    return path


if __name__=="__main__":
    audit("--partial" in sys.argv)
