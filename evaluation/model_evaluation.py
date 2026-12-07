"""Optional real local-model evaluation. Never installs/downloads a model.
Readiness: python3 -m evaluation.model_evaluation --check
Run: python3 -m evaluation.model_evaluation --model EXISTING_NAME
Raw prompt/response records stay in ignored data/evidence/ by default.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import time
import urllib.request
from zoneinfo import ZoneInfo

from src.analytics import Engine, InputError
from src.query import parse_question
from src.config import load_env, api_config


def readiness():
    try:
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open('http://127.0.0.1:11434/api/tags',timeout=3) as response:
            data=json.loads(response.read(1000000))
        return {'status':'ready' if data.get('models') else 'no_model',
                'models':[{'name':r['name'],'digest':r.get('digest')} for r in data.get('models',[])]}
    except (OSError,ValueError):
        return {'status':'service_unavailable','models':[]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--model')
    parser.add_argument('--api', action='store_true', help='Use Chat Completions configuration from .env')
    parser.add_argument('--suite',type=Path,default=Path('evaluation/cases.json'))
    parser.add_argument('--output',type=Path,default=Path('data/evidence/model-evaluation.json'))
    args=parser.parse_args()
    load_env()
    if args.api:
        try:
            config=api_config()
        except InputError as e:
            parser.error(str(e))
        if not config:
            parser.error('Fill LLM_API_BASE_URL, LLM_API_KEY and LLM_MODEL in .env first.')
        state={'status':'configured_unverified','models':[{'name':config['LLM_MODEL']}]}
    else:
        state=readiness()
    state['checked_at']=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
    if args.check:
        path=Path('evaluation/paper-results/model-readiness.json')
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps(state,ensure_ascii=False));return
    if args.api:
        args.model=config['LLM_MODEL']
    if not args.model or args.model not in [m['name'] for m in state['models']]:
        parser.error('An existing local Ollama model is required; use --check first. No model inference was run.')
    engine=Engine();context=engine.validate({})
    if not args.api:
        for key in ['LLM_API_BASE_URL','LLM_API_KEY','LLM_MODEL']:
            os.environ.pop(key,None)
        os.environ['OLLAMA_MODEL']=args.model
    report={'mode':'real API model' if args.api else 'real local Ollama','model':next(m for m in state['models'] if m['name']==args.model),
            'dataset_sha256':engine.meta['archive_sha256'],'cases':[]}
    for case in json.loads(args.suite.read_text()):
        trace={};start=time.perf_counter();row={'question':case['question']}
        try:
            plan,mode=parse_question(case['question'],context,engine,trace=trace)
            expected=case.get('expected')
            row['plan_correct']=expected is not None and all(plan[k]==v for k,v in expected.items() if v is not None)
            result=engine.analyze(plan)
            row.update(plan=plan,evidence_id=result['evidence_id'],summary=result['summary'])
        except InputError as error:
            row.update(plan_correct=None if case.get('expected_error') else False, error=str(error),
                       boundary_review='manual_review_required' if case.get('expected_error') else 'not_applicable')
        row.update(elapsed_ms=round((time.perf_counter()-start)*1000,2),trace=trace)
        report['cases'].append(row)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(f'Real model run saved to {args.output}; review plans and failure reasons before citing.')


if __name__=='__main__':main()
