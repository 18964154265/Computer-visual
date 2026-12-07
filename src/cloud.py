"""Stateless evidence for read-only serverless deployments; no remote credentials."""
import hashlib
import json
from .analytics import InputError


def result_digest(result):
    return hashlib.sha256(json.dumps({k:v for k,v in result.items() if k!='result_sha256'},
        ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode()).hexdigest()


def cloud_result(engine, plan, evidence_id=None):
    result = engine.analyze(plan, save=False)
    if evidence_id is not None and result['evidence_id'] != evidence_id:
        raise InputError('证据编号与查询计划、数据或计算版本不匹配。')
    result['result_sha256'] = result_digest(result)
    return result


def cloud_replay(engine, manifest):
    if manifest.get('dataset_sha256') != engine.meta['archive_sha256'] or manifest.get('engine_sha256') != engine.version:
        raise InputError('快照的数据或算法版本与当前环境不同，不能声称重跑一致。')
    if not isinstance(manifest.get('plan'),dict) or not isinstance(manifest.get('result_sha256'),str):
        raise InputError('线上重跑需要原答案的计划与结果指纹，请从当前证据面板操作。')
    result = cloud_result(engine, manifest['plan'], manifest.get('id',''))
    return {'consistent':result['result_sha256']==manifest['result_sha256'],
            'evidence_id':result['evidence_id'],'summary':result['summary']}
