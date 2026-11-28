from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from ops_agent import server


class OpsAgentTests(unittest.TestCase):
    def test_initialize_advertises_tools_without_write_capabilities(self) -> None:
        response = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert response is not None
        self.assertEqual(response["result"]["capabilities"], {"tools": {}})
        self.assertEqual(response["result"]["serverInfo"]["name"], "telegram-news-vps-readonly")

    def test_tool_list_contains_only_read_only_operations(self) -> None:
        response = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert response is not None
        names = {tool["name"] for tool in response["result"]["tools"]}
        self.assertEqual(names, {"host_summary", "service_status", "compose_status", "compose_logs"})
        self.assertFalse(any("restart" in name or "exec" in name or "shell" in name for name in names))

    def test_notifications_have_no_response(self) -> None:
        self.assertIsNone(server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_service_name_is_allowlisted(self) -> None:
        with self.assertRaises(ValueError):
            server.service_status("postgresql")
        with self.assertRaises(ValueError):
            server.service_status(["docker"])  # type: ignore[arg-type]

    def test_compose_logs_rejects_database_and_redis(self) -> None:
        with self.assertRaises(ValueError):
            server.compose_logs("db")
        with self.assertRaises(ValueError):
            server.compose_logs("redis")

    def test_compose_logs_caps_tail_and_calls_fixed_sudo_helper(self) -> None:
        with patch.object(server, "_docker_helper", return_value="safe logs") as helper:
            self.assertEqual(server.compose_logs("bot", 25), "safe logs")
            helper.assert_called_once_with("logs", "bot", "25")
        with self.assertRaises(ValueError):
            server.compose_logs("bot", 101)

    def test_invalid_tool_arguments_do_not_execute_commands(self) -> None:
        with patch.object(server, "service_status") as service:
            response = server.handle_message({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "service_status", "arguments": {"service": "docker", "extra": "x"}},
            })
            service.assert_not_called()
        assert response is not None
        self.assertTrue(response["result"]["isError"])

    def test_tool_result_is_valid_json_text_for_structured_values(self) -> None:
        result = server._tool_result({"ok": True})
        self.assertEqual(json.loads(result["content"][0]["text"]), {"ok": True})


if __name__ == "__main__":
    unittest.main()
