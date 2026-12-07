"""Export standalone paper figures from recorded experiment outputs."""
import csv
import hashlib
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import TwoSlopeNorm

SOURCE=Path('evaluation/paper-results')
OUTPUT=Path('paper/figures')
COLORS=['#1b6592','#de8735','#087d76']


def save(fig,name):
    fig.savefig(OUTPUT/(name+'.png'),dpi=240,bbox_inches='tight',facecolor='white')
    fig.savefig(OUTPUT/(name+'.svg'),bbox_inches='tight',facecolor='white')
    plt.close(fig)


def main():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'axes.spines.top':False,
                         'axes.spines.right':False,'axes.labelcolor':'#24394b', 'text.color':'#24394b',
                         'axes.edgecolor':'#a8b7c1','svg.fonttype':'none'})
    missing=list(csv.DictReader((SOURCE/'monthly-missing.csv').open(encoding='utf-8-sig')))
    stations=sorted({r['station'] for r in missing});months=sorted({r['month'] for r in missing})
    matrix=np.array([[next(float(r['fraction'])*100 for r in missing if r['metric']=='PM2.5' and r['station']==s and r['month']==m) for m in months] for s in stations])
    fig,ax=plt.subplots(figsize=(12,4.5));im=ax.imshow(matrix,aspect='auto',cmap='Blues',vmin=0,vmax=100)
    ax.set_yticks(range(len(stations)),stations);ax.set_xticks(range(0,len(months),4),months[::4],rotation=40,ha='right')
    ax.set_title('PM2.5 missing observations by station and month',loc='left',pad=15)
    fig.colorbar(im,ax=ax,label='Missing hourly observations (%)',pad=.02)
    fig.tight_layout();save(fig,'missingness')
    sensitivity=list(csv.DictReader((SOURCE/'sensitivity.csv').open(encoding='utf-8-sig')))
    fig,axes=plt.subplots(1,2,figsize=(11,4.2))
    for alignment,style in [('intersection','-o'),('available','--s')]:
        rs=[r for r in sensitivity if r['metric']=='PM2.5' and r['alignment']==alignment]
        rs=sorted(rs,key=lambda r:int(r['threshold']))
        label='Common valid dates' if alignment=='intersection' else 'Available dates per station'
        axes[0].plot([int(r['threshold']) for r in rs],[float(r['mean']) for r in rs],style,label=label,color=COLORS[alignment=='available'])
        axes[1].plot([int(r['threshold']) for r in rs],[int(r['station_days']) for r in rs],style,label=label,color=COLORS[alignment=='available'])
    axes[0].set_ylabel('Mean PM2.5 (µg/m³)');axes[1].set_ylabel('Included station-days')
    for ax in axes:
        ax.set_xlabel('Minimum valid hourly observations per day');ax.set_xticks([16,18,20]);ax.grid(axis='y',alpha=.2)
    axes[0].legend(frameon=False,fontsize=9);fig.suptitle('Sensitivity to completeness and date alignment',x=.07,ha='left');fig.tight_layout();save(fig,'sensitivity')
    cases=json.loads((SOURCE/'cases.json').read_text())
    fig,axes=plt.subplots(2,1,figsize=(11,6.5),sharey=True)
    for ax,record in zip(axes,cases['cases']):
        r=json.loads((SOURCE/('case-'+record['name']+'.json')).read_text())
        dates=r['dates']
        for station in r['plan']['stations']:
            values={x['day']:x['value'] for x in r['daily'] if x['station']==station and x['included']}
            ax.plot(dates,[values.get(d,np.nan) for d in dates],color='#6c9db4',alpha=.4,lw=1)
        ax.plot(dates,[d['value'] for d in r['trend']],color=COLORS[0],marker='o',label='Equal-weight station mean',lw=2)
        ax.set_title(('Highest' if record['name']=='high' else 'Lowest non-overlapping')+' complete 7-day window: '+record['start'],loc='left')
        ax.set_ylabel('PM2.5 (µg/m³)');ax.grid(axis='y',alpha=.2);ax.legend(frameon=False)
    axes[-1].set_xlabel('Date (source local clock)');fig.tight_layout();save(fig,'event-windows')
    c=json.loads((SOURCE/'seasonal-correlation.json').read_text());months=c['months']
    fig,ax=plt.subplots(figsize=(12,4))
    ax.bar(range(len(months)),[m['rho'] if m['rho'] is not None else 0 for m in months],color=COLORS[0],width=.75)
    ax.axhline(c['overall']['rho'],color=COLORS[1],ls='--',label=f"Pooled rho = {c['overall']['rho']:.3f}")
    ax.axhline(0,color='#71818f',lw=.7);ax.set_ylim(-1,1);ax.set_xticks(range(0,len(months),4),[m['month'] for m in months][::4],rotation=40,ha='right')
    ax.set_ylabel('Spearman rho');ax.set_title('PM2.5 and wind speed: monthly station-day associations',loc='left',pad=13);ax.legend(frameon=False);fig.tight_layout();save(fig,'monthly-correlation')
    perf=json.loads((SOURCE/'performance.json').read_text())['results']
    fig,ax=plt.subplots(figsize=(8,4));x=np.arange(len(perf))
    ax.bar(x-.18,[r['median_ms'] for r in perf],width=.36,label='Median',color=COLORS[0]);ax.bar(x+.18,[r['p95_ms'] for r in perf],width=.36,label='P95',color=COLORS[1]);ax.set_xticks(x,[r['scope'] for r in perf]);ax.set_ylabel('Calculation + serialization (ms)');ax.set_title('Local backend latency, 20 repeats after warmup',loc='left');ax.legend(frameon=False);ax.grid(axis='y',alpha=.2);fig.tight_layout();save(fig,'backend-latency')
    manifest={'source_manifest_sha256':hashlib.sha256((SOURCE/'manifest.json').read_bytes()).hexdigest(),
              'plot_script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'matplotlib':matplotlib.__version__, 'note':'Static scientific figures generated from experiment outputs, not application screenshots.',
              'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(OUTPUT.iterdir()) if p.suffix in ('.png','.svg')}}
    (OUTPUT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print('Exported 5 PNG/SVG figure pairs to paper/figures/')


if __name__=='__main__':main()
