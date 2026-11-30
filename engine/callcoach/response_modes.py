"""Per-feature response preferences, loaded at dispatch so a live change affects the next request."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import threading
import json

from callcoach.config import TOOLS_DIR
from callcoach.cards import load_json
from callcoach.providers import Result, ProviderUnavailable

DEFAULTS = {'questions': 'fast', 'terms': 'fast', 'translation': 'fast',
            'summary': 'smart', 'preparation': 'smart', 'details': 'fast'}


def preferences(path):
    try:
        value = json.loads(Path(path).read_text())
        return {k: value.get(k) if value.get(k) in ('fast', 'smart') else v for k, v in DEFAULTS.items()}
    except (OSError, ValueError, AttributeError):
        return dict(DEFAULTS)


class ModeProvider:
    """Separate clients per feature prevent a slow question blocking terms or translation."""
    def __init__(self, account, factory, path=TOOLS_DIR / 'response-modes.json'):
        self.name, self.folder = account.provider, account.folder
        self.factory, self.path = factory, path
        self.system, self.schema = '', None
        self.clients, self.opened = {}, set()
        self.lock = threading.RLock()
        self.closed = False
        self.models = {}
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='coach-live')
        self.manual_reply_window_s = 120.0

    @property
    def limit(self):
        with self.lock:
            values = [getattr(p, 'limit', 'ok') for p in self.clients.values()]
        return 'reached' if 'reached' in values else 'near' if 'near' in values else 'ok'

    def live_reply_window(self):
        return 45.0 if preferences(self.path)["questions"] == "smart" else 8.0

    def open_call(self, system, schema):
        self.system, self.schema = system, schema

    def _client(self, feature, mode):
        with self.lock:
            if self.closed:
                raise ProviderUnavailable('The account was closed')
            key = (feature, mode)
            if key not in self.clients:
                self.clients[key] = self.factory(mode)
            return self.clients[key]

    def _step(self, feature, mode, message):
        p = self._client(feature, mode)
        key = (feature, mode)
        if key not in self.opened:
            p.open_call(self.system, self.schema)
            self.opened.add(key)
        result = p.step(message)
        with self.lock:
            self.models[feature] = result.model
        return result

    def live_steps(self, message):
        modes = preferences(self.path)
        # One request when the settings match; split only when both sections are enabled.
        split = (modes['questions'] != modes['terms'] and 'ask on' in message
                 and 'terms on' in message and 'mode: forced_question' not in message)
        if not split:
            feature = 'questions' if 'ask on' in message else 'terms'
            yield self._step(feature, modes[feature], message)
            return
        jobs = {}
        jobs[self.pool.submit(self._step, 'questions', modes['questions'], message.replace('terms on', 'terms off'))] = 'questions'
        terms_message = message.replace('ask on', 'ask off').replace('now on', 'now off')
        jobs[self.pool.submit(self._step, 'terms', modes['terms'], terms_message)] = 'terms'
        error = None
        for job in as_completed(jobs):
            try:
                result = job.result()
                obj = load_json(result.data)
                if jobs[job] == 'terms':
                    obj = {'card': None, 'terms': obj.get('terms', []), 'goals': [], '_terms_only': True}
                else:
                    obj['terms'] = []
                yield Result(obj, result.usage, result.model)
            except Exception as exc:
                error = exc
        if error:
            raise error

    def step(self, message):
        # Callers needing a single reply (outside the live orchestrator).
        return self._step('questions', preferences(self.path)['questions'], message)

    def _call(self, method, feature, *args):
        mode = preferences(self.path)[feature]
        result = getattr(self._client(feature, mode), method)(*args)
        with self.lock:
            self.models[feature] = result.model
        return result

    def prepare(self, *args): return self._call('prepare', 'preparation', *args)
    def research(self, *args): return self._call('research', 'preparation', *args)
    def brief(self, *args): return self._call('brief', 'preparation', *args)
    def summarize(self, *args): return self._call('summarize', 'summary', *args)
    def recap(self, *args): return self._call('recap', 'summary', *args)
    def followup(self, *args): return self._call('followup', 'summary', *args)
    def translate(self, *args): return self._call('translate', 'translation', *args)
    def spot(self, *args): return self._call('spot', 'terms', *args)
    def explain(self, *args): return self._call('explain', 'details', *args)
    def look(self, *args): return self._call('look', 'details', *args)
    def check(self): return self._call('check', 'questions')

    def response_status(self):
        with self.lock:
            timings = [getattr(p, 'last_timing', {}) for p in self.clients.values()]
            latest = max(timings, key=lambda t: t.get('at', 0), default={})
            return {'ai_models': dict(self.models),
                    **({'ai_setup_seconds': latest['setup_s'], 'ai_response_seconds': latest['response_s']}
                       if latest else {})}

    def take_notes(self):
        with self.lock:
            clients = list(self.clients.values())
        return [note for p in clients for note in p.take_notes()]

    def close(self):
        with self.lock:
            self.closed = True
            clients = list(self.clients.values())
        for p in clients:
            p.close()
        self.pool.shutdown(wait=False, cancel_futures=True)
