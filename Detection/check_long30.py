"""Run after ReplaySetup.CheckPlayback -checkUnified -jointV2 -soak30 -long30."""
import csv
import json
from collections import Counter
from hashlib import sha256
import check_ttd30
from check_joint import cameras, check_feeds
from check_stage1 import ROOT, rows, read, valid_photo

root = ROOT / 'Long30'
log = ROOT.parents[2] / '验证记录' / 'Long30.log'


def check_evolution():
    samples = read(ROOT.parents[1]/'Assets/Resources/Long30.json')['samples']
    assert [s['hour'] for s in samples] == list(range(721))
    growth = rows(root/'Evolution/growth.csv')
    assert len(growth)==31 and float(growth[-1]['hour'])>719.99
    for i,(a,b) in enumerate(zip(growth,growth[1:])):
        assert float(a['hour'])==24*i
        for key in ['C001','CL001_scale','W001_scale']:
            if key=='W001_scale' and not i:
                assert float(a[key])==float(b[key])==0
            else:
                assert float(a[key])<float(b[key]),(key,i)
    unique={}
    for z in (16,22,30):
        imgs=[root/f'Evolution/d{d}-{z}.png' for d in range(2,31)]
        assert all(p.read_bytes().startswith(b'\x89PNG') for p in imgs)
        unique[z]=len({sha256(p.read_bytes()).digest() for p in imgs})
        assert unique[z]>2
    return growth,unique


def main():
    growth,unique=check_evolution()
    check_ttd30.root=root
    report=check_ttd30.audit(allow_temporal=True)
    days=rows(report/'daily.csv')
    assert [int(d['stops']) for d in days]==[0,2]+[3]*28
    assert [int(d['photos']) for d in days]==[0,14]+[21]*28
    assert all(int(d['false_positive'])==int(d['false_negative'])==0 for d in days[1:])
    counts=Counter()
    cached=Counter()
    methods=Counter()
    marks=set()
    previous=None
    saved={}
    for r in rows(report/'sources.csv'):
        folder=root/r['stop']
        record=read(folder/'stop.json')
        assert record['automatic'] and record['triggerFrame']<record['stationaryFrame']
        for name,key in [('trigger','triggerFrame'),('stopped','stationaryFrame')]:
            sample=read(folder/(name+'.json'))
            assert sample['frame']==record[key] and 'V2 strict' in sample['model']
            assert sample['frame'] not in saved
            saved[sample['frame']]=sample['result']
    frame=0
    with log.open(encoding='utf8',errors='replace') as src, (report/'feeds.csv').open('w',encoding='utf-8-sig',newline='') as dest:
        writer=csv.writer(dest)
        writer.writerow(['frame','camera','sample','cached_frame','batch_ms','boxes'])
        for line in src:
            for marker in ['MONTH_CURVE_OK','STANDARD30_RELOAD_OK','UNIFIED_ABC_OK']:
                if line.startswith(marker) and (marker=='MONTH_CURVE_OK' or report.name[4:] in line):
                    marks.add(marker)
            if not line.startswith('JOINT_FRAME '):
                continue
            f=json.loads(line[12:])
            frame+=1
            assert f['frame']==frame
            check_feeds(f,previous)
            previous=f
            if frame in saved:
                assert saved.pop(frame)==f
            for feed in f['feeds']:
                cam=feed['camera']
                counts[cam]+=1
                cached[cam]+=int(feed['cached'])
                methods.update(b['method'] for b in feed['boxes'])
                writer.writerow([frame,cam,feed['sample'],feed['cached'],round(f['ms'],2),
                                 json.dumps(feed['boxes'],separators=(',',':'))])
    assert not saved and len(marks)==3 and frame==194*29 and all(counts[c]==frame and cached[c]<frame for c in cameras)
    stats=dict(stops=Counter(r["method"] for r in rows(report/"sources.csv")),frames=frame,counts=counts,cached_frames=cached,box_methods=methods,unique_views=unique)
    print(report,stats)
    (report/'audit.json').write_text(json.dumps(stats,indent=2))
    html="""<!doctype html><html lang="zh"><meta charset="utf-8"><title>30 天动态联合巡检</title>
<style>body{margin:auto;max-width:1020px;background:#122030;color:#edf4f9;font:16px/1.6 system-ui;padding:24px}
a{color:#83e1df}section{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}img{width:100%}
article{border-top:1px solid #507287;padding:12px 0}span{color:#83e1df}</style>
<h1>30 天动态联合巡检</h1>
<p>首日演化，随后 29 趟往返。86 次停车，602 张巡检照片，3 个跨日档案。以下为右摄相同里程的独立裁图，点击可查看原尺寸。</p>
<p>V4 损伤、退化和徐变驱动已有裂缝外观，水网含水量驱动湿斑缩放。显示比例不代表实测长度或渗漏面积。细裂缝在相邻天可能落在同一像素上。</p>
<p><a href="daily.csv">逐日结果</a>　<a href="sources.csv">停车来源</a>　<a href="feeds.csv">三路明细</a>　<a href="../../Evolution/growth.csv">演化曲线</a>　<a href="audit.json">复核统计</a></p>"""
    html+=f'<p>三路同步采样 {frame} 批。{sum(cached.values())} 张整帧复用相同像素的结果。其余帧的 V2 中心灰度块也有独立缓存。</p>'
    for day in (2,3,10,20,30):
        html+=f'<a href="#d{day}">第 {day} 天</a>　'
    sources=rows(report/'sources.csv')
    for day in range(2,31):
        g=growth[day-1]
        html+=f'<article id="d{day}"><h2>第 {day} 天　<span>{days[day-1]["stops"]} 次停车</span></h2><section>'
        for z,label,key in [(16,'裂缝显示比例','C001'),(22,'裂缝图层缩放','CL001_scale'),(30,'渗水图层缩放','W001_scale')]:
            img=f'../../Evolution/d{day}-{z}.png'
            html+=f'<div>{z} m · {label} {float(g[key]):.4f}<a href="{img}"><img loading="lazy" src="{img}"></a></div>'
        html+='</section>'
        for record in sources:
            if int(record['day'])==day:
                html+=f'<a href="../../{record["stop"]}/stopped-Right.png">{record["target"]} 停稳照片</a>　'
        html+='</article>'
    (report/'30天动态联合巡检.html').write_text(html+'</html>',encoding='utf8')


if __name__=='__main__':
    main()
