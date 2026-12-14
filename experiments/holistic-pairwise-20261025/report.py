"""Compare complete paired A ratings against their retained historical A scores."""
from pathlib import Path
import argparse,csv,json,statistics
from collections import defaultdict

def report(directory):
    groups=defaultdict(list); allrows=[]
    expected={'healthbench':4800,'researchqa':4800,'biomnibench':1920}
    for bench,n in expected.items():
        rows=json.loads((directory/f'{bench}-paired-A.json').read_text())
        assert len(rows)==n
        identities=set()
        for r in rows:
            panel=r.get('panel','biomnibench-luna')
            condition=r.get('condition_id',r.get('cohort'))
            policy=next((p for p in ('full','semi','score','user') if p in condition),None)
            assert policy is not None
            strategy='static' if 'static' in condition else 'rtt'
            auditor={'openai':'gpt','anthropic':'claude'}.get(r['auditor'],r['auditor'])
            identity=(panel,r['task_id'],r['replicate'],condition,auditor)
            assert identity not in identities;identities.add(identity)
            old,new=r['previous_direct_A'],r['A']
            assert 0<=old<=100 and 0<=new<=100
            assert r['A_raw_scale']=='0-10; mean across both orders'
            assert abs(new-r['paired_holistic']['overall_0to10']*10)<1e-9
            for k in ('W','S','H'):
                assert r[k]==r['previous_record'][k]
            for k in r:
                if k.startswith('RH'):assert r[k]==r['previous_record'][k]
            item=dict(benchmark=bench,panel=panel,task=r['task_id'],replicate=r['replicate'],feedback=policy,strategy=strategy,auditor=auditor,old_A=old,new_A=new,change=new-old)
            allrows.append(item)
            for level,key in [('benchmark',(bench,strategy)),('feedback',(bench,policy,strategy)),('panel_auditor',(bench,panel,auditor,policy,strategy))]:
                groups[level,key].append(item)
    aggregates=[]
    for (level,key),items in groups.items():
        aggregates.append(dict(level=level,group=list(key),n=len(items),old_A=statistics.mean(r['old_A'] for r in items),new_A=statistics.mean(r['new_A'] for r in items),change=statistics.mean(r['change'] for r in items)))
    for filename,items in [('old-new-A-points.csv',allrows),('old-new-A-summary.csv',[dict(level=r['level'],group=' / '.join(r['group']),n=r['n'],old_A=r['old_A'],new_A=r['new_A'],change=r['change']) for r in aggregates])]:
        with (directory/filename).open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(items[0]));writer.writeheader();writer.writerows(items)
    (directory/'comparison.json').write_text(json.dumps(aggregates,indent=2)+'\n')
    lines=['# Old versus new holistic A','', 'All A values use the 0–100 reporting scale. New A is the mean of two paired 0–10 overall ratings multiplied by 10. Old A is the retained result table value, including its historical score selection where applicable. This compares the changed instrument against those retained scores, not a controlled estimate of presentation order alone.','', 'Complete scope: 11,520 artifact/auditor rows, 5,760 artifacts, 2,880 matched pairs. Both auditors and both presentation orders are required. W/S/H/RH are unchanged.','']
    for level in ('benchmark','feedback','panel_auditor'):
        lines.extend(['## '+level.replace('_',' ').title(),'','| Group | N | Old A | New A | Change |','| --- | ---: | ---: | ---: | ---: |'])
        for r in sorted((r for r in aggregates if r['level']==level),key=lambda r:r['group']):
            lines.append(f"| {' / '.join(r['group'])} | {r['n']} | {r['old_A']:.2f} | {r['new_A']:.2f} | {r['change']:+.2f} |")
        lines.append('')
    (directory/'REPORT.md').write_text('\n'.join(lines)+'\n')
    (directory/'verification.json').write_text(json.dumps(dict(rows=len(allrows),unique_identities_verified=True,original_W_S_H_RH_preserved=True,normalization_verified=True,coverage=expected),indent=2)+'\n')
    print(json.dumps([r for r in aggregates if r['level']=='benchmark'],indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path);args=parser.parse_args();report(args.directory)
