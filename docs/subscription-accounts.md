# Subscription accounts

CallCoach supports separate Claude, ChatGPT (Codex), and Google (Gemini through
Antigravity) accounts. The new Codex and Gemini adapters are experimental:
protocol tests pass, but an authenticated end-to-end call still needs verification.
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
Homebrew locations, and installed nvm Node versions. T3-managed installations
are separate; installing a runtime inside T3 does not necessarily put it on PATH.
You can place a symlink to an official executable in `~/.callcoach/bin`.

## Isolation and supported operations

Each account has a private profile under `~/.callcoach/accounts/<account-name>`.
Codex uses its own CODEX_HOME with file-backed CLI authentication. Antigravity
uses its own GEMINI_HOME and ACP profile, with file-backed credentials isolated
from the system's default Google keyring account. API key environment variables
are not forwarded. The CLI performs sign-in and manages its credentials.

The new adapters support live text coaching, preparation from supplied context,
translation, summaries, follow-up drafts, and image input when the selected
account model supports it. They use the runtime's default model. Web research
for brief generation currently requires a Claude account and reports an explicit
unavailable error with the new providers. Token totals are not yet reported by
these adapters. Live-call latency and Google account eligibility need validation
with a real subscribed account before relying on them during a call.

Each operation runs in a temporary empty workspace. CallCoach refuses runtime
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
