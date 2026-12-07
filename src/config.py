"""Minimal .env loading without shell evaluation or credential output."""
import os
from pathlib import Path
from urllib.parse import urlparse
from .analytics import InputError

ENV_KEYS = {'LLM_API_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL', 'OLLAMA_MODEL'}


def load_env(path=None, environ=None):
    target = os.environ if environ is None else environ
    path = Path(path) if path else Path(__file__).resolve().parent.parent / '.env'
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('export '):
            line = line[7:].strip()
        if '=' not in line:
            continue
        key, value = line.split('=', 1)
        key, value = key.strip(), value.strip()
        if key not in ENV_KEYS:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        target.setdefault(key, value)


def api_config():
    values = {k: os.getenv(k, '').strip() for k in ['LLM_API_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL']}
    if not any(values.values()):
        return None
    missing = [k for k,v in values.items() if not v]
    if missing:
        raise InputError('LLM 配置未完成，请在本机 .env 填写：' + ', '.join(missing))
    base = values['LLM_API_BASE_URL'].rstrip('/')
    parsed = urlparse(base)
    if parsed.scheme not in ('https','http') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise InputError('LLM_API_BASE_URL 应为不含凭证、查询参数或片段的 HTTP(S) API 地址。')
    if parsed.scheme == 'http' and parsed.hostname not in ('localhost','127.0.0.1','::1'):
        raise InputError('远程 LLM API 请使用 HTTPS；HTTP 仅用于本机服务。')
    values['endpoint'] = base if base.endswith('/chat/completions') else base + '/chat/completions'
    return values


def parser_mode():
    try:
        config = api_config()
        if config:
            return 'API 模型：' + config['LLM_MODEL']
    except InputError:
        return 'LLM 配置未完成'
    model = os.getenv('OLLAMA_MODEL','').strip()
    return '本地 Ollama：' + model if model else '规则解析（未启用大模型）'
