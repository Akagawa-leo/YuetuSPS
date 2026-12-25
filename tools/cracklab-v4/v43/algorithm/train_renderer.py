"""Train one local realistic-pattern renderer for one (dataset, raw class) unit."""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from taxonomy import class_key
from renderer_data import TTDPatchDataset, Dacl10kPatchDataset, DatasetNinjaPatchDataset, PackedPatchDataset, count_by_split
from renderer_model import make_model, model_input, _torch, save_checkpoint
from stage2_render import dilate, composite_patch


def _seed(seed):
    import random
    import torch
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _batch_tensors(batch, device):
    torch = _torch()
    images = batch['image'].to(device=device, dtype=torch.float32).permute(0, 3, 1, 2)
    masks = batch['mask'].to(device=device, dtype=torch.float32)
    controls = np.asarray(batch['control']).astype(np.float32)
    allowed = np.stack([dilate(c > 0, 2).astype(np.float32) for c in controls])
    ctrl_t = torch.tensor(controls, dtype=torch.float32, device=device)
    allowed_t = torch.tensor(allowed, dtype=torch.float32, device=device)
    b, h, w = ctrl_t.shape
    yy, xx = torch.meshgrid(torch.linspace(-1, 1, h, device=device),
                            torch.linspace(-1, 1, w, device=device), indexing='ij')
    x = torch.stack((ctrl_t, allowed_t, xx[None].expand(b, h, w), yy[None].expand(b, h, w)), dim=1)
    return x, images, masks[:, None], allowed_t[:, None]


def _loss(output, images, masks, allowed):
    torch = _torch()
    F = torch.nn.functional
    rgb = torch.sigmoid(output[:, :3])
    alpha_logits = output[:, 3:4]
    alpha = torch.sigmoid(alpha_logits) * allowed
    bce = F.binary_cross_entropy_with_logits(alpha_logits, masks)
    inter = (alpha * masks).sum()
    dice = 1.0 - (2.0 * inter + 1.0) / (alpha.sum() + masks.sum() + 1.0)
    weight = masks * allowed
    rgb_l1 = ((rgb - images).abs().mean(dim=1, keepdim=True) * weight).sum() / weight.sum().clamp(min=1.0)
    return bce + 0.5 * dice + 4.0 * rgb_l1, {'bce': float(bce.detach()), 'dice': float(dice.detach()),
                                             'rgb_l1': float(rgb_l1.detach())}


def _run_epoch(model, dataset, args, device, optimizer=None):
    torch = _torch()
    loader = torch.utils.data.DataLoader(dataset, batch_size=args.batch_size,
                                         shuffle=optimizer is not None, num_workers=args.workers,
                                         drop_last=False)
    training = optimizer is not None
    model.train(training)
    totals = {}
    samples = 0
    accepted = 0
    covs, precisions, ious = [], [], []
    start = time.perf_counter()
    for batch in loader:
        x, images, masks, allowed = _batch_tensors(batch, device)
        with torch.set_grad_enabled(training):
            output = model(x)
            loss, parts = _loss(output, images, masks, allowed)
            if training:
                optimizer.zero_grad(); loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
                optimizer.step()
        b = len(batch['mask'])
        samples += b
        for k, v in parts.items():
            totals[k] = totals.get(k, 0.0) + v * b
        if not training:
            pred = torch.sigmoid(output[:, 3:4]) * allowed
            rgb = torch.sigmoid(output[:, :3])
            pc = pred.detach().cpu().numpy()[:, 0]
            mc = (masks[:, 0] * allowed[:, 0]).detach().cpu().numpy()
            ctrl = batch['control'].detach().cpu().numpy() if hasattr(batch['control'], 'detach') else np.asarray(batch['control'])
            rgbs = rgb.detach().cpu().numpy().transpose(0, 2, 3, 1)
            for i in range(b):
                pm = pc[i] >= 0.5
                tm = mc[i] > 0.5
                inter = int((pm & tm).sum())
                union = int((pm | tm).sum())
                ious.append(inter / union if union else 1.0)
                rgba = np.zeros((*pm.shape, 4), dtype=np.uint8)
                rgba[..., :3] = np.clip(np.round(rgbs[i] * 255), 0, 255).astype(np.uint8)
                rgba[..., 3] = np.where(pm, 255, 0).astype(np.uint8)
                _, ok, _, stats = composite_patch(ctrl[i], rgba)
                accepted += int(ok)
                if ok:
                    covs.append(stats['coverage'])
                    precisions.append(stats['precision'])
    result = {'samples': samples, 'seconds': time.perf_counter() - start,
              **{k: v / max(1, samples) for k, v in totals.items()}}
    if not training:
        result.update({'mask_iou_mean': float(np.mean(ious)) if ious else 0.0,
                       'acceptance_rate': accepted / max(1, samples),
                       'coverage_mean': float(np.mean(covs)) if covs else 0.0,
                       'precision_mean': float(np.mean(precisions)) if precisions else 0.0})
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset', default='tack_tunnel_data', choices=['tack_tunnel_data', 'dacl10k'])
    p.add_argument('--class-id', type=int, default=40)
    p.add_argument('--root', help='TTD root containing 2_model_input/3_img/3_mask')
    p.add_argument('--pack', help='compact per-class patch .npz from prepare_ninja_packs.py')
    p.add_argument('--output', required=True)
    p.add_argument('--epochs', type=int, default=20)
    p.add_argument('--patch-size', type=int, default=128)
    p.add_argument('--crops-per-image', type=int, default=4)
    p.add_argument('--batch-size', type=int, default=16)
    p.add_argument('--workers', type=int, default=4)
    p.add_argument('--lr', type=float, default=2e-4)
    p.add_argument('--seed', type=int, default=43)
    p.add_argument('--device', default='cuda')
    p.add_argument('--dacl-source', default='labelme', choices=['ninja', 'labelme'])
    p.add_argument('--base-channels', type=int, default=24)
    p.add_argument('--approve-on-pass', action='store_true')
    args = p.parse_args()
    _seed(args.seed)
    torch = _torch()
    if args.pack:
        dataset = PackedPatchDataset(args.pack)
        ck = class_key(dataset.metadata['dataset'], dataset.metadata['class_id'])
        if dataset.metadata.get('class_key') != ck.key:
            raise ValueError('pack class key mismatch')
    else:
        if not args.root:
            raise ValueError('provide --root or --pack')
        ck = class_key(args.dataset, args.class_id)
        if args.dataset == 'tack_tunnel_data':
            dataset = TTDPatchDataset(args.root, class_id=args.class_id, patch_size=args.patch_size,
                                      crops_per_image=args.crops_per_image, seed=args.seed)
        elif args.dacl_source == 'ninja':
            dataset = DatasetNinjaPatchDataset(args.root, class_id=args.class_id, patch_size=args.patch_size,
                                               crops_per_image=args.crops_per_image, seed=args.seed)
        else:
            dataset = Dacl10kPatchDataset(args.root, class_id=args.class_id, patch_size=args.patch_size,
                                          crops_per_image=args.crops_per_image, seed=args.seed)
    provenance = (dataset.metadata if args.pack else {'dataset': ck.dataset})
    train = dataset.subset('train'); val = dataset.subset('val'); test = dataset.subset('test')
    if len(train) == 0 or len(val) == 0:
        raise ValueError('official train and val patches required')
    device = torch.device(args.device)
    model = make_model(args.base_channels).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    out = Path(args.output); out.mkdir(parents=True, exist_ok=True)
    history = []
    best = float('inf')
    start = time.perf_counter()
    for epoch in range(1, args.epochs + 1):
        tr = _run_epoch(model, train, args, device, optimizer)
        va = _run_epoch(model, val, args, device)
        score = float(va['bce'] + 0.5 * va['dice'] + 4.0 * va['rgb_l1'])
        history.append({'epoch': epoch, 'train': tr, 'val': va, 'score': score})
        print(json.dumps({'epoch': epoch, 'val': va, 'score': score}), flush=True)
        if score < best:
            best = score
            save_checkpoint(model, out / 'renderer', class_key=ck.key,
                            model_version=f'local-pattern-unet-{ck.dataset}-{ck.raw_id}-seed{args.seed}',
                            approved=False, base=args.base_channels,
                            metadata={'epoch': epoch, 'dataset': ck.dataset, 'class_id': ck.raw_id,
                                      'class_name': ck.name, 'data_provenance': provenance})
    # load best? save_checkpoint overwrites only when improved; model in memory may be last epoch.
    from renderer_model import load_checkpoint
    renderer, config = load_checkpoint(out / 'renderer', device=args.device)
    model = renderer.model
    test_metrics = _run_epoch(model, test, args, device) if test else None
    val_metrics = _run_epoch(model, val, args, device)
    threshold_ok = (val_metrics['acceptance_rate'] >= 0.95 and test_metrics is not None and
                    test_metrics['acceptance_rate'] >= 0.90 and val_metrics['mask_iou_mean'] >= 0.5 and
                    val_metrics['rgb_l1'] <= 0.12 and test_metrics['rgb_l1'] <= 0.12)
    approved = bool(args.approve_on_pass and threshold_ok)
    if approved:
        config['approved'] = True
        config['metadata']['validation'] = val_metrics
        config['metadata']['test'] = test_metrics
        Path(out / 'renderer.json').write_text(json.dumps(config, indent=2), encoding='utf-8')
    report = {
        'class_key': ck.key, 'dataset_name': ck.dataset, 'class_id': ck.raw_id, 'class_name': ck.name,
        'data_counts': count_by_split(dataset), 'data_provenance': provenance, 'seed': args.seed,
        'device': args.device, 'gpu': torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        'seconds_total': time.perf_counter() - start, 'epochs': history,
        'validation': val_metrics, 'test': test_metrics, 'best_score': best,
        'approved_for_display': approved, 'threshold_ok': threshold_ok,
        'approval_rule': 'val/test composite_patch acceptance >=0.95/0.90, val mask IoU >=0.5, val/test RGB L1 <=0.12; mask overlap + colour L1 are only baseline guards, visual realism still needs review',
        'model_version': config['model_version'],
        'unresolved': 'The same class mask is both control and mask target. Validation selects the checkpoint; these metrics do not establish realism or generalization to solver-derived controls.'
    }
    (out / 'train_report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({'done': True, 'validation': val_metrics, 'test': test_metrics,
                      'approved': approved}, indent=2))


if __name__ == '__main__':
    main()
