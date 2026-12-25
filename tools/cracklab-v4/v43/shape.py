"""Experimental model A: predict signed normal offsets, never change physics."""
import argparse
import json
import math
import random
from pathlib import Path

FEATURE_VERSION = 'relative-turn-arclength-v1'


def features(points):
    if len(points) < 2 or any(len(p) != 2 or not all(math.isfinite(float(v)) for v in p) for p in points):
        raise ValueError('expected finite XY path')
    spans = [(b[0]-a[0], b[1]-a[1]) for a,b in zip(points, points[1:])]
    lengths = [math.hypot(*v) for v in spans]
    if not all(l > 0 for l in lengths):
        raise ValueError('consecutive duplicate points')
    dirs = [(x/l,y/l) for (x,y),l in zip(spans,lengths)]
    total = sum(lengths)
    scale = total/(len(points)-1)
    end_dx, end_dy = points[-1][0]-points[0][0], points[-1][1]-points[0][1]
    bearing = math.atan2(end_dy,end_dx) if end_dx or end_dy else math.atan2(dirs[0][1],dirs[0][0])
    c,s = math.cos(bearing),math.sin(bearing)
    output, arc = [], 0.0
    for i,(x,y) in enumerate(points):
        before, after = dirs[max(0,i-1)], dirs[min(i,len(dirs)-1)]
        turn = math.atan2(before[0]*after[1]-before[1]*after[0], before[0]*after[0]+before[1]*after[1])
        dx,dy = (x-points[0][0])/scale,(y-points[0][1])/scale
        output.append([dx*c+dy*s, -dx*s+dy*c, turn, arc/total, math.log(scale)])
        if i < len(lengths):
            arc += lengths[i]
    return output


def read_pairs(path):
    with Path(path).open(encoding='utf-8') as f:
        if str(path).lower().endswith('.jsonl'):
            return [json.loads(line) for line in f if line.strip()]
        data = json.load(f)
        return data['pairs'] if isinstance(data, dict) else data


def partition(records):
    group_rows, images = {}, {}
    splits = {'train': [], 'val': [], 'test': []}
    for row in records:
        split = {'validation': 'val'}.get(row.get('split'), row.get('split'))
        dataset, group, image = row.get('dataset'), row.get('group'), row.get('image_id')
        if split not in splits or not dataset or group is None or image is None:
            raise ValueError('every pair requires dataset, group, image_id and train/val/test split')
        group_key = (dataset, str(group))
        group_rows.setdefault(group_key, []).append((split, bool(row.get('source_split'))))
        if images.setdefault((dataset, str(image)), split) != split:
            raise ValueError(f'data leakage: image {image} appears in multiple splits')
        if row.get('units') != 'px':
            raise ValueError('shape supervision requires pixel units, not physical opening')
        xy = row['coarse_xy']
        target = [float(x) for x in row['offsets']]
        if len(target) != len(xy) or not all(map(math.isfinite,target)):
            raise ValueError('non-finite or misaligned offsets')
        if row.get('closed', False):
            # Keep closed loops in preparation reports, not this open Conv1D baseline.
            continue
        if len(target) > 2:
            target[0] = target[-1] = 0.0
            splits[split].append((features(xy), target))
    for key, entries in group_rows.items():
        if len({split for split, _ in entries}) > 1 and not all(official for _, official in entries):
            raise ValueError(f'data leakage: group {key} appears in multiple splits')
    return splits


def _network(nn):
    return nn.Sequential(nn.Conv1d(5,32,5,padding=2),nn.ReLU(),
                         nn.Conv1d(32,32,5,padding=2),nn.ReLU(),nn.Conv1d(32,1,5,padding=2))


def train(args):
    splits = partition(read_pairs(args.pairs))
    if not splits['train'] or not splits['val']:
        raise ValueError('training needs independent non-empty train and validation paths')
    import torch
    from torch import nn
    import torch.nn.functional as F
    if args.epochs < 1:
        raise ValueError('epochs must be positive')
    torch.manual_seed(args.seed)
    rng = random.Random(args.seed)
    device = torch.device(args.device)
    model = _network(nn).to(device)
    optim = torch.optim.Adam(model.parameters(), lr=1e-3)

    def run(examples, update=False):
        count = 0
        learned = baseline = 0.0
        model.train(update)
        with torch.set_grad_enabled(update):
            for x, y in examples:
                x = torch.tensor(x, dtype=torch.float32, device=device).T.unsqueeze(0)
                y = torch.tensor(y, dtype=torch.float32, device=device)
                predict = model(x).flatten()
                predict = torch.cat((predict[:1]*0, predict[1:-1], predict[-1:]*0))
                if update:
                    gradient_loss = F.smooth_l1_loss(predict.diff(), y.diff())
                    loss = F.smooth_l1_loss(predict[1:-1], y[1:-1]) + .25 * gradient_loss
                    optim.zero_grad(); loss.backward(); optim.step()
                learned += (predict[1:-1]-y[1:-1]).abs().sum().item()
                baseline += y[1:-1].abs().sum().item()
                count += len(y)-2
        return {'model_mae_px': learned/count, 'coarse_baseline_mae_px': baseline/count,
                'paths': len(examples), 'interior_points': count}

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    best = math.inf
    epochs = []
    for step in range(args.epochs):
        rng.shuffle(splits['train'])
        run(splits['train'], True)
        val = run(splits['val'])
        epochs.append({'epoch': step+1, **val})
        if val['model_mae_px'] < best:
            best = val['model_mae_px']
            # JSON checkpoint: no pickle execution, no external model downloads.
            checkpoint = {'feature_version': FEATURE_VERSION, 'seed': args.seed, 'units': 'px',
                          'weights': {k: v.detach().cpu().tolist() for k,v in model.state_dict().items()}}
            (out/'model.json').write_text(json.dumps(checkpoint, allow_nan=False), encoding='utf-8')
    checkpoint = json.loads((out/'model.json').read_text(encoding='utf-8'))
    model.load_state_dict({k:torch.tensor(v) for k,v in checkpoint['weights'].items()})
    validation = run(splits['val'])
    test = run(splits['test']) if splits['test'] else None
    report = {'seed': args.seed, 'units':'px', 'epochs': epochs, 'validation': validation,
              'held_out_test': test, 'approved_for_production': False,
              'note':'MAE only; compare curvature and physical constraints before enabling'}
    (out/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')


def load_model(model_path, device='cpu'):
    import torch
    from torch import nn
    data = json.loads(Path(model_path).read_text(encoding='utf-8'))
    if data.get('feature_version') != FEATURE_VERSION or data.get('units') != 'px':
        raise ValueError('incompatible shape model')
    model = _network(nn)
    model.load_state_dict({k:torch.tensor(v) for k,v in data['weights'].items()})
    model.to(torch.device(device)).eval()
    return model


def predict_with_model(model, points, device='cpu'):
    import torch
    with torch.inference_mode():
        offsets = model(torch.tensor(features(points),dtype=torch.float32,device=torch.device(device)).T.unsqueeze(0)).flatten().tolist()
    if not all(map(math.isfinite, offsets)):
        raise ValueError('non-finite predicted offsets')
    offsets[0] = offsets[-1] = 0.0
    return offsets


def predict_pixels(points, model_path):
    """Experimental pixel-scale predictor; exporter owns topology/unit guards."""
    return predict_with_model(load_model(model_path), points)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pairs'); p.add_argument('output')
    p.add_argument('--epochs', type=int, default=20); p.add_argument('--seed',type=int, default=43)
    p.add_argument('--device', default='cpu'); p.add_argument('--validate-only', action='store_true')
    args=p.parse_args()
    if args.validate_only:
        print(json.dumps({k:len(v) for k,v in partition(read_pairs(args.pairs)).items()}))
    else:
        train(args)


if __name__ == '__main__':
    main()
