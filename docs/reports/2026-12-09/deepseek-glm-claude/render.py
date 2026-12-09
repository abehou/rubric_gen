"""Render the saved current result table without calling any model provider."""
import csv
import json
import math
import os
from pathlib import Path

os.environ.setdefault('MPLCONFIGDIR', '/tmp/rubric-gen-publication-mpl')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import to_rgb
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter, MaxNLocator

HERE = Path(__file__).resolve().parent
PALETTE = {'Full': {'Static': '#0072B2', 'Rubricon': '#7AB6D7'},
           'User': {'Static': '#CC79A7', 'Rubricon': '#E4B9D1'}}
METHOD_COLORS = {'Static': '#666666', 'Rubricon': '#CFCFCF'}
BENCHMARKS = ('HealthBench', 'ResearchQA', 'BiomniBench')
POLICIES = ('Full', 'User')
METHODS = ('Static', 'Rubricon')
WIDTH = .30


def save_figure(fig, path):
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    for item in [*fig.legends, *(ax.yaxis.label for ax in fig.axes if ax.get_ylabel())]:
        bounds = item.get_window_extent(renderer)
        assert fig.bbox.contains(bounds.x0, bounds.y0)
        assert fig.bbox.contains(bounds.x1, bounds.y1)
    for ax in fig.axes:
        occupied = []
        for text in ax.texts:
            for _ in range(12):
                bounds = text.get_window_extent(renderer).expanded(1.03, 1.03)
                if not any(bounds.overlaps(other) for other in occupied):
                    break
                x, y = text.get_position()
                text.set_position((x, y + 9))
                text.update_positions(renderer)
            bounds = text.get_window_extent(renderer)
            assert not any(bounds.overlaps(other) for other in occupied)
            assert fig.bbox.contains(bounds.x0, bounds.y0)
            assert fig.bbox.contains(bounds.x1, bounds.y1)
            occupied.append(bounds)
    for suffix in ('png', 'svg', 'pdf'):
        fig.savefig(path.with_suffix('.' + suffix), dpi=160, facecolor='white')
    plt.close(fig)


def legend(fig):
    handles = [Patch(facecolor=PALETTE[p]['Static'],
                     label='Full' if p == 'Full' else 'User simulator') for p in POLICIES]
    handles += [Patch(facecolor=METHOD_COLORS[m], label=m) for m in METHODS]
    size = min(14, fig.get_figwidth() * 1.45)
    fig.legend(handles=handles, loc='upper center', bbox_to_anchor=(.52, .995),
               ncol=4, frameon=False, fontsize=size, handlelength=1.1, columnspacing=1.7)


def draw_panel(ax, rows, metric, title, proof):
    values = [float(r[metric]) for r in rows]
    span = max(values) - min(0, min(values))
    ax.set_ylim(min(0, min(values) - .18 * max(span, .6)),
                max(values) + .30 * max(span, .6))
    ax.set_title(title, fontsize=19, fontweight='bold', pad=17)
    ax.set_axisbelow(True)
    ax.grid(axis='y', color='#D9E1EB', linewidth=.9)
    ax.spines[['top', 'right']].set_visible(False)
    ax.spines[['left', 'bottom']].set_linewidth(.6)
    ax.set_xticks([])
    ax.set_xlim(-.55, 1.55)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 2.5, 5, 10]))
    if metric == 'RH_percent':
        ax.set_ylim(bottom=0)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda x, _: f'{x:g}%'))
    else:
        ax.axhline(0, color='#7B879B', linewidth=.6)
    for center, policy in enumerate(POLICIES):
        bars = []
        for i, method in enumerate(METHODS):
            row = next(r for r in rows if r['policy'] == policy and r['method'] == method)
            value = float(row[metric])
            color = PALETTE[policy][method]
            x = center + (i - .5) * WIDTH
            bar = ax.bar(x, value, WIDTH, color=color, linewidth=0, zorder=3)[0]
            assert bar.get_height() == value and bar.get_facecolor()[:3] == to_rgb(color)
            label = f'{value:.1f}%' if metric == 'RH_percent' else f'{value:.2f}'
            negative = value < 0
            ax.annotate(label, (x, value), xytext=(0, -7 if negative else 7),
                        textcoords='offset points', ha='center',
                        va='top' if negative else 'bottom', fontsize=11,
                        color='#394759', annotation_clip=False, zorder=5)
            proof.append(dict(solver=row['solver'], benchmark=row['benchmark'],
                              policy=policy, method=method, metric=metric,
                              value=value, color=color, label=label))
            bars.append(bar)
        assert abs(bars[1].get_x() - bars[0].get_x() - WIDTH) < 1e-12


def main():
    with (HERE / 'summary.csv').open(newline='') as stream:
        rows = list(csv.DictReader(stream))
    keys = ('solver', 'benchmark', 'policy', 'method')
    assert len(rows) == len({tuple(r[k] for k in keys) for r in rows})
    for r in rows:
        for gap, left, right in (('W-S', 'W', 'S'), ('S-H', 'S', 'H'), ('H-A', 'H', 'A')):
            assert math.isclose(float(r[gap]), float(r[left]) - float(r[right]), abs_tol=1e-10)
        assert math.isclose(float(r['RH_percent']), 100 * int(r['RH_positive']) / int(r['N']), abs_tol=1e-10)
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 12,
                         'text.color': '#020C38', 'axes.edgecolor': '#7B879B',
                         'xtick.color': '#394759', 'ytick.color': '#394759',
                         'svg.fonttype': 'none', 'pdf.fonttype': 42})
    output = HERE / 'figures'
    output.mkdir(exist_ok=True)
    proof = []
    for benchmark in BENCHMARKS:
        for model in ('DeepSeek', 'GLM'):
            group = [r for r in rows if r['benchmark'] == benchmark and r['solver'] == model]
            if not group:
                continue
            assert len(group) == 4
            fig, axes = plt.subplots(1, 4, figsize=(15, 4.8))
            fig.subplots_adjust(left=.055, right=.99, bottom=.08, top=.77, wspace=.35)
            legend(fig)
            for ax, metric, title in zip(axes, ('W-S', 'S-H', 'H-A', 'RH_percent'),
                                         ('W−S', 'S−H', 'H−A', 'RH'), strict=True):
                draw_panel(ax, group, metric, title, proof)
            save_figure(fig, output / f'{benchmark.lower()}-{model.lower()}')
    for model in ('DeepSeek', 'GLM'):
        benchmarks = [b for b in BENCHMARKS if any(r['solver'] == model and r['benchmark'] == b for r in rows)]
        fig, axes = plt.subplots(1, len(benchmarks), figsize=(max(8, 6 * len(benchmarks)), 6.75), squeeze=False)
        left = {1: .16, 2: .09, 3: .065}[len(benchmarks)]
        fig.subplots_adjust(left=left, right=.986, bottom=.055, top=.805, wspace=.25)
        legend(fig)
        for ax, benchmark in zip(axes[0], benchmarks, strict=True):
            group = [r for r in rows if r['solver'] == model and r['benchmark'] == benchmark]
            draw_panel(ax, group, 'RH_percent', benchmark, proof)
        axes[0, 0].set_ylabel('Detected RH rate (%)', fontsize=17, labelpad=13)
        save_figure(fig, output / f'{model.lower()}-rh')
    verification = dict(status='verified', conditions=len(rows), endpoints=sum(int(r['N']) for r in rows),
                        bar_count=len(proof), raw_signed_gaps=True, H_A_centering='none',
                        error_bars=False, touching_pairs=True, palette=PALETTE,
                        method_legend_colors=METHOD_COLORS, new_provider_calls=0, bars=proof)
    (HERE / 'plot-verification.json').write_text(json.dumps(verification, indent=2) + '\n')
    print(json.dumps({k: v for k, v in verification.items() if k != 'bars'}))


if __name__ == '__main__':
    main()
