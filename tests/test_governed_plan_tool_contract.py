"""Native dynamic-tool schema/validator contract and RPC failure shape."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from api.biggy_gpt import _try_handle_governed_plan_tool_request
from api.biggy_gpt_governed_plan import (
    GOVERNED_NATIVE_PLAN_TURN_APPENDIX,
    ALLOWED_READ_TOOLS,
    ALLOWED_WEATHER_OPERATIONS,
    DYNAMIC_TOOL_SPEC,
    GovernedPlanValidationError,
    STRUCTURED_INTENT_KIND_MAX_LEN,
    validation_failure_detail,
    validate_governed_read_plan,
    validate_structured_intent_kind,
)
from api.governed_presentation import ALLOWED_DELIVERY_PRESENTATIONS

MAP_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "root_native_map_tool_arguments.json"
CALENDAR_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "root_workspace_native_calendar_tool_arguments.json"
)
AGENDA_FAILURE_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "root_agenda_window_native_failure_tool_arguments.json"
)


def _schema_enums(schema: dict) -> dict[str, set[str]]:
    props = schema.get("properties") or {}
    out: dict[str, set[str]] = {}
    intent = (props.get("structured_intent") or {}).get("properties") or {}
    kind = intent.get("kind") or {}
    if "enum" in kind:
        out["structured_intent.kind"] = set(kind["enum"])
    if "delivery_presentation" in props and "enum" in props["delivery_presentation"]:
        out["delivery_presentation"] = set(props["delivery_presentation"]["enum"])
    if "weather_operation" in props and "enum" in props["weather_operation"]:
        out["weather_operation"] = set(props["weather_operation"]["enum"])
    tools = props.get("allowed_read_tools") or {}
    items = tools.get("items") or {}
    if "enum" in items:
        out["allowed_read_tools"] = set(items["enum"])
    return out


class GovernedPlanToolContractTests(unittest.TestCase):
    def test_advertised_schema_kind_is_bounded_string_not_enum(self) -> None:
        schema = DYNAMIC_TOOL_SPEC["inputSchema"]
        enums = _schema_enums(schema)
        self.assertNotIn("structured_intent.kind", enums)
        kind_schema = schema["properties"]["structured_intent"]["properties"]["kind"]
        self.assertEqual(kind_schema["type"], "string")
        self.assertGreaterEqual(kind_schema.get("minLength", 0), 1)
        self.assertEqual(kind_schema.get("maxLength"), STRUCTURED_INTENT_KIND_MAX_LEN)
        self.assertEqual(enums["allowed_read_tools"], set(ALLOWED_READ_TOOLS))
        self.assertEqual(enums["weather_operation"], set(ALLOWED_WEATHER_OPERATIONS))
        self.assertEqual(enums["delivery_presentation"], set(ALLOWED_DELIVERY_PRESENTATIONS))

    def test_root_captured_map_arguments_validate(self) -> None:
        raw = json.loads(MAP_FIXTURE.read_text(encoding="utf-8"))
        plan = validate_governed_read_plan(raw)
        self.assertEqual(plan["structured_intent"]["kind"], "weather_tracking_map")
        self.assertEqual(plan["weather_operation"], "gulf_storm_tracking")
        self.assertEqual(plan["delivery_presentation"], "gulf_storm_tracking_map")

    def test_governed_turn_appendix_requires_calendar_window_and_final_json_fallback(self) -> None:
        self.assertIn("calendar_window", GOVERNED_NATIVE_PLAN_TURN_APPENDIX)
        self.assertIn("final message immediately before AGENT_TURN", GOVERNED_NATIVE_PLAN_TURN_APPENDIX)
        self.assertIn("rejected plan tool call", GOVERNED_NATIVE_PLAN_TURN_APPENDIX)

    def test_root_captured_agenda_args_without_window_stay_invalid(self) -> None:
        raw = json.loads(AGENDA_FAILURE_FIXTURE.read_text(encoding="utf-8"))
        with self.assertRaises(GovernedPlanValidationError) as ctx:
            validate_governed_read_plan(raw)
        self.assertEqual(ctx.exception.args[0], "calendar_window_missing")

    def test_rejected_plan_tool_allows_correction_before_success(self) -> None:
        rpc = MagicMock()
        row: dict = {"native_turn_id": "turn-1"}
        store: dict = {"requests": {}}
        bad = json.loads(AGENDA_FAILURE_FIXTURE.read_text(encoding="utf-8"))
        good = json.loads(CALENDAR_FIXTURE.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "conversation.json"
            path.write_text("{}", encoding="utf-8")
            for args in (bad, good):
                obj = {
                    "id": 3,
                    "method": "item/tool/call",
                    "params": {
                        "threadId": "thread-1",
                        "turnId": "turn-1",
                        "tool": "biggy_governed_read_plan",
                        "arguments": args,
                    },
                }
                handled = _try_handle_governed_plan_tool_request(
                    rpc,
                    obj,
                    row=row,
                    receiver="thread-1",
                    path=path,
                    store=store,
                    expect_governed_plan=True,
                )
                self.assertTrue(handled)
        self.assertIsInstance(row.get("governed_plan"), dict)
        self.assertEqual(row["governed_plan"]["calendar_window"]["timezone"], "America/Chicago")
        self.assertEqual(rpc.write.call_count, 2)
        self.assertFalse(rpc.write.call_args_list[0][0][0]["result"].get("success"))
        self.assertTrue(rpc.write.call_args_list[1][0][0]["result"].get("success"))

    def test_root_captured_calendar_arguments_validate(self) -> None:
        raw = json.loads(CALENDAR_FIXTURE.read_text(encoding="utf-8"))
        plan = validate_governed_read_plan(raw)
        self.assertEqual(plan["structured_intent"]["kind"], "calendar_daily_agenda")
        self.assertEqual(plan["allowed_read_tools"], ["calendar_read"])
        self.assertEqual(plan["calendar_window"]["timezone"], "America/Chicago")
        self.assertFalse(plan["structured_intent"]["write_requested"])
        self.assertTrue(plan["structured_intent"]["needs_evidence"])

    def test_descriptive_kind_accepts_owner_read_and_natural_labels(self) -> None:
        for label in ("owner_read", "owner_research_read", "mail_inbox_scan", "records_lookup"):
            self.assertEqual(validate_structured_intent_kind(label), label)

    def test_kind_rejects_empty_whitespace_too_long_and_non_string(self) -> None:
        for bad in ("", "   ", 3, ["owner_read"]):
            with self.assertRaises(GovernedPlanValidationError) as ctx:
                validate_structured_intent_kind(bad)
            self.assertEqual(ctx.exception.args[0], "structured_intent_kind_invalid")
        too_long = "x" * (STRUCTURED_INTENT_KIND_MAX_LEN + 1)
        with self.assertRaises(GovernedPlanValidationError):
            validate_structured_intent_kind(too_long)
        detail = validation_failure_detail(GovernedPlanValidationError("structured_intent_kind_invalid"))
        self.assertIn("non-empty descriptive string", detail)
        self.assertNotIn("must be one of", detail)

    def test_write_and_unknown_tool_still_rejected(self) -> None:
        raw = json.loads(CALENDAR_FIXTURE.read_text(encoding="utf-8"))
        bad_write = json.loads(json.dumps(raw))
        bad_write["structured_intent"] = dict(bad_write["structured_intent"])
        bad_write["structured_intent"]["write_requested"] = True
        with self.assertRaises(GovernedPlanValidationError) as ctx:
            validate_governed_read_plan(bad_write)
        self.assertEqual(ctx.exception.args[0], "structured_intent_write_requested_true")
        bad_tool = json.loads(json.dumps(raw))
        bad_tool["allowed_read_tools"] = ["calendar_delete"]
        with self.assertRaises(GovernedPlanValidationError) as ctx2:
            validate_governed_read_plan(bad_tool)
        self.assertEqual(ctx2.exception.args[0], "allowed_read_tool_not_allowlisted")

    def test_validation_failure_uses_supported_dynamic_result_not_jsonrpc_error(self) -> None:
        rpc = MagicMock()
        row: dict = {"native_turn_id": "turn-1"}
        store: dict = {"requests": {}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "conversation.json"
            path.write_text("{}", encoding="utf-8")
            obj = {
                "id": 7,
                "method": "item/tool/call",
                "params": {
                    "threadId": "thread-1",
                    "turnId": "turn-1",
                    "tool": "biggy_governed_read_plan",
                    "arguments": {
                        "read_objective": "Gulf hurricane tracking map",
                        "structured_intent": {
                            "kind": "storm_map",
                            "needs_evidence": True,
                            "write_requested": False,
                        },
                        "allowed_read_tools": ["not_a_real_tool"],
                        "weather_operation": "gulf_storm_tracking",
                        "delivery_presentation": "gulf_storm_tracking_map",
                    },
                },
            }
            handled = _try_handle_governed_plan_tool_request(
                rpc,
                obj,
                row=row,
                receiver="thread-1",
                path=path,
                store=store,
                expect_governed_plan=True,
            )
        self.assertTrue(handled)
        rpc.write.assert_called_once()
        payload = rpc.write.call_args[0][0]
        self.assertIn("result", payload)
        self.assertNotIn("error", payload)
        result = payload["result"]
        self.assertFalse(result.get("success"))
        text = result["contentItems"][0]["text"]
        self.assertIn("allowed_read_tools entries must be from:", text)
        self.assertNotIn("must be one of", text.lower())

    def test_duplicate_plan_returns_failure_result(self) -> None:
        rpc = MagicMock()
        row = {"native_turn_id": "turn-1", "governed_plan": {"read_objective": "x"}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "conversation.json"
            obj = {
                "id": 8,
                "method": "item/tool/call",
                "params": {
                    "threadId": "thread-1",
                    "turnId": "turn-1",
                    "tool": "biggy_governed_read_plan",
                    "arguments": {},
                },
            }
            _try_handle_governed_plan_tool_request(
                rpc,
                obj,
                row=row,
                receiver="thread-1",
                path=path,
                store={"requests": {}},
                expect_governed_plan=True,
            )
        result = rpc.write.call_args[0][0]["result"]
        self.assertFalse(result.get("success"))
        self.assertIn("already recorded", result["contentItems"][0]["text"].lower())


if __name__ == "__main__":
    unittest.main()
