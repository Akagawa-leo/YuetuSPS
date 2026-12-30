"""Check registered temporal length against raw frame estimates and editor-only geometry."""
import argparse
import json
from pathlib import Path
from collections import Counter
from compare_length import indexed, errors


def audit(path, baseline, output):
    rows, old = indexed(path), indexed(baseline)
    assert rows.keys() == old.keys()
    assert {d for d, _ in rows} == set(range(16,31))
    assert len(rows) == 90
    for k,r in rows.items():
        assert r['newStatus'] == old[k]['newStatus'] == r['oldStatus']
        for col in ('meshMM','visibleRefMM'):
            assert abs(float(r[col])-float(old[k][col])) < .2, (k,col)
        assert abs(float(r['rawMM'])-float(old[k]['newMM'])) < .2, k
        assert abs(float(r['newMM'])-float(r['oldMM'])) < .2, k
    def metrics(series):
        drops=Counter()
        for a,b in zip(series,series[1:]):
            for col in ('meshMM','visibleRefMM','rawMM','newMM'):
                if float(b[col]) < float(a[col]):
                    drops[col]+=1
        return {k:drops[k] for k in ('meshMM','visibleRefMM','rawMM','newMM')}
    sites={}
    for site in sorted({s for _,s in rows}):
        series=[rows[d,site] for d in range(16,31)]
        assert len({r['archive'] for r in series})==1
        assert series[0]['anchored']=='False'
        sites[site]=metrics(series)
    all_rows=list(rows.values())
    result=dict(observations=len(rows),anchored=sum(r['anchored']=='True' for r in all_rows),
                status=Counter(r['newStatus'] for r in all_rows),
                raw=errors(all_rows,'rawMM'),tracked=errors(all_rows,'newMM'),
                drops_by_site=sites, drops={k:sum(s[k] for s in sites.values()) for k in next(iter(sites.values()))})
    print(result)
    output.write_text(json.dumps(result,indent=2),encoding='utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('path','baseline','output'):
        parser.add_argument(name,type=Path)
    audit(**vars(parser.parse_args()))
