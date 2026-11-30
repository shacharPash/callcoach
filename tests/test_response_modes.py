import json
import threading
from types import SimpleNamespace

import pytest

from callcoach.response_modes import DEFAULTS, ModeProvider, preferences
from callcoach.providers import Result, Usage, ProviderUnavailable


class Client:
    def __init__(self, mode):
        self.mode, self.closed = mode, False
        self.calls = []
    def open_call(self, *args): self.calls.append(('open', args))
    def step(self, message):
        self.calls.append(('step', message))
        return Result({'card': {'kind': 'question', 'text': 'why'}, 'terms': [{'term': 'API'}]}, Usage(requests=1), self.mode)
    def translate(self, *args): return Result('text', Usage(requests=1), self.mode)
    summarize = translate
    def take_notes(self): return []
    def close(self): self.closed = True


def make(tmp_path, factory=Client):
    path = tmp_path / 'modes.json'
    p = ModeProvider(SimpleNamespace(provider='gemini', folder=tmp_path), factory, path)
    p.open_call('system', {})
    return p, path


def test_defaults_invalid_values_and_corrupt_settings(tmp_path):
    path = tmp_path / 'modes.json'
    assert preferences(path) == DEFAULTS
    path.write_text('{"questions":"smart","terms":"bad","unknown":"smart"}')
    assert preferences(path)['questions'] == 'smart'
    assert preferences(path)['terms'] == 'fast'
    path.write_text('[]')
    assert preferences(path) == DEFAULTS


def test_change_applies_next_request_and_does_not_reopen_same_client(tmp_path):
    p, path = make(tmp_path)
    try:
        assert list(p.live_steps('sections: ask on, terms on'))[0].model == 'fast'
        list(p.live_steps('sections: ask on, terms on'))
        assert len([c for c in p.clients[('questions', 'fast')].calls if c[0] == 'open']) == 1
        path.write_text('{"questions":"smart","terms":"smart"}')
        assert list(p.live_steps('sections: ask on, terms on'))[0].model == 'smart'
        assert p.translate('s', 'm').model == 'fast'
        assert p.summarize('s', 'm').model == 'smart'
    finally: p.close()
    assert all(c.closed for c in p.clients.values())
    with pytest.raises(ProviderUnavailable): p.check()


def test_fast_terms_arrive_before_slow_questions_and_have_no_question_side_effects(tmp_path):
    release = threading.Event()
    class Slow(Client):
        def step(self, message):
            if self.mode == 'smart':
                assert release.wait(3)
            return super().step(message)
    p, path = make(tmp_path, Slow)
    path.write_text('{"questions":"smart","terms":"fast"}')
    try:
        responses = p.live_steps('sections: ask on, terms on, now on')
        first = next(responses)
        assert first.model == 'fast' and first.data['card'] is None and first.data['terms']
        release.set()
        second = next(responses)
        assert second.model == 'smart' and second.data['terms'] == []
        assert list(responses) == []
    finally:
        release.set()
        p.close()
