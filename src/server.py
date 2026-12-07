"""Loopback-only application server: python3 -m src.server."""
import argparse
import csv
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .analytics import Engine, InputError
from .data import DB, ROOT, FIELDS, POLLUTANTS, STATIONS, prepare
from .query import DateClarification, explanation, parse_question, parse_rule
from .config import load_env, parser_mode


def handler_for(engine, public=False):
    def analyze(plan):
        if public:
            from .cloud import cloud_result
            return cloud_result(engine, plan)
        return engine.analyze(plan)

    def evidence(key, args):
        if public:
            from .cloud import cloud_result
            if 'plan' not in args:
                raise InputError('线上证据需附带查询计划，请从证据面板下载。')
            return cloud_result(engine,json.loads(args['plan'][0]),key)
        return engine.evidence(key)

    class Handler(BaseHTTPRequestHandler):
        def send(self, status, value, content_type='application/json; charset=utf-8', filename=None):
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            elif isinstance(value, str):
                value = value.encode()
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(value)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            if filename:
                self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(value)

        def allowed(self):
            host = self.headers.get('Host', '')
            if not public and host.split(':')[0] not in ('localhost', '127.0.0.1'):
                self.send(403, {'error': '仅支持本机访问。'})
                return False
            origin = self.headers.get('Origin')
            if origin and origin not in ('http://' + host, 'https://' + host):
                self.send(403, {'error': '不接受跨站请求。'})
                return False
            return True

        def do_GET(self):
            if not self.allowed():
                return
            path = urlparse(self.path).path
            try:
                if path == '/api/meta':
                    self.send(200, dict(engine.meta, fields=FIELDS, pollutants=POLLUTANTS,
                                        station_labels=STATIONS, engine_sha256=engine.version,
                                        parser_mode='规则解析（公开演示）' if public else parser_mode(),
                                        evidence_storage='stateless' if public else 'local'))
                elif path.startswith('/api/evidence/'):
                    self.send(200, evidence(path.rsplit('/', 1)[1],parse_qs(urlparse(self.path).query)))
                elif path == '/api/export':
                    args = parse_qs(urlparse(self.path).query)
                    snapshot = evidence(args.get('id', [''])[0],args)
                    stream = io.StringIO(newline='')
                    writer = csv.writer(stream)
                    writer.writerow(['evidence_id', 'dataset_sha256', 'metric', 'unit', 'station', 'day', 'valid_hours', 'mean', 'included'])
                    for r in snapshot['daily']:
                        writer.writerow([snapshot['evidence_id'], snapshot['dataset_sha256'], snapshot['plan']['metric'], snapshot['unit'], r['station'], r['day'], r['n'], r['value'], r['included']])
                    self.send(200, '\ufeff' + stream.getvalue(), 'text/csv; charset=utf-8', 'air-quality-evidence.csv')
                else:
                    files = {'/': ROOT/'web/index.html', '/app.js': ROOT/'web/app.js', '/style.css': ROOT/'web/style.css',
                             '/assets/echarts.min.js': ROOT/'node_modules/echarts/dist/echarts.min.js'}
                    target = files.get(path)
                    if not target or not target.is_file():
                        self.send(404, {'error': '文件不存在。请先运行 npm ci 安装图表依赖。'})
                    else:
                        mime = mimetypes.guess_type(str(target))[0] or 'application/octet-stream'
                        self.send(200, target.read_bytes(), mime + '; charset=utf-8')
            except (ValueError,TypeError,KeyError) as e:
                self.send(400, {'error': str(e) if isinstance(e,InputError) else '查询参数或 JSON 格式无效。'})

        def do_POST(self):
            if not self.allowed():
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 32768:
                    raise InputError('请求体大小无效。')
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise InputError('请求应为 JSON 对象。')
                path = urlparse(self.path).path
                if path == '/api/analyze':
                    self.send(200, analyze(body))
                elif path == '/api/records':
                    self.send(200, engine.records(body.get('plan', {}), body.get('page', 0), body.get('limit', 100)))
                elif path == '/api/query':
                    context = engine.validate(body.get('context', {}))
                    if public:
                        plan = engine.validate(parse_rule(body.get('question'),context,body.get('use_current_range',False)))
                        mode = '规则解析（公开演示）'
                    else:
                        plan, mode = parse_question(body.get('question'), context, engine,
                                                    use_current_range=body.get('use_current_range', False))
                    result = analyze(plan)
                    self.send(200, {'result': result, 'answer': explanation(result), 'parser_mode': mode})
                elif path == '/api/replay':
                    if public:
                        from .cloud import cloud_replay
                        self.send(200,cloud_replay(engine,body))
                        return
                    previous = engine.evidence(body.get('id'))
                    if previous['dataset_sha256'] != engine.meta['archive_sha256'] or previous['engine_sha256'] != engine.version:
                        raise InputError('快照的数据或算法版本与当前环境不同，不能声称重跑一致。')
                    fresh = engine.analyze(previous['plan'], save=False)
                    self.send(200, {'consistent': fresh == previous, 'evidence_id': previous['evidence_id'], 'summary': fresh['summary']})
                else:
                    self.send(404, {'error': '接口不存在。'})
            except DateClarification as e:
                self.send(400, {'error': str(e), 'code': 'date_required',
                                'current_range': {k: context[k] for k in ('start', 'end_exclusive')}})
            except (ValueError, TypeError, KeyError) as e:
                self.send(400, {'error': str(e) if isinstance(e, InputError) else '输入类型或 JSON 格式无效。'})
            except Exception as e:
                self.log_error('Unhandled %s', type(e).__name__)
                self.send(500, {'error': '计算失败，请查看本地服务日志。'})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--database', type=Path, default=DB)
    parser.add_argument('--no-env', action='store_true', help='Do not load .env (offline QA)')
    args = parser.parse_args()
    if not args.no_env:
        load_env()
    if not args.database.exists():
        print('Preparing SQLite database from the local archive...', flush=True)
        prepare(database=args.database)
    if not (ROOT/'node_modules/echarts/dist/echarts.min.js').exists():
        parser.error('Missing ECharts. Run npm ci first.')
    server = ThreadingHTTPServer(('127.0.0.1', args.port), handler_for(Engine(args.database)))
    print(f'Local: http://127.0.0.1:{args.port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
