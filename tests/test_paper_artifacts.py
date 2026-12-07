"""Validate the published experiment artifacts without analysis dependencies."""
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import unittest

BASE=Path('evaluation/paper-results')


def read(name):
    return json.loads((BASE/name).read_text())


def rows(name):
    return list(csv.DictReader((BASE/name).open(encoding='utf-8-sig')))


class PaperArtifactTests(unittest.TestCase):
    def test_experiment_and_figure_fingerprints(self):
        manifest=read('manifest.json')
        for name,digest in manifest['artifacts'].items():
            with self.subTest(name=name):
                self.assertEqual(hashlib.sha256((BASE/name).read_bytes()).hexdigest(),digest)
        self.assertEqual(hashlib.sha256(Path('evaluation/paper_experiments.py').read_bytes()).hexdigest(),manifest['experiment_sha256'])
        figures=Path('paper/figures')
        figure_manifest=json.loads((figures/'manifest.json').read_text())
        self.assertEqual(hashlib.sha256((BASE/'manifest.json').read_bytes()).hexdigest(),figure_manifest['source_manifest_sha256'])
        for name,digest in figure_manifest['files'].items():
            self.assertEqual(hashlib.sha256((figures/name).read_bytes()).hexdigest(),digest)

    def test_independent_references_and_sensitivity(self):
        reference=read('reference-checks.json')
        self.assertEqual(len(reference['aggregation']),36)
        self.assertEqual(len(reference['spearman']),150)
        self.assertTrue(all(r['passed'] for r in reference['aggregation']+reference['spearman']))
        sensitivity=rows('sensitivity.csv')
        self.assertEqual(len(sensitivity),36)
        for metric in ['PM2.5','PM10','SO2','NO2','CO','O3']:
            for alignment in ['intersection','available']:
                selected=sorted((r for r in sensitivity if r['metric']==metric and r['alignment']==alignment),key=lambda r:int(r['threshold']))
                counts=[int(r['station_days']) for r in selected]
                self.assertEqual(counts,sorted(counts,reverse=True))

    def test_missingness_totals_and_run_lengths(self):
        missing=rows('monthly-missing.csv')
        self.assertEqual(sum(int(r['missing_or_invalid']) for r in missing if r['metric']=='PM2.5'),8739)
        self.assertEqual(sum(int(r['missing_or_invalid']) for r in missing if r['metric']=='CO'),20701)
        for r in rows('longest-missing-runs.csv'):
            if int(r['longest_missing_hours']):
                length=(datetime.fromisoformat(r['end_inclusive'])-datetime.fromisoformat(r['start'])).total_seconds()/3600+1
                self.assertEqual(length,int(r['longest_missing_hours']))

    def test_objective_non_overlapping_event_selection(self):
        candidates=rows('candidate-windows.csv')
        cases=read('cases.json')
        high,low=cases['cases']
        expected_high=min(candidates,key=lambda r:(-float(r['mean']),r['start']))
        self.assertEqual(high['start'],expected_high['start'])
        eligible=[r for r in candidates if r['end_exclusive']<=high['start'] or r['start']>=high['end_exclusive']]
        self.assertEqual(low['start'],min(eligible,key=lambda r:(float(r['mean']),r['start']))['start'])
        for r in [high,low]:
            self.assertEqual(r['summary']['station_days'],84)
            result=read('case-'+r['name']+'.json')
            self.assertEqual(result['evidence_id'],r['evidence_id'])
            self.assertEqual(len(result['trend']),7)
