"""Recompute the disposition of every target and stop independently of the Unity report."""
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
from check_stage1 import ROOT, rows, read, valid_photo
from check_joint import check_feeds

def write(path,records):
    with path.open('w',newline='',encoding='utf-8-sig') as file:
        writer=csv.DictWriter(file,fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)

def audit(key,partial=False,*,run_dir=None,log=None,output=None,late15=False):
    root=Path(run_dir) if run_dir else ROOT/key
    if log is None:
        logs=list((ROOT.parents[0]/'MergeChecks').glob(key+'-*.log'))
        log=max(logs,key=lambda p:p.stat().st_mtime_ns) if logs else ROOT.parents[2]/'验证记录'/(key+'.log')
    scenario=read(root/'scenario.json')
    sites={s['id']:s for s in scenario['sites']}
    label=key.split('-')[0]
    assert label in ('Mixed5','Mixed15','Random15','Random30')
    mixed=label.startswith('Mixed')
    if late15: assert label=='Random15'
    first=16 if late15 else 2
    last=int(label[5:])+1 if mixed else (first+14 if label=='Random15' else 30)
    assert key==f"{label}-{scenario['seed']}-{len(sites)-(4 if mixed else 0)}"
    if mixed:
        assert Counter(s['origin'] for s in sites.values())==dict(fixed=2,manual=2,random=len(sites)-4)
    report=max(root.glob('Inspection/exp-*/summary.csv'),key=lambda p:p.stat().st_mtime_ns).parent
    summary=sorted(rows(report/'summary.csv'),key=lambda r:r['day'])
    obs={o['id']:o for o in rows(report/'observations.csv')}
    growth=defaultdict(list)
    for r in rows(root/'growth.csv'):
        growth[r['id']].append((int(r['hour']),float(r['visible']),float(r['height'])))
    for target in sites:
        g=growth[target]
        assert [a for a,b,c in g]==list(range(721))
        onset=sites[target]['onset'] + (sites[target].get('origin','random')=='random')
        assert all((v>0)==(h*3600>=onset) for h,v,_ in g)
        assert g[-1][1]>g[360][1]>g[144][1]
        assert all(b[1]>=a[1] for a,b in zip(g,g[1:]))
    expected_frames={}
    stop_ids=set()
    max_brake=0.0
    records=[]
    daily=[]
    archives=defaultdict(set)
    b_archives=defaultdict(set)
    assert summary[0]['status']=='not_run'
    for day,row in enumerate(summary[1:],first):
        if row['status']=='incomplete' and partial:continue
        assert row['day']==f'2026-01-{day:02d}' and row['status']=='executed'
        task=read(root/'tasks'/(row['task']+'.json'))
        assert task['day']==day and task['experiment']==report.name[4:]
        events=[json.loads(l) for l in (root/'announcements'/(row['task']+'.jsonl')).read_text(encoding='utf-8-sig').splitlines()]
        assert events[0]['type']=='patrol_started' and events[-1]['type']=='patrol_completed'
        assert len({e['eventId'] for e in events})==len(events)
        assert not any(e['type']=='patrol_failed' for e in events)
        targets={k:s for k,s in sites.items() if s['onset']+(s.get('origin','random')=='random')<=(day-1)*86400}
        assert len(targets)==int(row['expected'])
        hit=set()
        seen=set()
        tally=Counter()
        for sid in task['stops']:
            assert sid not in stop_ids, sid
            stop_ids.add(sid)
            folder=root/sid
            stop=read(folder/'resume.json')
            max_brake=max(max_brake,abs(stop['triggerMetres']-stop['stationaryMetres']))
            assert stop['automatic'] and stop['day']==day and 0<stop['checkedAt']<=stop['savedAt']<=stop['resumedAt']
            assert stop['triggerFrame']<stop['stationaryFrame']
            for kind,k in [('trigger','triggerFrame'),('stopped','stationaryFrame')]:
                sample=read(folder/(kind+'.json'))
                assert sample['frame']==stop[k] and 'V2 strict' in sample['model']
                assert sample['frame'] not in expected_frames
                expected_frames[sample['frame']]=sample['result']
                if not partial:
                    for cam in ('Front','Left','Right'):
                        assert valid_photo(folder/f'{kind}-{cam}.png'),sid
            repeated=True
            for item in read(folder/'archive.json')['rows']:
                o=obs[item['observation']]
                assert o['task']==row['task'] and o['source']=='Inference'
                if not partial:assert valid_photo(report/o['photo'])
                candidates=[k for k,s in targets.items() if item['wall']==s['wall'] and
                    item['group']==s['category'] and abs(item['point']['z']-s['z'])<=.5 and
                    abs(item['point']['y']-s['height'])<s['size']*.5+.15]
                assert len(candidates)<=1
                target=next(iter(candidates),'')
                if target not in seen or not target:repeated=False
                if target:seen.add(target)
                if not item['confirmed']:status='unconfirmed'
                elif not target:status='false_positive'
                elif target in hit:status='duplicate'
                else:
                    status='hit'
                    hit.add(target)
                    archives[target].add(item['archive'])
                    b_archives[target].add(o['archive'])
                tally[status]+=1
                box=next(h['box'] for h in stop['observations'] if h['id']==item['observation'])
                records.append(dict(day=day,id=target,status=status,wall=item['wall'],category=item['group'],
                    z=round(item['point']['z'],3),height=round(item['point']['y'],3),method=item['method'],
                    support=box.get('support') or '',archive=item['archive'],stop=sid,photo=item['photo'],evidence=o['photo']))
            if repeated:tally['duplicate_stops']+=1
        assert len(seen)==int(row['hits'])
        assert tally.total()-tally['duplicate_stops']-len(seen)==int(row['false_positive'])
        daily.append(dict(day=day,expected=len(targets),reported_hits=int(row['hits']),
            reported_only=len(seen-hit),confirmed=len(hit),miss=len(targets)-len(hit),
            false_positive=tally['false_positive'],duplicate=tally['duplicate'],duplicate_stops=tally['duplicate_stops'],
            unconfirmed=tally['unconfirmed'],stops=len(task['stops']),missing=' '.join(sorted(set(targets)-hit))))
    totals={k:sum(r[k] for r in daily) for k in daily[0] if k not in ('day','missing')}
    print(report.name,len(daily),totals)
    print('issues', [r for r in daily if r['miss']+r['unconfirmed']+r['false_positive']+r['duplicate']])
    if partial:return
    assert len(daily)==last-first+1 and len(obs)==len(records)
    if run_dir:
        assert {p.parent.name for p in root.glob('*/stop.json')}==stop_ids, 'Unlisted physical stop'
        assert {p.parent.name for p in root.glob('*/resume.json')}==stop_ids, 'Incomplete stop'
    counts=Counter()
    previous=None
    frame=0
    marks=[]
    with log.open(encoding='utf8',errors='replace') as source:
        for line in source:
            if line.startswith(label.upper()+'_COMPLETE '):assert report.name in line;counts['complete']+=1
            if line.startswith('DAY '):marks.append(int(line.split()[1]))
            if not line.startswith('JOINT_FRAME '):continue
            f=json.loads(line[12:])
            counts['cuda_frames']+=int(f.get('device')=='CUDA')
            frame+=1
            assert f['frame']==frame
            check_feeds(f,previous)
            previous=f
            if frame in expected_frames:assert expected_frames.pop(frame)==f
            for feed in f['feeds']:
                counts['camera_samples']+=1
                counts['cached']+=int(feed['cached'])
                counts['registered']+=int(feed['registered'])
                for b in feed['boxes']:
                    counts[b['method']]+=1
    assert not expected_frames and marks==list(range(first,last+1)) and counts['complete']==1
    totals.update(photos=6*totals['stops']+len(records),frames=frame,max_brake_m=max_brake,**counts)
    totals['precision']=totals['confirmed']/max(1,len(records))
    totals['recall']=totals['confirmed']/totals['expected']
    # A direct neural trigger has no secondary support field.
    totals['support']=Counter(r['support'] or ('change_only' if r['method']=='wall-change' else r['method'])
                              for r in records)
    totals['methods']=Counter(r['method'] for r in records)
    totals['buckets']=Counter(r['wall']+' '+r['category'] for r in records if r['status']=='hit')
    for name,mapping in [('C',archives),('B',b_archives)]:
        unique={v for a in mapping.values() for v in a if v}
        totals[name+'_archives']=len(unique)
        totals[name+'_stable']=len(unique)==len(sites)==len(mapping) and all(len(v)==1 and '' not in v for v in mapping.values())
    print(totals)
    if output is not None:
        report=Path(output)
        report.mkdir(parents=True,exist_ok=True)
    write(report/'random_daily.csv',daily)
    write(report/'random_stops.csv',records)
    (report/'random_metrics.json').write_text(json.dumps(totals,indent=2,ensure_ascii=False),encoding='utf8')
    return report

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('key',nargs='?',default='Random30-82631-12')
    parser.add_argument('--partial',action='store_true')
    parser.add_argument('--run-dir',type=Path,help='Isolated patrol folder with adjacent .log')
    parser.add_argument('--log',type=Path)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--late15',action='store_true',help='Require days 16 through 30 for Random15')
    args=parser.parse_args()
    selected_log=args.log
    if args.run_dir and not selected_log:
        selected_log=Path(str(args.run_dir)+'.log')
    audit(args.key,args.partial,run_dir=args.run_dir,log=selected_log,output=args.output,late15=args.late15)
