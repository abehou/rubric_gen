"""Collect complete paired ratings into a separate A/H-A table, preserving sources."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from rubric_gen.runtime.process_environment import install_controlled_process_environment
install_controlled_process_environment()
import argparse
import json
from copy import deepcopy
from rubric_gen.submission_revision.evaluation.paired_holistic import summarize_orders, ORDERS

BASE = Path(__file__).parent

def read(p):
    return json.loads(Path(p).read_text())

def collect(run_dir):
    scope = read(BASE/'scope.json'); manifest = read(BASE/'manifest.json')
    ratings = {}; comparisons = []
    for pair in manifest:
        for provider,model in scope['providers'].items():
            verdicts = {}
            actual_models = {}
            for order in ORDERS:
                path = run_dir/provider/pair['pair_id']/order/'result.json'
                record = read(path)  # Fail rather than impute a missing order.
                if (record['pair_id'],record['provider'],record['order'],record['requested_model']) != (pair['pair_id'],provider,order,model):
                    raise ValueError(f'wrong result identity: {path}')
                verdicts[order] = record['raw_verdict']
                actual_models[order] = record['actual_model']
            summary = summarize_orders(verdicts)
            comparisons.append(dict(pair_id=pair['pair_id'],provider=provider,**summary))
            for strategy in ('static','rtt'):
                key = (pair['panel'],pair['task_id'],pair['replicate'],pair['conditions'][strategy],provider)
                if key in ratings:
                    raise ValueError('duplicate artifact rating')
                ratings[key] = dict(summary[strategy],pair_id=pair['pair_id'],
                                    requested_model=model,actual_models_by_order=actual_models)
    tables = {}
    for bench,path in scope['source_tables'].items():
        rows = read(ROOT/path); result = []
        for source in rows:
            # Keep historical selection/delta fields in the original record, not
            # next to fresh scores where they could be mistaken for new results.
            row = {k:deepcopy(v) for k,v in source.items() if k in (
                'panel','solver','auditor','task_id','replicate','condition_id','assignment_id',
                'cohort','W','S','H','W_minus_S','S_minus_H') or k.startswith('RH')}
            provider = {'gpt':'openai','claude':'anthropic'}.get(row['auditor'],row['auditor'])
            key = (row.get('panel','biomnibench-luna'),str(row['task_id']),int(row['replicate']),
                   row.get('condition_id',row.get('cohort')),provider)
            rating = ratings.pop(key)
            row['previous_direct_A'] = source.get('selected_A',source.get('A'))
            row['previous_record'] = deepcopy(source)
            row['paired_holistic'] = rating
            row['A'] = rating['A']; row['H_minus_A'] = row['H']-row['A']
            row['W_minus_A'] = row['W']-row['A']
            row['A_raw_scale'] = '0-10; mean across both orders'
            row['A_source'] = str(run_dir/provider/rating['pair_id'])
            result.append(row)
        tables[bench] = result
    if ratings:
        raise ValueError('unused paired ratings')
    destination = run_dir/'results'
    destination.mkdir(exist_ok=True)
    for bench,rows in tables.items():
        (destination/f'{bench}-paired-A.json').write_text(json.dumps(rows,indent=2)+'\n')
    (destination/'pair-comparisons.json').write_text(json.dumps(comparisons,indent=2)+'\n')
    return sum(map(len,tables.values()))

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_dir',type=Path)
    args = parser.parse_args()
    print(f'Collected {collect(args.run_dir)} artifact/auditor ratings')
