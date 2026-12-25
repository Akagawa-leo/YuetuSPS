"""Read official TTD files read-only; stage the official split and export V4.3 pairs."""
import argparse
import csv
import json
import os
import re
from collections import defaultdict
from pathlib import Path

from dataset import prepare_dataset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--positive-only', action='store_true',
                        help='stage only official positive crack rows (for shape pairs; report as subset)')
    args = parser.parse_args()
    root, out = args.root, args.output
    img, mask = root/'3_img', root/'3_mask'
    if not img.is_dir() or not mask.is_dir():
        parser.error('TTD requires 3_img and 3_mask')
    records = {}
    for path in sorted((root/'2_model_input').glob('T?_*.csv')):
        if path.name.endswith('dataset_labels.csv'):
            continue
        parts = path.stem.rsplit('_', 1)
        if len(parts) != 2 or parts[1] not in ('train','val','test'):
            continue
        tunnel_split = parts[1]
        with path.open(encoding='utf-8-sig', newline='') as f:
            for row in csv.DictReader(f):
                if args.positive_only and int(row['target']) != 1:
                    continue
                name = Path(row['filename']).name
                if not re.fullmatch(r'(T[A-C]_(?:Camera\d+)_\d+_[A-Z](?:_[A-Z])?)\.png', name):
                    raise ValueError('unexpected TTD name ' + name)
                prefix, view = name[:-4].rsplit('_',1)
                mask_name = f'{prefix}_fuse_{view}_1band.png'
                if name in records and records[name]['split'] != tunnel_split:
                    raise ValueError('conflicting source splits for '+name)
                records[name] = {'split':tunnel_split,'label':row['label'],
                                 'target':int(row['target']),'mask':mask_name,
                                 'group':'_'.join(name[:-4].split('_')[:3])}
    stage = out/'staged'
    (stage/'images').mkdir(parents=True, exist_ok=True)
    (stage/'masks').mkdir(parents=True, exist_ok=True)
    splits, groups, targets = {}, {}, {}
    for name, row in sorted(records.items()):
        source_image, source_mask = img/name, mask/row['mask']
        if not source_image.is_file() or not source_mask.is_file():
            raise FileNotFoundError(str(source_image)+' or '+str(source_mask))
        for folder, dest, source in [('images', name, source_image), ('masks', name, source_mask)]:
            link = stage/folder/dest
            if not link.exists(): os.symlink(source.resolve(), link)
        stem = name[:-4]
        splits[stem] = row['split']
        groups[stem] = row['group']
        targets[stem] = {'label':row['label'],'target':row['target'],'tunnel':row['group'][:2]}
    (out/'splits.json').write_text(json.dumps(splits, indent=2), encoding='utf-8')
    (out/'groups.json').write_text(json.dumps(groups, indent=2), encoding='utf-8')
    (out/'labels.json').write_text(json.dumps({
        'dataset':'tack_tunnel_data','version':'official-hf-main',
        'source':'https://huggingface.co/datasets/TACK-project/TACK_Tunnel_Data (CC BY-NC 4.0)',
        'crack_label_ids':[40],'region_label_ids':[],
        'labels':[
            {'id':40,'name':'Crack','kind':'damage'},
            {'id':160,'name':'Water','kind':'damage'},
            {'id':200,'name':'Leaching','kind':'damage'}]}, indent=2), encoding='utf-8')
    (out/'official_targets.json').write_text(json.dumps(targets, indent=2), encoding='utf-8')
    report = prepare_dataset('tack_tunnel_data', stage/'images', output_dir=out/'pairs',
                             fmt='index_mask', images_root=stage/'images', masks_dir=stage/'masks',
                             label_map_path=out/'labels.json', version='official-hf-main',
                             split_map=out/'splits.json', group_map=out/'groups.json',
                             taxonomy_path=out/'labels.json', crack_label_ids=[40],
                             config={'overlay_limit':12,
                                     'allow_official_group_overlap': True})
    q=report['quality_report']['counts']
    print(json.dumps({'staged_images':len(records),'positive_only':args.positive_only,
                      'pairs':q.get('pairs',0),'counts':q}, indent=2))


if __name__ == '__main__':
    main()
