# Privacy & security

## Never leaves your machine

No account, no server, no telemetry. The only network calls are ones you ask for:
`dt ask --llm` (sends the matching, redacted records to Anthropic), the one-time model
download if you enable embeddings, and, if your team uses DecisionTrace Cloud, `dt login`
and `dt sync`, which send your records (as `dt export` writes them, already redacted) to the
server address you give ([Sync to DecisionTrace Cloud](cloud-sync.md)). There is no
built-in server address.

## Redacted before anything is written

- **Secrets removed**: Anthropic, OpenAI, Stripe, GitHub, Slack, AWS and Google keys, JWTs,
  private keys, bearer tokens, credentials in URLs, `password=` / `api_key:` style values.
- **Personal data pseudonymised**: e-mail addresses, phone numbers, cards (Luhn-checked),
  Indian PAN and Aadhaar (Verhoeff-checked) become `[EMAIL:3f9a1c07]`-style tokens keyed by
  a per-store salt, so traces about the same person still link.
- The Claude Code hook redacts *before* writing its queue file, too.

## Not stored at all

- model reasoning / chain-of-thought, and assistant replies
- prompt and response bodies (unless `bodies = true` in `config.toml`; even then redacted)
- file contents, command output, tool results, OpenTelemetry message attributes

Records hold references, hashes and redacted summaries instead. One summary can be long:
the Claude Code adapter keeps your request (the prompt you typed) as a redacted summary of
up to 2,000 characters, line by line, so a list of requirements is not cut short. Most
prompts fit whole, so treat that summary as your prompt text with secrets and personal data
redacted. `bodies = true` keeps the full text beyond 2,000 characters, outside the chain.

## Tamper-evident, not tamper-proof

The hash chain detects edited, deleted, inserted or reordered records. Someone who can
rewrite the *entire* file can forge a consistent chain — so anchor it: `dt verify` prints
the head hash; commit or publish it somewhere you trust.

## Erasure

Optional bodies live outside the chain and can be erased without breaking `dt verify`.
Records themselves are append-only by design; keep personal data out of them (redaction
does most of this) and use namespaces to separate stores.

## Reporting a vulnerability

See [SECURITY.md](https://github.com/Liquicent/liquicent-decisiontrace/blob/main/SECURITY.md).
