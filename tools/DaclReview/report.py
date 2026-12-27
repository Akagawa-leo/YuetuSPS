"""Check direct Unity camera readbacks and build the local comparison browser."""
from pathlib import Path
import json,csv
from collections import Counter
import numpy as np
import cv2
root=Path(__file__).resolve().parents[2]/'LocalData'/'Dacl19'
shots=root/'unity'
rows=json.loads((root/'review.json').read_text(encoding='utf8'))['rows']
def load(name):
    a=cv2.imdecode(np.fromfile(shots/(name+'.png'),np.uint8),1)
    assert a.shape==(450,800,3) and a.std()>3,name
    return a

def check():
    assert len(rows)==19
    counts=Counter()
    for suffix,view in [('', 'near'),('_wide','wide')]:
        base=load('base_wall'+suffix)
        for r in rows:
            for ex in r['examples']:
                name=ex['stem']
                model,ref=[load(name+'_'+k+suffix) for k in ('model','ref')]
                # Count every changed pixel including subtle color changes. No image correction.
                changed=np.any(model!=base,axis=2)
                ref_changed=np.any(ref!=base,axis=2)
                area=int(changed.sum())
                if not suffix:
                    assert area>0 and ref_changed.any(),name
                    assert not changed[:30].any() and not changed[-30:].any(),name
                counts[view]+=int(area>0)
                ex[view]=dict(pixels=area,ref_pixels=int(ref_changed.sum()))
                if not suffix:
                    region=changed|ref_changed
                    for k,img in (('model',model),('ref',ref)):
                        ex[k+'_std']=round(float(cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)[region].std()),2)
    print(counts)
    export=[]
    for r in rows:
        v=r['val']
        assert v['rgb_l1']>.12 and not r['approval'] and r['test']==0
        e=r['examples'][:3]
        r['model_std']=round(float(np.mean([p['model_std'] for p in e])),2)
        r['ref_std']=round(float(np.mean([p['ref_std'] for p in e])),2)
        export.append(dict(id=r['id'],name=r['name'],validation=v['samples'],iou=v['mask_iou_mean'],
                         acceptance=v['acceptance_rate'],rgb_l1=v['rgb_l1'],tests=0,
                         avg_model_std=r['model_std'],avg_reference_std=r['ref_std'],
                         approved=False,reason='val_rgb_l1_above_0.12 + missing_independent_test',sha256=r['sha']))
    print('lower contrast',sum(i['model_std']<i['ref_std'] for i in rows))
    print('invisible',[(e['stem'],e['wide']) for i in rows for e in i['examples'] if not e['wide']['pixels']])
    for i in (0,2):
        print(rows[i]['name'],Counter(e['reason'] for e in rows[i]['tunnel']))
    with (root/'验收明细.csv').open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=export[0].keys())
        writer.writeheader()
        writer.writerows(export)
    (root/'audit.json').write_text(json.dumps(rows,indent=2),encoding='utf8')
    return counts

if __name__=='__main__':
    counts=check()
    template=Path(__file__).with_name('review.html').read_text(encoding='utf8')
    page=template.replace('__ROWS__',json.dumps(rows)).replace('__WIDE__',str(counts['wide']))
    (root/'19类模型验收.html').write_text(page,encoding='utf8')
