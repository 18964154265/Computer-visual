"""One validated calculation path for charts, questions, exports and replay."""
from collections import defaultdict
from datetime import date, timedelta
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import statistics

from .data import DB, FIELDS, POLLUTANTS, ROOT, STATIONS


class InputError(ValueError):
    pass


def mean(values):
    return statistics.fmean(values) if values else None


def quantile(values, p):
    """Linear interpolation at (n-1)*p, including singleton groups."""
    if not values:
        return None
    ordered = sorted(values)
    x = (len(ordered) - 1) * p
    i = int(x)
    return ordered[i] + (ordered[min(i + 1, len(ordered) - 1)] - ordered[i]) * (x - i)


def ranks(values):
    order = sorted(range(len(values)), key=values.__getitem__)
    result = [0.] * len(values)
    i = 0
    while i < len(order):
        j = i + 1
        while j < len(order) and values[order[j]] == values[order[i]]:
            j += 1
        for k in range(i, j):
            result[order[k]] = (i + j - 1) / 2 + 1
        i = j
    return result


def spearman(pairs):
    if len(pairs) < 3:
        return None
    # Daily averages from SQLite and CSV can differ at machine precision.
    # Quantize only rank inputs to 10 decimal places so true ties stay tied;
    # retain original daily values in charts and evidence.
    x, y = (ranks([round(value, 10) for value in v]) for v in zip(*pairs))
    mx, my = mean(x), mean(y)
    dx, dy = [v - mx for v in x], [v - my for v in y]
    denom = math.sqrt(sum(v*v for v in dx) * sum(v*v for v in dy))
    return sum(a*b for a, b in zip(dx, dy)) / denom if denom else None


class Engine:
    def __init__(self, database=DB, evidence_dir=None):
        self.database = Path(database)
        self.evidence_dir = Path(evidence_dir or ROOT / 'data/evidence')
        with self.connect() as con:
            self.meta = json.loads(con.execute('SELECT value FROM metadata').fetchone()[0])
            maxima = con.execute('SELECT ' + ','.join('max('+v[0]+')' for v in FIELDS.values()) + ' FROM readings').fetchone()
            self.meta['display_max'] = {k: max(1, maxima[i] or 0) for i, k in enumerate(FIELDS)}
        self.version = hashlib.sha256(b''.join((Path(__file__).parent / n).read_bytes()
                                             for n in ['analytics.py', 'data.py'])).hexdigest()

    def connect(self):
        con = sqlite3.connect(self.database.resolve().as_uri() + '?mode=ro', uri=True)
        con.row_factory = sqlite3.Row
        return con

    def validate(self, supplied):
        if not isinstance(supplied, dict):
            raise InputError('查询计划必须是对象。')
        allowed = {'metric', 'stations', 'start', 'end_exclusive', 'min_valid_hours', 'date_alignment', 'weather', 'operation'}
        if set(supplied) - allowed:
            raise InputError('不支持的查询字段：' + ', '.join(sorted(set(supplied) - allowed)))
        p = dict(supplied)
        p.setdefault('metric', 'PM2.5')
        p.setdefault('stations', self.meta['stations'])
        p.setdefault('start', '2016-01-01')
        p.setdefault('end_exclusive', '2016-02-01')
        p.setdefault('min_valid_hours', 18)
        p.setdefault('date_alignment', 'intersection')
        p.setdefault('weather', 'WSPM')
        p.setdefault('operation', 'compare')
        if p['metric'] not in POLLUTANTS or p['weather'] not in FIELDS:
            raise InputError('请选择受支持的污染物和关联变量。')
        if not isinstance(p['stations'], list) or not p['stations'] or any(not isinstance(s, str) or s not in self.meta['stations'] for s in p['stations']):
            raise InputError('站点不存在或未选择站点。')
        p['stations'] = sorted(set(p['stations']))
        try:
            start, end = date.fromisoformat(p['start']), date.fromisoformat(p['end_exclusive'])
        except (ValueError, TypeError):
            raise InputError('日期应为 YYYY-MM-DD。')
        if start >= end or start < date.fromisoformat(self.meta['start']) or end > date.fromisoformat(self.meta['last_day']) + timedelta(days=1):
            raise InputError('日期必须在 2013-03-01 至 2017-02-28 内，结束日期不包含在范围中。')
        if type(p['min_valid_hours']) is not int or not 1 <= p['min_valid_hours'] <= 24:
            raise InputError('日均有效小时门槛必须为 1—24 的整数。')
        if p['date_alignment'] not in ('intersection', 'available') or p['operation'] not in ('compare', 'rank', 'rank_low', 'mean', 'correlation'):
            raise InputError('不支持的对齐方式或操作。')
        return p

    def where(self, p):
        return 'day >= ? AND day < ? AND station IN (' + ','.join('?' for _ in p['stations']) + ')', [p['start'], p['end_exclusive']] + p['stations']

    def analyze(self, supplied, save=True):
        p = self.validate(supplied)
        where, params = self.where(p)
        col = FIELDS[p['metric']][0]
        with self.connect() as con:
            rows = con.execute(f'SELECT station, day, count(*) total, count({col}) n, avg({col}) value FROM readings WHERE {where} GROUP BY station,day ORDER BY day,station', params).fetchall()
            daily = [dict(r) for r in rows]
            valid = {(r['station'], r['day']): r for r in daily if r['n'] >= p['min_valid_hours']}
            good_days = defaultdict(set)
            for station, day in valid:
                good_days[day].add(station)
            accepted = {d for d, ss in good_days.items() if p['date_alignment'] == 'available' or len(ss) == len(p['stations'])}
            included = {(s, d) for s, d in valid if d in accepted}
            groups = defaultdict(list)
            for key in sorted(included):
                groups[key[0]].append(valid[key]['value'])
            station_stats = []
            for s in p['stations']:
                vals = groups[s]
                q1, q2, q3 = [quantile(vals, q) for q in (.25, .5, .75)]
                whisker = [None, None]
                if vals:
                    low, high = q1 - 1.5*(q3-q1), q3 + 1.5*(q3-q1)
                    within = [v for v in vals if low <= v <= high]
                    whisker = [min(within), max(within)]
                station_stats.append({'station': s, 'label': STATIONS.get(s, s), 'mean': mean(vals), 'days': len(vals),
                                      'box': [whisker[0], q1, q2, q3, whisker[1]],
                                      'outliers': sorted(v for v in vals if v < whisker[0] or v > whisker[1]) if vals else []})
            by_day = defaultdict(list)
            for key in sorted(included):
                by_day[key[1]].append(valid[key]['value'])
            dates = []
            day = date.fromisoformat(p['start'])
            while day < date.fromisoformat(p['end_exclusive']):
                dates.append(day.isoformat())
                day += timedelta(days=1)
            # Each variable gets its own valid-hour threshold before pairwise correlation.
            columns = ','.join(f'avg({c}) AS {c},count({c}) AS n_{c}' for c, _ in FIELDS.values())
            feature_rows = con.execute(f'SELECT station, day,{columns} FROM readings WHERE {where} GROUP BY station,day ORDER BY day,station', params).fetchall()
            feature_rows = [r for r in feature_rows if (r['station'], r['day']) in included]
            corr_fields = [p['metric']] + [k for k in ['WSPM', 'TEMP', 'PRES', 'DEWP'] if k != p['metric']]
            matrix = []
            for i, a in enumerate(corr_fields):
                for j, b in enumerate(corr_fields):
                    ca, cb = FIELDS[a][0], FIELDS[b][0]
                    pairs = [(r[ca], r[cb]) for r in feature_rows if r['n_'+ca] >= p['min_valid_hours'] and r['n_'+cb] >= p['min_valid_hours']]
                    matrix.append({'x': i, 'y': j, 'rho': spearman(pairs), 'n': len(pairs)})
            weather_col = FIELDS[p['weather']][0]
            scatter = [[r[weather_col], r[col], r['station'], r['day']] for r in feature_rows
                       if r['n_'+weather_col] >= p['min_valid_hours'] and r['n_'+col] >= p['min_valid_hours']]
            hourly_n = sum(r['n'] for r in daily)
            total = sum(r['total'] for r in daily)
            included_hours = sum(valid[k]['n'] for k in included)
            numerator = con.execute(f'SELECT sum({col}) FROM readings WHERE {where}', params).fetchone()[0]
        result = {
            'plan': p, 'unit': FIELDS[p['metric']][1], 'dataset_sha256': self.meta['archive_sha256'],
            'engine_sha256': self.version, 'source': self.meta['source'],
            'semantics': {'weighting': '对所纳入的站点日均值等权平均', 'date_alignment': p['date_alignment'],
                          'missing': '不插补；无效值不参与统计', 'correlation': '站点日均值的配对 Spearman 描述性相关；排名输入统一至小数后10位处理浮点并列值',
                          'timezone': self.meta['timezone'], 'boxplot': '站点日均值；线性插值分位数，须线为 1.5×IQR 内的最远观测'},
            'summary': {'total_hours': total, 'valid_hours': hourly_n, 'missing_or_invalid_hours': total-hourly_n,
                        'included_hours': included_hours, 'excluded_valid_hours': hourly_n-included_hours,
                        'station_days': len(included), 'dates': len(accepted),
                        'mean': mean([valid[k]['value'] for k in sorted(included)]),
                        'hourly_weighted_mean': numerator/hourly_n if hourly_n else None},
            'stations': station_stats, 'dates': dates,
            'trend': [{'date': d, 'value': mean(by_day[d]), 'stations': len(by_day[d])} for d in dates],
            'daily': [dict(r, included=(r['station'], r['day']) in included) for r in daily],
            'correlation': {'fields': corr_fields, 'cells': matrix},
            'scatter': {'x': p['weather'], 'x_unit': FIELDS[p['weather']][1], 'points': scatter,
                        'rho': spearman([(r[0], r[1]) for r in scatter]), 'n': len(scatter)}}
        result['evidence_id'] = hashlib.sha256(json.dumps([result['dataset_sha256'], self.version, p], sort_keys=True).encode()).hexdigest()
        if save:
            self.evidence_dir.mkdir(parents=True, exist_ok=True)
            # One content-addressed snapshot; concurrent identical queries produce identical bytes.
            encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, sort_keys=True)
            target = self.evidence_dir / (result['evidence_id'] + '.json')
            if not target.exists():
                import tempfile, os
                with tempfile.NamedTemporaryFile(mode='w', dir=self.evidence_dir, encoding='utf-8', delete=False) as out:
                    out.write(encoded)
                    temp = out.name
                os.replace(temp, target)
        return result

    def evidence(self, key):
        if not isinstance(key, str) or len(key) != 64 or any(c not in '0123456789abcdef' for c in key):
            raise InputError('证据编号无效。')
        path = self.evidence_dir / (key + '.json')
        if not path.exists():
            raise InputError('未找到该证据快照。')
        return json.loads(path.read_text())

    def records(self, supplied, page=0, limit=100):
        p = self.validate(supplied)
        if type(page) is not int or not 0 <= page <= 5000 or type(limit) is not int or not 1 <= limit <= 200:
            raise InputError('分页参数超出范围。')
        where, params = self.where(p)
        with self.connect() as con:
            rows = con.execute(f'SELECT * FROM readings WHERE {where} ORDER BY timestamp,station LIMIT ? OFFSET ?', params + [limit, page*limit]).fetchall()
            count = con.execute(f'SELECT count(*) FROM readings WHERE {where}', params).fetchone()[0]
        return {'plan': p, 'rows': [dict(r) for r in rows], 'total': count, 'page': page, 'limit': limit,
                'note': '所选日期和站点内的全部小时记录，包含未达到日均门槛的记录；日均纳入情况见证据快照。'}
