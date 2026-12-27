"""Per-class local pattern renderer training/inference model (lightweight U-Net).

Training pairs come from official images and masks: input is a class-localized
width control/support map; target is the real photograph restricted to the
official class mask. No external base weights are required.
"""
import json
import math
from pathlib import Path

import numpy as np


def _torch():
    import torch
    return torch


def make_model(base=24):
    import torch
    from torch import nn

    class ConvBlock(nn.Module):
        def __init__(self, cin, cout):
            super().__init__()
            self.net = nn.Sequential(
                nn.Conv2d(cin, cout, 3, padding=1), nn.GroupNorm(4, cout), nn.SiLU(),
                nn.Conv2d(cout, cout, 3, padding=1), nn.GroupNorm(4, cout), nn.SiLU())

        def forward(self, x):
            return self.net(x)

    class LocalPatternUNet(nn.Module):
        def __init__(self):
            super().__init__()
            self.e1 = ConvBlock(4, base)
            self.e2 = ConvBlock(base, base * 2)
            self.e3 = ConvBlock(base * 2, base * 4)
            self.pool = nn.MaxPool2d(2)
            self.b = ConvBlock(base * 4, base * 4)
            self.up3 = nn.ConvTranspose2d(base * 4, base * 4, 2, stride=2)
            self.d3 = ConvBlock(base * 8, base * 2)
            self.up2 = nn.ConvTranspose2d(base * 2, base * 2, 2, stride=2)
            self.d2 = ConvBlock(base * 4, base)
            self.up1 = nn.ConvTranspose2d(base, base, 2, stride=2)
            self.d1 = ConvBlock(base * 2, base)
            self.out = nn.Conv2d(base, 4, 1)

        def forward(self, x):
            e1 = self.e1(x)
            e2 = self.e2(self.pool(e1))
            e3 = self.e3(self.pool(e2))
            b = self.b(self.pool(e3))
            d3 = self.up3(b)
            d3 = self.d3(torch.cat((d3, e3), dim=1))
            d2 = self.up2(d3)
            d2 = self.d2(torch.cat((d2, e2), dim=1))
            d1 = self.up1(d2)
            d1 = self.d1(torch.cat((d1, e1), dim=1))
            return self.out(d1)

    return LocalPatternUNet()


def model_input(control_alpha, allowed_mask=None):
    """Build 4-channel control tensor [1,4,H,W] for arbitrary H,W."""
    torch = _torch()
    ctrl = np.asarray(control_alpha, dtype=np.float32)
    h, w = ctrl.shape
    support = (ctrl > 0).astype(np.float32) if allowed_mask is None else np.asarray(allowed_mask, dtype=np.float32)
    yy, xx = np.meshgrid(np.linspace(-1, 1, h, dtype=np.float32),
                         np.linspace(-1, 1, w, dtype=np.float32), indexing='ij')
    arr = np.stack((ctrl, support, xx, yy), axis=0)[None]
    return torch.tensor(arr)


class TrainedPatternRenderer:
    """Adapter for stage2 PatternRendererRegistry; approved only via report."""
    def __init__(self, model, class_key, model_version, approved=False, alpha_threshold=0.5):
        self.model = model
        self.class_key = class_key
        self.model_version = model_version
        self.approved = bool(approved)
        self.alpha_threshold = float(alpha_threshold)

    def render(self, request):
        torch = _torch()
        if request.get('class_key') != self.class_key:
            raise ValueError('renderer class mismatch')
        ctrl = np.asarray(request['control_alpha'], dtype=np.float32)
        h, w = ctrl.shape
        ph = (8 - h % 8) % 8
        pw = (8 - w % 8) % 8
        support = ctrl > 0
        # Allowed editing region is a small dilation of control support.
        from stage2_render import dilate
        allowed = dilate(support, 2)
        x = model_input(ctrl, allowed.astype(np.float32))
        if ph or pw:
            x = torch.nn.functional.pad(x, (0, pw, 0, ph), mode='replicate')
        device = next(self.model.parameters()).device
        with torch.inference_mode():
            output = self.model(x.to(device))[:, :, :h, :w]
            rgb = torch.sigmoid(output[:, :3])
            learned_gate = torch.sigmoid(output[:, 3:4]) * torch.tensor(allowed, dtype=torch.float32, device=device)[None, None]
            rgb_np = rgb[0].permute(1, 2, 0).detach().cpu().numpy()
            gate_np = learned_gate[0, 0].detach().cpu().numpy()
        # Physical opening/coverage alpha is authoritative: appearance generation
        # may not thicken, thin or shift the physical crack away from its width map.
        rgba = np.zeros((h, w, 4), dtype=np.uint8)
        rgba[..., :3] = np.clip(np.round(rgb_np * 255.0), 0, 255).astype(np.uint8)
        rgba[..., 3] = np.clip(np.round(np.clip(ctrl, 0.0, 1.0) * 255.0), 0, 255).astype(np.uint8)
        rgba[..., :3][rgba[..., 3] == 0] = 0
        mask = rgba[..., 3] >= 1
        return {'rgba': rgba, 'mask': mask, 'learned_mask': gate_np >= self.alpha_threshold,
                'modelVersion': self.model_version, 'classKey': self.class_key}


def save_checkpoint(model, path_prefix, *, class_key, model_version, approved=False,
                    base=24, metadata=None):
    torch = _torch()
    prefix = Path(path_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    weights = {k: v.detach().cpu().numpy().astype(np.float32) for k, v in model.state_dict().items()}
    np.savez_compressed(str(prefix) + '.npz', **weights)
    config = {'format': 'v43-local-pattern-unet/1', 'class_key': class_key,
              'model_version': model_version, 'base_channels': base,
              'weights': str(prefix) + '.npz', 'approved': bool(approved),
              'metadata': metadata or {}}
    Path(str(prefix) + '.json').write_text(json.dumps(config, indent=2), encoding='utf-8')
    return config


def load_checkpoint(path_prefix, device='cpu'):
    torch = _torch()
    prefix = Path(path_prefix)
    config = json.loads(Path(str(prefix) + '.json').read_text(encoding='utf-8'))
    if config.get('format') != 'v43-local-pattern-unet/1':
        raise ValueError('unsupported renderer checkpoint format')
    model = make_model(int(config.get('base_channels', 24)))
    weights_path = Path(config['weights'])
    if not weights_path.is_absolute():
        weights_path = prefix.parent / weights_path
    with np.load(weights_path, allow_pickle=False) as data:
        state = {k: torch.tensor(data[k]) for k in data.files}
    model.load_state_dict(state)
    model.to(torch.device(device)).eval()
    return TrainedPatternRenderer(model, config['class_key'], config['model_version'],
                                  approved=config.get('approved', False), alpha_threshold=0.5), config
