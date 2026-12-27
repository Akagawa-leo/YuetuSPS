"""Train on the grouped training split; select the checkpoint on validation only."""
from pathlib import Path
import numpy as np
import torch
from torch import nn
import torch.nn.functional as F
import time

root = Path(__file__).resolve().parents[1] / 'LocalData' / 'TTD'


def block(a, b, stride=1):
    return nn.Sequential(nn.Conv2d(a,b,3,stride,1,bias=False),nn.BatchNorm2d(b),nn.ReLU(),
                         nn.Conv2d(b,b,3,1,1,bias=False),nn.BatchNorm2d(b),nn.ReLU())


class Segmenter(nn.Module):
    def __init__(self):
        super().__init__()
        self.a = block(3,16)
        self.b = block(16,32,2)
        self.c = block(32,48,2)
        self.d = block(48,80,2)
        self.e = block(80,128,2)
        self.f = block(128+80,64)
        self.g = block(64+48,40)
        self.h = block(40+32,24)
        self.i = block(24+16,16)
        self.out = nn.Conv2d(16,2,1)
        self.tag = nn.Sequential(nn.AdaptiveAvgPool2d(1),nn.Flatten(),nn.Linear(128,2))

    def forward(self, x):
        def join(low,high):
            return torch.cat((F.interpolate(low,scale_factor=2,mode="nearest"),high),1)
        # Local contrast at two scales preserves narrow cracks despite global lighting changes.
        high = x-F.avg_pool2d(x,5,1,2,count_include_pad=False)
        mid = x-F.avg_pool2d(x,15,1,7,count_include_pad=False)
        a=self.a(torch.cat((x,high*4,mid*2),1))
        b=self.b(a)
        c=self.c(b)
        d=self.d(c)
        e=self.e(d)
        m=self.g(join(self.f(join(e,d)),c))
        return self.out(self.i(join(self.h(join(m,b)),a))), self.tag(e)


def train(sim=False,resume=False,residual=False):
    torch.manual_seed(2601)
    torch.backends.cudnn.benchmark=True
    if residual:
        from ttd_residual import ResidualUNet
        assert not (sim or resume)
        net=ResidualUNet(root/"resnet18-f37072fd.pth")
    else:
        net=Segmenter()
    net=net.to("cuda",memory_format=torch.channels_last)
    offset=0
    if sim or resume:
        start_state=torch.load(root/'best.pt',map_location='cpu',weights_only=True)
        net.load_state_dict(start_state["weights"])
        print("transfer from TTD epoch",start_state["epoch"],flush=True)
        if resume:
            offset=start_state["epoch"]
    data=np.load(root/('sim.npz' if sim else 'data.npz'))
    split=data['split']
    x=torch.from_numpy(data['x']).to("cuda")[:,None]
    y=torch.from_numpy(data['y']).to("cuda")[:,None]
    bits=torch.tensor([1,2],device='cuda')[None,:,None,None].byte()
    flags=(y & bits).amax(dim=(2,3))>0
    tr=torch.from_numpy(np.where(split=='train')[0]).cuda()
    val=torch.from_numpy(np.where(split=='val')[0]).cuda()
    cp,wp=[tr[flags[tr,k]] for k in range(2)]
    batch,epochs,steps=(24,14,27) if sim else (24,36,84)
    if residual:
        epochs,steps=24,100
    epochs-=offset
    if epochs<=0:
        return
    opt=torch.optim.AdamW(net.parameters(),lr=.002,weight_decay=.0003,fused=True)
    lr=torch.optim.lr_scheduler.OneCycleLR(opt,.001 if sim else (.00045 if resume else .002),epochs*steps,pct_start=.09)
    if residual:
        groups=[[],[]]
        for name,param in net.named_parameters():
            groups[int(name.startswith(("dec.","out.","tag.")))].append(param)
        opt=torch.optim.AdamW([dict(params=g) for g in groups],weight_decay=.001,fused=True)
        lr=torch.optim.lr_scheduler.OneCycleLR(opt,[.00025,.002],epochs*steps,pct_start=.12)
    scaler=torch.amp.GradScaler("cuda")
    weight=torch.tensor([150.,10.] if sim else [14.,5.],device="cuda")[None,:,None,None]
    def sample(pool,n):
        return pool[torch.randint(len(pool),(n,),device='cuda')]
    def get(idx):
        return x[idx].float()/64-2, ((y[idx]&bits)>0).float()
    def uniform(n):
        return torch.rand((n,1,1,1),device='cuda')
    best=-1
    start=time.time()
    for epoch in range(-1 if resume else 0,epochs):
        net.train()
        for step in range(steps if epoch>=0 else 0):
            idx=torch.cat([sample(tr,16),sample(cp,4),sample(wp,4)]) if residual else torch.cat([sample(tr,12),sample(cp,6),sample(wp,6)])
            a,b=get(idx)
            if torch.rand(()).item()<.5:
                a,b=a.flip(3),b.flip(3)
            if torch.rand(()).item()<.5:
                a,b=a.flip(2),b.flip(2)
            if not sim and torch.rand(()).item()<.5:
                a,b=a.transpose(2,3),b.transpose(2,3)
            if sim:
                a=(a*(.94+.12*uniform(batch))+(uniform(batch)-.5)*.08).clamp(-2,2)
            else:
                a=(a*(.72+.56*uniform(batch))+(uniform(batch)-.5)*.65+torch.randn_like(a)*.04*uniform(batch)).clamp(-2,2)
            opt.zero_grad(set_to_none=True)
            with torch.autocast("cuda"):
                logits,t=net(a.contiguous(memory_format=torch.channels_last))
                p=logits.float().sigmoid()
                dice=(2*(p*b).sum((0,2,3))+1)/((p+b).sum((0,2,3))+1)
                loss=F.binary_cross_entropy_with_logits(logits,b,pos_weight=weight)+1-dice.mean()
                loss=loss+.13*F.binary_cross_entropy_with_logits(t,flags[idx].float())
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            lr.step()
        net.eval()
        totals=torch.zeros((3,2),device='cuda')
        with torch.no_grad(),torch.autocast('cuda'):
            for idx in val.split(batch):
                a,b=get(idx)
                m,t=net(a)
                p=(m>0).float()
                totals+=torch.stack([(p*b).sum((0,2,3)),p.sum((0,2,3)),b.sum((0,2,3))])
        score=(2*totals[0]/(totals[1]+totals[2])).cpu().numpy()
        with (root/("residual.log" if residual else "transfer.log" if sim else "epochs.log")).open("a") as f:
            print(offset+epoch+1,round(time.time()-start,1),*score,file=f)
        print(offset+epoch+1,round(time.time()-start,1),*score,flush=True)
        if score.mean()>best:
            best=score.mean()
            target=root/('residual.pt' if residual else 'sim.pt' if sim else 'best.pt')
            torch.save(dict(weights=net.state_dict(),epoch=offset+epoch+1),target.with_suffix(".tmp"))
            target.with_suffix(".tmp").replace(target)


if __name__=="__main__":
    import sys
    train("--sim" in sys.argv,"--resume" in sys.argv,"--residual" in sys.argv)
