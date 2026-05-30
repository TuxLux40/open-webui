# Honcho Memory for Open WebUI

Give Open WebUI **Claude-web–style memory** backed by [Honcho](https://honcho.dev).
You don't manage memory by hand: every turn, relevant things Honcho has learned
about you are pulled in as context, and the conversation is pushed to Honcho, whose
background **Deriver** decides what's worth remembering. Memory is keyed per Open
WebUI user, so it persists **across chats**.

This runs **alongside** Open WebUI's built-in memory — it doesn't replace or modify
any core code. Everything is configured through Valves in the existing admin UI.

## What's here

| File | Type | Purpose |
| --- | --- | --- |
| `honcho_memory_filter.py` | **Filter Function** (primary) | Automatic recall (inlet) + automatic storage (outlet) on every turn. |
| `honcho_memory_tool.py` | **Tool** (optional) | Model-callable `recall_memory` / `remember` for explicit "remember this" / "what do you know about me?". |
| `smoke_test.py` | script | Verify your Honcho credentials and SDK calls before wiring into Open WebUI. |

Why a Filter (not the "Tools / OpenAPI server" route)? OpenAPI tool servers only run
when the model *chooses* to call them — there's no guarantee of recall before / storage
after every turn — and Honcho doesn't publish a public OpenAPI spec. A Filter's
`inlet`/`outlet` hooks run on every turn, which is what makes memory "just work."

## Prerequisites

- An Open WebUI instance (>= 0.5.0) where you're an admin.
- A Honcho API key. Managed service: sign up at https://honcho.dev and use
  `https://api.honcho.dev`. Self-hosting later: just change `honcho_base_url`.
- Outbound network access from the Open WebUI backend to your Honcho host.
- The `honcho-ai` Python package — Open WebUI installs it automatically from the
  `requirements:` header in each file when you save it.

## Install

### 1. Filter (the automatic memory layer)

1. Open WebUI → **Admin Settings → Functions → +** (Import / New).
2. Paste the contents of `honcho_memory_filter.py` and save.
3. Click the gear to edit **Valves** and set at least:
   - `honcho_api_key` — your key.
   - `workspace_id` — defaults to `open-webui`; change to isolate environments.
   - (self-host) `honcho_base_url` and `environment`.
4. Enable it as a **Global** filter so it applies to every model. (You can instead
   attach it to specific models from the model editor.)
5. A per-chat toggle appears in the message bar for turning memory off ad hoc.

### 2. Tool (optional, explicit control)

1. Open WebUI → **Workspace → Tools → +**.
2. Paste the contents of `honcho_memory_tool.py` and save.
3. Set the same Valves (`honcho_api_key`, `workspace_id`, base URL/env) as the filter.
4. Enable the tool for the models/chats where you want explicit `remember` / `recall`.
   (Native function calling must be available on the model.)

## Configuration reference (Valves)

| Valve | Default | Notes |
| --- | --- | --- |
| `honcho_api_key` | `""` | Required. |
| `honcho_base_url` | `https://api.honcho.dev` | Set to your host when self-hosting. |
| `environment` | `production` | `production` or `local`. |
| `workspace_id` | `open-webui` | Isolates memory per deployment. |
| `assistant_peer_id` | `assistant` | (filter) Peer id for assistant messages. |
| `inject_context` | `true` | (filter) Recall on inlet. |
| `push_messages` | `true` | (filter) Store on outlet. |
| `recall_mode` | `representation` | (filter) `representation` (fast) or `dialectic` (richer, slower). |
| `context_tokens` | `1500` | (filter) Token budget for injected context. |
| `enabled` / `priority` | `true` / `0` | (filter) Master switch / ordering. |

## Verify

1. **Credentials + SDK:**
   ```bash
   pip install honcho-ai
   HONCHO_API_KEY=sk-... python integrations/honcho/smoke_test.py
   ```
   It creates a peer/session, pushes two messages, and prints recalled context.
2. **End-to-end in Open WebUI:**
   - Say a durable fact in a chat ("my dog's name is Rex"). The turn is pushed to
     Honcho (visible in the Honcho dashboard / via the API).
   - Start a **new** chat and ask "what's my dog's name?" — the inlet injects your
     memory so the model answers without being told again.
   - Toggle the filter off → no Honcho calls; built-in memory still works.
   - Use a bad key / stop Honcho → chat still works (the filter degrades silently and
     logs the error).

## Notes

- The filter catches all its own errors and returns the message unchanged, because
  Open WebUI re-raises exceptions thrown inside filter handlers — a Honcho outage must
  never break chat.
- Storage is fire-and-forget (a background task), so it adds no latency to responses;
  Honcho derives memory asynchronously.
- Self-hosting Honcho: run it via Docker (Postgres + pgvector), then set
  `honcho_base_url` to your endpoint (e.g. `http://honcho:8000`) and `environment`
  to `local`. No other changes needed.
