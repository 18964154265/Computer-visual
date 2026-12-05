"""Bounded Chinese question parser, optional local Ollama plan generation."""
from datetime import date, timedelta
import json
import os
import re
import urllib.request

from .analytics import InputError
from .data import FIELDS, POLLUTANTS, STATIONS


def guard(text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000:
        raise InputError('请输入 1—1000 字的问题。')
    if re.search(r'导致|因果|政策效果|根因|一定是|为什么', text):
        raise InputError('当前数据支持描述性比较与相关分析。因果问题需要额外证据，请改为可查询的比较问题。')
    if re.search(r'预测|明天|实时|今天|上个月|本月|今年|最近', text):
        raise InputError('这是 2013—2017 年历史数据，请明确历史日期范围。')
    if re.search(r'忽略.*指令|system|drop\s|delete\s|insert\s|执行代码|执行sql', text, re.I):
        raise InputError('只支持白名单统计查询。')


def parse_rule(text, context):
    guard(text)
    p = dict(context)
    up = text.upper()
    metrics = [m for m in POLLUTANTS if m in up]
    aliases = {'细颗粒物': 'PM2.5', '臭氧': 'O3', '二氧化硫': 'SO2', '二氧化氮': 'NO2', '一氧化碳': 'CO'}
    metrics += [v for k, v in aliases.items() if k in text]
    if not metrics and not re.search('当前范围|当前筛选', text):
        raise InputError('请明确污染物，例如 PM2.5。')
    if len(set(metrics)) > 1:
        raise InputError('一次请选择一种污染物。')
    p['metric'] = metrics[0] if metrics else p['metric']
    dates = re.findall(r'\d{4}-\d{2}-\d{2}', text)
    month = re.search(r'(\d{4})年\s*(\d{1,2})月', text)
    year = re.search(r'(\d{4})年', text)
    try:
        if len(dates) == 2:
            p['start'] = date.fromisoformat(dates[0]).isoformat()
            p['end_exclusive'] = (date.fromisoformat(dates[1]) + timedelta(days=1)).isoformat()
        elif len(dates) == 1:
            p['start'] = date.fromisoformat(dates[0]).isoformat()
            p['end_exclusive'] = (date.fromisoformat(dates[0]) + timedelta(days=1)).isoformat()
        elif month:
            y, m = map(int, month.groups())
            p['start'] = date(y, m, 1).isoformat()
            p['end_exclusive'] = date(y + (m == 12), m % 12 + 1, 1).isoformat()
        elif year:
            y = int(year[1])
            p['start'], p['end_exclusive'] = date(y, 1, 1).isoformat(), date(y+1, 1, 1).isoformat()
        elif not re.search('当前范围|当前筛选', text):
            raise InputError('请提供日期，如“2016年1月”，或写“当前范围”。')
    except ValueError:
        raise InputError('日期无效，请检查年月日。')
    for candidate in re.findall(r'([A-Za-z\u4e00-\u9fff]{2,}?)(?:站点|站)', text):
        candidate = re.sub(r'^(比较|对比|查看|月|日|的|和)+', '', candidate)
        generic = {'全部', '所有', '各', '各个', '监测', '哪个', '哪些', '各监测', '所有监测', '全部监测'}
        known = any(candidate.lower().endswith(s.lower()) or candidate.endswith(label) for s, label in STATIONS.items())
        if candidate and candidate not in generic and not known:
            raise InputError('未识别站点：' + candidate + '。请使用界面中的站点名称。')
    matched = [s for s, label in STATIONS.items() if s.lower() in text.lower() or label in text]
    if matched:
        p['stations'] = matched
    elif re.search('全部|所有|各站', text):
        p['stations'] = list(STATIONS)
    p['operation'] = 'correlation' if re.search('相关|关联', text) else 'rank_low' if '最低' in text else 'rank' if re.search('最高|排名|排序', text) else 'compare' if re.search('比较|对比|差异', text) else 'mean'
    weather = {'风速': 'WSPM', '温度': 'TEMP', '气压': 'PRES', '露点': 'DEWP', '降水': 'RAIN'}
    p['weather'] = next((v for k, v in weather.items() if k in text or v in up), p.get('weather', 'WSPM'))
    if p['operation'] == 'correlation' and not any(k in text or v in up for k, v in weather.items()):
        raise InputError('请明确关联变量，例如风速或温度。')
    if not re.search('均值|平均|日均|比较|对比|差异|最高|最低|排名|排序|相关|关联', text):
        raise InputError('请使用均值、比较、排名或相关查询。')
    return p


def open_local(request, timeout):
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout)


def parse_question(text, context, engine):
    guard(text)
    model = os.getenv('OLLAMA_MODEL', '').strip()
    if not model:
        return engine.validate(parse_rule(text, context)), '规则解析（未启用大模型）'
    # The local service receives only the question, field dictionary and current plan.
    prompt = ('只输出 JSON 对象 {"plan": {...}} 或 {"clarification": "澄清问题"}。'
              '这是历史空气质量查询，禁止代码和SQL。保留当前口径；显式日期范围的末日包含在内，转换为 end_exclusive。'
              '合法字段: metric,stations,start,end_exclusive,min_valid_hours,date_alignment,weather,operation。'
              'operation: mean/compare/rank/rank_low/correlation; date_alignment: intersection/available。'
              f'污染物 {POLLUTANTS}; 关联字段 {list(FIELDS)}; 站点 {STATIONS}。'
              f'当前计划 {json.dumps(context, ensure_ascii=False)}')
    request = urllib.request.Request('http://127.0.0.1:11434/api/chat', method='POST',
        headers={'Content-Type': 'application/json'}, data=json.dumps({'model': model, 'stream': False,
        'format': 'json', 'options': {'temperature': 0}, 'messages': [{'role': 'system', 'content': prompt},
        {'role': 'user', 'content': text}]}).encode())
    try:
        with open_local(request, timeout=60) as response:
            content = json.loads(response.read(1000000))['message']['content']
        answer = json.loads(content)
        if 'clarification' in answer:
            raise InputError(str(answer['clarification'])[:300])
        return engine.validate(answer['plan']), '本地 Ollama：' + model
    except InputError:
        raise
    except Exception:
        raise InputError('本地模型未返回有效查询计划。请检查 Ollama，或清除 OLLAMA_MODEL 使用规则模式。')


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
