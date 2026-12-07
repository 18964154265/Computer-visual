"""Rebuild official data and public assets; never copies local credentials."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from scripts.audit_dataset import download
from src.data import ARCHIVE, DB, prepare

EXPECTED_ARCHIVE = 'b04da438b2f331ac0ffd45aebdfec0d20d2367feb5f6948c4b1f7ce1191e33c4'


def main():
    if not ARCHIVE.exists():download(ARCHIVE)
    if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()!=EXPECTED_ARCHIVE:
        raise SystemExit('Official archive fingerprint mismatch; refusing deployment.')
    meta = prepare()
    if meta['rows']!=420768 or len(meta['stations'])!=12:
        raise SystemExit('Unexpected dataset scope.')
    destination = ROOT/'public'
    destination.mkdir(exist_ok=True)
    for name in ['index.html','app.js','style.css']:
        shutil.copyfile(ROOT/'web'/name,destination/name)
    (destination/'assets').mkdir(exist_ok=True)
    shutil.copyfile(ROOT/'node_modules/echarts/dist/echarts.min.js',destination/'assets/echarts.min.js')
    shutil.copyfile(ROOT/'node_modules/echarts/LICENSE',destination/'assets/ECHARTS-LICENSE.txt')
    from src.analytics import Engine
    manifest = {'source':meta['source'],'license':meta['license'],'rows':meta['rows'],
                'stations':len(meta['stations']),'archive_sha256':EXPECTED_ARCHIVE,
                'engine_sha256':Engine().version,'mode':'public deterministic rules; no LLM credentials',
                'git_revision':os.getenv('VERCEL_GIT_COMMIT_SHA'),
                'server_sha256':hashlib.sha256(b''.join((ROOT/name).read_bytes()
                    for name in ['src/server.py','src/cloud.py','api/index.py'])).hexdigest()}
    (destination/'data-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print('Built static assets and verified SQLite:',DB.stat().st_size,'bytes; source rows:',meta['rows'])


if __name__=='__main__':main()
