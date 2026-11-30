import json
import os
from pathlib import Path
import sys
import time

import pytest

from callcoach import subscription_provider as sp
from callcoach.provider_factory import Account, build_provider, read_account
from callcoach.providers import ProviderAuth, ProviderUnavailable


@pytest.mark.parametrize('provider', ['codex', 'gemini'])
def test_account_environment_is_private_and_never_inherits_keys(provider, tmp_path, monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'secret')
    monkeypatch.setenv('GEMINI_API_KEY', 'secret')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', '/other-account')
    env = sp.environment(provider, tmp_path, Path('/cli/bin/tool'))
    assert not any('KEY' in k or k == 'CLAUDE_CONFIG_DIR' for k in env)
    assert env['CODEX_HOME' if provider == 'codex' else 'GEMINI_HOME'] == str(tmp_path)
    assert env['PATH'].startswith('/cli/bin:')
    if provider == 'gemini':
        assert env['SSH_CONNECTION'] and env['AGY_ACP_FORCE_FILE_STORAGE'] == '1'


@pytest.mark.parametrize('provider', ['codex', 'gemini'])
def test_factory_preserves_existing_account_and_builds_new_provider(provider, tmp_path, monkeypatch):
    monkeypatch.setattr(sp, 'executable', lambda _: Path('/cli'))
    account, key = read_account({'CALLCOACH_PROVIDER': provider, 'CALLCOACH_ACCOUNT_DIR': str(tmp_path)})
    result = build_provider(account, key)
    assert result.name == provider and result.folder == tmp_path


def test_profile_does_not_overwrite_existing_settings(tmp_path):
    sp.prepare_profile('codex', tmp_path)
    assert '"file"' in (tmp_path / 'config.toml').read_text()
    (tmp_path / 'config.toml').write_text('custom')
    sp.prepare_profile('codex', tmp_path)
    assert (tmp_path / 'config.toml').read_text() == 'custom'
    assert tmp_path.stat().st_mode & 0o777 == 0o700


class FakeRpc:
    instances = []
    fail = False

    def __init__(self, argv, env, cwd):
        self.calls = []
        self.closed = False
        self.instances.append(self)

    def send(self, message):
        pass

    def request(self, method, params, deadline, on_event=lambda _: None):
        self.calls.append((method, params))
        if self.fail:
            raise ProviderAuth('sign in')
        if method == 'account/read':
            return {'account': {'type': 'chatgpt'}}
        if method == 'thread/start':
            return {'thread': {'id': 't'}, 'model': 'test-model'}
        if method == 'turn/start':
            on_event({'method': 'item/completed', 'params': {'item': {'type': 'agentMessage', 'text': '{"ok":true}'}}})
            on_event({'method': 'turn/completed', 'params': {'turn': {'status': 'completed'}}})
        if method == 'session/new':
            return {'sessionId': 's'}
        if method == 'session/prompt':
            on_event({'method': 'session/update', 'params': {'update': {'sessionUpdate': 'agent_message_chunk',
                      'content': {'type': 'text', 'text': '{"ok":true}'}}}})
            return {'stopReason': 'end_turn'}
        return {}

    def close(self):
        self.closed = True


@pytest.fixture
def fake(monkeypatch):
    FakeRpc.instances = []
    FakeRpc.fail = False
    monkeypatch.setattr(sp, 'Rpc', FakeRpc)
    monkeypatch.setattr(sp, 'executable', lambda _: Path('/cli'))
    return FakeRpc


@pytest.mark.parametrize('provider', ['codex', 'gemini'])
def test_prompt_image_and_schema_reach_official_runtime(provider, tmp_path, fake):
    p = sp.SubscriptionProvider(provider, tmp_path)
    result = p.look('system', 'question', b'image', 'image/png')
    assert result.data == '{"ok":true}'
    calls = dict(fake.instances[-1].calls)
    prompt = calls['turn/start']['input'] if provider == 'codex' else calls['session/prompt']['prompt']
    assert prompt[0]['text'].startswith('system') and prompt[1]['type'] == 'image'
    assert fake.instances[-1].closed
    p.prepare('prep', 'request', {'type': 'object'})
    calls = dict(fake.instances[-1].calls)
    prompt = calls['turn/start']['input'] if provider == 'codex' else calls['session/prompt']['prompt']
    assert '"type": "object"' in prompt[0]['text']


def test_live_context_is_bounded_and_failed_requests_do_not_enter_history(tmp_path, fake):
    p = sp.SubscriptionProvider('codex', tmp_path)
    p.open_call('system', {})
    for n in range(12):
        p.step(str(n))
    assert len(p.history) == 20
    before = list(p.history)
    fake.fail = True
    with pytest.raises(ProviderAuth):
        p.step('failed')
    assert p.history == before and fake.instances[-1].closed


def test_closed_provider_cannot_start_a_new_request(tmp_path, fake):
    p = sp.SubscriptionProvider('codex', tmp_path)
    p.close()
    with pytest.raises(ProviderUnavailable):
        p.check()
    assert not fake.instances


def test_rpc_timeout_and_close_reap_process(tmp_path):
    rpc = sp.Rpc([sys.executable, '-c', 'import time; time.sleep(10)'], dict(os.environ), str(tmp_path))
    try:
        with pytest.raises(ProviderUnavailable, match='timed out'):
            rpc.request('test', {}, time.monotonic() + .05)
    finally:
        rpc.close()
    assert rpc.proc.poll() is not None


def test_rpc_denies_permission_without_running_tools(tmp_path):
    script = '''import json, sys
request=json.loads(input())
print(json.dumps({'jsonrpc':'2.0','id':99,'method':'session/request_permission','params':{}}),flush=True)
reply=json.loads(input())
print(json.dumps({'id':request['id'],'result':reply}),flush=True)
'''
    rpc = sp.Rpc([sys.executable, '-c', script], dict(os.environ), str(tmp_path))
    try:
        result = rpc.request('test', {}, time.monotonic() + 2)
        assert result['result']['outcome']['outcome'] == 'cancelled'
    finally:
        rpc.close()
