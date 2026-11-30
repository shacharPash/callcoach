"""The final transcript of a finished call: each turn of each side of call.m4a transcribed again whole once the call
is over, with the call's names and terms as the prompt. Whisper then hears a turn's sentences together, rather than in
the live pieces of about 8 s, so a word cut at the edge of a piece comes out whole, and lines of one speaker that
follow each other are joined into one. A turn is at most one Whisper window (PIECE_S): in a longer piece Whisper
sometimes skips a sentence.

The live lines stay in lines.live.jsonl. lines.jsonl gets the final ones beside the call's marks and notes, so the call
page, transcript.md, a summary or follow-up written later and the copy for the export folder all read them. Each stretch
of a side gets its language from Whisper's large model, asked about every WINDOW_S of it in turn, as CallRec does: the
live pass tells the language from far shorter pieces with a small model and gets it wrong too often. It runs in a process of its own after the call, waits while another call is recording, and
changes nothing when it fails. A call whose mic still had the other side in it (no echo cancellation) keeps its live
lines, which were checked for echo as they came. Where the other side was talking, a line of mine is kept only where the
live pass heard me too, so echo that the live checks dropped stays out. A live line of LANG_WORDS words or more where
the final pass found nothing on its side stays as it was."""
from __future__ import annotations

import array
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from callcoach.config import RATE, RUN_DIR, SAMPLE_BYTES, model_path, tool
from callcoach.data import CHANNELS, ME, THEM, Line
from callcoach.recorder import process_start
from callcoach.textfilter import clean, repeats
from callcoach.transcriber import glossary_prompt

LIVE_NAME = "lines.live.jsonl"
PIECE_S = 28.0  # one Whisper window at most, so it never skips ahead inside a piece
TURN_GAP_S = 1.5  # live lines of one side closer than this are one turn
PAD_S = 1.0  # audio around a turn, no further than halfway to the next one
JOIN_GAP_S = 2.0  # lines of one speaker this close, with nobody between, are one line
JOIN_MAX_S = 40.0
ECHO_WINDOW_S = 2.0
LIVE_NEAR_S = 1.0  # a line of mine this close to one of my live lines was heard live too
LANG_WORDS = 4  # a shorter live line ("Thank you.", "Mm-hmm") is too short to tell its language
WAIT_S = 20.0
WINDOW_S = 30.0  # what Whisper hears at once, so each language check uses all of it
SURE = 0.8  # a window in another language than the side's counts only this sure, and only two in a row
QUIET = 0.003  # a window no louder than this (RMS of full scale) has nobody talking in it and is not asked


@dataclass(frozen=True)
class FinalResult:
    ok: bool
    lines: int = 0
    reason: str = ""


def echo_free(folder: Path) -> bool:
    """Whether the mic of this call was free of the other side: CallCoach's echo canceller ran to the end of it
    (events.log notes when it starts and when it stops). Stretches on headphones, where it lets the mic through as it
    came, had no echo to remove."""
    try:
        text = (folder / "events.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    states = []
    for raw in text.splitlines():
        if '"aec"' in raw:
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "note" and event.get("kind") == "aec":
                states.append(event.get("state"))
    return "on" in states and "stopped" not in states


def read_entries(path: Path) -> list[dict]:
    entries = []
    for raw in path.read_text(encoding="utf-8", errors="replace").split("\n"):
        try:
            entries.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return entries


def most_words(lines: list[dict], default: str) -> str:
    """The language most of the lines' words were in."""
    words: dict[str, int] = {}
    for e in lines:
        words[e["lang"]] = words.get(e["lang"], 0) + len(e["text"].split())
    return max(sorted(words), key=words.get) if words else default


def loud(pcm: bytes) -> bool:
    a = array.array("h")
    a.frombytes(pcm[:len(pcm) // 2 * 2])
    xs = a[::8]
    return bool(xs) and (sum(x * x for x in xs) / len(xs)) ** 0.5 / 32768 > QUIET


def detected_runs(pcm: bytes, duration: float, detect: Callable[[bytes], dict[str, float] | None],
                  default: str) -> list[tuple[float, float, str]]:
    """One side's stretches of one language, from Whisper's language check on each WINDOW_S of its audio in turn.
    The side's language is the one most windows were in; a window counts for the other one only when Whisper is
    SURE of it, and only two such windows in a row make a stretch in it. A quiet window, or one in a language other
    than Hebrew or English, takes the language before it."""
    starts = [i * WINDOW_S for i in range(int(duration // WINDOW_S) + 1) if i * WINDOW_S < duration - 5] or [0.0]
    votes: list[tuple[str | None, float]] = []
    for i, st in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else duration
        chunk = pcm[int(st * RATE) * SAMPLE_BYTES:int(min(end, st + WINDOW_S) * RATE) * SAMPLE_BYTES]
        probs = detect(chunk) if loud(chunk) else None
        lang = max(probs, key=probs.get) if probs else None
        votes.append((lang, probs[lang]) if lang in ("he", "en") else (None, 0.0))
    counted = [lang for lang, _ in votes if lang]
    main = max(("he", "en"), key=lambda l: (counted.count(l), l == default)) if counted else default
    heard = [lang if lang and (lang == main or p >= SURE) else None for lang, p in votes]
    labels = list(heard)
    for i, lang in enumerate(labels):
        if lang is None:
            labels[i] = labels[i - 1] if i else main
    i = 0
    while i < len(labels):
        j = i
        while j < len(labels) and labels[j] == labels[i]:
            j += 1
        if labels[i] != main and heard[i:j].count(labels[i]) < 2:  # a quiet or unsure window it took is no second
            labels[i:j] = [main] * (j - i)
        i = j
    out: list[list] = []
    for i, (st, lang) in enumerate(zip(starts, labels)):
        end = starts[i + 1] if i + 1 < len(starts) else duration
        if out and out[-1][2] == lang:
            out[-1][1] = end
        else:
            out.append([st, end, lang])
    return [(a, b, lang) for a, b, lang in out if b > a]


def lang_at(stretches: list[tuple[float, float, str]], t: float) -> str | None:
    return next((lang for a, b, lang in stretches if a <= t < b), stretches[-1][2] if stretches else None)


def pieces(stretches: list[tuple[float, float, str]], spans: list[tuple[float, float]],
           longest: float = PIECE_S) -> list[tuple[float, float, str]]:
    """The turns of one side, from its live lines: lines with less than TURN_GAP_S between them, cut at their widest
    silence to `longest` at most, with PAD_S of audio around each. Whisper hears each turn whole, not in the live
    pieces of about 8 s; a stretch with no live line has nothing to send."""
    out = []
    for a, b, lang in stretches:
        groups: list[list[tuple[float, float]]] = []
        for s, e in sorted(x for x in spans if a <= (x[0] + x[1]) / 2 < b):
            if groups and s - groups[-1][-1][1] < TURN_GAP_S:
                groups[-1].append((s, e))
            else:
                groups.append([(s, e)])
        turns = [t for g in groups for t in _split(g, longest - 2 * PAD_S)]
        for i, (s, e) in enumerate(turns):
            lo = max(a, s - PAD_S, (turns[i - 1][1] + s) / 2 if i else a)
            hi = min(b, e + PAD_S, (e + turns[i + 1][0]) / 2 if i + 1 < len(turns) else b)
            out.append((lo, hi, lang))
    return out


def _split(group: list[tuple[float, float]], longest: float) -> list[tuple[float, float]]:
    if group[-1][1] - group[0][0] <= longest or len(group) == 1:
        return [(group[0][0], group[-1][1])]
    cut = max(range(1, len(group)), key=lambda k: group[k][0] - group[k - 1][1])
    return _split(group[:cut], longest) + _split(group[cut:], longest)


def channel_pcm(audio: Path, index: int) -> bytes:
    proc = subprocess.run([tool("ffmpeg"), "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(audio),
                           "-af", f"pan=mono|c0=c{index}", "-ar", str(RATE), "-f", "s16le", "pipe:1"],
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=600, start_new_session=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg could not read {audio.name}: {proc.stderr.decode(errors='replace')[-300:]}")
    return proc.stdout


def join(segments: list[tuple[float, float, str, str, str]]) -> list[tuple[float, float, str, str, str]]:
    """(start, end, channel, lang, text) in time order, with lines of one speaker in one language that follow each
    other closely made one."""
    out: list[list] = []
    for start, end, channel, lang, text in sorted(segments):
        last = out[-1] if out else None
        if (last and last[2] == channel and last[3] == lang and start - last[1] <= JOIN_GAP_S
                and end - last[0] <= JOIN_MAX_S):
            last[1] = max(last[1], end)
            last[4] = f"{last[4]} {text}"
        else:
            out.append([start, end, channel, lang, text])
    return [tuple(x) for x in out]


def other_call_recording(data: Path, folder: Path) -> bool:
    from callcoach.recorder import recording_in_progress

    calls = data / "calls"
    recent = sorted((p for p in calls.iterdir() if p.is_dir() and p != folder), reverse=True)[:3] if calls.exists() else []
    return any(recording_in_progress(p) for p in recent)


class Servers:
    """One whisper server at a time, for the language of the piece at hand; stopped while another call records."""

    def __init__(self, log_dir: Path):
        self.log_dir = log_dir
        self.server = None
        self.lang = None

    def client(self, lang: str, timeout: float):
        from callcoach.whisper import WhisperClient, WhisperServer

        if self.lang != lang:
            self.stop()
            self.server = WhisperServer(f"final-{lang}", model_path(lang), binary=tool("whisper-server"), lang=lang,
                                        vad_model=model_path("vad"), log_dir=self.log_dir, run_dir=RUN_DIR)
            self.server.start()
            self.server.wait_ready()
            self.lang = lang
        return WhisperClient(self.server.url, timeout=timeout)

    def detector(self, timeout: float = 120.0):
        """The large multilingual model with no language set, for language checks."""
        from callcoach.whisper import WhisperClient, WhisperServer

        if self.lang != "detect":
            self.stop()
            self.server = WhisperServer("final-detect", model_path("en"), binary=tool("whisper-server"),
                                        log_dir=self.log_dir, run_dir=RUN_DIR)
            self.server.start()
            self.server.wait_ready()
            self.lang = "detect"
        return WhisperClient(self.server.url, timeout=timeout)

    def stop(self) -> None:
        if self.server:
            self.server.stop()
        self.server, self.lang = None, None


def final_pass(folder: Path, data: Path, *, servers=None, read_channel: Callable[[Path, int], bytes] = channel_pcm,
               busy: Callable[[], bool] | None = None, sleep: Callable[[float], None] = time.sleep,
               clock: Callable[[], float] = time.time) -> FinalResult:
    """Replaces the call's live lines with the final ones; returns how it went and leaves the call as it was when
    anything fails."""
    from callcoach.store import started_at, update_meta

    audio, live, current = folder / "call.m4a", folder / LIVE_NAME, folder / "lines.jsonl"
    if not audio.exists() or not (live.exists() or current.exists()):
        return FinalResult(False, reason="the call has no recording or no lines")
    if not echo_free(folder):
        return FinalResult(False, reason="the mic was not free of the other side's voice")
    entries = read_entries(live if live.exists() else current)
    lines = [e for e in entries if e.get("kind") == "line"]
    started = started_at(folder)
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    terms = list(meta.get("glossary") or [])
    try:
        terms += [t["term"] for t in json.loads((folder / "terms.json").read_text(encoding="utf-8")) if t.get("term")]
    except (OSError, ValueError, TypeError, KeyError):
        pass
    glossary = tuple(dict.fromkeys(terms))
    prompt = glossary_prompt(glossary)
    default = most_words(lines, "he")
    busy = busy or (lambda: other_call_recording(data, folder))
    servers = servers or Servers(folder / "logs")
    t0 = clock()
    segments = []
    stretches: dict[str, list[tuple[float, float, str]]] = {}
    try:
        work = []
        for index, channel in enumerate(CHANNELS):
            pcm = read_channel(audio, index)
            duration = len(pcm) / SAMPLE_BYTES / RATE
            mine = [e for e in lines if e.get("channel") == channel]
            spans = [(e["t_start"] - started, e["speech_end"] - started) for e in mine]
            stretches[channel] = detected_runs(pcm, duration, lambda chunk: detect_with(servers, chunk, busy, sleep),
                                               most_words(mine, default))
            work += [(lang, a, b, channel, pcm) for a, b, lang in pieces(stretches[channel], spans)]
        for lang, a, b, channel, pcm in sorted(work, key=lambda w: (w[0] != default, w[0], w[3], w[1])):
            while busy():
                servers.stop()
                sleep(WAIT_S)
            chunk = pcm[int(a * RATE) * SAMPLE_BYTES:int(b * RATE) * SAMPLE_BYTES]
            client = servers.client(lang, timeout=max(120.0, b - a))
            for start, end, text in client.segments(chunk, lang, prompt=prompt):
                text = clean(text, glossary)
                if text:
                    segments.append((a + start, a + end, channel, lang, text))
    except Exception as e:
        return FinalResult(False, reason=f"{type(e).__name__}: {e}"[:300])
    finally:
        servers.stop()
    theirs = [(s, e, t) for s, e, ch, _, t in segments if ch == THEM]
    heard = [(e["t_start"] - started, e["speech_end"] - started) for e in lines if e.get("channel") == ME]
    segments = [seg for seg in segments if seg[2] != ME or _mine(seg[0], seg[1], seg[4], theirs, heard)]
    joined = sorted(join(segments) + skipped(lines, segments, started, stretches))
    final = [Line(n, n, ch, lang, text, started + a, started + b, started + b)
             for n, (a, b, ch, lang, text) in enumerate(joined, 1)]
    if lines and not final:
        return FinalResult(False, reason="the final pass found no speech")
    if not live.exists():
        _replace(live, current.read_text(encoding="utf-8"))
    rows = [e for e in entries if e.get("kind") != "line"] + [{"kind": "line", **line.to_dict()} for line in final]
    _replace(current, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    update_meta(folder, final_transcript={"lines": len(final), "seconds": round(clock() - t0, 1)})
    return FinalResult(True, lines=len(final))


def skipped(lines: list[dict], segments: list[tuple[float, float, str, str, str]], started: float,
            stretches: dict[str, list[tuple[float, float, str]]] | None = None) -> list[tuple[float, float, str, str, str]]:
    """The live lines of LANG_WORDS words or more with no final segment of their side at the same time: speech the
    final pass did not hear (its voice detection is not the live one), kept as the live pass heard it. One in another
    language than the final pass found there is dropped: heard in the wrong language, its text is not what was said."""
    out = []
    for e in lines:
        if len(e["text"].split()) < LANG_WORDS:
            continue
        a, b = e["t_start"] - started, e["speech_end"] - started
        found = lang_at((stretches or {}).get(e["channel"], []), (a + b) / 2)
        if found and found != e["lang"]:
            continue
        if not any(ch == e["channel"] and s < b and t > a for s, t, ch, _, _ in segments):
            out.append((a, b, e["channel"], e["lang"], " ".join(e["text"].split())))
    return out


def detect_with(servers, chunk: bytes, busy: Callable[[], bool], sleep: Callable[[float], None]) -> dict[str, float] | None:
    """Whisper's language probabilities for a chunk, once no other call records; nothing when these servers cannot
    check languages."""
    detector = getattr(servers, "detector", None)
    if not detector:
        return None
    while busy():
        servers.stop()
        sleep(WAIT_S)
    return detector().detect(chunk)


def _mine(a: float, b: float, text: str, theirs: list[tuple[float, float, str]],
          heard: list[tuple[float, float]]) -> bool:
    """Whether a final line of mine is mine and not the other side's echo: not their words of the same moment, and,
    while they talk, heard live too."""
    if repeats(text, [t for s, e, t in theirs if s < b + ECHO_WINDOW_S and e > a - ECHO_WINDOW_S]):
        return False
    over_them = any(s < b and e > a for s, e, _ in theirs)
    return not over_them or any(s < b + LIVE_NEAR_S and e > a - LIVE_NEAR_S for s, e in heard)


def _replace(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def mark(run_dir: Path, pid: int, folder: Path | None = None) -> None:
    """final-PID.json in run_dir while the final pass in process PID runs: the app does not update CallCoach under
    it, and shows that the transcript of that call is still being improved. The start time tells this process from a
    later one the system gives the same pid. A mark that cannot be written leaves the final pass as it was."""
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        fields = {"pid": pid, "start": process_start(pid), **({"call": str(folder)} if folder else {})}
        (run_dir / f"final-{pid}.json").write_text(json.dumps(fields))
    except OSError:
        pass


def finish_call(folder: Path, data: Path, run_dir: Path = RUN_DIR) -> FinalResult:
    """The final pass, then transcript.md and the export folder's copy again when it changed the lines; its mark goes
    when it ends, whatever happened."""
    from callcoach.export import export_and_mark, export_root
    from callcoach.store import render, update_meta

    mark(run_dir, os.getpid(), folder)
    try:
        result = final_pass(folder, data)
        if result.ok:
            render(folder)
            export_and_mark(folder, export_root())
        else:
            try:
                update_meta(folder, final_transcript={"skipped": result.reason})
            except OSError:
                pass
        return result
    finally:
        try:
            (run_dir / f"final-{os.getpid()}.json").unlink(missing_ok=True)
        except OSError:
            pass


def spawn(folder: Path, data: Path, run_dir: Path = RUN_DIR) -> None:
    """Starts the final pass of a call that just ended in a process of its own, so the next call can start at once;
    its output goes to logs/final.log in the call's folder. Its mark is there from the start, before Python has even
    loaded it."""
    log_dir = folder / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / "final.log", "ab") as log:
        proc = subprocess.Popen([sys.executable, "-m", "callcoach", "final", "--call", str(folder), "--data", str(data)],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    mark(run_dir, proc.pid, folder)
