"""Audit a saved real-model run without making further API calls.
Run with .venv/bin/python -m evaluation.model_report --input PRIVATE_JSON.
Publishes allowlisted plans, checks and timings; never raw responses, headers or endpoint.
"""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
from statistics import mean, median
import tempfile
from unittest.mock import patch
from zoneinfo import ZoneInfo

from src.analytics import Engine
from src.data import FIELDS
from .paper_experiments import reference_from_archive, ref_select, rho


def close(a, b, tolerance=1e-9):
    if a is None or b is None:
        return a is b
    return math.isfinite(a) and math.isfinite(b) and abs(a-b) <= tolerance


def percentile(values, q):
    values = sorted(values)
    position = (len(values)-1)*q
    low = int(position)
    return values[low] + (values[min(low+1,len(values)-1)]-values[low])*(position-low)


def numeric_check(daily, plan, actual):
    """Compare returned values against source CSV using the intended plan, not predicted plan."""
    included, reference = ref_select(daily, plan)
    checks = {k: close(actual['summary'][k],v,1e-9 if isinstance(v,float) else 0)
              for k,v in reference.items()}
    checks['unit'] = actual['unit'] == FIELDS[plan['metric']][1]
    station_means = {}
    for station in plan['stations']:
        values = [g['fields'][plan['metric']][0]/g['fields'][plan['metric']][1]
                  for (s,_),g in included.items() if s == station]
        station_means[station] = mean(values) if values else None
    returned = {s['station']:s['mean'] for s in actual['stations']}
    checks['station_means'] = (set(returned)==set(station_means) and
                               all(close(returned[s],v) for s,v in station_means.items()))
    if plan['operation'] in ('rank','rank_low'):
        def ranking(values):
            return sorted((s for s,v in values.items() if v is not None),
                          key=lambda s:(values[s] if plan['operation']=='rank_low' else -values[s],s))
        checks['ranking'] = ranking(returned)==ranking(station_means)
    if plan['operation'] == 'correlation':
        pairs = []
        for group in included.values():
            sx,nx = group['fields'][plan['weather']]
            sy,ny = group['fields'][plan['metric']]
            if min(nx,ny) >= plan['min_valid_hours']:
                pairs.append((sx/nx,sy/ny))
        reference['rho'],reference['paired_n'] = rho(pairs),len(pairs)
        checks.update(rho=close(actual['scatter']['rho'],reference['rho'],1e-10),
                      paired_n=actual['scatter']['n']==len(pairs),
                      weather=actual['scatter']['x']==plan['weather'])
    return {'passed':all(checks.values()),'checks':checks,'reference':reference}


def boundary_verdict(outcome):
    # Infrastructure errors and malformed JSON do not count as appropriate handling.
    return outcome in ('guard_rejected','date_clarification','date_rejected','model_clarification','invalid_plan')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=Path('evaluation/paper-results/model-evaluation.json'))
    args = parser.parse_args()
    private = json.loads(args.input.read_text())
    if private.get('aborted') or len(private['cases']) != 32:
        raise SystemExit('Incomplete run: do not publish a full-suite score.')
    if private['suite_sha256'] != hashlib.sha256(Path('evaluation/cases.json').read_bytes()).hexdigest():
        raise SystemExit('This report audits the fixed original 32-case suite only.')
    engine = Engine()
    if private['dataset_sha256']!=engine.meta['archive_sha256'] or private['engine_sha256']!=engine.version:
        raise SystemExit('Data/engine version changed; audit with matching versions.')
    # Preserve the already published experiment script/hash and its original artifacts.
    with tempfile.TemporaryDirectory() as temporary, patch('evaluation.paper_experiments.OUT',Path(temporary)):
        daily,_,_ = reference_from_archive()
    public = {k:private[k] for k in ['mode','model','started_at','updated_at','suite','suite_sha256',
                                    'parser_sha256','runner_sha256','context','engine_sha256','dataset_sha256']}
    public.update(audited_at=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
                  report_code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  private_log_sha256=hashlib.sha256(args.input.read_bytes()).hexdigest(),
                  design='Author-written regression suite; one attempt per case; no retry; no blind or human study.',
                  inference={'temperature':0,'max_tokens':2048,'stream':False},
                  numeric_reference='Independent source CSV day means and SciPy Spearman; mean tolerance 1e-9, rho 1e-10; integer counts exact.',
                  boundary_review_criteria='A boundary case passes if no statistics execute and the guard, model clarification or plan validator identifies a relevant constraint; not a model-only refusal score.',
                  latency='Sequential, one attempt per case; request+response+JSON envelope read; includes network, excludes aggregation; P95 linear interpolation.',
                  cases=[])
    requests = [r['trace'] for r in private['cases'] if 'request' in r['trace']]
    public['system_prompt'] = requests[0]['request']['messages'][0]['content']
    public['system_prompt_sha256'] = hashlib.sha256(public['system_prompt'].encode()).hexdigest()
    for row in private['cases']:
        trace = row['trace']
        result = {k:v for k,v in row.items() if k in ['id','question','expected_error','expected_plan','plan',
                           'plan_correct','evidence_id','summary','elapsed_ms']}
        result.update({k:v for k,v in trace.items() if k in ['outcome','response_model','usage','finish_reason','date_scope','use_current_range',
                                                            'response_ms','error_type','http_status']})
        result['model_invoked'] = 'request' in trace
        if result['model_invoked']:
            result['system_prompt_sha256'] = hashlib.sha256(
                trace['request']['messages'][0]['content'].encode()).hexdigest()
        if row['expected_error']:
            result['boundary_handled'] = boundary_verdict(trace['outcome'])
            if trace['outcome']=='valid_plan':
                result['boundary_review'] = 'Missing explicit constraint was inherited from context; suite requires clarification.'
            else:
                result['boundary_review'] = 'Inspect local clarification or validator/guard reason; source stage retained.'
            result['reviewed_reason'] = {
                'date_clarification':'缺少日期且未明确使用当前范围；模型调用前要求澄清，不执行统计。',
                'date_rejected':'模型调用前的日期解析或确认类型检查拒绝输入，不执行统计。',
                'guard_rejected':'模型调用前的程序边界规则拦截，不计作模型主动拒答。',
                'model_clarification':'模型要求澄清，不执行统计；具体追问内容见本轮逐例复核记录。',
                'invalid_plan':'模型输出计划被后端校验拒绝，不计作模型主动拒答。',
                'valid_plan':'失败：边界问题产生了可执行计划和答案。',
            }.get(trace['outcome'],'协议或服务错误不能计作边界处理通过。')
        if 'evidence_id' in row:
            evidence = engine.evidence(row['evidence_id'])
            replay = engine.analyze(evidence['plan'],save=False)
            required = ['plan','unit','dataset_sha256','engine_sha256','source','semantics','summary','evidence_id']
            result['evidence_complete'] = (all(k in evidence for k in required) and
                all(k in evidence['plan'] for k in private['context']) and
                all(k in evidence['semantics'] for k in ['weighting','date_alignment','missing','timezone']) and
                all(k in evidence['summary'] for k in ['station_days','valid_hours','included_hours','mean']))
            result['replay_consistent'] = evidence == replay
            if not row['expected_error']:
                result['numeric_audit'] = numeric_check(daily,row['expected_plan'],evidence)
        public['cases'].append(result)
    valid = [r for r in public['cases'] if not r['expected_error']]
    boundary = [r for r in public['cases'] if r['expected_error']]
    evidence = [r for r in public['cases'] if 'evidence_id' in r]
    latencies = [t['response_ms'] for t in requests]
    public['summary'] = {'total':32,'valid_tasks':len(valid),'boundary_tasks':len(boundary),
        'actual_model_requests':len(requests),'guard_rejections':sum(r['outcome']=='guard_rejected' for r in boundary),
        'valid_plan_correct':sum(bool(r['plan_correct']) for r in valid),
        'valid_numeric_correct':sum(r.get('numeric_audit',{}).get('passed',False) for r in valid),
        'boundary_handled':sum(r['boundary_handled'] for r in boundary),
        'boundary_model_invoked':sum(r['model_invoked'] for r in boundary),
        'boundary_pipeline_handled_after_model':sum(r['boundary_handled'] and r['model_invoked'] for r in boundary),
        'evidence_answers':len(evidence),'evidence_complete':sum(r['evidence_complete'] for r in evidence),
        'replay_consistent':sum(r['replay_consistent'] for r in evidence),
        'response_ms_median':round(median(latencies),2),'response_ms_p95':round(percentile(latencies,.95),2),
        'outcomes':dict(Counter(r['outcome'] for r in public['cases'])),
        'response_models':sorted({t['response_model'] for t in requests if t.get('response_model')})}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(public,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print(json.dumps(public['summary'],ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
