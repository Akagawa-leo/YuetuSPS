"""Compare C07 versions on aligned observations, retaining partial measurements as such."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import mean, median


def indexed(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        rows = list(csv.DictReader(f))
    by_day = {(int(r["day"]), r["site"]):r for r in rows}
    assert len(by_day)==len(rows), "duplicate site-day"
    return by_day


def errors(rows, field):
    valid=[r for r in rows if float(r[field])>0 and float(r["visibleRefMM"])>0]
    if not valid:
        return {"n":0}
    signed=[float(r[field])-float(r["visibleRefMM"]) for r in valid]
    absolute=list(map(abs,signed))
    return dict(n=len(valid),mae_mm=round(mean(absolute),2),median_abs_mm=round(median(absolute),2),
                bias_mm=round(mean(signed),2),max_abs_mm=round(max(absolute),2),
                mape_pct=round(100*mean(a/float(r["visibleRefMM"]) for a,r in zip(absolute,valid)),2))


def summarize(rows):
    paired=[r for r in rows if min(float(r["oldMM"]),float(r["newMM"]))>0]
    return dict(n=len(rows),old=Counter(r["oldStatus"] for r in rows),new=Counter(r["newStatus"] for r in rows),
                old_paired=errors(paired,"oldMM"),new_paired=errors(paired,"newMM"),
                all_measurable=errors(rows,"newMM"),
                complete=errors([r for r in rows if r["newStatus"]=="estimated"],"newMM"),
                partial=errors([r for r in rows if r["newStatus"]=="partial"],"newMM"))


def compare(original,current,output):
    base,actual=indexed(original),indexed(current)
    assert set(actual)=={k for k in base if k[0]<=16}
    assert {d for d,_ in actual}==set(range(2,17))
    comparable=[]
    for key,r in actual.items():
        ref=base[key]
        assert abs(float(r["visibleRefMM"])-float(ref["visibleRefMM"]))<0.2, key
        assert r["newStatus"]==ref["newStatus"] and abs(float(r["newMM"])-float(ref["newMM"]))<0.2, key
        comparable.append(dict(r,oldStatus=ref["oldStatus"],oldMM=ref["oldMM"]))
    output.mkdir(parents=True,exist_ok=True)
    with (output/"measures.csv").open("w",newline="",encoding="utf-8-sig") as f:
        writer=csv.DictWriter(f,fieldnames=list(comparable[0]))
        writer.writeheader()
        writer.writerows(comparable)
    result={"retest":summarize(comparable),"baseline_replay":summarize(list(base.values()))}
    for site in sorted({r["site"] for r in comparable}):
        result[site]=summarize([r for r in comparable if r["site"]==site])
    print(result["retest"])
    (output/"measurement_metrics.json").write_text(json.dumps(result,indent=2),encoding="utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("original",type=Path)
    p.add_argument("current",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    compare(args.original,args.current,args.output)
