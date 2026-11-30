# Subscription accounts

CallCoach supports separate Claude, ChatGPT (Codex), and Google (Gemini through
Antigravity) accounts. The new Codex and Gemini adapters are experimental:
protocol tests pass and a Gemini account has produced a real call summary.
Live coaching and Codex still need authenticated end-to-end verification.
No API key is required for these account types. Access and limits come from the
account's plan and the models available through its official runtime.

## Setup

Install the official runtime before adding an account:

- ChatGPT: [Codex CLI](https://developers.openai.com/codex/cli/), executable `codex`.
- Google: [Antigravity CLI](https://antigravity.google/docs/getting-started), executable `agy`.
  The Gemini chat application alone is not sufficient. Use a current Antigravity
  release with ACP support (`agy acp --help`).

In Settings > Accounts > Add account, select the provider, name the account, and
sign in in the Terminal window that opens. For Google, open the printed sign-in
link and paste the completion code into that Terminal window if requested.
Return to CallCoach and use Check, then Activate. You can keep multiple named
accounts; activation is available between calls.

The app finds executables on PATH, in `~/.callcoach/bin`, `~/.local/bin`,
Homebrew locations, and installed nvm Node versions. For Gemini it also reads
T3's active Antigravity runtime manifest and uses that executable when available.
Only the executable is shared; T3 account credentials are not imported.
You can place a symlink to an official executable in `~/.callcoach/bin`.

## Isolation and supported operations

Each account has a private profile under `~/.callcoach/accounts/<account-name>`.
Codex uses its own CODEX_HOME with file-backed CLI authentication. Antigravity
uses its own GEMINI_HOME and ACP profile, with file-backed credentials isolated
from the system's default Google keyring account. API key environment variables
are not forwarded. The CLI performs sign-in and manages its credentials.

The new adapters support live text coaching, preparation from supplied context,
translation, summaries, follow-up drafts, and image input when the selected
account model supports it. Response modes select an advertised model and supported reasoning level. Web research
for brief generation currently requires a Claude account and reports an explicit
unavailable error with the new providers. Token totals are not yet reported by
these adapters. Live-call latency and Google account eligibility need validation
with a real subscribed account before relying on them during a call.

Each runtime runs in a temporary empty workspace. Codex and Gemini reuse the initialized process across requests, creating a new thread/session for each operation and recycling the process after 40 requests. CallCoach refuses runtime
requests for filesystem, terminal, or interactive tools. Codex shell tools and
web search are disabled. The live call supplies a bounded recent conversation
history to each request. Switching providers during an active call is not part
of this change.

## Validation

Tests cover account factory dispatch, isolated credential environments, profile
creation, both protocol exchanges, image input, structured prompt instructions,
bounded history, failures, cancellation and timeout cleanup. The macOS app's
self-check covers account persistence and UI helpers. A real Codex process was
also exercised with a fresh unauthenticated profile; no personal call data was
sent and no existing login was copied.

## Live status

The panel keeps a small provider logo and a Usage and connection button. Their
popover contains the account, reply status, completed request count and token usage.
Routine waiting status stays out of the panel; authentication and availability
errors remain visible. Codex and Gemini show tokens as not reported, with an
explanation that subscription usage is not zero. Technical details are collapsed.

In quiet and normal modes, automatic live requests are triggered by the other
speaker. For a microphone-only test, use active mode or explicitly ask a question.
Terms from the local knowledge list can appear without an AI request.

Manual questions for Codex and Gemini can wait up to 120 seconds in the request
queue and accept replies for up to 120 seconds after dispatch; the runtime itself
still times out after 90 seconds. Automatic suggestions retain the short freshness limit in fast mode; smart mode
allows 45 seconds. The window is captured when the request is dispatched. A successful
summary does not establish that the runtime is fast enough for automatic coaching.

## Response modes

Coach settings opens a separate popover with a Response style section and independent
Fast/Smart choices for questions, terms, translation, details/screenshots, summaries,
and preparation. Live features default to Fast; summaries and preparation default
to Smart. Preferences persist in ~/.callcoach/response-modes.json and are read at
dispatch, so an in-flight request is unaffected by a change.

Claude uses the configured Haiku model for Fast and Sonnet for Smart. Gemini
chooses an advertised Flash/low model for Fast and the available high-thinking
Gemini model for Smart. Codex uses an advertised smaller model when offered,
otherwise the default model with a supported low/high reasoning effort. No model
identifier is invented when the account does not advertise one; fallback is logged.
Usage and connection reports the last model per feature under diagnostics.

When questions and terms differ and both are enabled, two requests run in parallel.
Terms are applied as soon as their result arrives, without waiting for that batch's
questions. Matching modes use one combined request to avoid doubling usage.
Different settings can therefore use more subscription requests. The next live
batch still waits for the current batch to finish.

Runtime diagnostics separate setup time from response time and record whether the
connection was reused, without storing prompts in timing records. On 2026-11-30,
two synthetic pings on each connected account verified Gemini Flash/low and Codex
low-effort selection and process reuse. Reused setup took about 0.005 seconds for
Gemini and 0.013 seconds for Codex. These are smoke-test measurements, not a live
call latency guarantee.
