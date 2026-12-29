"""Independently compare UI07 CSV exports against the read-only stop and task evidence."""
import csv
import json
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

EPOCH = date(2026, 1, 1)
LOCAL = Path(__file__).resolve().parents[1] / 'LocalData'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def table(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def when(n):
    return EPOCH + timedelta(days=n - 1)


def full(item):
    m = item.get('length')
    return m and m['status'] == 'estimated' and not m['clipped'] and m['millimetres'] > 0


def audit(folder, label):
    totals = table(folder / '趋势汇总.csv')
    raw = table(folder / '观测明细.csv')
    meta = totals[0]
    root = (LOCAL / meta['来源']).resolve()
    assert LOCAL.resolve() in root.parents
    key, target = meta['实验编号'], meta['档案编号']
    tasks = [read(f) for f in sorted((root / 'tasks').glob('T*.json'))]
    tasks = [t for t in tasks if t['experiment'] == key]
    n = 2 if label == 'live' else 29
    assert sorted(t['day'] for t in tasks) == list(range(2, n + 2))
    by_date, events, first, ids = defaultdict(list), defaultdict(set), {}, {}
    for t in sorted(tasks, key=lambda t: t['day']):
        day = when(t['day'])
        for sid in t['stops']:
            assert sid not in events[day]
            events[day].add(sid)
            stop = root / sid
            assert read(stop / 'resume.json')['resumedAt'] > 0
            for r in read(stop / 'archive.json')['rows']:
                assert r['experiment'] == key and r['day'] == t['day']
                known = r['decision'] != 'review' and r['archive']
                if known:
                    first.setdefault(r['archive'], day)
                if target and (not known or target != r['archive']):
                    continue
                ids[r['observation']] = t['taskId'], r
                by_date[day].append(r)
    assert len(raw) == len(ids) and {r['观测编号'] for r in raw} == set(ids)
    for x in raw:
        task, r = ids[x['观测编号']]
        assert task == x['任务号'] and x['停车事件'] == r['stop']
        assert x['日期'] == str(when(r['day'])) and x['档案编号'] == r['archive']
        assert x['照片状态'] == '有照片' and (root / x['照片相对路径']).is_file()
        assert x['归档决定'] == r['decision']
    end = date.fromisoformat(meta['查询止日'])
    assert end == when(30)
    buckets = defaultdict(list)
    for i in range(1, 31):
        day = when(i)
        period = {'日': day, '周': day - timedelta(days=day.weekday()), '月': day.replace(day=1)}[meta['粒度']]
        buckets[period].append(day)
    assert len(buckets) == len(totals)
    for dates, p in zip(buckets.values(), totals):
        assert (str(dates[0]), str(dates[-1])) == (p['周期起日'], p['周期止日'])
        actual = [x for x in dates if 2 <= (x - EPOCH).days + 1 <= n + 1]
        assert len(actual) == int(p['完成天数']) == int(p['有记录天数'])
        rows = [r for d in dates for r in by_date[d]]
        if not target:
            arcs = {r['archive']: r['group'] for r in rows if r['decision'] != 'review' and r['archive']}
            stats = {
                '确认裂缝(处)': list(arcs.values()).count('crack'),
                '确认渗水(处)': list(arcs.values()).count('water'),
                '首次发现(处)': sum(first[k] in dates for k in arcs),
                '全部自动停车(次)': sum(len(events[d]) for d in dates),
                '待复核(条)': sum(r['decision'] == 'review' for r in rows),
                '主值': len(arcs)
            }
            for field, value in stats.items():
                assert p[field] == (str(value) if actual else ''), (label, dates[0], field, p[field], value)
        else:
            valid = [r for r in rows if full(r)]
            chosen = valid[-1] if valid else None
            if meta['粒度'] == '日' and not chosen:
                partial = [r for r in rows if r['length']['millimetres'] > 0]
                chosen = partial[-1] if partial else None
            if not chosen:
                assert not p['主值'] and not p['取值日']
                continue
            assert p['取值日'] == str(when(chosen['day']))
            assert abs(float(p['主值']) - chosen['length']['millimetres']) <= .0501
            if valid:
                values = [r['length']['millimetres'] for r in valid if
                          (r['wall'], r['channel'], r['length']['version']) ==
                          (chosen['wall'], chosen['channel'], chosen['length']['version'])]
                assert abs(float(p['最小值(mm)']) - min(values)) <= .0501
                assert abs(float(p['最大值(mm)']) - max(values)) <= .0501
            else:
                assert not p['最小值(mm)'] and not p['最大值(mm)']
    print(label, 'periods:', len(totals), 'observations:', len(raw), 'OK')


if __name__ == '__main__':
    log = Path(sys.argv[1]).read_text(encoding='utf-8', errors='replace').splitlines()
    assert 'UI07_COMPLETE' in log
    exports = {s.split(' ', 2)[1]: Path(s.split(' ', 2)[2]) for s in log if s.startswith('UI07_EXPORT ')}
    assert {'daily', 'weekly', 'monthly', 'monthly-crack', 'weekly-crack', 'daily-crack'} <= exports.keys()
    for label, folder in exports.items():
        audit(folder, label)
