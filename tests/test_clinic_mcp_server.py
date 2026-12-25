import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from clinic_mcp_server import ClinicMCPServer, ToolError, load_bookings

DATA = Path(__file__).resolve().parent.parent / "sample-bookings.json"


def fresh_server() -> ClinicMCPServer:
    return ClinicMCPServer(copy.deepcopy(load_bookings(str(DATA))))


def call(server, name, arguments):
    response = server.handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    })
    return response["result"]


class TestClinicMCPServer(unittest.TestCase):
    def test_initialize_and_tools_list(self):
        server = fresh_server()
        init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                              "params": {"clientInfo": {"name": "test"}}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "clinic-mcp-proof")
        tools = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in tools["result"]["tools"]]
        self.assertEqual(names, ["list_tomorrow_appointments", "search_booking",
                                 "prepare_reminder_draft", "approve_reminder"])

    def test_list_tomorrow_excludes_cancelled_and_other_days(self):
        server = fresh_server()
        result = call(server, "list_tomorrow_appointments", {"today": "2026-12-25"})
        output = result["structuredContent"]
        self.assertEqual(output["date"], "2026-12-26")
        ids = [a["id"] for a in output["appointments"]]
        self.assertEqual(ids, ["BK-001", "BK-002", "BK-005"])

    def test_contact_details_are_masked(self):
        server = fresh_server()
        output = call(server, "search_booking", {"query": "BK-001"})["structuredContent"]
        booking = output["bookings"][0]
        self.assertNotIn("patient.one@example.com", json.dumps(booking))
        self.assertTrue(booking["email_masked"].endswith("@example.com"))
        self.assertTrue(booking["phone_masked"].startswith("***"))

    def test_search_booking_by_service(self):
        server = fresh_server()
        output = call(server, "search_booking", {"query": "cleaning"})["structuredContent"]
        self.assertEqual([b["id"] for b in output["bookings"]], ["BK-002"])

    def test_draft_requires_human_approval_and_never_sends(self):
        server = fresh_server()
        draft = call(server, "prepare_reminder_draft",
                     {"booking_id": "BK-001"})["structuredContent"]
        self.assertEqual(draft["status"], "pending_approval")
        approved = call(server, "approve_reminder",
                        {"draft_id": draft["draft_id"],
                         "approver": "Afuh Ofon"})["structuredContent"]
        self.assertEqual(approved["status"], "approved_ready_to_send")
        self.assertEqual(approved["approved_by"], "Afuh Ofon")
        self.assertIn("never sends", approved["note"])

    def test_approve_without_approver_is_refused(self):
        server = fresh_server()
        draft = call(server, "prepare_reminder_draft",
                     {"booking_id": "BK-001"})["structuredContent"]
        result = call(server, "approve_reminder", {"draft_id": draft["draft_id"]})
        self.assertTrue(result["isError"])
        self.assertIn("named human", result["content"][0]["text"])

    def test_double_approval_is_refused(self):
        server = fresh_server()
        draft = call(server, "prepare_reminder_draft",
                     {"booking_id": "BK-002"})["structuredContent"]
        call(server, "approve_reminder",
             {"draft_id": draft["draft_id"], "approver": "Afuh Ofon"})
        result = call(server, "approve_reminder",
                      {"draft_id": draft["draft_id"], "approver": "Afuh Ofon"})
        self.assertTrue(result["isError"])

    def test_cancelled_booking_gets_no_reminder(self):
        server = fresh_server()
        result = call(server, "prepare_reminder_draft", {"booking_id": "BK-003"})
        self.assertTrue(result["isError"])
        self.assertIn("Cancelled", result["content"][0]["text"])

    def test_duplicate_reminder_and_duplicate_draft_refused(self):
        server = fresh_server()
        already_sent = call(server, "prepare_reminder_draft", {"booking_id": "BK-005"})
        self.assertTrue(already_sent["isError"])
        call(server, "prepare_reminder_draft", {"booking_id": "BK-001"})
        duplicate = call(server, "prepare_reminder_draft", {"booking_id": "BK-001"})
        self.assertTrue(duplicate["isError"])

    def test_unknown_tool_and_method(self):
        server = fresh_server()
        result = call(server, "send_everything", {})
        self.assertTrue(result["isError"])
        response = server.handle({"jsonrpc": "2.0", "id": 9, "method": "nope"})
        self.assertEqual(response["error"]["code"], -32601)

    def test_audit_log_records_every_step(self):
        server = fresh_server()
        call(server, "list_tomorrow_appointments", {"today": "2026-12-25"})
        draft = call(server, "prepare_reminder_draft",
                     {"booking_id": "BK-001"})["structuredContent"]
        call(server, "approve_reminder",
             {"draft_id": draft["draft_id"], "approver": "Afuh Ofon"})
        events = [entry["event"] for entry in server.audit_log]
        self.assertEqual(events, ["list_tomorrow_appointments",
                                  "prepare_reminder_draft", "approve_reminder"])


if __name__ == "__main__":
    unittest.main()
