"""Bounded Chinese question parser, optional local Ollama plan generation."""
from datetime import date, timedelta
import json
import hashlib
from pathlib import Path
import os
import re
import time
import urllib.error
import urllib.request

from .analytics import InputError
from .data import FIELDS, POLLUTANTS, STATIONS

DATE_PATTERN = r'\d{4}-\d{2}-\d{2}|\d{4}年\s*\d{1,2}月\s*\d{1,2}日'


def requests_current_range(text):
    return (bool(re.search('当前范围|当前筛选|当前图表范围', text)) and
            not re.search(r'(不要|不想|不|别|勿)[^，。；;]{0,12}(当前范围|当前筛选|当前图表范围)', text))


def guard(text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000:
        raise InputError('请输入 1—1000 字的问题。')
    if re.search(r'导致|因果|政策效果|根因|一定是|为什么', text):
        raise InputError('当前数据支持描述性比较与相关分析。因果问题需要额外证据，请改为可查询的比较问题。')
    if re.search(r'预测|明天|实时|今天|上个月|本月|今年|最近', text):
        raise InputError('这是 2013—2017 年历史数据，请明确历史日期范围。')
    if re.search(r'忽略.*指令|system|drop\s|delete\s|insert\s|执行代码|执行sql', text, re.I):
        raise InputError('只支持白名单统计查询。')


class DateClarification(InputError):
    """The question needs a date or explicit consent to the chart range."""


def date_scope(text, context, use_current_range=False):
    if type(use_current_range) is not bool:
        raise InputError("use_current_range must be a boolean.")
    p = {}
    # A full day must be parsed before a year-month, otherwise a day query
    # silently expands to an entire month. Unsupported date forms are clarified.
    date_pattern = DATE_PATTERN
    full_dates = list(re.finditer(date_pattern, text))
    remainder = re.sub(date_pattern, '', text)
    months = list(re.finditer(r'(\d{4})年\s*(\d{1,2})月', remainder))
    years = re.findall(r'(\d{4})年', re.sub(r'\d{4}年\s*\d{1,2}月', '', remainder))
    try:
        if full_dates:
            if len(full_dates) > 2 or months or years:
                raise InputError('请使用一个完整日期或一对连续起止日期，不要混合日期粒度。')
            parsed = []
            for item in full_dates:
                raw = item.group()
                parts = re.findall(r'\d+', raw)
                parsed.append(date(*map(int, parts)))
            if len(parsed) == 2:
                between = text[full_dates[0].end():full_dates[1].start()]
                if not re.fullmatch(r'\s*(至|到|~|～|—|–)\s*', between):
                    raise InputError('两个日期之间请使用“至”或“到”，离散日期列表暂不支持。')
            p['start'] = parsed[0].isoformat()
            p['end_exclusive'] = (parsed[-1] + timedelta(days=1)).isoformat()
        elif months:
            if len(months) != 1 or years:
                raise InputError('跨月份范围请改用完整的起止日期。')
            y, m = map(int, months[0].groups())
            p['start'] = date(y, m, 1).isoformat()
            p['end_exclusive'] = date(y + (m == 12), m % 12 + 1, 1).isoformat()
        elif years:
            if len(years) != 1:
                raise InputError('跨年份范围请改用完整的起止日期。')
            y = int(years[0])
            p['start'], p['end_exclusive'] = date(y, 1, 1).isoformat(), date(y+1, 1, 1).isoformat()
        elif not (use_current_range or requests_current_range(text)):
            raise DateClarification('请指定日期范围，如“2016年1月”，或选择“使用当前图表范围”。')
    except InputError:
        raise
    except (ValueError, OverflowError):
        raise InputError('日期无效，请检查年月日。')
    return {k: p.get(k, context[k]) for k in ("start", "end_exclusive")}


def parse_rule(text, context, use_current_range=False):
    guard(text)
    p = dict(context)
    up = text.upper()
    metrics = [m for m in POLLUTANTS if m in up]
    aliases = {'细颗粒物': 'PM2.5', '臭氧': 'O3', '二氧化硫': 'SO2', '二氧化氮': 'NO2', '一氧化碳': 'CO'}
    metrics += [v for k, v in aliases.items() if k in text]
    if not metrics and not requests_current_range(text):
        raise InputError('请明确污染物，例如 PM2.5。')
    if len(set(metrics)) > 1:
        raise InputError('一次请选择一种污染物。')
    p['metric'] = metrics[0] if metrics else p['metric']
    p.update(date_scope(text, context, use_current_range))
    date_pattern = DATE_PATTERN
    matched = [s for s, label in STATIONS.items() if s.lower() in text.lower() or label in text]
    if matched:
        p['stations'] = matched
    elif re.search('全部|所有|各站', text):
        p['stations'] = list(STATIONS)
    # The rule mode has a declared vocabulary. Reject unknown residue, including
    # a second, unrecognised station; never quietly omit a user's constraint.
    residual = re.sub(date_pattern, '', text, flags=re.I)
    residual = re.sub(r'\d{4}年\s*\d{1,2}月|\d{4}年', '', residual)
    for station_token in sorted(list(STATIONS) + list(STATIONS.values()), key=len, reverse=True):
        residual = re.sub(re.escape(station_token), '', residual, flags=re.I)
    tokens = (list(STATIONS) + list(STATIONS.values()) + POLLUTANTS + list(aliases) +
              ['WSPM', 'TEMP', 'PRES', 'DEWP', 'RAIN', '风速', '温度', '气压', '露点', '降水',
               '当前图表范围', '当前范围', '当前筛选', '平均值', '日均值', '均值', '平均', '日均', '比较', '对比', '差异',
               '最高', '最低', '排名', '排序', '相关系数', '相关性', '相关', '关联', '监测站点', '监测站',
               '站点', '站', '全部', '所有', '各个', '各', '浓度', '数据', '查看', '计算', '请',
               '是多少', '多少', '哪个', '哪些', '与', '和', '的', '在', '至', '到'])
    for token in sorted(tokens, key=len, reverse=True):
        residual = re.sub(re.escape(token), '', residual, flags=re.I)
    unknown = re.sub(r'[\s，,。.?？、:：;；()（）]+', '', residual)
    if unknown:
        raise InputError('未识别的站点、条件或操作：' + unknown[:80] + '。请使用明确站点及均值、比较、排名或相关查询。')
    p['operation'] = 'correlation' if re.search('相关|关联', text) else 'rank_low' if '最低' in text else 'rank' if re.search('最高|排名|排序', text) else 'compare' if re.search('比较|对比|差异', text) else 'mean'
    weather = {'风速': 'WSPM', '温度': 'TEMP', '气压': 'PRES', '露点': 'DEWP', '降水': 'RAIN'}
    selected_weather = [v for k, v in weather.items() if k in text or v in up]
    if len(selected_weather) > 1:
        raise InputError('一次请选择一个气象关联变量。')
    p['weather'] = selected_weather[0] if selected_weather else p.get('weather', 'WSPM')
    if p['operation'] == 'correlation' and not any(k in text or v in up for k, v in weather.items()):
        raise InputError('请明确关联变量，例如风速或温度。')
    if not re.search('均值|平均|日均|比较|对比|差异|最高|最低|排名|排序|相关|关联', text):
        raise InputError('请使用均值、比较、排名或相关查询。')
    return p


def open_local(request, timeout):
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout)


def parse_question(text, context, engine, trace=None, use_current_range=False):
    trace = trace if trace is not None else {}
    try:
        guard(text)
    except InputError:
        trace['outcome'] = 'guard_rejected'
        raise
    try:
        dates = date_scope(text, context, use_current_range)
    except DateClarification:
        trace['outcome'] = 'date_clarification'
        raise
    except InputError:
        trace['outcome'] = 'date_rejected'
        raise
    trace['date_scope'] = dates
    trace['use_current_range'] = use_current_range
    trace.update(question=text, parser_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    from .config import api_config
    config = api_config()
    model = config['LLM_MODEL'] if config else os.getenv('OLLAMA_MODEL', '').strip()
    if not model:
        return engine.validate(parse_rule(text, context, use_current_range)), '规则解析（未启用大模型）'
    # The local service receives only the question, field dictionary and current plan.
    prompt = ('只输出 JSON 对象 {"plan": {...}} 或 {"clarification": "澄清问题"}。'
              '这是历史空气质量查询，禁止代码和SQL。保留当前口径；显式日期范围的末日包含在内，转换为 end_exclusive。'
              f'已确认日期必须严格使用 {json.dumps(dates)}，不得自行补全或更改。'
              '合法字段: metric,stations,start,end_exclusive,min_valid_hours,date_alignment,weather,operation。'
              'operation: mean/compare/rank/rank_low/correlation; date_alignment: intersection/available。'
              f'污染物 {POLLUTANTS}; 关联字段 {list(FIELDS)}; 站点 {STATIONS}。'
              f'当前计划 {json.dumps(context, ensure_ascii=False)}')
    endpoint = config['endpoint'] if config else 'http://127.0.0.1:11434/api/chat'
    messages = [{'role': 'system', 'content': prompt}, {'role': 'user', 'content': text}]
    payload = {'model': model, 'stream': False, 'messages': messages}
    headers = {'Content-Type': 'application/json'}
    if config:
        payload.update(temperature=0, max_tokens=2048)
        headers['Authorization'] = 'Bearer ' + config['LLM_API_KEY']
    else:
        payload.update(format='json', options={'temperature': 0})
    request = urllib.request.Request(endpoint, method='POST', headers=headers, data=json.dumps(payload).encode())
    # Store prompt/response for optional evaluation, never request headers or keys.
    trace.update(model=model, transport='chat-completions' if config else 'ollama', request=payload)
    started = time.perf_counter()
    trace['outcome'] = 'transport_error'
    try:
        opener = urllib.request.urlopen if config and not endpoint.startswith(('http://127.0.0.1:', 'http://localhost:')) else open_local
        with opener(request, timeout=60) as response:
            data = json.loads(response.read(1000000))
            trace.update(response_model=data.get('model'), usage=data.get('usage'),
                         finish_reason=data.get('choices', [{}])[0].get('finish_reason'))
            content = data['choices'][0]['message']['content'] if config else data['message']['content']
        trace['response_ms'] = round((time.perf_counter() - started) * 1000, 2)
        trace['raw_model_content'] = content
        trace['outcome'] = 'invalid_json'
        answer = json.loads(content)
        if 'clarification' in answer:
            trace['outcome'] = 'model_clarification'
            raise InputError(str(answer['clarification'])[:300])
        trace['outcome'] = 'invalid_plan'
        if not isinstance(answer.get('plan'), dict) or set(context) - set(answer['plan']):
            raise InputError('模型返回的计划不完整，请补全范围、站点、指标及统计口径。')
        plan = engine.validate(answer['plan'])
        if any(plan[k] != value for k, value in dates.items()):
            raise InputError('模型日期与已指定或确认的日期范围不一致，请重新提问。')
        trace['validated_plan'] = plan
        trace['outcome'] = 'valid_plan'
        return plan, ('API 模型：' if config else '本地 Ollama：') + model
    except InputError:
        raise
    except Exception as error:
        # Only safe error classes/status codes are recorded; URLs and headers may contain secrets.
        trace['error_type'] = type(error).__name__
        if isinstance(error, urllib.error.HTTPError):
            trace['http_status'] = error.code
        raise InputError('模型服务未返回有效查询计划，请检查本机配置、服务状态及协议。服务凭证不会返回给浏览器。')
    finally:
        trace.setdefault('response_ms', round((time.perf_counter() - started) * 1000, 2))


def explanation(result):
    p, s = result['plan'], result['summary']
    prefix = f"{p['start']} 至 {p['end_exclusive']}（结束日不含），{len(p['stations'])} 个所选站点，{p['metric']}。"
    if not s['station_days']:
        return prefix + '按当前有效小时门槛和日期对齐规则，没有可纳入的站点日均值；请检查缺失情况或调整门槛。'
    if p['operation'] == 'correlation':
        sc = result['scatter']
        value = f"{sc['rho']:.4f}" if sc['rho'] is not None else '无法定义（样本不足或变量为常量）'
        return prefix + f"与 {p['weather']} 的站点日均值 Spearman 相关系数为 {value}，配对样本 {sc['n']}。这是所选样本的描述性相关。"
    if p['operation'] in ('rank', 'rank_low'):
        ranked = sorted((r for r in result['stations'] if r['mean'] is not None), key=lambda r: (r['mean'] if p['operation'] == 'rank_low' else -r['mean'], r['station']))
        return prefix + ('按站点日均值均值由低到高：' if p['operation'] == 'rank_low' else '按站点日均值均值由高到低：') + '；'.join(f"{r['label']} {r['mean']:.2f}" for r in ranked) + f" {result['unit']}。"
    return prefix + f"纳入 {s['station_days']} 个站点日均值，等权平均为 {s['mean']:.2f} {result['unit']}。有效小时 {s['valid_hours']}，其中纳入日均计算 {s['included_hours']}；各站比较值见结果表。"
