import array
import json
import os

import pytest

from callcoach import final
from callcoach.config import RATE, SAMPLE_BYTES
from callcoach.final import detected_runs, echo_free, final_pass, join, pieces, skipped

STARTED = 1000.0


def note(kind, **fields):
    return json.dumps({"type": "note", "t": 1.0, "kind": kind, **fields})


def line(n, channel, lang, text, start, end):
    return {"kind": "line", "id": n, "segment_id": n, "channel": channel, "lang": lang, "text": text,
            "t_start": STARTED + start, "speech_end": STARTED + end, "line_ready": STARTED + end + 1}


def make_call(tmp_path, entries, aec=("on",), meta=None, terms=None):
    folder = tmp_path / "data" / "calls" / "2026-11-25_1430_call"
    folder.mkdir(parents=True)
    (folder / "call.m4a").write_bytes(b"audio")
    (folder / "meta.json").write_text(json.dumps({"started": STARTED, **(meta or {})}))
    (folder / "events.log").write_text("\n".join([note("mic", source="helper")] + [note("aec", state=s) for s in aec]) + "\n")
    (folder / "lines.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries))
    if terms is not None:
        (folder / "terms.json").write_text(json.dumps([{"term": t} for t in terms]))
    return folder


class Client:
    def __init__(self, servers, lang):
        self.servers, self.lang = servers, lang

    def segments(self, pcm, lang, prompt=""):
        self.servers.asked.append((self.lang, len(pcm) / SAMPLE_BYTES / RATE, prompt))
        return self.servers.answers.pop(0)


class Servers:
    def __init__(self, *answers, fail=None):
        self.answers = list(answers)
        self.asked, self.stops, self.fail = [], 0, fail

    def client(self, lang, timeout):
        if self.fail:
            raise self.fail
        return Client(self, lang)

    def stop(self):
        self.stops += 1


def silence(seconds):
    return lambda audio, index: bytes(int(seconds * RATE) * SAMPLE_BYTES)


def lines_of(folder):
    return [json.loads(l) for l in (folder / "lines.jsonl").read_text().splitlines()]


def loud_audio(seconds):
    """PCM loud enough everywhere to be asked about."""
    return array.array("h", [3000, -3000] * (int(seconds * RATE) // 2)).tobytes()


def checker(answers):
    """A language check that answers each window in turn and counts how often it was asked."""
    asked = []

    def detect(chunk):
        asked.append(len(chunk))
        return answers[len(asked) - 1]
    detect.asked = asked
    return detect


HE, EN = {"he": 0.95, "en": 0.03}, {"en": 0.9, "he": 0.05}


def test_every_window_of_a_side_is_checked_in_turn_and_a_hebrew_call_is_one_stretch():
    detect = checker([HE, HE, {"en": 0.6, "he": 0.3}, HE])
    assert detected_runs(loud_audio(120), 120.0, detect, "he") == [(0.0, 120.0, "he")]
    assert detect.asked == [int(30 * RATE) * SAMPLE_BYTES] * 4


def test_one_window_heard_as_english_stays_in_the_language_of_the_side():
    assert detected_runs(loud_audio(150), 150.0, checker([HE, HE, EN, HE, HE]), "he") == [(0.0, 150.0, "he")]


def test_two_sure_windows_in_a_row_make_a_stretch_in_the_other_language():
    runs = detected_runs(loud_audio(180), 180.0, checker([HE, HE, EN, EN, HE, HE]), "he")
    assert runs == [(0.0, 60.0, "he"), (60.0, 120.0, "en"), (120.0, 180.0, "he")]


def test_unsure_windows_do_not_switch():
    unsure = {"en": 0.7, "he": 0.2}
    assert detected_runs(loud_audio(120), 120.0, checker([HE, unsure, unsure, HE]), "he") == [(0.0, 120.0, "he")]


def test_a_quiet_or_unsure_window_after_one_sure_window_is_not_a_second_one():
    unsure = {"en": 0.7, "he": 0.2}
    assert detected_runs(loud_audio(150), 150.0, checker([HE, HE, EN, unsure, HE]), "he") == [(0.0, 150.0, "he")]
    pcm = loud_audio(90)[:int(60 * RATE) * SAMPLE_BYTES] + bytes(int(30 * RATE) * SAMPLE_BYTES)
    pcm += loud_audio(30)
    assert detected_runs(pcm, 120.0, checker([HE, EN, HE]), "he") == [(0.0, 120.0, "he")]


def test_two_sure_windows_with_a_quiet_one_between_them_still_switch():
    pcm = loud_audio(60) + bytes(int(30 * RATE) * SAMPLE_BYTES) + loud_audio(60)
    runs = detected_runs(pcm, 150.0, checker([HE, EN, EN, HE]), "he")
    assert runs == [(0.0, 30.0, "he"), (30.0, 120.0, "en"), (120.0, 150.0, "he")]


def test_the_side_takes_the_language_most_windows_were_in():
    assert detected_runs(loud_audio(120), 120.0, checker([EN, EN, EN, HE]), "he") == [(0.0, 120.0, "en")]


def test_quiet_windows_are_not_asked_and_a_side_with_no_answer_keeps_its_default():
    detect = checker([])
    assert detected_runs(bytes(int(90 * RATE) * SAMPLE_BYTES), 90.0, detect, "en") == [(0.0, 90.0, "en")]
    assert detect.asked == []
    assert detected_runs(loud_audio(60), 60.0, lambda chunk: None, "he") == [(0.0, 60.0, "he")]


def test_the_last_short_bit_joins_the_window_before_it():
    assert detected_runs(loud_audio(63), 63.0, checker([HE, HE]), "he") == [(0.0, 63.0, "he")]


def test_a_live_line_the_final_pass_missed_is_dropped_when_heard_in_another_language():
    lines = [line(1, "them", "en", "Ket Kerem, Kerem Lerauter.", 5, 8), line(2, "them", "he", "אז מה אתם אומרים על זה", 20, 23)]
    kept = skipped(lines, [], STARTED, {"them": [(0.0, 60.0, "he")]})
    assert [t for *_, t in kept] == ["אז מה אתם אומרים על זה"]


def test_a_side_is_sent_turn_by_turn_with_a_little_audio_around_each():
    spans = [(2, 5), (5.5, 9), (20, 24), (24.5, 30), (31, 40), (60, 62)]
    assert pieces([(0.0, 50.0, "he"), (50.0, 70.0, "en")], spans, longest=20) == [
        (1.0, 10.0, "he"), (19.0, 30.5, "he"), (30.5, 41.0, "he"), (59.0, 63.0, "en")]
    assert pieces([(0.0, 500.0, "en")], []) == []


def test_lines_of_one_speaker_that_follow_each_other_are_one_line():
    got = join([(5.0, 7.0, "them", "he", "כן"), (0.0, 2.0, "me", "he", "שלום"), (2.5, 4.0, "me", "he", "מה נשמע"),
                (7.5, 9.0, "them", "en", "sure"), (30.0, 31.0, "them", "en", "bye")])
    assert got == [(0.0, 4.0, "me", "he", "שלום מה נשמע"), (5.0, 7.0, "them", "he", "כן"),
                   (7.5, 9.0, "them", "en", "sure"), (30.0, 31.0, "them", "en", "bye")]


@pytest.mark.parametrize("states, free", [(("on",), True), (("on", "headphones", "on"), True),
                                          (("on", "stopped"), False), (("on", "headphones", "stopped"), False),
                                          (("off",), False), (("unavailable",), False), ((), False)])
def test_only_a_call_whose_echo_canceller_ran_to_the_end_is_free_of_echo(tmp_path, states, free):
    assert echo_free(make_call(tmp_path, [], aec=states)) is free


def test_the_final_lines_replace_the_live_ones_and_keep_the_marks(tmp_path):
    live = [line(1, "me", "he", "שלום מה", 1, 2), {"kind": "bookmark", "t": STARTED + 3},
            line(2, "me", "he", "נשמע", 2.2, 3), line(3, "them", "he", "הכל טוב", 4, 6),
            {"kind": "hearing", "on": False, "t": STARTED + 7}]
    folder = make_call(tmp_path, live, meta={"glossary": ["Okta"]}, terms=["Acme", "Okta"])
    servers = Servers([(1.0, 3.0, "שלום מה נשמע"), (2.5, 3.9, "הכל טוב ואצלך")], [(1.0, 3.0, "הכל טוב ואצלך")])
    result = final_pass(folder, folder.parents[1], servers=servers, read_channel=silence(10), busy=lambda: False)
    assert result.ok and result.lines == 2
    rows = lines_of(folder)
    assert [r["kind"] for r in rows] == ["bookmark", "hearing", "line", "line"]
    got = [(r["channel"], r["text"], r["t_start"], r["speech_end"]) for r in rows if r["kind"] == "line"]
    assert got == [("me", "שלום מה נשמע", 1001.0, 1003.0), ("them", "הכל טוב ואצלך", 1004.0, 1006.0)]
    assert [json.loads(l) for l in (folder / "lines.live.jsonl").read_text().splitlines()] == live
    assert [(lang, secs) for lang, secs, _ in servers.asked] == [("he", 4.0), ("he", 4.0)]
    assert {prompt for *_, prompt in servers.asked} == {"Okta, Acme"} and servers.stops >= 1
    assert json.loads((folder / "meta.json").read_text())["final_transcript"]["lines"] == 2


def test_my_line_that_only_repeats_the_other_side_is_dropped_and_a_short_answer_is_kept(tmp_path):
    folder = make_call(tmp_path, [line(1, "me", "he", "כן", 1, 2), line(2, "them", "he", "נשלח את זה ביום ראשון", 1, 3)])
    servers = Servers([(1.2, 3.1, "נשלח את זה ביום ראשון"), (8.0, 8.5, "כן")], [(1.0, 3.0, "נשלח את זה ביום ראשון")])
    assert final_pass(folder, folder.parents[1], servers=servers, read_channel=silence(10), busy=lambda: False).ok
    assert [(r["channel"], r["text"]) for r in lines_of(folder)] == [("them", "נשלח את זה ביום ראשון"), ("me", "כן")]


def test_while_they_talk_my_line_stays_only_where_the_live_pass_heard_me(tmp_path):
    live = [line(1, "me", "he", "רגע אני שואל", 20, 22), line(2, "them", "en", "we ship on monday", 1, 30)]
    folder = make_call(tmp_path, live)
    servers = Servers([(1.0, 30.0, "we ship on monday and then the rest")],
                      [(5.0, 7.0, "they ship something"), (20.5, 22.5, "רגע אני שואל משהו"), (40.0, 41.0, "תודה")])
    assert final_pass(folder, folder.parents[1], servers=servers, read_channel=silence(50), busy=lambda: False).ok
    assert [(r["channel"], r["text"]) for r in lines_of(folder)] == [
        ("them", "we ship on monday and then the rest"), ("me", "רגע אני שואל משהו"), ("me", "תודה")]


def test_a_live_sentence_the_final_pass_did_not_hear_stays_and_a_short_one_does_not():
    lines = [line(1, "me", "he", "האמת שזה לא נכון בכלל", 10, 14), line(2, "me", "he", "כן כן", 16, 17),
             line(3, "them", "he", "אז נדבר על זה מחר", 20, 22), line(4, "me", "he", "שלום לכולם מה נשמע", 1, 3),
             line(5, "me", "he", "ואחר כך נראה מה קורה", 30, 33)]
    segments = [(0.5, 9.0, "me", "he", "שלום לכולם מה שלומכם"), (20.0, 22.0, "them", "he", "אז נדבר מחר"),
                (29.0, 34.0, "me", "he", "ואז נראה")]
    assert final.skipped(lines, segments, STARTED) == [(10.0, 14.0, "me", "he", "האמת שזה לא נכון בכלל")]


def test_a_run_again_starts_from_the_live_lines(tmp_path):
    folder = make_call(tmp_path, [line(1, "them", "en", "hello there", 1, 2)])
    for text in ("hello there friend", "hello there again"):
        servers = Servers([(1.0, 2.0, text)])
        assert final_pass(folder, folder.parents[1], servers=servers, read_channel=silence(5), busy=lambda: False).ok
    assert [r["text"] for r in lines_of(folder)] == ["hello there again"]
    assert [json.loads(l)["text"] for l in (folder / "lines.live.jsonl").read_text().splitlines()] == ["hello there"]


def test_it_waits_while_another_call_records(tmp_path):
    folder = make_call(tmp_path, [line(1, "them", "en", "hello", 1, 2)])
    waits, busy = [], iter([True, True, False, False])
    servers = Servers([(1.0, 2.0, "hello")])
    assert final_pass(folder, folder.parents[1], servers=servers, read_channel=silence(5), busy=lambda: next(busy),
                      sleep=waits.append).ok
    assert waits == [final.WAIT_S, final.WAIT_S] and servers.stops >= 2


def test_a_failure_leaves_the_call_as_it_was(tmp_path):
    live = [line(1, "them", "en", "hello", 1, 2)]
    folder = make_call(tmp_path, live)
    before = (folder / "lines.jsonl").read_text()
    result = final_pass(folder, folder.parents[1], servers=Servers(fail=RuntimeError("no server")),
                        read_channel=silence(5), busy=lambda: False)
    assert not result.ok and "no server" in result.reason
    assert (folder / "lines.jsonl").read_text() == before and not (folder / "lines.live.jsonl").exists()


def test_a_call_with_echo_in_the_mic_or_no_speech_found_keeps_its_live_lines(tmp_path):
    folder = make_call(tmp_path, [line(1, "them", "en", "hello", 1, 2)], aec=("off",))
    before = (folder / "lines.jsonl").read_text()
    assert not final_pass(folder, folder.parents[1], servers=Servers(), read_channel=silence(5), busy=lambda: False).ok
    other = make_call(tmp_path / "b", [line(1, "them", "en", "hello", 1, 2)])
    assert not final_pass(other, other.parents[1], servers=Servers([], []), read_channel=silence(5),
                          busy=lambda: False).ok
    assert (folder / "lines.jsonl").read_text() == before == (other / "lines.jsonl").read_text()


def test_a_final_pass_started_after_a_call_leaves_a_mark_with_its_process(tmp_path, monkeypatch):
    class Started:
        pid = 4242

    monkeypatch.setattr(final.subprocess, "Popen", lambda *a, **k: Started())
    monkeypatch.setattr(final, "process_start", lambda pid: f"started {pid}")
    run = tmp_path / "run"
    final.spawn(tmp_path / "call", tmp_path, run_dir=run)
    assert json.loads((run / "final-4242.json").read_text()) == {"pid": 4242, "start": "started 4242",
                                                                "call": str(tmp_path / "call")}


def test_the_final_pass_takes_its_mark_away_when_it_ends_even_when_it_fails(tmp_path, monkeypatch):
    run = tmp_path / "run"
    mark = run / f"final-{os.getpid()}.json"
    seen = []

    def fails(folder, data):
        seen.append(mark.exists())
        raise RuntimeError("whisper fell")

    monkeypatch.setattr(final, "process_start", lambda pid: "started")
    monkeypatch.setattr(final, "final_pass", fails)
    with pytest.raises(RuntimeError):
        final.finish_call(tmp_path / "call", tmp_path, run_dir=run)
    assert seen == [True] and not mark.exists()


def test_a_mark_that_cannot_be_written_leaves_the_final_pass_as_it_was(tmp_path, monkeypatch):
    blocked = tmp_path / "file"
    blocked.write_text("not a folder")
    monkeypatch.setattr(final, "final_pass", lambda folder, data: final.FinalResult(True, lines=3))
    monkeypatch.setattr(final, "process_start", lambda pid: "started")
    for name in ("render", "export_and_mark"):
        monkeypatch.setattr(f"callcoach.{'store' if name == 'render' else 'export'}.{name}", lambda *a, **k: None)
    assert final.finish_call(tmp_path / "call", tmp_path, run_dir=blocked / "run") == final.FinalResult(True, lines=3)
