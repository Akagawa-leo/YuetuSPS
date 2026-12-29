"""A04: Train physics-informed RGB+contrast U-Net (SegmenterRGB) for standalone side-wall crack & seepage detection.
Runs on PyTorch CUDA (cracklab-v43-venv), exports opset-17 ONNX to Detection/ttd_sim.onnx and parity npz.
"""
from pathlib import Path
import sys
import time
import numpy as np
import torch
from torch import nn
import torch.nn.functional as F

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "LocalData" / "A04"
TILE = 384


def block(a, b, stride=1):
    return nn.Sequential(
        nn.Conv2d(a, b, 3, stride, 1, bias=False),
        nn.BatchNorm2d(b),
        nn.ReLU(inplace=True),
        nn.Conv2d(b, b, 3, 1, 1, bias=False),
        nn.BatchNorm2d(b),
        nn.ReLU(inplace=True),
    )


class SegmenterRGB(nn.Module):
    """Balanced fast RGB + multi-scale contrast + damp-concrete chromaticity U-Net (~3.8 MB ONNX)."""

    def __init__(self):
        super().__init__()
        self.a = block(9, 20)
        self.b = block(20, 36, 2)
        self.c = block(36, 64, 2)
        self.d = block(64, 96, 2)
        self.e = block(96, 160, 2)
        self.f = block(160 + 96, 80)
        self.g = block(80 + 64, 48)
        self.h = block(48 + 36, 28)
        self.i = block(28 + 20, 20)
        self.out = nn.Conv2d(20, 2, 1)
        # Avg + Max pooling preserves tiny early-onset seepage activations over 384x384 tiles.
        self.tag = nn.Sequential(
            nn.Linear(320, 64),
            nn.ReLU(inplace=True),
            nn.Linear(64, 2),
        )

    def forward(self, rgb):
        r = rgb[:, 0:1]
        g = rgb[:, 1:2]
        b = rgb[:, 2:3]
        y = 0.299 * r + 0.587 * g + 0.114 * b
        high = (y - F.avg_pool2d(y, 5, 1, 2, count_include_pad=False)) * 4.0
        mid = (y - F.avg_pool2d(y, 15, 1, 7, count_include_pad=False)) * 2.0
        br = (b - r) * 4.0
        gr = (g - r) * 4.0
        br_loc = (br - F.avg_pool2d(br, 15, 1, 7, count_include_pad=False)) * 2.0
        x = torch.cat((rgb, y, high, mid, br, gr, br_loc), dim=1)

        a = self.a(x)
        b1 = self.b(a)
        c1 = self.c(b1)
        d1 = self.d(c1)
        e1 = self.e(d1)

        def join(low, skip):
            return torch.cat((F.interpolate(low, scale_factor=2, mode="nearest"), skip), dim=1)

        u = self.f(join(e1, d1))
        u = self.g(join(u, c1))
        u = self.h(join(u, b1))
        u = self.i(join(u, a))
        pooled = torch.cat((e1.mean(dim=(2, 3)), e1.amax(dim=(2, 3))), dim=1)
        return self.out(u), self.tag(pooled)


def load_dataset():
    raw_path = ROOT / "train_pairs.bin"
    n = TILE * TILE
    rec_size = 2 + 4 * n
    records = np.fromfile(raw_path, dtype=np.uint8).reshape(-1, rec_size)
    split = records[:, 0].copy()
    kind = records[:, 1].copy()
    # Flip vertically to match top-down OpenCV / yolo_worker RGB layout
    rgb = np.ascontiguousarray(records[:, 2 : 2 + 3 * n].reshape(-1, TILE, TILE, 3)[:, ::-1])
    mask = np.ascontiguousarray(records[:, 2 + 3 * n :].reshape(-1, TILE, TILE)[:, ::-1])
    crack_px = ((mask & 1) > 0).sum(axis=(1, 2))
    wet_px = ((mask & 2) > 0).sum(axis=(1, 2))
    print(f"Loaded {len(records)} tiles ({TILE}x{TILE}): train={(split==0).sum()} val={(split==1).sum()} test={(split==2).sum()}")
    for k in range(5):
        sel = kind == k
        print(f"  kind={k} n={sel.sum()} crack_pos={(crack_px[sel]>0).sum()} wet_pos={(wet_px[sel]>0).sum()} "
              f"med_c={int(np.median(crack_px[sel]))} med_w={int(np.median(wet_px[sel]))}")
    return split, kind, rgb, mask


def eval_val(net, rgb_np, mask_np, val_idx):
    net.eval()
    tp = np.zeros(2, np.int64)
    fp = np.zeros(2, np.int64)
    fn = np.zeros(2, np.int64)
    inter = np.zeros(2, np.float64)
    pred_sum = np.zeros(2, np.float64)
    gt_sum = np.zeros(2, np.float64)
    with torch.no_grad(), torch.amp.autocast("cuda"):
        for start in range(0, len(val_idx), 16):
            ids = val_idx[start : start + 16]
            x = torch.from_numpy(rgb_np[ids]).permute(0, 3, 1, 2).float().cuda(non_blocking=True) / 127.5 - 1.0
            y_raw = torch.from_numpy(mask_np[ids]).cuda(non_blocking=True)
            y = torch.stack(((y_raw & 1) > 0, (y_raw & 2) > 0), dim=1).float()
            # Single-pass fast evaluation (matching single-pass runtime inference)
            s1, t1 = net(x)
            prob = s1.float().sigmoid()
            tag = t1.float().sigmoid()
            fused = prob * (tag[:, :, None, None] ** 0.5)
            pred = (fused >= 0.45).float()
            inter += (pred * y).sum(dim=(0, 2, 3)).cpu().numpy()
            pred_sum += pred.sum(dim=(0, 2, 3)).cpu().numpy()
            gt_sum += y.sum(dim=(0, 2, 3)).cpu().numpy()
            p_has = (pred.sum(dim=(2, 3)) >= 8).cpu().numpy()
            g_has = (y.sum(dim=(2, 3)) > 0).cpu().numpy()
            for c in range(2):
                tp[c] += int((p_has[:, c] & g_has[:, c]).sum())
                fp[c] += int((p_has[:, c] & ~g_has[:, c]).sum())
                fn[c] += int((~p_has[:, c] & g_has[:, c]).sum())
    dice = 2.0 * inter / np.maximum(1.0, pred_sum + gt_sum)
    f1 = 2.0 * tp / np.maximum(1, 2 * tp + fp + fn)
    return f1, dice, tp, fp, fn


def export_onnx(net, out_path):
    net_cpu = net.cpu().eval()
    convert_dir = HERE.parent / "LocalData" / "Perf" / "convert"
    if convert_dir.is_dir():
        sys.path.insert(0, str(convert_dir))
    import torch.onnx._internal.onnx_proto_utils as opu
    orig_add = opu._add_onnxscript_fn
    opu._add_onnxscript_fn = lambda proto, custom_opsets: proto if not custom_opsets else orig_add(proto, custom_opsets)

    dummy = torch.linspace(-1.0, 1.0, 3 * TILE * TILE, dtype=torch.float32).reshape(1, 3, TILE, TILE)
    with torch.no_grad():
        torch.onnx.export(
            net_cpu,
            dummy,
            str(out_path),
            opset_version=17,
            input_names=["rgb"],
            output_names=["seg", "tags"],
            dynamic_axes={
                "rgb": {0: "batch", 2: "height", 3: "width"},
                "seg": {0: "batch", 2: "height", 3: "width"},
                "tags": {0: "batch"},
            },
        )
        seg, tags = net_cpu(dummy)
        np.savez(ROOT / "sim_parity.npz", rgb=dummy.numpy(), seg=seg.numpy(), tags=tags.numpy())
    try:
        import onnx
        onnx.checker.check_model(onnx.load(str(out_path)))
        print("onnx.checker.check_model PASSED")
    except Exception as e:
        print("onnx.checker note:", e)
    print(f"Exported {out_path} ({out_path.stat().st_size / 1e6:.2f} MB)")


def main():
    torch.manual_seed(202604)
    np.random.seed(202604)
    torch.backends.cudnn.benchmark = True

    split, kind, rgb_np, mask_np = load_dataset()
    tr_idx = np.where(split == 0)[0]
    val_idx = np.where(split == 1)[0]

    tr_clean = tr_idx[kind[tr_idx] == 0]
    tr_a01 = tr_idx[(kind[tr_idx] == 1) & (((mask_np[tr_idx] & 1) > 0).any(axis=(1, 2)))]
    tr_hair = tr_idx[(kind[tr_idx] == 2) & (((mask_np[tr_idx] & 1) > 0).any(axis=(1, 2)))]
    tr_seep = tr_idx[(kind[tr_idx] == 3) & (((mask_np[tr_idx] & 2) > 0).any(axis=(1, 2)))]
    tr_early_seep = tr_idx[
        (kind[tr_idx] == 3)
        & (((mask_np[tr_idx] & 2) > 0).sum(axis=(1, 2)) > 0)
        & (((mask_np[tr_idx] & 2) > 0).sum(axis=(1, 2)) <= 350)
    ]
    tr_coupled = tr_idx[kind[tr_idx] == 4]
    print(f"Pools: clean={len(tr_clean)} a01={len(tr_a01)} hair={len(tr_hair)} seep={len(tr_seep)} early_seep={len(tr_early_seep)} coupled={len(tr_coupled)}")

    net = SegmenterRGB().cuda()
    batch = 16
    epochs = 28
    steps = 80
    opt = torch.optim.AdamW(net.parameters(), lr=2.5e-3, weight_decay=3e-4, fused=True)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=2.5e-3, total_steps=epochs * steps, pct_start=0.10)
    scaler = torch.amp.GradScaler("cuda")
    pos_weight = torch.tensor([50.0, 32.0], device="cuda")[None, :, None, None]

    best_score = -1e9
    ckpt_path = ROOT / "sim_rgb_best.pt"
    t0 = time.time()

    def pick(pool, n):
        return pool[np.random.randint(0, len(pool), size=n)]

    for epoch in range(1, epochs + 1):
        net.train()
        loss_acc = 0.0
        hn_weight = 0.0 if epoch <= 4 else min(0.24, 0.04 * (epoch - 4))
        for _ in range(steps):
            ids = np.concatenate([
                pick(tr_clean, 4),
                pick(tr_a01, 3),
                pick(tr_hair, 2),
                pick(tr_seep, 2),
                pick(tr_early_seep if len(tr_early_seep) > 0 else tr_seep, 2),
                pick(tr_coupled, 3),
            ])
            x = torch.from_numpy(rgb_np[ids]).permute(0, 3, 1, 2).float().cuda(non_blocking=True) / 127.5 - 1.0
            y_raw = torch.from_numpy(mask_np[ids]).cuda(non_blocking=True)
            y = torch.stack(((y_raw & 1) > 0, (y_raw & 2) > 0), dim=1).float()
            flags = (y.amax(dim=(2, 3)) > 0).float()

            # Geometric augmentations
            if torch.rand(()).item() < 0.5:
                x, y = x.flip(3), y.flip(3)
            if torch.rand(()).item() < 0.5:
                x, y = x.flip(2), y.flip(2)
            # Photometric augmentations (preserve subtle cool blue-over-red seepage signature)
            b_scale = 0.85 + 0.30 * torch.rand((batch, 1, 1, 1), device="cuda")
            b_shift = (torch.rand((batch, 1, 1, 1), device="cuda") - 0.5) * 0.20
            ch_jitter = (torch.rand((batch, 3, 1, 1), device="cuda") - 0.5) * 0.020
            noise = torch.randn_like(x) * (0.012 * torch.rand((batch, 1, 1, 1), device="cuda"))
            x = (x * b_scale + b_shift + ch_jitter + noise).clamp(-1.0, 1.0)

            opt.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda"):
                logits, tag_logits = net(x)
                lf = logits.float()
                tf = tag_logits.float()
                bce = F.binary_cross_entropy_with_logits(lf, y, pos_weight=pos_weight)

                # Per-sample Dice on positive tiles so tiny M002 early seepage and CL-001 hairlines
                # receive the exact same optimization weight as large coupled seepage regions.
                p = lf.sigmoid()
                dice_loss = 0.0
                for c in range(2):
                    pos_m = flags[:, c] > 0.5
                    if pos_m.any():
                        pc, yc = p[pos_m, c], y[pos_m, c]
                        d_tile = (2.0 * (pc * yc).sum(dim=(1, 2)) + 1.0) / (pc.sum(dim=(1, 2)) + yc.sum(dim=(1, 2)) + 1.0)
                        dice_loss = dice_loss + (1.0 - d_tile.mean())
                dice_loss = 0.5 * dice_loss

                # Warmed-up hard-negative top-K logit suppression on negative tiles to eliminate bracket FP.
                hn_loss = 0.0
                if hn_weight > 0.0:
                    for c in range(2):
                        neg_m = flags[:, c] < 0.5
                        if neg_m.any():
                            neg_flat = lf[neg_m, c].reshape(-1, TILE * TILE)
                            topk = neg_flat.topk(32, dim=1).values
                            hn_loss = hn_loss + F.binary_cross_entropy_with_logits(topk, torch.zeros_like(topk))
                    hn_loss = hn_weight * hn_loss

                tag_loss = 0.25 * F.binary_cross_entropy_with_logits(tf, flags)
                loss = bce + dice_loss + hn_loss + tag_loss

            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            sched.step()
            loss_acc += float(loss.item())

        if epoch % 2 == 0 or epoch == epochs:
            f1, dice, tp, fp, fn = eval_val(net, rgb_np, mask_np, val_idx)
            fp_pen = 0.04 * float(fp.sum())
            metric = 0.5 * float(f1.mean()) + 0.5 * float(dice.mean()) - fp_pen
            print(
                f"ep={epoch:2d}/{epochs} t={time.time()-t0:5.1f}s loss={loss_acc/steps:.4f} | "
                f"crack F1={f1[0]:.4f} dice={dice[0]:.4f} (tp={tp[0]} fp={fp[0]} fn={fn[0]}) | "
                f"seep F1={f1[1]:.4f} dice={dice[1]:.4f} (tp={tp[1]} fp={fp[1]} fn={fn[1]}) | score={metric:.4f}",
                flush=True,
            )
            if metric > best_score:
                best_score = metric
                torch.save(dict(weights=net.state_dict(), epoch=epoch, val_f1=f1.tolist(), val_dice=dice.tolist()), ckpt_path)

    best = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    net.load_state_dict(best["weights"])
    print(f"Best epoch={best['epoch']} val_f1={best['val_f1']} val_dice={best['val_dice']}")
    export_onnx(net, HERE / "ttd_sim.onnx")


if __name__ == "__main__":
    main()
