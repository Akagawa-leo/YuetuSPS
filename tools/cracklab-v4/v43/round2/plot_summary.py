"""Make summary bar chart from real round-2 evaluation JSON reports."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('reports')  # directory containing a0.json, a1.json, a2.json, a3.json
    p.add_argument('output')
    p.add_argument('--title', default='CrackLab V4.3 round 2')
    a = p.parse_args()
    names = ['a0', 'a1', 'a2', 'a3']
    labels = ['A0\nold Conv', 'A1\nstatistical', 'A2\nmorph Conv', 'A3\nCVAE']
    data = [json.loads((Path(a.reports) / (n + '.json')).read_text(encoding='utf-8')) for n in names]
    metrics = [
        ('Offset MAE (px, lower better)', [d['mae_px']['mean'] for d in data]),
        ('Turn W1 vs true (deg, lower better)', [d['turn_deg']['generated_vs_true_wasserstein1_deg'] for d in data]),
        ('Tortuosity mean abs error (lower better)', [d['tortuosity']['mean_abs_error'] for d in data]),
        ('Diversity: pairwise RMS offset (px)', [d['diversity']['mean_pairwise_rms_offset_px'] for d in data]),
        ('Autocorrelation mean abs error (lower better)', [d['offset_autocorrelation']['mean_abs_difference'] for d in data]),
        ('Raw physical violation rate', [d['physics']['raw_violation_path_rate'] for d in data]),
    ]
    fig, axes = plt.subplots(2, 3, figsize=(13, 7))
    colors = ['#607d8b', '#3f51b5', '#ef6c00', '#2e7d32']
    for ax, (title, values) in zip(axes.flat, metrics):
        ax.bar(labels, values, color=colors)
        ax.set_title(title, fontsize=9)
        ax.tick_params(labelsize=8)
        ax.grid(axis='y', alpha=.25)
        for i, v in enumerate(values):
            ax.text(i, v, f'{v:.3f}', ha='center', va='bottom', fontsize=7)
    fig.suptitle(a.title, fontsize=12)
    fig.tight_layout()
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.output, dpi=150)
    plt.close(fig)


if __name__ == '__main__':
    main()
