"""Audit the P07 interactive benchmark and the isolated GPU regression against A01."""
from pathlib import Path
from statistics import median
import csv
import hashlib
import json
import check_random_month as checks

local = Path(__file__).resolve().parents[1]/'LocalData'
perf = local/'Perf'


def run_stats(log):
    samples=[]
    summary=None
    for line in log.read_text(encoding='utf8',errors='replace').splitlines():
        if line.startswith('PERF_SAMPLE '):
            _,seq,z,model,total,channels=line.split()
            assert int(seq)==len(samples)+1 and int(channels)==3
            samples.append((float(z),float(model),float(total)))
        elif line.startswith('PERF_RESULT '):
            summary=dict(pair.split('=',1) for pair in line.split()[2:] if '=' in pair)
    assert summary and len(samples)==69 and [s[0] for s in samples]==[i/2 for i in range(69)]
    summary.pop("root",None)
    return dict(log=log.name,**summary,cold_ms=samples[0][2],inference_ms=median(s[1] for s in samples[1:]),
                latency_ms=median(s[2] for s in samples[1:]))


def evidence(report):
    with (report/'random_stops.csv').open(encoding='utf-8-sig') as file:
        rows=list(csv.DictReader(file))
    out={}
    for row in rows:
        folder=report.parents[1]/row['stop']
        record=checks.read(folder/'resume.json')
        assert abs(record['triggerMetres']-record['stationaryMetres'])<=.501
        photos={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in folder.glob('*.png')}
        assert len(photos)==6
        key=(row['day'],row['id'])
        assert key not in out
        out[key]=(record['triggerFrame'],record['stationaryFrame'],record['triggerMetres'],
                  record['stationaryMetres'],row['status'],photos)
    return out


def candidates(log):
    boxes=[]
    for line in log.read_text(encoding="utf8",errors="replace").splitlines():
        if not line.startswith("JOINT_FRAME "):
            continue
        result=json.loads(line[12:])
        for feed in result["feeds"]:
            for box in feed["boxes"]:
                boxes.append((result["frame"],feed["channel"],box["label"],box["method"],box["gate"],
                              box["x"],box["y"],box["w"],box["h"],box["score"]))
    return sorted(boxes)


def main():
    cpu=run_stats(max(perf.glob('CPU-*.log')))
    gpu=run_stats(max(perf.glob('Fusion-*.log')))
    frame_log=max(perf.glob('Fusion-*.log')).read_text(encoding="utf-8",errors="replace")
    assert 'PATROL_DEVICE CUDA' in frame_log and 'PERF_ASYNC True' in frame_log
    frames=[json.loads(line[11:]) for line in frame_log.splitlines() if line.startswith("PERF_FEEDS ")]
    assert len(frames)==69 and all(f['device']=='CUDA' and len(f['feeds'])==3 for f in frames)
    key='Mixed5-82631-8'
    folder=local/'验证记录'/key
    baseline=max((folder/'Inspection').glob('exp-*/random_metrics.json'),key=lambda p:p.stat().st_mtime)
    checks.ROOT=perf/'验证记录'
    assert checks.read(folder/'scenario.json')==checks.read(checks.ROOT/key/'scenario.json')
    log=max((perf/'MergeChecks').glob(key+'-*.log'))
    assert 'PATROL_DEVICE CUDA' in log.read_text(encoding='utf8',errors='ignore')
    before=candidates(max((local/'MergeChecks').glob(key+'-*.log')))
    after=candidates(log)
    assert before and [b[:-1] for b in before]==[b[:-1] for b in after]
    drift=max(abs(x[-1]-y[-1]) for x,y in zip(before,after))
    report=checks.audit(key)
    original=checks.read(baseline)
    current=checks.read(report/'random_metrics.json')
    a,b=evidence(baseline.parent),evidence(report)
    result={'matched_candidates':len(before),'max_score_delta':drift,'before':cpu,'after':gpu,'baseline':str(baseline),'report':str(report),
            'same_observations':a.keys()==b.keys(),'identical_stop_evidence':sum(a[k]==b.get(k) for k in a),
            'different':[k for k in a if a[k]!=b.get(k)],'metrics':current}
    (perf/'P07.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf8')
    print('PERF',cpu,gpu)
    print('Matched evidence',result['identical_stop_evidence'],'/',len(a))
    assert result['identical_stop_evidence']==len(a)
    assert result['same_observations'] and current['miss']<=original['miss']
    assert not current['duplicate_stops'] and not current['false_positive']
    assert current['C_stable'] and current['B_stable']

if __name__=='__main__':
    main()
