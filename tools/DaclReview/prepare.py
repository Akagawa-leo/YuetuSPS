"""Offline V4.3 evaluation and Unity texture baking. No training, no approval writes."""
import hashlib,json,sys
from types import SimpleNamespace
from pathlib import Path
import numpy as np
import torch
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/'cracklab-v4'/'v43'/'algorithm'))
from train_renderer import _run_epoch,PackedPatchDataset,composite_patch
from renderer_model import load_checkpoint
root=here.parents[1]/'LocalData'/'Dacl19'
workspace=here.parents[3]
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def tunnel(renderer,i,dest):
    data=np.load(root.parent/'TTD'/'sim.npz')
    label=1 if i==0 else 2
    masks=data['y']==label
    ids=np.flatnonzero((data['split']=='val') & masks.any((1,2)))
    records=np.memmap(root.parent/'TTD'/'pairs.bin',dtype='u1',mode='r').reshape(-1,4*256**2+2)
    cases=[]
    for j in ids:
        y,x=np.where(masks[j])
        top,left=[int(np.clip((a.min()+a.max())//2-64,0,128)) for a in (y,x)]
        crop=np.s_[top:top+128,left:left+128]
        ctrl=masks[j][crop].astype(np.float32)
        assert ctrl.sum()==len(x)
        image=records[j,2:2+3*256**2].reshape(256,256,3)[::-1][crop]
        target=np.dstack((image,(ctrl*255).astype('u1')))
        output=renderer.render(dict(class_key=renderer.class_key,control_alpha=ctrl))
        rgba=output['rgba']
        assert np.array_equal(rgba[:,:,3],target[:,:,3])
        check=rgba.copy()
        check[:,:,3]=output['learned_mask'].astype('u1')*255
        _,ok,why,stats=composite_patch(ctrl,check)
        cases.append((dict(index=int(j),pixels=len(x),mask_ok=bool(ok),reason=why,
                       coverage=stats['coverage'],precision=stats['precision']),rgba,target))
    cases.sort(key=lambda v:v[0]['pixels'])
    assert len(cases)==45
    samples=[]
    for slot,q in enumerate((.25,.5,.75)):
        info,rgba,target=cases[round(q*(len(cases)-1))]
        stem=f'{i:02}_{slot+3}'
        for kind,im in [('model',rgba),('ref',target)]:
            im[::-1].tofile(dest/(stem+'_'+kind+'.rgba'))
        samples.append(dict(info,stem=stem,source='Unity validation '+str(info['index'])))
    return samples,[c[0] for c in cases]

def main():
    torch.set_num_threads(3)
    device='cuda' if torch.cuda.is_available() else 'cpu'
    dest=root/'tiles'
    dest.mkdir(exist_ok=True)
    rows=[]
    folders=sorted((root/'weights').glob('dacl10k_*'))
    assert len(folders)==19
    for i,f in enumerate(folders):
        key=f'dacl10k:{i}'
        renderer,cfg=load_checkpoint(f/'renderer',device)
        pack=workspace/'datasets'/'dacl-packs-v2'/(f.name+'.npz')
        dataset=PackedPatchDataset(pack)
        report=json.loads((f/'train_report.json').read_text(encoding='utf8'))
        assert key==renderer.class_key==report['class_key']==dataset.metadata['class_key']
        assert cfg['weights']=='renderer.npz' and not renderer.approved
        for p in f.iterdir():
            assert sha(p)==sha(workspace/'runs'/'dacl10k-ninja-baselines'/f.name/p.name)
        val=dataset.subset('val')
        test=dataset.subset('test')
        args=SimpleNamespace(batch_size=16,workers=0)
        m=_run_epoch(renderer.model,val,args,device)
        assert m['samples']==report['validation']['samples']
        delta=max(abs(m[k]-report['validation'][k]) for k in ('rgb_l1','acceptance_rate','mask_iou_mean'))
        assert delta<.001,delta
        assert not len(test)
        row=dict(id=i,name=report['class_name'],key=key,model=renderer.model_version,
                 sha=sha(f/'renderer.npz'),pack=sha(pack),val=m,delta=delta,test=0,
                 approval=False,examples=[])
        # Three deterministic control-area quantiles. The reference photo is never a model input.
        indices=sorted(val.indices,key=lambda j:int(dataset.masks[j].sum()))
        for slot,q in enumerate((.25,.50,.75)):
            j=indices[round(q*(len(indices)-1))]
            ctrl=dataset[j]['control']
            out=renderer.render(dict(class_key=key,control_alpha=ctrl))
            rgba=out['rgba']
            assert np.array_equal(rgba[:,:,3],dataset.masks[j])
            independent=rgba.copy()
            independent[:,:,3]=out['learned_mask'].astype(np.uint8)*255
            _,ok,why,_=composite_patch(ctrl,independent)
            stem=f'{i:02}_{slot}'
            target=np.dstack((dataset.images[j],dataset.masks[j]))
            for name,im in [('model',rgba),('ref',target)]:
                im[::-1].tofile(dest/(stem+'_'+name+'.rgba'))
            mask=ctrl>0
            assert mask.any()
            row['examples'].append(dict(stem=stem,source=dataset.image_ids[j],index=j,
               pixels=int(mask.sum()),mask_ok=bool(ok),reason=why,
               l1=float(np.abs(rgba[:,:,:3].astype(float)-dataset.images[j])[mask].mean()/255)))
        if i in (0,2):
            samples,row['tunnel']=tunnel(renderer,i,dest)
            row['examples'].extend(samples)
        rows.append(row)
        print(i,row['name'],m['samples'],round(m['rgb_l1'],5),flush=True)
    assert sum(r['val']['samples'] for r in rows)==2766
    (root/'review.json').write_text(json.dumps(dict(rows=rows,device=device),indent=2),encoding='utf8')
if __name__=='__main__':
    main()
