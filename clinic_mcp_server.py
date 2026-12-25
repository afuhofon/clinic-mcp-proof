#!/usr/bin/env python3
"""Clinic MCP proof server (demo only).

A small Model Context Protocol (MCP) style server using JSON-RPC 2.0 over
stdio (one JSON object per line), implemented with the Python standard
library only. It exposes approved clinic tools to an AI assistant while
keeping a human in control of every patient message.

Honest demo label: fake sample data only, no secrets, no real sending,
no database, no authentication. Approving a reminder only marks the
draft ``approved_ready_to_send``; nothing is ever sent by this code.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SERVER_NAME = "clinic-mcp-proof"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSION = "2024-11-05"

REMINDABLE_STATUSES = {"booked", "confirmed"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mask_email(email: str) -> str:
    if "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    return f"{local[:1]}***@{domain}"


def _mask_phone(phone: str) -> str:
    digits = [c for c in phone if c.isdigit()]
    if len(digits) < 4:
        return "***"
    return "***" + "".join(digits[-4:])


class ToolError(Exception):
    """Raised when a tool call is refused; message is safe to show."""


class ClinicMCPServer:
    """MCP-style tool server over an in-memory list of fake bookings."""

    def __init__(self, bookings: list[dict[str, Any]], log_path: str | None = None):
        self.bookings = bookings
        self.drafts: dict[str, dict[str, Any]] = {}
        self._draft_counter = 0
        self.audit_log: list[dict[str, Any]] = []
        self.log_path = Path(log_path) if log_path else None
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)

    # -- audit ---------------------------------------------------------
    def _audit(self, event: str, details: dict[str, Any]) -> None:
        entry = {"ts": _now_iso(), "event": event, **details}
        self.audit_log.append(entry)
        if self.log_path:
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")

    # -- helpers -------------------------------------------------------
    def _public_booking(self, booking: dict[str, Any]) -> dict[str, Any]:
        """Booking view with contact details masked for privacy."""
        return {
            "id": booking["id"],
            "patient_name": booking["patient_name"],
            "email_masked": _mask_email(booking.get("email", "")),
            "phone_masked": _mask_phone(booking.get("phone", "")),
            "service": booking["service"],
            "appointment_date": booking["appointment_date"],
            "appointment_time": booking["appointment_time"],
            "status": booking["status"],
            "reminder_sent": bool(booking.get("reminder_sent", False)),
        }

    def _find_booking(self, booking_id: str) -> dict[str, Any]:
        for booking in self.bookings:
            if booking["id"] == booking_id:
                return booking
        raise ToolError(f"Booking not found: {booking_id}")

    # -- tools ---------------------------------------------------------
    def tool_list_tomorrow_appointments(self, args: dict[str, Any]) -> dict[str, Any]:
        today_raw = args.get("today")
        try:
            today = date.fromisoformat(today_raw) if today_raw else date.today()
        except ValueError:
            raise ToolError("today must be an ISO date, e.g. 2026-12-25")
        tomorrow = (today + timedelta(days=1)).isoformat()
        matches = [
            b for b in self.bookings
            if b["appointment_date"] == tomorrow
            and b["status"].lower() in REMINDABLE_STATUSES
        ]
        matches.sort(key=lambda b: b["appointment_time"])
        self._audit("list_tomorrow_appointments",
                    {"date": tomorrow, "count": len(matches)})
        return {
            "date": tomorrow,
            "count": len(matches),
            "appointments": [self._public_booking(b) for b in matches],
        }

    def tool_search_booking(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query", "")).strip().lower()
        if not query:
            raise ToolError("query is required")
        matches = []
        for booking in self.bookings:
            haystack = " ".join(str(booking.get(k, "")) for k in
                                ("id", "patient_name", "service", "status",
                                 "appointment_date")).lower()
            if query in haystack:
                matches.append(booking)
        self._audit("search_booking", {"query": query, "count": len(matches)})
        return {"count": len(matches),
                "bookings": [self._public_booking(b) for b in matches]}

    def tool_prepare_reminder_draft(self, args: dict[str, Any]) -> dict[str, Any]:
        booking_id = str(args.get("booking_id", "")).strip()
        if not booking_id:
            raise ToolError("booking_id is required")
        booking = self._find_booking(booking_id)
        if booking["status"].lower() not in REMINDABLE_STATUSES:
            raise ToolError(
                f"Cannot prepare a reminder for a '{booking['status']}' booking; "
                "only Booked or Confirmed bookings get reminders."
            )
        if booking.get("reminder_sent"):
            raise ToolError("Reminder already sent for this booking; refusing duplicate.")
        for draft in self.drafts.values():
            if draft["booking_id"] == booking_id and draft["status"] == "pending_approval":
                raise ToolError(f"A pending draft already exists: {draft['draft_id']}")
        self._draft_counter += 1
        draft_id = f"draft-{self._draft_counter:03d}"
        message = (
            f"Hello {booking['patient_name']}, this is a friendly reminder of your "
            f"{booking['service']} appointment on {booking['appointment_date']} at "
            f"{booking['appointment_time']}. Please arrive a few minutes early. "
            "Reply to this message if you need to reschedule."
        )
        draft = {
            "draft_id": draft_id,
            "booking_id": booking_id,
            "channel": "email (simulated, demo only)",
            "to_masked": _mask_email(booking.get("email", "")),
            "message": message,
            "status": "pending_approval",
            "created_at": _now_iso(),
            "approved_by": None,
        }
        self.drafts[draft_id] = draft
        self._audit("prepare_reminder_draft",
                    {"draft_id": draft_id, "booking_id": booking_id,
                     "status": "pending_approval"})
        return {**draft, "next_step": "A human must call approve_reminder before anything is sent."}

    def tool_approve_reminder(self, args: dict[str, Any]) -> dict[str, Any]:
        draft_id = str(args.get("draft_id", "")).strip()
        approver = str(args.get("approver", "")).strip()
        if not draft_id:
            raise ToolError("draft_id is required")
        if not approver:
            raise ToolError("approver is required: a named human must approve every reminder.")
        draft = self.drafts.get(draft_id)
        if draft is None:
            raise ToolError(f"Draft not found: {draft_id}")
        if draft["status"] != "pending_approval":
            raise ToolError(f"Draft {draft_id} is already '{draft['status']}'; refusing to approve twice.")
        draft["status"] = "approved_ready_to_send"
        draft["approved_by"] = approver
        draft["approved_at"] = _now_iso()
        self._audit("approve_reminder",
                    {"draft_id": draft_id, "booking_id": draft["booking_id"],
                     "approved_by": approver, "status": draft["status"]})
        return {**draft,
                "note": "Demo only: approved and ready, but this server never sends real messages."}

    # -- MCP / JSON-RPC layer ------------------------------------------
    TOOLS = [
        {
            "name": "list_tomorrow_appointments",
            "description": "List Booked/Confirmed appointments for tomorrow, contact details masked.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "today": {"type": "string",
                              "description": "Optional ISO date override for testing, e.g. 2026-12-25."}
                },
            },
        },
        {
            "name": "search_booking",
            "description": "Search bookings by id, patient name, service, status, or date. Contact details masked.",
            "inputSchema": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
        {
            "name": "prepare_reminder_draft",
            "description": "Prepare a reminder draft for a Booked/Confirmed booking. Draft stays pending_approval; nothing is sent.",
            "inputSchema": {
                "type": "object",
                "properties": {"booking_id": {"type": "string"}},
                "required": ["booking_id"],
            },
        },
        {
            "name": "approve_reminder",
            "description": "Human approval step. A named approver marks a pending draft approved_ready_to_send. Demo only: no real sending.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "draft_id": {"type": "string"},
                    "approver": {"type": "string",
                                 "description": "Name of the human approving the reminder."},
                },
                "required": ["draft_id", "approver"],
            },
        },
    ]

    def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "list_tomorrow_appointments": self.tool_list_tomorrow_appointments,
            "search_booking": self.tool_search_booking,
            "prepare_reminder_draft": self.tool_prepare_reminder_draft,
            "approve_reminder": self.tool_approve_reminder,
        }
        handler = handlers.get(name)
        if handler is None:
            raise ToolError(f"Unknown tool: {name}")
        return handler(args or {})

    def handle(self, request: dict[str, Any]) -> dict[str, Any] | None:
        """Handle one JSON-RPC request; returns None for notifications."""
        method = request.get("method", "")
        request_id = request.get("id")
        params = request.get("params") or {}

        def result(payload: Any) -> dict[str, Any]:
            return {"jsonrpc": "2.0", "id": request_id, "result": payload}

        def error(code: int, message: str) -> dict[str, Any]:
            return {"jsonrpc": "2.0", "id": request_id,
                    "error": {"code": code, "message": message}}

        if method.startswith("notifications/"):
            return None
        if method == "initialize":
            self._audit("initialize", {"client": params.get("clientInfo", {})})
            return result({
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            })
        if method == "ping":
            return result({})
        if method == "tools/list":
            return result({"tools": self.TOOLS})
        if method == "tools/call":
            name = params.get("name", "")
            try:
                output = self._call_tool(name, params.get("arguments") or {})
            except ToolError as exc:
                self._audit("tool_refused", {"tool": name, "reason": str(exc)})
                return result({
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                })
            return result({
                "content": [{"type": "text",
                             "text": json.dumps(output, indent=2)}],
                "structuredContent": output,
                "isError": False,
            })
        return error(-32601, f"Method not found: {method}")

    def serve_stdio(self, stdin=None, stdout=None) -> None:
        stdin = stdin or sys.stdin
        stdout = stdout or sys.stdout
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except json.JSONDecodeError:
                stdout.write(json.dumps({
                    "jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700, "message": "Parse error"},
                }) + "\n")
                stdout.flush()
                continue
            response = self.handle(request)
            if response is not None:
                try:
                    stdout.write(json.dumps(response) + "\n")
                    stdout.flush()
                except BrokenPipeError:
                    return


def load_bookings(path: str) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict):
        return data["bookings"]
    return data


def run_sample(server: ClinicMCPServer, today: str) -> None:
    """Deterministic demo: list tomorrow, draft a reminder, approve it."""
    def call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        response = server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        })
        print(f"\n== tools/call {name} ==")
        print(response["result"]["content"][0]["text"])
        return response["result"].get("structuredContent", {})

    print("Clinic MCP proof sample (fake data, nothing is sent)")
    listing = call("list_tomorrow_appointments", {"today": today})
    if listing.get("appointments"):
        first = listing["appointments"][0]
        draft = call("prepare_reminder_draft", {"booking_id": first["id"]})
        call("approve_reminder",
             {"draft_id": draft["draft_id"], "approver": "Afuh Ofon (demo human)"})
    print("\n== audit log ==")
    for entry in server.audit_log:
        print(json.dumps(entry))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default=str(Path(__file__).with_name("sample-bookings.json")),
                        help="Path to bookings JSON (fake sample data).")
    parser.add_argument("--log", default=None,
                        help="Optional audit log file (JSON lines).")
    parser.add_argument("--sample", action="store_true",
                        help="Run a deterministic demo instead of serving stdio.")
    parser.add_argument("--today", default="2026-12-25",
                        help="Date override for --sample so tomorrow matches the sample data.")
    args = parser.parse_args(argv)

    server = ClinicMCPServer(load_bookings(args.data), log_path=args.log)
    if args.sample:
        run_sample(server, args.today)
    else:
        server.serve_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
