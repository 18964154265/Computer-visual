import csv
from collections import defaultdict
from datetime import date, timedelta
import io
import json
from pathlib import Path
import sqlite3
import statistics
import tempfile
import unittest
import zipfile

from src.analytics import Engine, InputError, quantile, spearman
from src.data import ARCHIVE, DB, FIELDS, number
from src.query import explanation, parse_rule


class StatisticsTests(unittest.TestCase):
    def test_linear_quantiles(self):
        self.assertEqual(quantile([0, 10, 20, 30], .25), 7.5)
        self.assertEqual(quantile([7], .5), 7)
        self.assertIsNone(quantile([], .5))

    def test_tied_spearman(self):
        self.assertAlmostEqual(spearman([(1, 1), (1, 2), (2, 3)]), .8660254037844387)
        self.assertEqual(spearman([(1, 3), (2, 2), (3, 1)]), -1)
        self.assertIsNone(spearman([(1, 1), (1, 2), (1, 3)]))
        self.assertIsNone(spearman([(1, 2)]))

    def test_quality_zero_missing_invalid(self):
        self.assertEqual(number('0', 'RAIN'), (0., None))
        self.assertEqual(number('NA', 'PM2.5'), (None, 'missing'))
        for x in ['-1', 'NaN', 'inf', 'bad']:
            self.assertEqual(number(x, 'PM2.5')[1], 'invalid')
        self.assertEqual(number('-10', 'TEMP'), (-10., None))


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        db = Path(self.temp.name)/'test.sqlite'
        with sqlite3.connect(db) as con:
            columns = ','.join(v[0]+' REAL' for v in FIELDS.values())
            con.execute(f'CREATE TABLE readings(station TEXT,timestamp TEXT,day TEXT,{columns},wd TEXT,source_file TEXT,source_line INTEGER)')
            con.execute('CREATE TABLE metadata(value TEXT)')
            con.execute('INSERT INTO metadata VALUES(?)', (json.dumps({'archive_sha256':'fixture','stations':['Aotizhongxin','Changping'],'start':'2016-01-01','last_day':'2016-01-02','source':'test','timezone':'test'}),))
            # A: 24 hours @10 then 17 hours @100. B: 24 @30 then 24 @50.
            for station, day, n, value in [('Aotizhongxin','2016-01-01',24,10),('Aotizhongxin','2016-01-02',17,100),('Changping','2016-01-01',24,30),('Changping','2016-01-02',24,50)]:
                for h in range(24):
                    row=[station,f'{day}T{h:02d}:00:00',day]+[value if h<n else None]*len(FIELDS)+['N','fixture.csv',h+2]
                    con.execute('INSERT INTO readings VALUES('+','.join('?' for _ in row)+')',row)
        self.engine = Engine(db, Path(self.temp.name)/'evidence')
        self.plan = {'start':'2016-01-01','end_exclusive':'2016-01-03','stations':['Aotizhongxin','Changping']}

    def tearDown(self):
        self.temp.cleanup()

    def test_common_dates_and_missing(self):
        r = self.engine.analyze(self.plan)
        self.assertEqual(r['summary']['mean'],20)
        self.assertEqual(r['summary']['station_days'],2)
        self.assertEqual(r['summary']['valid_hours'],89)
        self.assertEqual(r['summary']['included_hours'],48)
        self.assertEqual(r['summary']['missing_or_invalid_hours'],7)
        self.assertIsNone(r['trend'][1]['value'])
        self.assertTrue(all(s['days']==1 for s in r['stations']))

    def test_available_day_weighting_differs_from_hourly(self):
        r=self.engine.analyze(dict(self.plan,date_alignment='available'))
        self.assertEqual(r['summary']['station_days'],3)
        self.assertEqual(r['summary']['mean'],30)
        self.assertAlmostEqual(r['summary']['hourly_weighted_mean'],(24*10+17*100+24*30+24*50)/89)
        self.assertNotEqual(r['summary']['mean'],r['summary']['hourly_weighted_mean'])

    def test_threshold_sensitivity(self):
        a=self.engine.analyze(dict(self.plan,min_valid_hours=16))
        b=self.engine.analyze(dict(self.plan,min_valid_hours=20))
        self.assertEqual(a['summary']['mean'],47.5)
        self.assertEqual(b['summary']['mean'],20)

    def test_empty_result(self):
        r=self.engine.analyze(dict(self.plan,stations=['Aotizhongxin'],start='2016-01-02'))
        self.assertEqual(r['summary']['station_days'],0)
        self.assertIsNone(r['summary']['mean'])
        self.assertIn('没有可纳入',explanation(r))

    def test_stable_snapshot_replay(self):
        a=self.engine.analyze(self.plan)
        saved=self.engine.evidence(a['evidence_id'])
        self.assertEqual(saved,self.engine.analyze(saved['plan'],save=False))
        self.assertNotEqual(a['evidence_id'],self.engine.analyze(dict(self.plan,min_valid_hours=16))['evidence_id'])

    def test_validation_rejects_unsafe_and_outside_input(self):
        for p in [dict(self.plan,metric='pm25;DROP TABLE readings'),dict(self.plan,stations=[]),dict(self.plan,stations=['Mars']),dict(self.plan,start='2018-01-01'),dict(self.plan,min_valid_hours=True),dict(self.plan,min_valid_hours=0),dict(self.plan,date_alignment='bad'),dict(self.plan,operation='execute'),dict(self.plan,sql='select 1')]:
            with self.subTest(p=p),self.assertRaises(InputError):self.engine.validate(p)
        with self.assertRaises(InputError):self.engine.evidence('../metadata')

    def test_records_keep_missing_and_provenance(self):
        r=self.engine.records(self.plan,limit=200)
        self.assertEqual(r['total'],96)
        self.assertEqual(sum(v['pm25'] is None for v in r['rows']),7)
        self.assertEqual(r['rows'][0]['source_line'],2)


@unittest.skipUnless(DB.exists() and ARCHIVE.exists(), 'Run data preparation first')
class RealDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.engine=Engine(DB,Path(cls.temp.name))
        # Independent reference from source CSVs, not product aggregation functions.
        cls.values=defaultdict(list)
        with zipfile.ZipFile(ARCHIVE) as outer, zipfile.ZipFile(io.BytesIO(outer.read('PRSA2017_Data_20130301-20170228.zip'))) as inner:
            for name in inner.namelist():
                if not name.endswith('.csv'):continue
                with inner.open(name) as raw:
                    for row in csv.DictReader(io.TextIOWrapper(raw,encoding='utf-8-sig')):
                        if row['year']=='2016' and row['month']=='1' and row['station'] in ['Aotizhongxin','Changping'] and row['PM2.5']!='NA':
                            key=(row['station'],int(row['day']))
                            cls.values[key].append(float(row['PM2.5']))

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_archive_totals_match_import(self):
        self.assertEqual(self.engine.meta['rows'],420768)
        self.assertEqual(len(self.engine.meta['stations']),12)
        report=json.loads(Path('docs/data-audit.json').read_text())
        self.assertEqual(self.engine.meta['archive_sha256'],report['archive_sha256'])
        with self.engine.connect() as con:
            self.assertEqual(con.execute('SELECT count(*) FROM readings WHERE pm25 IS NULL').fetchone()[0],8739)
            self.assertEqual(con.execute('SELECT count(*) FROM readings WHERE co IS NULL').fetchone()[0],20701)

    def test_real_csv_independent_comparison(self):
        p={'start':'2016-01-01','end_exclusive':'2016-02-01','stations':['Aotizhongxin','Changping']}
        r=self.engine.analyze(p)
        ds={d for _,d in self.values if all(len(self.values[(s,d)])>=18 for s in p['stations'])}
        expected=[]
        for station in p['stations']:
            daily=[sum(self.values[(station,d)])/len(self.values[(station,d)]) for d in sorted(ds)]
            expected+=daily
            self.assertAlmostEqual(next(s['mean'] for s in r['stations'] if s['station']==station),sum(daily)/len(daily),places=10)
        self.assertAlmostEqual(r['summary']['mean'],sum(expected)/len(expected),places=10)
        self.assertEqual(r['summary']['station_days'],len(expected))

    def test_full_four_year_range(self):
        r=self.engine.analyze({'start':'2013-03-01','end_exclusive':'2017-03-01'})
        self.assertEqual(r['summary']['total_hours'],420768)
        self.assertEqual(len(r['dates']),1461)
        self.assertTrue(r['summary']['station_days']>0)
        self.assertLessEqual(r['summary']['included_hours'],r['summary']['valid_hours'])

class ImportTests(unittest.TestCase):
    def make_archive(self, path, duplicate=False):
        header=['No','year','month','day','hour']+list(FIELDS)+['wd','station']
        stream=io.StringIO(newline='');writer=csv.writer(stream);writer.writerow(header)
        writer.writerow([1,2016,1,1,0]+['-2']+['0']*(len(FIELDS)-1)+['NA','Changping'])
        if duplicate:writer.writerow([2,2016,1,1,0]+['1']*len(FIELDS)+['N','Changping'])
        blob=io.BytesIO()
        with zipfile.ZipFile(blob,'w') as inner:inner.writestr('fixture.csv',stream.getvalue())
        with zipfile.ZipFile(path,'w') as outer:outer.writestr('PRSA2017_Data_20130301-20170228.zip',blob.getvalue())

    def test_import_quality_provenance_and_reuse(self):
        from src.data import prepare
        with tempfile.TemporaryDirectory() as directory:
            archive=Path(directory)/'archive.zip';db=Path(directory)/'data.sqlite'
            self.make_archive(archive)
            meta=prepare(archive,db)
            self.assertEqual(meta['rows'],1)
            self.assertEqual(meta['quality_counts']['Changping:PM2.5:invalid'],1)
            self.assertEqual(prepare(archive,db),meta)
            with sqlite3.connect(db) as con:
                row=con.execute('SELECT pm25,rain,source_file,source_line FROM readings').fetchone()
                self.assertEqual(row,(None,0.,'fixture.csv',2))
                self.assertEqual(con.execute('SELECT original FROM quality WHERE field=?',('PM2.5',)).fetchone()[0],'-2')
            with zipfile.ZipFile(archive,'a') as z:z.writestr('changed.txt','different source')
            with self.assertRaises(ValueError):prepare(archive,db)

    def test_duplicate_import_fails_atomically(self):
        from src.data import prepare
        with tempfile.TemporaryDirectory() as directory:
            archive=Path(directory)/'archive.zip';db=Path(directory)/'data.sqlite'
            self.make_archive(archive,duplicate=True)
            with self.assertRaises(sqlite3.IntegrityError):prepare(archive,db)
            self.assertFalse(db.exists())
            self.assertFalse(db.with_suffix('.building').exists())
