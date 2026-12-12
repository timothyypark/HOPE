"""Summarize matched rows and check disjoint flight parent IDs."""
from pathlib import Path
import numpy as np
import csv,json
from collections import defaultdict
from scipy.stats import binomtest
from fresh import assets,old
parents=np.load(assets/'physical_tuple_bank.npz')['physics_parent_row']
prior=np.concatenate([np.load(old/k/'packets.npz')['rows'] for k in ['train','heldout','train_boundary']])
banned=set(parents[prior])|set(np.load('../data/bank/parent.npy'))
data={}
for prefix in ('','confirm_'):
    z=np.load(prefix+'fresh_inputs.npz')
    assert len(set(z['parent']))==852 and not banned.intersection(z['parent'])
    banned.update(z['parent'])
    assert np.isfinite(z['truth']).all()
    np.testing.assert_array_equal(np.bincount(z['family']),[213]*4)
    for case in ('fresh','four','disturbed'):
        d=np.load(prefix+case+'.npz')
        for k in ('truth','incoming','rows'):
            np.testing.assert_array_equal(z[k],d[k])
for name in ['allsolve','new_scores','confirm_scores']:
    groups=defaultdict(dict)
    for row in csv.DictReader(open(name+'.csv')):
        table=groups[row['mode']]
        key=int(row['row'])
        assert key not in table
        table[key]=row
    ids=sorted(np.load(('confirm_' if name=='confirm_scores' else '')+'fresh_inputs.npz')['rows'])
    data[name]={}
    for mode,group in groups.items():
        assert sorted(group)==ids
        def col(k):return np.array([float(group[i][k]) for i in ids])
        base=groups[mode.split('_')[0]+'_prior']
        delta=col('legal_return')-[float(base[i]['legal_return']) for i in ids]
        gain,loss=int((delta>0).sum()),int((delta<0).sum())
        stats=dict(contacts=int(col('mesh_contact').sum()),legal=int(col('legal_return').sum()),
                   gains_vs_prior=gain,losses_vs_prior=loss,paired_p=binomtest(gain,gain+loss).pvalue if gain+loss else 1.,
                   missing=sum(not r['first_lead_s'] for r in group.values()),saturated=int(col('saturated').sum()),
                   p95={k:float(np.percentile(col(k),95)) for k in ('step','cmd_jerk','jerk')})
        data[name][mode]=stats
        if name=='confirm_scores': print(mode,*list(stats.values())[:4],stats['missing'],stats['saturated'])
    with open(name+'_paired.csv','w') as f:
        w=csv.writer(f)
        w.writerow(['row']+[m+'_'+k for m in groups for k in ('contact','legal')])
        for i in ids:w.writerow([i]+[r[i][k] for r in groups.values() for k in ('mesh_contact','legal_return')])
Path('validated.json').write_text(json.dumps(data,indent=2)+'\n')
