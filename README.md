# Clinic MCP Proof

**Honest demo label:** This is a proof-of-work demonstration built with fake sample bookings. It is not client work, it holds no secrets or real patient data, and it never sends a real message.

## What it proves

MCP (Model Context Protocol) is a safe plug between an AI assistant and a business system. Without MCP, the AI can only talk. With MCP, the AI can use approved tools. This server shows that pattern for a clinic, with a human approving every patient message.

- An MCP-style JSON-RPC 2.0 server over stdio (one JSON object per line), Python standard library only, no dependencies.
- `initialize`, `ping`, `tools/list`, and `tools/call` methods, with tool input schemas.
- Four approved tools only:
  - `list_tomorrow_appointments` — Booked/Confirmed appointments for tomorrow, sorted by time, cancelled and other-day bookings excluded.
  - `search_booking` — search by id, patient name, service, status, or date.
  - `prepare_reminder_draft` — prepares a reminder draft that stays `pending_approval`. Cancelled bookings, already-sent reminders, and duplicate pending drafts are refused.
  - `approve_reminder` — the human approval step. A named approver is required; approving twice is refused. Approval only marks the draft `approved_ready_to_send`.
- Privacy by default: email and phone details are masked in every tool output.
- An audit log (JSON lines) records every tool call, refusal, draft, and approval with who approved it.

## Safety rule

The AI prepares, the human approves. This server has no sending tool at all, so an AI assistant connected to it cannot message a patient by itself.

## Architecture

```text
AI assistant (MCP client)
  -> JSON-RPC over stdio: initialize / tools/list / tools/call
  -> approved tools only (list, search, prepare draft, approve)
  -> fake sample bookings (masked contact details)
  -> reminder draft: pending_approval -> human approves -> approved_ready_to_send
  -> audit log (JSON lines)
  -> NO real sending anywhere in this code
```

## Run the sample

```bash
cd ~/workspace/clinic-mcp-proof
python3 clinic_mcp_server.py --sample
```

The sample uses `--today 2026-12-25` by default so "tomorrow" matches the fake data (2026-12-26). It lists tomorrow's appointments, prepares a reminder draft for the first one, approves it as a demo human, and prints the audit log.

## Run as an MCP stdio server

```bash
python3 clinic_mcp_server.py --log logs/audit.log
```

Then send newline-delimited JSON-RPC, for example:

```json
{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "demo-client"}}}
{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_tomorrow_appointments", "arguments": {"today": "2026-12-25"}}}
```

## Test it

```bash
python3 -m unittest discover -s tests -v
```

## Production replacement points

- Replace the fake JSON file with the client's own database or Google Sheet, owned by the client.
- Add authentication and per-user permissions so only approved staff and assistants can connect.
- Connect an approved sending channel (client-owned email/WhatsApp) that only fires after human approval, with consent and opt-out handling.
- Keep the audit log, add retention rules, rate limits, and error alerts.
- Measure accuracy, cost, and time saved in a small pilot before expanding.

## Limitations

Demo only with fake data; in-memory drafts are lost on restart; no authentication, no database, no real AI client tested against it, and no real sending. It implements the MCP-style JSON-RPC shape (initialize, tools/list, tools/call) in stdlib Python rather than using an official MCP SDK, so production use should adopt the official SDK and a privacy review.

## Related proof

Clinic API proof, clinic n8n proof, lead follow-up proof, CRM pipeline proof, and guarded agent proof in the same GitHub portfolio: https://github.com/afuhofon
