"""Reproducible source-CSV reference, sensitivity, cases and backend benchmarks.
Run: .venv/bin/python -m evaluation.paper_experiments
Optional packages are pinned in requirements-analysis.txt; production remains stdlib.
"""
from collections import defaultdict
from datetime import date, timedelta
import argparse
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
import zipfile

import numpy as np
import scipy
from scipy.stats import spearmanr

from src.analytics import Engine
from src.data import ARCHIVE, FIELDS, POLLUTANTS, STATIONS

OUT = Path('evaluation/paper-results')


def write_json(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def write_csv(name, rows):
    if not rows:
        return
    with (OUT / name).open('w', encoding='utf-8-sig', newline='') as target:
        writer = csv.DictWriter(target, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def reference_from_archive():
    """Independent CSV traversal, no product importer or aggregation calls."""
    daily = {}
    months = defaultdict(lambda: [0, 0])
    missing_runs = []
    with zipfile.ZipFile(ARCHIVE) as outer, zipfile.ZipFile(io.BytesIO(outer.read('PRSA2017_Data_20130301-20170228.zip'))) as inner:
        for name in sorted(n for n in inner.namelist() if n.endswith('.csv')):
            runs = {k: {'current': 0, 'longest': 0, 'start': None, 'longest_start': None, 'longest_end': None} for k in POLLUTANTS}
            with inner.open(name) as stream:
                reader = csv.DictReader(io.TextIOWrapper(stream, encoding='utf-8-sig'))
                for row in reader:
                    day = '{:04d}-{:02d}-{:02d}'.format(*(int(row[k]) for k in ['year', 'month', 'day']))
                    stamp = day + 'T{:02d}:00:00'.format(int(row['hour']))
                    station = row['station']
                    key = (station, day)
                    if key not in daily:
                        daily[key] = {'station': station, 'day': day, 'hours': 0,
                                      'fields': {k: [0., 0] for k in FIELDS}}
                    group = daily[key]
                    group['hours'] += 1
                    for field in FIELDS:
                        raw = row[field]
                        value = None
                        if raw not in ('NA', ''):
                            try:
                                x = float(raw)
                                if math.isfinite(x) and not (field in POLLUTANTS + ['RAIN', 'WSPM'] and x < 0) and not (field == 'PRES' and x <= 0):
                                    value = x
                            except ValueError:
                                pass
                        if value is not None:
                            group['fields'][field][0] += value
                            group['fields'][field][1] += 1
                        if field in POLLUTANTS:
                            m = months[(station, day[:7], field)]
                            m[0] += 1
                            m[1] += value is None
                            r = runs[field]
                            if value is None:
                                if r['current'] == 0:
                                    r['start'] = stamp
                                r['current'] += 1
                                if r['current'] > r['longest']:
                                    r['longest'], r['longest_start'], r['longest_end'] = r['current'], r['start'], stamp
                            else:
                                r['current'] = 0
            for metric, r in runs.items():
                missing_runs.append({'station': station, 'metric': metric, 'longest_missing_hours': r['longest'],
                                     'start': r['longest_start'], 'end_inclusive': r['longest_end']})
    month_rows = [{'station': s, 'month': m, 'metric': k, 'total': v[0], 'missing_or_invalid': v[1], 'fraction': v[1]/v[0]}
                  for (s, m, k), v in sorted(months.items())]
    write_csv('monthly-missing.csv', month_rows)
    write_csv('longest-missing-runs.csv', missing_runs)
    return daily, month_rows, missing_runs


def ref_select(daily, plan):
    metric = plan['metric']
    selected = {k: v for k, v in daily.items() if k[0] in plan['stations'] and plan['start'] <= k[1] < plan['end_exclusive']}
    good = {k: v for k, v in selected.items() if v['fields'][metric][1] >= plan['min_valid_hours']}
    dates = {d for _, d in good}
    if plan['date_alignment'] == 'intersection':
        dates = {d for d in dates if all((s, d) in good for s in plan['stations'])}
    included = {k: v for k, v in good.items() if k[1] in dates}
    values = [v['fields'][metric][0]/v['fields'][metric][1] for k, v in sorted(included.items())]
    hourly_n = sum(v['fields'][metric][1] for v in selected.values())
    return included, {'mean': sum(values)/len(values) if values else None,
                     'station_days': len(values), 'dates': len(dates),
                     'valid_hours': hourly_n, 'total_hours': sum(v['hours'] for v in selected.values()),
                     'included_hours': sum(v['fields'][metric][1] for v in included.values()),
                     'hourly_weighted_mean': sum(v['fields'][metric][0] for v in selected.values())/hourly_n if hourly_n else None}


def rho(values):
    if len(values) < 3:
        return None
    x, y = zip(*values)
    if len(set(x)) < 2 or len(set(y)) < 2:
        return None
    return float(spearmanr([round(v, 10) for v in x], [round(v, 10) for v in y]).statistic)


def sensitivity(engine, daily):
    rows, checks, baselines = [], [], {}
    for metric in POLLUTANTS:
        for alignment in ['intersection', 'available']:
            for threshold in [16, 18, 20]:
                p = engine.validate({'metric': metric, 'start': '2013-03-01', 'end_exclusive': '2017-03-01',
                                     'date_alignment': alignment, 'min_valid_hours': threshold})
                r = engine.analyze(p, save=False)
                _, reference = ref_select(daily, p)
                differences = {}
                for k, value in reference.items():
                    actual = r['summary'][k]
                    differences[k] = abs(actual-value) if actual is not None and value is not None else (0 if actual == value else None)
                passed = all(v is not None and v <= 1e-9 for v in differences.values())
                ranked = sorted((s for s in r['stations'] if s['mean'] is not None), key=lambda s: (-s['mean'], s['station']))
                rows.append({'metric': metric, 'alignment': alignment, 'threshold': threshold, **r['summary'],
                             'ranking': '|'.join(s['station'] for s in ranked), 'top_station': ranked[0]['station'] if ranked else None})
                checks.append({'metric': metric, 'alignment': alignment, 'threshold': threshold, 'passed': passed,
                               'absolute_differences': differences})
                if threshold == 18:
                    baselines[(metric, alignment)] = r
    for row in rows:
        base = next(r for r in rows if r['metric'] == row['metric'] and r['alignment'] == row['alignment'] and r['threshold'] == 18)
        row['mean_delta_vs_18'] = row['mean'] - base['mean']
        before, after = base['ranking'].split('|'), row['ranking'].split('|')
        row['max_rank_shift_vs_18'] = max(abs(before.index(s)-after.index(s)) for s in before) if before and after else None
    write_csv('sensitivity.csv', rows)
    # Independent Spearman reference uses direct CSV day means + SciPy.
    correlation_checks = []
    for metric in POLLUTANTS:
        r = baselines[(metric, 'intersection')]
        included, _ = ref_select(daily, r['plan'])
        for cell in r['correlation']['cells']:
            a, b = r['correlation']['fields'][cell['x']], r['correlation']['fields'][cell['y']]
            pairs = []
            for group in included.values():
                sa, na = group['fields'][a]
                sb, nb = group['fields'][b]
                if na >= 18 and nb >= 18:
                    pairs.append((sa/na, sb/nb))
            expected = rho(pairs)
            delta = abs(expected-cell['rho']) if expected is not None and cell['rho'] is not None else (0 if expected == cell['rho'] else None)
            correlation_checks.append({'metric': metric, 'a': a, 'b': b, 'n': len(pairs), 'reference_rho': expected,
                                       'product_rho': cell['rho'], 'absolute_difference': delta,
                                       'passed': delta is not None and delta <= 1e-10 and len(pairs) == cell['n']})
    write_json('reference-checks.json', {'aggregation': checks, 'spearman': correlation_checks,
               'tolerance_mean': 1e-9, 'tolerance_rho': 1e-10,
               'note': 'Reference CSV reader, loops and SciPy are independent of product importer/SQL/quantile/rank implementations.'})
    if not all(c['passed'] for c in checks + correlation_checks):
        raise AssertionError('Independent reference check failed; inspect reference-checks.json')
    return rows, baselines


def select_event_windows(trend, days=7):
    """Non-imputed contiguous windows, tie broken by earliest start."""
    candidates = []
    for i in range(len(trend)-days+1):
        part = trend[i:i+days]
        if any(r['value'] is None for r in part):
            continue
        if any(date.fromisoformat(part[j]['date']) != date.fromisoformat(part[0]['date']) + timedelta(days=j) for j in range(days)):
            continue
        candidates.append({'start': part[0]['date'], 'end_exclusive': (date.fromisoformat(part[-1]['date']) + timedelta(days=1)).isoformat(),
                           'mean': sum(r['value'] for r in part)/days})
    if not candidates:
        raise ValueError('No complete event windows')
    high = min(candidates, key=lambda r: (-r['mean'], r['start']))
    controls = [r for r in candidates if r['end_exclusive'] <= high['start'] or r['start'] >= high['end_exclusive']]
    if not controls:
        raise ValueError('No non-overlapping control window')
    low = min(controls, key=lambda r: (r['mean'], r['start']))
    return high, low, candidates


def cases_and_correlations(engine, daily, baseline):
    high, low, candidates = select_event_windows(baseline['trend'])
    write_csv('candidate-windows.csv', candidates)
    write_csv('pm25-daily-overview.csv', baseline['trend'])
    cases = {'selection': 'Across the full dataset, choose the largest complete seven-day mean and smallest non-overlapping complete seven-day mean; ties use earliest date.',
             'eligible_windows': len(candidates), 'cases': []}
    for name, window in [('high', high), ('low', low)]:
        result = engine.analyze(dict(baseline['plan'], start=window['start'], end_exclusive=window['end_exclusive']))
        write_json('case-'+name+'.json', result)
        write_csv('case-'+name+'-daily.csv', result['daily'])
        where, args = engine.where(result['plan'])
        with engine.connect() as con:
            peak = dict(con.execute(f'SELECT station,timestamp,pm25,source_file,source_line FROM readings WHERE {where} AND pm25 IS NOT NULL ORDER BY pm25 DESC,timestamp,station LIMIT 1', args).fetchone())
        cases['cases'].append({'name': name, **window, 'plan': result['plan'], 'summary': result['summary'],
                               'evidence_id': result['evidence_id'], 'hourly_peak': peak,
                               'wind_correlation': result['scatter']['rho'], 'wind_pairs': result['scatter']['n']})
    included, _ = ref_select(daily, baseline['plan'])
    monthly_pairs = defaultdict(list)
    season_pairs = defaultdict(list)
    seasonal_labels = {12:'DJF',1:'DJF',2:'DJF',3:'MAM',4:'MAM',5:'MAM',6:'JJA',7:'JJA',8:'JJA',9:'SON',10:'SON',11:'SON'}
    for group in included.values():
        a, na = group['fields']['PM2.5']; b, nb = group['fields']['WSPM']
        if nb >= 18:
            pair=(a/na,b/nb)
            monthly_pairs[group['day'][:7]].append(pair)
            season_pairs[seasonal_labels[int(group['day'][5:7])]].append(pair)
    all_pairs = [p for month in sorted(monthly_pairs) for p in monthly_pairs[month]]
    association = {'definition': 'PM2.5 and WSPM site-day means; all 12 sites share valid pollutant dates, both variables >=18 hours; descriptive rho, no independent-observation p-values.',
                   'overall': {'rho': rho(all_pairs), 'n': len(all_pairs)},
                   'months': [{'month': m, 'rho': rho(monthly_pairs[m]), 'n': len(monthly_pairs[m])} for m in sorted(monthly_pairs)],
                   'seasons': [{'season': s, 'rho': rho(season_pairs[s]), 'n': len(season_pairs[s])} for s in ['DJF','MAM','JJA','SON']]}
    write_json('cases.json', cases)
    write_json('seasonal-correlation.json', association)
    write_csv('monthly-correlation.csv', association['months'])
    return cases, association


def benchmark(engine, repeats):
    jobs = [('day', '2016-01-01', '2016-01-02'), ('month', '2016-01-01', '2016-02-01'),
            ('year', '2016-01-01', '2017-01-01'), ('four_years', '2013-03-01', '2017-03-01')]
    results=[]
    for name, start, end in jobs:
        p=engine.validate({'start':start,'end_exclusive':end})
        engine.analyze(p,save=False)  # warmup, excluded from samples
        samples=[]
        for _ in range(repeats):
            t=time.perf_counter();r=engine.analyze(p,save=False);mid=time.perf_counter()
            payload=json.dumps(r,ensure_ascii=False,allow_nan=False).encode();stop=time.perf_counter()
            samples.append({'compute_ms':(mid-t)*1000,'serialization_ms':(stop-mid)*1000,'total_ms':(stop-t)*1000})
        total=[s['total_ms'] for s in samples]
        results.append({'scope':name,'plan':p,'repetitions':repeats,'median_ms':float(np.median(total)),
                        'p95_ms':float(np.percentile(total,95,method='linear')),
                        'response_bytes':len(payload),'samples':samples})
    write_json('performance.json',{'measurement':'Single-process direct backend calculation + JSON UTF-8 serialization; one warmup excluded per scope; no browser/network/model time, no snapshot disk writes. OS caches warm, no result memoization.',
                                   'results':results})
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeats',type=int,default=20)
    args=parser.parse_args()
    if args.repeats < 2:parser.error('Use at least 2 repetitions')
    OUT.mkdir(parents=True,exist_ok=True)
    start=time.perf_counter();engine=Engine()
    source_revision=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    manifest={'run_date':'2026-12-07','dataset_sha256':engine.meta['archive_sha256'],'engine_sha256':engine.version,
              'experiment_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'git_revision_before_run':source_revision,'working_tree_dirty':bool(subprocess.check_output(['git','status','--porcelain'],text=True).strip()),
              'python':platform.python_version(),'system':platform.system(),'system_release':platform.release(),
              'numpy':np.__version__,'scipy':scipy.__version__,'backend_benchmark_repeats':args.repeats,
              'inference':'No causal claims, no human participants, no LLM run.'}
    print('Reading source CSV reference...',flush=True)
    daily,missing,runs=reference_from_archive()
    print('Running 36 aggregation and 150 Spearman reference checks...',flush=True)
    rows,baselines=sensitivity(engine,daily)
    print('Building objective cases and seasonal comparisons...',flush=True)
    events,association=cases_and_correlations(engine,daily,baselines[('PM2.5','intersection')])
    print('Benchmarking backend...',flush=True)
    perf=benchmark(engine,args.repeats)
    manifest['elapsed_seconds']=round(time.perf_counter()-start,3)
    manifest['reference_station_days']=len(daily)
    generated = ['monthly-missing.csv', 'longest-missing-runs.csv', 'sensitivity.csv', 'reference-checks.json', 'case-high.json', 'case-low.json', 'case-high-daily.csv', 'case-low-daily.csv', 'cases.json', 'seasonal-correlation.json', 'monthly-correlation.csv', 'performance.json', 'candidate-windows.csv', 'pm25-daily-overview.csv']
    manifest['artifacts']={name:hashlib.sha256((OUT/name).read_bytes()).hexdigest() for name in generated}
    write_json('manifest.json',manifest)
    print(json.dumps({'station_days':len(daily),'high':events['cases'][0]['start'],'low':events['cases'][1]['start'],
                      'overall_wind_rho':association['overall']['rho'],'elapsed_seconds':manifest['elapsed_seconds']},ensure_ascii=False))


if __name__=='__main__':main()
