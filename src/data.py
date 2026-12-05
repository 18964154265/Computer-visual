"""Import the original archive into an indexed, versioned SQLite database."""
import argparse
from collections import Counter
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import sqlite3
import zipfile

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / 'data/processed/air-quality.sqlite'
ARCHIVE = ROOT / 'data/raw/beijing-air-quality.zip'
# Public source field names, database identifiers, display units.
FIELDS = {
    'PM2.5': ('pm25', 'μg/m³'), 'PM10': ('pm10', 'μg/m³'),
    'SO2': ('so2', 'μg/m³'), 'NO2': ('no2', 'μg/m³'),
    'CO': ('co', 'μg/m³'), 'O3': ('o3', 'μg/m³'),
    'TEMP': ('temp', '°C'), 'PRES': ('pres', 'hPa'),
    'DEWP': ('dewp', '°C'), 'RAIN': ('rain', 'mm'), 'WSPM': ('wspm', 'm/s')}
POLLUTANTS = list(FIELDS)[:6]
STATIONS = dict(zip(
    ['Aotizhongxin', 'Changping', 'Dingling', 'Dongsi', 'Guanyuan', 'Gucheng',
     'Huairou', 'Nongzhanguan', 'Shunyi', 'Tiantan', 'Wanliu', 'Wanshouxigong'],
    ['奥体中心', '昌平', '定陵', '东四', '官园', '古城', '怀柔', '农展馆', '顺义', '天坛', '万柳', '万寿西宫']))


def number(value, field):
    if value.strip() in ('', 'NA'):
        return None, 'missing'
    try:
        x = float(value)
        if not math.isfinite(x) or (field in POLLUTANTS + ['RAIN', 'WSPM'] and x < 0) or (field == 'PRES' and x <= 0):
            return None, 'invalid'
        return x, None
    except ValueError:
        return None, 'invalid'


def prepare(archive=ARCHIVE, database=DB):
    blob = archive.read_bytes()
    fingerprint = hashlib.sha256(blob).hexdigest()
    if database.exists():
        with sqlite3.connect(database) as con:
            try:
                old = json.loads(con.execute('SELECT value FROM metadata').fetchone()[0])
                if old['archive_sha256'] == fingerprint and old.get('import_version') == 1:
                    return old
            except (sqlite3.Error, KeyError, TypeError):
                pass
        raise ValueError('Existing database differs; choose a new --database path or archive.')
    database.parent.mkdir(parents=True, exist_ok=True)
    temporary = database.with_suffix('.building')
    counts, stations, total = Counter(), set(), 0
    try:
        with sqlite3.connect(temporary) as con:
            con.execute('PRAGMA journal_mode=OFF')
            columns = ','.join(v[0] + ' REAL' for v in FIELDS.values())
            con.execute(f'CREATE TABLE readings(station TEXT, timestamp TEXT, day TEXT, {columns}, wd TEXT, source_file TEXT, source_line INTEGER, PRIMARY KEY(station,timestamp))')
            con.execute('CREATE TABLE quality(station TEXT,timestamp TEXT,field TEXT,original TEXT,reason TEXT)')
            with zipfile.ZipFile(io.BytesIO(blob)) as outer:
                with zipfile.ZipFile(io.BytesIO(outer.read('PRSA2017_Data_20130301-20170228.zip'))) as inner:
                    for name in sorted(n for n in inner.namelist() if n.endswith('.csv')):
                        batch = []
                        with inner.open(name) as raw:
                            for line, row in enumerate(csv.DictReader(io.TextIOWrapper(raw, encoding='utf-8-sig')), 2):
                                from datetime import datetime
                                dt = datetime(*(int(row[k]) for k in ['year', 'month', 'day', 'hour']))
                                ts, day = dt.isoformat(timespec='seconds'), dt.date().isoformat()
                                values = []
                                for field in FIELDS:
                                    value, reason = number(row[field], field)
                                    values.append(value)
                                    if reason:
                                        counts[f'{row["station"]}:{field}:{reason}'] += 1
                                        if reason == 'invalid':
                                            con.execute('INSERT INTO quality VALUES(?,?,?,?,?)', (row['station'], ts, field, row[field], reason))
                                wd = None if row['wd'] in ('NA', '') else row['wd']
                                batch.append([row['station'], ts, day] + values + [wd, name, line])
                                stations.add(row['station'])
                                total += 1
                                if len(batch) >= 2000:
                                    con.executemany('INSERT INTO readings VALUES(' + ','.join('?' for _ in batch[0]) + ')', batch)
                                    batch = []
                            if batch:
                                con.executemany('INSERT INTO readings VALUES(' + ','.join('?' for _ in batch[0]) + ')', batch)
            con.execute('CREATE INDEX date_station ON readings(day,station)')
            low, high = con.execute('SELECT min(day), max(day) FROM readings').fetchone()
            meta = {'archive_sha256': fingerprint, 'import_version': 1, 'rows': total, 'stations': sorted(stations),
                    'start': low, 'last_day': high, 'quality_counts': dict(counts),
                    'timezone': 'Asia/Shanghai (source clock assumption; no UTC conversion)',
                    'source': 'https://doi.org/10.24432/C5RK5G', 'license': 'CC BY 4.0'}
            con.execute('CREATE TABLE metadata(value TEXT)')
            con.execute('INSERT INTO metadata VALUES(?)', (json.dumps(meta),))
        temporary.replace(database)
        return meta
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, default=ARCHIVE)
    parser.add_argument('--database', type=Path, default=DB)
    args = parser.parse_args()
    print(json.dumps(prepare(args.archive, args.database), ensure_ascii=False, indent=2))
