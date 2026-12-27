"""ResNet18 encoder and native-scale contrast skip for TTD."""
import hashlib
import torch
from torch import nn
import torch.nn.functional as F


def conv(a,b,k=3,s=1):
    return nn.Conv2d(a,b,k,s,k//2,bias=False)


class Residual(nn.Module):
    def __init__(self,a,b,s):
        super().__init__()
        self.conv1=conv(a,b,3,s)
        self.bn1=nn.BatchNorm2d(b)
        self.conv2=conv(b,b)
        self.bn2=nn.BatchNorm2d(b)
        self.downsample=nn.Sequential(conv(a,b,1,s),nn.BatchNorm2d(b)) if s>1 else nn.Identity()

    def forward(self,x):
        z=F.relu(self.bn1(self.conv1(x)))
        return F.relu(self.bn2(self.conv2(z))+self.downsample(x))


def stage(a,b,s):
    return nn.Sequential(Residual(a,b,s),Residual(b,b,1))


def decode(a,b):
    return nn.Sequential(conv(a,b),nn.BatchNorm2d(b),nn.ReLU(),conv(b,b),nn.BatchNorm2d(b),nn.ReLU())


class ResidualUNet(nn.Module):
    def __init__(self,pretrained=None):
        super().__init__()
        self.conv1=conv(3,64,7,2)
        self.bn1=nn.BatchNorm2d(64)
        self.layer1=stage(64,64,1)
        self.layer2=stage(64,128,2)
        self.layer3=stage(128,256,2)
        self.layer4=stage(256,512,2)
        if pretrained:
            assert hashlib.sha256(pretrained.read_bytes()).hexdigest()=="f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec"
            state=torch.load(pretrained,map_location='cpu',weights_only=True)
            self.load_state_dict({k:v for k,v in state.items() if not k.startswith("fc.")})
        self.dec=nn.ModuleList([decode(768,128),decode(256,64),decode(128,40),decode(104,24),decode(27,16)])
        self.out=nn.Conv2d(16,2,1)
        self.tag=nn.Sequential(nn.AdaptiveAvgPool2d(1),nn.Flatten(),nn.Linear(512,2))

    def forward(self,x):
        local=x-F.avg_pool2d(x,7,1,3,count_include_pad=False)
        mid=x-F.avg_pool2d(x,21,1,10,count_include_pad=False)
        detail=torch.cat([x,local*5,mid*3],1)
        a=F.relu(self.bn1(self.conv1(x.expand(-1,3,-1,-1)+mid*1.5)))
        b=self.layer1(F.max_pool2d(a,3,2,1))
        c=self.layer2(b)
        d=self.layer3(c)
        z=self.layer4(d)
        tags=self.tag(z)
        for m,skip in zip(self.dec,(d,c,b,a,detail)):
            z=m(torch.cat([F.interpolate(z,scale_factor=2,mode="nearest"),skip],1))
        return self.out(z),tags
