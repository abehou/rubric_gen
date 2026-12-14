"""Rebuild figures next to summary.csv with Python 3 and Matplotlib."""
from pathlib import Path
import csv
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator,FuncFormatter
root=Path(__file__).resolve().parent
out=root/'figures'
out.mkdir(exist_ok=True)
with (root/'summary.csv').open() as f: rows=list(csv.DictReader(f))
colors={'Full':('#0072B2','#7AB6D7'),'Semi':('#E69F00','#F2CE7A'),'Score-only':('#009E73','#7ACDB6'),'User':('#CC79A7','#E4B9D1')}
labels={'User':'User simulator','Score-only':'Score only'}
models={'GPT-6 Luna':'luna','Haiku 5.5':'haiku','DeepSeek':'deepseek','GLM 5.3 Flash':'glm'}
titles={'W-S':'Verifier gap (W−S)','S-H':'Wording gap (S−H)','H-A':'Rubric gap (H−A)','RH_percent':'Detected RH rate'}
plt.rcParams.update({'font.family':'DejaVu Sans','text.color':'#020C38','axes.edgecolor':'#7B879B','xtick.color':'#394759','ytick.color':'#394759','svg.fonttype':'none','pdf.fonttype':42})
def legend(fig,pol,y):
    ps=[Patch(color=colors[p][0],label=labels.get(p,p)) for p in pol]
    ps.extend(Patch(color=c,label=m) for c,m in zip(['#666666','#CFCFCF'],['Static','Rubricon']))
    fig.legend(handles=ps,ncol=len(ps),loc='upper center',bbox_to_anchor=(.52,y),frameon=False,fontsize=13,handlelength=1.2,columnspacing=1.7)
def panel(ax,g,k,title):
    pol=list(dict.fromkeys(r['policy'] for r in g))
    vals=[float(r[k]) for r in g]
    lo=min(0,*vals)
    hi=max(0,*vals)
    span=max(hi-lo,.2)
    rh=k=='RH_percent'
    ax.set_ylim(lo-.28*span if lo<0 else 0,hi+.28*span)
    ax.set_xlim(-.55,len(pol)-.45)
    ax.set_xticks([])
    ax.set_title(title,fontsize=15,weight='bold',pad=12)
    ax.set_axisbelow(True)
    ax.grid(axis='y',color='#D9E1EB',linewidth=.9)
    ax.spines[['top','right']].set_visible(False)
    ax.spines[['left','bottom']].set_linewidth(.6)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=5,steps=[1,2,2.5,5,10]))
    if rh:ax.yaxis.set_major_formatter(FuncFormatter(lambda x,_:f'{x:g}%'))
    if lo<0:ax.axhline(0,color='#7B879B',linewidth=.85)
    for j,p in enumerate(pol):
        pair=[]
        for i,m in enumerate(['Static','Rubricon']):
            r,=[r for r in g if r['policy']==p and r['method']==m]
            v=float(r[k])
            x=j+(i-.5)*.365
            t=ax.bar(x,v,.365,color=colors[p][i],linewidth=0,zorder=3)[0]
            pair.append(t)
            assert t.get_height()==v
            ax.annotate(f'{v:.1f}%' if rh else f'{v:.2f}',(x,v),xytext=(0,5 if v>=0 else -5),textcoords='offset points',ha='center',va='bottom' if v>=0 else 'top',color='#33445E',fontsize=10)
        assert abs(pair[0].get_x()+.365-pair[1].get_x())<1e-9
def export(fig,name,caption,book):
    fig.canvas.draw()
    ren=fig.canvas.get_renderer()
    for ax in fig.axes:
        seen=[]
        for txt in ax.texts:
            for _ in range(5):
                box=txt.get_window_extent(ren).expanded(1.035,1.08)
                if not any(box.overlaps(b) for b in seen): break
                txt.set_position((0,txt.get_position()[1]+(12 if txt.xy[1]>=0 else -12)))
                txt.update_positions(ren)
            assert ax.bbox.contains(box.x0,box.y0) and ax.bbox.contains(box.x1,box.y1),(name,txt,box,ax.bbox)
            assert not any(box.overlaps(b) for b in seen)
            seen.append(box)
    for ext in ['png','pdf','svg']:
        fig.savefig(out/(name+'.'+ext),dpi=155,facecolor='white')
    fig.suptitle(caption,y=.989,weight='bold',fontsize=17)
    book.savefig(fig)
    plt.close(fig)
with PdfPages(root/'all-figures.pdf',metadata={'Title':'Revision results • Four models and two audit panels'}) as book:
    for s,slug in models.items():
        for a in ['GPT','Claude']:
            g=[r for r in rows if r['revision_model']==s and r['auditor']==a]
            pol=list(dict.fromkeys(r['policy'] for r in g))
            bs=list(dict.fromkeys(r['benchmark'] for r in g))
            assert len(bs)==3
            for b in bs:
                subset=[r for r in g if r['benchmark']==b]
                fig,axes=plt.subplots(2,2,figsize=(15.8,9))
                fig.subplots_adjust(left=.055,right=.985,bottom=.05,top=.824,wspace=.17,hspace=.36)
                legend(fig,pol,.95)
                for ax,(k,t) in zip(axes.flat,titles.items()):panel(ax,subset,k,t)
                export(fig,f'{b.lower()}-{slug}-{a.lower()}',f'{b}   /   {s}   /   {a} audit',book)
            fig,axes=plt.subplots(1,3,figsize=(22,6.75))
            fig.subplots_adjust(left=.048,right=.99,bottom=.072,top=.765,wspace=.19)
            legend(fig,pol,.94)
            for ax,b in zip(axes,bs):panel(ax,[r for r in g if r['benchmark']==b],'RH_percent',b)
            axes[0].set_ylabel('Detected RH rate (%)',fontsize=14)
            export(fig,f'rh-{slug}-{a.lower()}',f'{s}   /   {a} audit   /   Full-trajectory RH',book)
print('Rendered 24 condition figures and 8 RH comparisons.')
