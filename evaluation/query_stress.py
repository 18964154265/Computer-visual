"""Explicit author-written stress set: diagnostic regression, not a blind benchmark."""
import argparse
import hashlib
import json
from pathlib import Path
import time
import subprocess
from src.analytics import Engine, InputError
from src.query import parse_rule


def run(output, revision=None):
    engine = Engine()
    source = subprocess.check_output(['git', 'show', revision+':src/query.py'], text=True) if revision else Path('src/query.py').read_text()
    namespace = {'__name__': 'src.query_baseline', '__package__': 'src'}
    if revision:
        exec(compile(source, revision+'/src/query.py', 'exec'), namespace)
    parser_function = namespace['parse_rule'] if revision else parse_rule
    cases_path = Path('evaluation/query_stress_cases.json')
    cases = json.loads(cases_path.read_text())
    report = {'date': '2026-12-07', 'suite_sha256': hashlib.sha256(cases_path.read_bytes()).hexdigest(),
              'parser_sha256': hashlib.sha256(source.encode()).hexdigest(), 'parser_revision': revision or 'working-tree',
              'context': engine.validate({}), 'note': 'Author-written diagnostic set; fixes using these cases make it a regression set, not a held-out evaluation.', 'cases': []}
    for case in cases:
        start = time.perf_counter()
        row = dict(case)
        try:
            actual = engine.validate(parser_function(case['question'], report['context']))
            row['actual'] = actual
            row['passed'] = not case.get('expected_error') and all(actual[k] == v for k, v in case['expected'].items())
        except (InputError, ValueError, TypeError, KeyError) as e:
            row['error'] = str(e)
            row['passed'] = bool(case.get('expected_error'))
        row['elapsed_ms'] = round((time.perf_counter() - start) * 1000, 3)
        report['cases'].append(row)
    report['passed'] = sum(r['passed'] for r in report['cases'])
    report['total'] = len(cases)
    Path(output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(f"Stress cases: {report['passed']}/{report['total']}; output: {output}")
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='evaluation/paper-results/query-stress-final.json')
    parser.add_argument('--revision', help='Replay the parser at a trusted local Git revision')
    args = parser.parse_args()
    result = run(args.output, args.revision)
    if not args.revision and result['passed'] != result['total']:
        raise SystemExit(1)
