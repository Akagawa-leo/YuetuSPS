"""Round-2 model A experiments: A1 empirical sampler, A2 morphology conv, A3 CVAE."""
import argparse
import json
import math
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from shape import read_pairs, features
from common import earth_mover_1d, local_canonical, turn_angles, tortuosity

FEATURE_VERSION = 'canonical-normal-offset-v2'


def _seed(value):
    random.seed(value)
    np.random.seed(value)
    import torch
    torch.manual_seed(value)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(value)


def _items(rows):
    items = []
    for row in rows:
        if row.get('closed') or len(row.get('offsets', [])) <= 2:
            continue
        coarse = np.asarray(row['coarse_xy'], dtype=float)
        xy_norm, normals_norm, scale = local_canonical(coarse)
        x = np.asarray(features(coarse), dtype=np.float32)
        target = np.asarray(row['offsets'], dtype=float)
        target_norm = target / scale
        items.append({
            'row': row, 'split': row['split'], 'variant': row.get('variant'),
            'x': x, 'xy': xy_norm.astype(np.float32),
            'normals': normals_norm.astype(np.float32), 'scale': float(scale),
            'target_norm': target_norm.astype(np.float32), 'target_px': target.astype(np.float32),
            'length': len(coarse),
        })
    return items


def _arc_repr(xy_norm, count=10):
    p = np.asarray(xy_norm, dtype=float)
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    arc = np.concatenate(([0.0], np.cumsum(seg)))
    if arc[-1] <= 1e-12:
        return np.repeat(p[:1], count, axis=0).reshape(-1)
    fraction = arc / arc[-1]
    grid = np.linspace(0, 1, count)
    return np.column_stack((np.interp(grid, fraction, p[:, 0]),
                            np.interp(grid, fraction, p[:, 1]))).reshape(-1).astype(np.float32)


class EmpiricalSampler:
    """A1 non-neural conditional template sampler from training skeletons only."""
    def __init__(self):
        self.descriptors = None

    def fit(self, items):
        train = [it for it in items if it['split'] == 'train']
        if not train:
            raise ValueError('no training items')
        desc, lengths, indices, scales, variants, xs, normals, targets, arcs = [], [], [], [], [], [], [], [], []
        variant_code = {'smooth': 0, 'grid': 1}
        cursor = 0
        for it in train:
            rep = _arc_repr(it['xy'])
            desc.append(np.concatenate((rep, [math.log(max(1, it['length'])) * 0.4,
                                              math.log(it['scale']) * 2.0])))
            lengths.append(it['length'])
            indices.append(cursor)
            cursor += it['length']
            scales.append(it['scale'])
            variants.append(variant_code.get(it['variant'], 0))
            xs.append(it['x'])
            normals.append(it['normals'])
            targets.append(it['target_norm'])
            arcs.append(it['x'][:, 3])
        self.descriptors = np.stack(desc).astype(np.float32)
        self.lengths = np.asarray(lengths, dtype=np.int32)
        self.indices = np.asarray(indices, dtype=np.int64)
        self.scales = np.asarray(scales, dtype=np.float32)
        self.variants = np.asarray(variants, dtype=np.int8)
        self.xs = np.concatenate(xs).astype(np.float32)
        self.normals = np.concatenate(normals).astype(np.float32)
        self.targets = np.concatenate(targets).astype(np.float32)
        self.arcs = np.concatenate(arcs).astype(np.float32)
        return self

    def save(self, path):
        np.savez_compressed(path, descriptors=self.descriptors, lengths=self.lengths,
                            indices=self.indices, scales=self.scales, variants=self.variants,
                            xs=self.xs, normals=self.normals, targets=self.targets, arcs=self.arcs)

    @classmethod
    def load(cls, path):
        obj = cls()
        with np.load(path, allow_pickle=False) as data:
            for key in data.files:
                setattr(obj, key, data[key])
        return obj

    def sample(self, it, rng, neighbors=24, temperature=0.12):
        query = np.concatenate((_arc_repr(it['xy']),
                                [math.log(max(1, it['length'])) * 0.4,
                                 math.log(it['scale']) * 2.0])).astype(np.float32)
        same_variant = self.variants == {'smooth': 0, 'grid': 1}.get(it['variant'], 0)
        pool = np.nonzero(same_variant)[0]
        if pool.size == 0:
            pool = np.arange(len(self.lengths))
        dist = np.sum((self.descriptors[pool] - query) ** 2, axis=1)
        k = min(neighbors, len(pool))
        sel = np.argpartition(dist, k - 1)[:k]
        distances = dist[sel]
        weights = np.exp(-(distances - distances.min()) / max(temperature, 1e-6))
        weights = weights / weights.sum()
        chosen = int(rng.choice(sel, p=weights))
        index, length = int(self.indices[chosen]), int(self.lengths[chosen])
        source_arc = self.arcs[index:index + length]
        source_off = self.targets[index:index + length]
        query_arc = it['x'][:, 3]
        predicted_norm = np.interp(query_arc, source_arc, source_off).astype(np.float32)
        predicted_norm[0] = predicted_norm[-1] = 0.0
        return predicted_norm * it['scale']


def _torch():
    import torch
    return torch


def _conv_network():
    import torch.nn as nn
    return nn.Sequential(nn.Conv1d(5, 32, 5, padding=2), nn.ReLU(),
                         nn.Conv1d(32, 32, 5, padding=2), nn.ReLU(),
                         nn.Conv1d(32, 1, 5, padding=2))


def _make_cvae(latent_dim=8):
    import torch
    from torch import nn

    class ConditionalVAE(nn.Module):
        def __init__(self):
            super().__init__()
            self.latent_dim = latent_dim
            self.encoder = nn.Sequential(
                nn.Conv1d(6, 32, 5, padding=2), nn.ReLU(),
                nn.Conv1d(32, 48, 5, stride=2, padding=2), nn.ReLU(),
                nn.Conv1d(48, 48, 5, stride=2, padding=2), nn.ReLU())
            self.mu = nn.Linear(96, latent_dim)
            self.logvar = nn.Linear(96, latent_dim)
            self.decoder = nn.Sequential(
                nn.Conv1d(5 + latent_dim, 32, 5, padding=2), nn.ReLU(),
                nn.Conv1d(32, 32, 5, padding=2), nn.ReLU(),
                nn.Conv1d(32, 32, 5, padding=2), nn.ReLU(),
                nn.Conv1d(32, 1, 5, padding=2))

        def encode(self, x, y):
            z = torch.cat((x, y), dim=1)
            h = self.encoder(z)
            mean = h.sum(dim=2) / h.shape[2]
            pooled = torch.cat((mean, h.max(dim=2).values), dim=1)
            return self.mu(pooled), self.logvar(pooled)

        def decode(self, x, z):
            expanded = z[:, :, None].expand(-1, -1, x.shape[2])
            return self.decoder(torch.cat((x, expanded), dim=1))

        def forward(self, x, y):
            mu, logvar = self.encode(x, y)
            std = torch.exp(0.5 * logvar.clamp(-8, 4))
            z = mu + std * torch.randn_like(std)
            return self.decode(x, z), mu, logvar

        def sample(self, x, noise):
            return self.decode(x, noise)
    return ConditionalVAE()


def collate(items, device):
    torch = _torch()
    b = len(items)
    max_len = max(it['length'] for it in items)
    x = np.zeros((b, 5, max_len), dtype=np.float32)
    normals = np.zeros((b, max_len, 2), dtype=np.float32)
    y = np.zeros((b, 1, max_len), dtype=np.float32)
    mask = np.zeros((b, max_len), dtype=np.float32)
    for i, it in enumerate(items):
        length = it['length']
        x[i, :, :length] = it['x'].T
        normals[i, :length] = it['normals']
        y[i, 0, :length] = it['target_norm']
        mask[i, :length] = 1.0
    # Interior mask excludes both endpoints, padding excluded.
    interior = mask.copy()
    interior[:, 0] = 0
    interior[np.arange(b), np.asarray([it['length'] - 1 for it in items])] = 0
    return (torch.tensor(x, device=device), torch.tensor(normals, device=device),
            torch.tensor(y, device=device), torch.tensor(mask, device=device),
            torch.tensor(interior, device=device))


def _turns_tensor(points):
    torch = _torch()
    v = points[:, 1:] - points[:, :-1]
    unit = v / torch.sqrt((v * v).sum(-1, keepdim=True) + 1e-10)
    a, b = unit[:, :-1], unit[:, 1:]
    cross = a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]
    dot = (a * b).sum(-1)
    # Avoid the undefined atan2(0, 0) derivative on masked padding; for real
    # segments dot is O(1), so 1e-4 changes angles by less than 0.006 degrees.
    return torch.atan2(cross, dot + 1e-4)


def morphology_loss(pred_norm, target_norm, x, normals, interior, mask=None, weights=None):
    torch = _torch()
    F = torch.nn.functional
    weights = weights or {'point': 1.0, 'lag': 0.35, 'turn': 0.8, 'turn_signed': 0.15,
                          'multi_turn': 0.35, 'tortuosity': 0.6}
    pred = pred_norm * interior.unsqueeze(1)
    target = target_norm * interior.unsqueeze(1)
    interior_bool = interior > 0
    point = F.smooth_l1_loss(pred[:, 0, :][interior_bool], target[:, 0, :][interior_bool], beta=0.1)

    lag_loss = pred.new_zeros(())
    for lag in (1, 2, 4):
        if pred.shape[2] > lag:
            pm = ((interior[:, :-lag] * interior[:, lag:]) > 0).unsqueeze(1)
            dp = pred[:, :, lag:] - pred[:, :, :-lag]
            dt = target[:, :, lag:] - target[:, :, :-lag]
            if pm.sum() > 0:
                lag_loss = lag_loss + F.smooth_l1_loss(dp[pm.expand_as(dp)],
                                                        dt[pm.expand_as(dt)], beta=0.1) / 3

    xy = x[:, :2, :].permute(0, 2, 1)
    n = normals
    pp = xy + n * pred.permute(0, 2, 1)
    pt = xy + n * target.permute(0, 2, 1)
    tp, tt = _turns_tensor(pp), _turns_tensor(pt)
    angle_mask = interior[:, 1:-1] > 0
    if angle_mask.sum() > 0:
        turn = F.smooth_l1_loss(tp[angle_mask], tt[angle_mask], beta=0.05)
        turn_signed = F.smooth_l1_loss(torch.abs(tp)[angle_mask], torch.abs(tt)[angle_mask], beta=0.05)
        # Match average bending magnitude as a distribution constraint, not noise.
        mean_pred = torch.abs(tp[angle_mask]).mean()
        mean_true = torch.abs(tt[angle_mask]).mean()
        turn = turn + torch.abs(mean_pred - mean_true) * 0.5
    else:
        turn = turn_signed = pred.new_zeros(())
    multi = pred.new_zeros(())
    for step in (2, 4):
        if tp.shape[1] >= step:
            psub = pp[:, ::step, :]
            tsub = pt[:, ::step, :]
            if psub.shape[1] >= 2:
                am = psub.norm(dim=2)
                # compare normalized segment length vectors / turning at decimated scale
                vp = (psub[:, 1:] - psub[:, :-1])
                vt = (tsub[:, 1:] - tsub[:, :-1])
                lnp = vp.norm(dim=2, keepdim=True).clamp(min=1e-6)
                lnt = vt.norm(dim=2, keepdim=True).clamp(min=1e-6)
                multi = multi + F.smooth_l1_loss(vp / lnp, vt / lnt, beta=0.05) / 2
    def path_tortuosity(p):
        if mask is not None:
            pair_mask = mask[:, 1:] * mask[:, :-1]
            length = ((p[:, 1:] - p[:, :-1]).norm(dim=2) * pair_mask).sum(1)
            last = (mask.sum(1).long() - 1).clamp(min=1)
            end = p[torch.arange(p.shape[0], device=p.device), last]
            chord = (end - p[:, 0]).norm(dim=1).clamp(min=1e-6)
        else:
            length = (p[:, 1:] - p[:, :-1]).norm(dim=2).sum(1)
            chord = (p[:, -1] - p[:, 0]).norm(dim=1).clamp(min=1e-6)
        return length / chord
    tort_loss = torch.abs(path_tortuosity(pp) - path_tortuosity(pt)).mean()
    total = (weights['point'] * point + weights['lag'] * lag_loss +
             weights['turn'] * turn + weights['turn_signed'] * turn_signed +
             weights['multi_turn'] * multi + weights['tortuosity'] * tort_loss)
    return total, {'point': float(point.detach()), 'lag': float(lag_loss.detach()),
                   'turn': float(turn.detach()), 'multi_turn': float(multi.detach()),
                   'tortuosity': float(tort_loss.detach()), 'total': float(total.detach())}


def _collate_metrics(items, outputs_norm, device):
    """Return validation MAE, turn W1, tortuosity error; no test data touched."""
    out = {}
    mae_sum = count = 0.0
    pred_turn, true_turn = [], []
    tort_diff = []
    for it, pred_norm in zip(items, outputs_norm):
        pred_px = np.asarray(pred_norm[:it['length']]) * it['scale']
        target_px = it['target_px']
        mae_sum += float(np.abs(pred_px[1:-1] - target_px[1:-1]).sum())
        count += max(0, it['length'] - 2)
        ppts = np.asarray(it['row']['coarse_xy'], dtype=float)
        from dataset import polyline_vertex_normals
        normals = polyline_vertex_normals(ppts, closed=False)
        pred_pts = ppts + normals * pred_px[:, None]
        true_pts = np.asarray(it['row']['fine_xy'], dtype=float)
        pt = np.degrees(turn_angles(pred_pts))
        tt = np.degrees(turn_angles(true_pts))
        pred_turn.extend(pt.tolist())
        true_turn.extend(tt.tolist())
        tp, tt = tortuosity(pred_pts), tortuosity(true_pts)
        if tp is not None and tt is not None:
            tort_diff.append(abs(tp - tt))
    out['mae_px'] = mae_sum / max(1, count)
    out['turn_w1_deg'] = earth_mover_1d(pred_turn, true_turn)
    out['turn_mean_pred_deg'] = float(np.mean(pred_turn)) if pred_turn else None
    out['turn_mean_true_deg'] = float(np.mean(true_turn)) if true_turn else None
    out['tortuosity_abs_diff'] = float(np.mean(tort_diff)) if tort_diff else 0.0
    out['composite'] = (out['mae_px'] / 0.5 + out['turn_w1_deg'] / 10.0 +
                        out['tortuosity_abs_diff'] / 0.05)
    return out


def _predict_batches(model, items, device, kind='conv', batch_size=64):
    torch = _torch()
    outputs = []
    model.eval()
    with torch.inference_mode():
        for start in range(0, len(items), batch_size):
            batch = items[start:start + batch_size]
            x, normals, y, mask, interior = collate(batch, device)
            if kind == 'conv':
                raw = model(x)
            else:
                raw = model.sample(x, torch.zeros((len(batch), model.latent_dim), device=device))
            raw = raw * interior.unsqueeze(1)
            raw = raw.detach().cpu().numpy()[:, 0, :]
            for i, it in enumerate(batch):
                outputs.append(raw[i, :it['length']].copy())
    return outputs


def train_conv(rows, args, kind='a2'):
    torch = _torch()
    from torch import nn
    from torch.nn import functional as F
    _seed(args.seed)
    all_items = _items(rows)
    train_items = [it for it in all_items if it['split'] == 'train']
    val_items = [it for it in all_items if it['split'] == 'val']
    rng = random.Random(args.seed)
    device = torch.device(args.device)
    model = _conv_network().to(device) if kind == 'a2' else _make_cvae(args.latent_dim).to(device)
    optim = torch.optim.Adam(model.parameters(), lr=args.lr)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    best = math.inf
    epochs = []
    for epoch in range(1, args.epochs + 1):
        rng.shuffle(train_items)
        model.train()
        loss_keys = {}
        for start in range(0, len(train_items), args.batch_size):
            batch = train_items[start:start + args.batch_size]
            x, normals, y, mask, interior = collate(batch, device)
            kl = 0.0
            if kind == 'a3':
                pred, mu, logvar = model(x, y)
                kl = (-0.5 * torch.sum(1 + logvar - mu.pow(2) - logvar.exp(), dim=1)).mean()
            else:
                pred = model(x)
            pred = pred * interior.unsqueeze(1)
            loss, parts = morphology_loss(pred, y, x, normals, interior, mask=mask)
            if kind == 'a3':
                loss = loss + args.beta * kl
                parts['kl'] = float(kl.detach())
            optim.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            optim.step()
            for key, value in parts.items():
                loss_keys[key] = loss_keys.get(key, 0.0) + value
            loss_keys['_batches'] = loss_keys.get('_batches', 0) + 1
        val_out = _predict_batches(model, val_items, device, 'conv' if kind == 'a2' else 'cvae')
        val = _collate_metrics(val_items, val_out, device)
        record = {'epoch': epoch, 'train': {k: v / max(1, loss_keys['_batches'])
                                             for k, v in loss_keys.items() if k != '_batches'},
                  'validation': val}
        epochs.append(record)
        print(json.dumps({'epoch': epoch, 'val': val}), flush=True)
        if val['composite'] < best:
            best = val['composite']
            checkpoint = {'type': 'conv-a2' if kind == 'a2' else 'cvae-a3',
                          'feature_version': FEATURE_VERSION, 'seed': args.seed,
                          'units': 'canonical_scale_normalized_offsets; multiply by local scale for px',
                          'target_preprocess': 'canonical local frame, normal offset / local scale',
                          'epoch': epoch, 'latent_dim': getattr(model, 'latent_dim', None),
                          'weights': {k: v.detach().cpu().tolist() for k, v in model.state_dict().items()}}
            (out / 'model.json').write_text(json.dumps(checkpoint, allow_nan=False), encoding='utf-8')
    report = {'kind': kind, 'seed': args.seed, 'epochs': epochs, 'best_validation_composite': best,
              'selection': 'validation composite = MAE/0.5 + turn_W1/10 + tortuosity_abs_diff/0.05',
              'production_approved': False}
    (out / 'train_report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def load_round2_model(path, device='cpu'):
    torch = _torch()
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data.get('feature_version') != FEATURE_VERSION:
        raise ValueError('incompatible round2 model')
    if data['type'] == 'conv-a2':
        model = _conv_network()
        model.load_state_dict({k: torch.tensor(v) for k, v in data['weights'].items()})
    elif data['type'] == 'cvae-a3':
        model = _make_cvae(int(data['latent_dim']))
        model.load_state_dict({k: torch.tensor(v) for k, v in data['weights'].items()})
    else:
        raise ValueError('unsupported model type')
    model.to(torch.device(device)).eval()
    return model, data


def generate_with_model(model, data, it, *, device='cuda', sample_count=1, seed=43):
    torch = _torch()
    rng = np.random.default_rng(seed)
    x = torch.tensor(it['x'].T[None], dtype=torch.float32, device=device)
    outputs = []
    with torch.inference_mode():
        for _ in range(sample_count):
            if data['type'] == 'conv-a2':
                raw = model(x)
            else:
                z = torch.tensor(rng.standard_normal((1, int(data['latent_dim']))),
                                 dtype=torch.float32, device=device)
                raw = model.sample(x, z)
            raw = raw[0, 0].detach().cpu().numpy()
            raw[0] = raw[-1] = 0.0
            outputs.append(raw * it['scale'])
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    common_args = ['--pairs', '--output', '--seed']
    for name in ('a1', 'a2', 'a3', 'screen'):
        p = sub.add_parser(name)
        p.add_argument('--pairs', required=True)
        p.add_argument('--output', required=True)
        p.add_argument('--seed', type=int, default=43)
        p.add_argument('--epochs', type=int, default=40)
        p.add_argument('--batch-size', type=int, default=32)
        p.add_argument('--lr', type=float, default=1e-3)
        p.add_argument('--device', default='cuda')
        p.add_argument('--latent-dim', type=int, default=8)
        p.add_argument('--beta', type=float, default=0.005)
    args = parser.parse_args()
    Path(args.output).mkdir(parents=True, exist_ok=True)
    rows = read_pairs(args.pairs)
    if args.cmd == 'a1':
        model = EmpiricalSampler().fit(_items(rows))
        model.save(args.output + '/model_a1.npz')
        report = {'kind': 'a1', 'method': 'conditional empirical skeleton template sampling',
                  'neighbors': 24, 'temperature': 0.12, 'training_paths': len(model.lengths),
                  'selection': 'non-neural baseline; no validation fit',
                  'feature_version': FEATURE_VERSION}
        Path(args.output, 'report_a1.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    elif args.cmd == 'a2':
        train_conv(rows, args, 'a2')
    elif args.cmd == 'a3':
        train_conv(rows, args, 'a3')
    elif args.cmd == 'screen':
        # Identical small-budget screen settings for A2/A3; full training is a separate call.
        for kind in ('a2', 'a3'):
            run_args = argparse.Namespace(**vars(args))
            run_args.output = str(Path(args.output) / kind)
            train_conv(rows, run_args, kind)


if __name__ == '__main__':
    main()
