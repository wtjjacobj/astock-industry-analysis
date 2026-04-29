"""
Industry Chart Style Template — Confirmed Version
Source: session 20260422_214655_b5833c.jsonl L107, user confirmed L108.
Usage:
  from chart_style import STYLE, get_font, setup_axes, adaptive_text_color
  fig, ax = plt.subplots(figsize=(16, 12), facecolor=STYLE['bg'])
  ax.set_facecolor(STYLE['panel'])
  setup_axes(ax)
"""

# ---- Color Palette (confirmed L107) ----
STYLE = {
    # Backgrounds
    'bg':           '#2b2b2b',
    'panel':        '#333333',
    # Grid & axes
    'grid':         '#444444',
    'grid_alpha':   0.5,
    'grid_lw':      0.6,
    'spine':        '#666666',
    'spine_lw':     1.8,
    # Text
    'text':         '#e0e0e0',
    'text_dim':     '#888888',
    'tick_size':    14,
    'title_size':   22,
    'label_size':   18,
    'bubble_size':  14,
    # Special
    'divider':      '#aaaaaa',
    'divider_lw':   2.2,
    'divider_alpha': 0.85,
    # Quadrant label colors
    'quad_hot':     '#ef5350',
    'quad_fast':    '#ff9800',
    'quad_cold':    '#90a4ae',
    'quad_deep':    '#42a5f5',
    # Colormap — confirmed: RdYlBu_r, NOT custom gradient!
    'cmap':         'RdYlBu_r',
    # Output
    'dpi':          180,
    'output_dir':   '~/Projects/stock/output/industry/',
    # Font
    'font_path':    '/System/Library/Fonts/STHeiti Medium.ttc',
}

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

_font_path = STYLE['font_path']

def get_font(size=14, bold=True):
    weight = 'bold' if bold else 'normal'
    return FontProperties(fname=_font_path, size=size, weight=weight)

def setup_axes(ax, title=None, xlabel=None, ylabel=None):
    """Apply standard dark theme to axes."""
    ax.grid(True, color=STYLE['grid'], alpha=STYLE['grid_alpha'], linewidth=STYLE['grid_lw'])
    ax.set_axisbelow(True)
    
    # Ticks inward (confirmed)
    ax.tick_params(axis='both', colors=STYLE['text'], labelsize=STYLE['tick_size'],
                   length=6, width=1.5, direction='in')
    
    # Tick label font
    fp = get_font(STYLE['tick_size'], bold=False)
    for label in ax.get_xticklabels():
        label.set_fontproperties(fp)
        label.set_color(STYLE['text'])
    for label in ax.get_yticklabels():
        label.set_fontproperties(fp)
        label.set_color(STYLE['text'])
    
    # Spines
    for spine in ax.spines.values():
        spine.set_color(STYLE['spine'])
        spine.set_linewidth(STYLE['spine_lw'])
    
    if title:
        ax.set_title(title, fontproperties=get_font(STYLE['title_size']), 
                     color=STYLE['text'], pad=20)
    if xlabel:
        ax.set_xlabel(xlabel, fontproperties=get_font(STYLE['label_size']),
                      color=STYLE['text'], labelpad=12)
    if ylabel:
        ax.set_ylabel(ylabel, fontproperties=get_font(STYLE['label_size']),
                      color=STYLE['text'], labelpad=12)

def adaptive_text_color(rgba):
    """Confirmed L65: dark bubbles→light text, light bubbles→dark text."""
    r, g, b = rgba[0], rgba[1], rgba[2]
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return '#1a1a2e' if luminance > 0.55 else '#f0f0f0'

def save_fig(fig, filename):
    import os
    out = os.path.expanduser(STYLE['output_dir'] + filename)
    fig.savefig(out, dpi=STYLE['dpi'], bbox_inches='tight', facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"Saved: {out}")
    return out
