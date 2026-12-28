"""Resolve only settings that Freehand 0.1.6 can pin on a fresh CLI session."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

PROVIDERS = ('openai-chat', 'openai-responses', 'anthropic', 'copilot')
EFFORTS = ('none', 'low', 'medium', 'high', 'xhigh', 'max')


def resolve(a, agent, session):
    # A model override replaces the agent's model block, not its role or policy.
    spec = {} if a.model is not None else agent.get('model', {})
    model = a.model if a.model is not None else spec.get('name')
    provider = a.provider if a.provider is not None else spec.get('provider')
    parent = {}
    if session:
        try:
            cfg = json.loads((Path(session) / 'config.json').read_text(encoding='utf-8'))
            if not isinstance(cfg, dict):
                raise ValueError()
            parent = cfg
        except (OSError, ValueError):
            if model is None or provider is None:
                raise ValueError('cannot read parent FREEHAND_SESSION/config.json; specify --model and --provider')
    if model is None:
        model = parent.get('model')
    if provider is None:
        provider = parent.get('provider')
    if not isinstance(model, str) or not model.strip():
        raise ValueError('cannot resolve model from parent session; specify --model and --provider')
    if provider not in PROVIDERS:
        raise ValueError('missing or unsupported provider; specify --provider: ' + ', '.join(PROVIDERS))

    # Never carry endpoint credentials across providers or changed addresses.
    route = parent if provider == parent.get('provider') else {}
    if spec.get('provider', provider) != provider:
        spec = {}
    base = route.get('api_base')
    key = route.get('api_key_env')
    effort = route.get('reasoning_effort') if model == route.get('model') else None
    for overrides in (spec, vars(a)):
        if overrides.get('api_base') is not None and overrides['api_base'] != base:
            base, key = overrides['api_base'], None
        if overrides.get('api_key_env') is not None:
            key = overrides['api_key_env']
        if overrides.get('effort') is not None:
            effort = overrides['effort']
    values = dict(model=model, provider=provider, effort=effort, api_base=base, api_key_env=key)
    for flag, value in values.items():
        if value is not None and (not isinstance(value, str) or not value.isprintable() or
                                  not value or value != value.strip() or value.startswith('-')):
            raise ValueError('invalid Freehand option: ' + flag)
    if effort is not None and effort not in EFFORTS:
        raise ValueError('unsupported reasoning effort: ' + ', '.join(EFFORTS))
    if provider == 'openai-chat' and not base:
        raise ValueError('openai-chat needs --api-base or a matching parent or agent endpoint')
    if base:
        url = urlsplit(base)
        if url.scheme not in ('http', 'https') or not url.hostname or url.username is not None or url.query or url.fragment:
            raise ValueError('expected HTTP(S) API URL without credentials; use --api-key-env')
    if key and not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*', key):
        raise ValueError('invalid --api-key-env variable name')
    return {k: v for k, v in values.items() if v is not None}


def verify(execution, home, sid, reported):
    """Use the fresh session's config, not the current connection or a transcript."""
    if not sid or not re.fullmatch(r'[A-Za-z0-9_-]+', sid):
        return 'Cannot verify Freehand session ID.'
    try:
        cfg = json.loads((home / 'sessions' / sid / 'config.json').read_text(encoding='utf-8'))
        if not isinstance(cfg, dict):
            raise ValueError()
    except (OSError, ValueError):
        return 'Cannot verify the selected model: missing or invalid Freehand session config.json.'
    actual = dict(provider=cfg.get('provider'), model=cfg.get('model'), effort=cfg.get('reasoning_effort'))
    if not all(isinstance(actual[k], str) for k in ('provider', 'model')):
        return 'Missing provider or model in Freehand session config.json.'
    if actual['effort'] is not None and not isinstance(actual['effort'], str):
        return 'Invalid reasoning effort in Freehand session config.json.'
    if reported is not None and reported != actual['model']:
        return 'Freehand result model differs from its session configuration.'
    extra = cfg.get('request_extra') or {}
    if actual['provider'] == 'openai-chat' and (not isinstance(extra, dict) or
                                                extra.get('model', actual['model']) != actual['model']):
        return 'Freehand request_extra overrides the selected model.'
    for key, value in actual.items():
        if execution.get(key) is not None and execution[key] != value:
            return f'Freehand did not select the requested {key}.'
    execution.update(actual, verified=True)
