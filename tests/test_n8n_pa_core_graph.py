"""Semantic n8n graph traversal for PA Core GPT tier candidate."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

FORBIDDEN_ORDINARY_NATIVE = frozenset(
    {
        "Jarvis II Decision Agent",
        "LM Studio 120B Decision Model",
        "Local 120B Plan",
        "Build 120B Plan Request",
    }
)

NODE_BIN = shutil.which("node")

# Tracked sanitized export (mirrors jarvis-n8n/workflows/p0/Jarvis-II-PA-Core-POC-gpt-tier.json).
PA_CORE_GPT_TIER_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "pa_core_gpt_tier_workflow.json"
PA_CORE_GPT_TIER_FIXTURE_SHA256 = "18abb6d029945518828ac9cddd88b03ac744945fb59ac0a3535e865ff2923dbd"
PA_CORE_GPT_TIER_WORKFLOW_ID = "cD6uUqpzXQl3n3iU"
PA_CORE_GPT_TIER_NODE_COUNT = 79


def _workflow_path() -> Path:
    if not PA_CORE_GPT_TIER_FIXTURE.is_file():
        raise FileNotFoundError(f"missing tracked fixture {PA_CORE_GPT_TIER_FIXTURE}")
    return PA_CORE_GPT_TIER_FIXTURE


def _load() -> dict:
    return json.loads(_workflow_path().read_text(encoding="utf-8"))


def _edges(con: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for src, data in con.items():
        outs: list[str] = []
        for branch in data.get("main", []):
            for e in branch:
                outs.append(e["node"])
        out[src] = outs
    return out


def _reachable_from(start: str, edges: dict[str, list[str]]) -> set[str]:
    seen: set[str] = set()
    stack = [start]
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        stack.extend(edges.get(n, []))
    return seen


def _workflow_js(node_name: str) -> str:
    wf = _load()
    for n in wf.get("nodes") or []:
        if n.get("name") == node_name:
            return str(n.get("parameters", {}).get("jsCode") or "")
    raise KeyError(node_name)


def _node_run(script: str) -> dict:
    assert NODE_BIN, "node required"
    result = subprocess.run([NODE_BIN, "-e", script], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr or result.stdout
    return json.loads(result.stdout)


def _run_n8n_code_capture_return(code: str, prelude: str) -> str:
    patched = re.sub(r"return\s*\[\{\s*json:", "items = [{json:", code, count=1)
    escaped = patched.replace("\\", "\\\\").replace("`", "\\`")
    return f"""
{prelude}
let items = null;
const run = new Function('$', '$json', `{escaped}`);
run($, $json);
"""


def _run_node_json(node_name: str, prelude: str, input_json: dict | None = None) -> dict:
    script = _run_n8n_code_capture_return(_workflow_js(node_name), prelude)
    script = f"const $json = {json.dumps(input_json or {})};\n" + script + "\nconsole.log(JSON.stringify(items[0].json));"
    return _node_run(script)


class N8nPaCoreGraphTests(unittest.TestCase):
    def test_tracked_workflow_fixture_identity(self) -> None:
        raw = PA_CORE_GPT_TIER_FIXTURE.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), PA_CORE_GPT_TIER_FIXTURE_SHA256)
        wf = _load()
        self.assertEqual(wf.get("id"), PA_CORE_GPT_TIER_WORKFLOW_ID)
        self.assertEqual(len(wf.get("nodes") or []), PA_CORE_GPT_TIER_NODE_COUNT)

    def test_workflow_name_not_suffixed_offline(self) -> None:
        wf = _load()
        self.assertEqual(wf.get("name"), "Jarvis II — PA Core POC")

    def test_native_gpt_route_skips_local_120b_nodes(self) -> None:
        wf = _load()
        edges = _edges(wf["connections"])
        reached = _reachable_from("Normalize Native GPT Plan", edges)
        for bad in FORBIDDEN_ORDINARY_NATIVE:
            self.assertNotIn(bad, reached, f"native plan path must not reach {bad}")
        self.assertIn("Governed PA Response", reached)

    def test_heavy_route_can_reach_decision_agent(self) -> None:
        wf = _load()
        edges = _edges(wf["connections"])
        reached = _reachable_from("Load Durable Context", edges)
        self.assertIn("Build 120B Plan Request", reached)
        self.assertIn("Jarvis II Decision Agent", reached)

    def test_ordinary_classify_model_branch_gated_before_agent(self) -> None:
        wf = _load()
        edges = _edges(wf["connections"])
        det_false = wf["connections"]["Deterministic Plan?"]["main"][1]
        self.assertEqual(det_false[0]["node"], "Allow 120B Decision Agent")
        allow_false = wf["connections"]["Allow 120B Decision Agent"]["main"][1]
        self.assertEqual(allow_false[0]["node"], "Governed PA Response")

    def test_route_switch_has_four_branches(self) -> None:
        wf = _load()
        branches = wf["connections"]["PA Route Switch"]["main"]
        self.assertEqual(len(branches), 4)
        targets = {b[0]["node"] for b in branches}
        self.assertIn("Normalize Native GPT Plan", targets)
        self.assertIn("Load Durable Context", targets)
        self.assertIn("Classify Deterministic Plan", targets)
        self.assertIn("Ordinary Outage Deterministic Reads", targets)

    def test_normalize_js_maps_tools_only_from_native_plan(self) -> None:
        from api.pa_core_gpt_plan_adapter import native_plan_to_agent_plan

        plan = native_plan_to_agent_plan(
            {
                "read_objective": "Calendar only",
                "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
                "allowed_read_tools": ["calendar_read"],
                "provenance": "native_gpt_json_final",
                "calendar_window": {
                    "time_min": "2026-10-08T05:00:00-05:00",
                    "time_max": "2026-10-09T05:00:00-05:00",
                    "timezone": "America/Chicago",
                },
            }
        )
        self.assertEqual(plan["required_tools"], ["calendar_read"])
        self.assertNotIn("research", plan["required_tools"])
        self.assertEqual(plan["calendar_window"]["timezone"], "America/Chicago")

    def test_normalize_native_gpt_plan_node_preserves_calendar_window(self) -> None:
        norm_js = _workflow_js("Normalize Native GPT Plan")
        self.assertIn("calendar_window:", norm_js)


class N8nNativePlanWeatherFlowTests(unittest.TestCase):
    @unittest.skipIf(NODE_BIN is None, "node not on PATH")
    def test_normalize_native_gpt_plan_preserves_weather(self) -> None:
        norm_js = _workflow_js("Normalize Native GPT Plan")
        cases = [
            (
                "seattle_regional",
                {
                    "read_objective": "Seattle 7-day forecast",
                    "structured_intent": {"kind": "owner_read"},
                    "allowed_read_tools": ["weather_read"],
                    "provenance": "native_gpt_json_final",
                    "delivery_presentation": "weather_summary_card",
                    "weather_operation": "regional_forecast",
                    "weather_parameters": {
                        "location_label": "Seattle, WA",
                        "postal_code": "98101",
                        "region": "us-west",
                    },
                },
                "98101",
                "regional_forecast",
            ),
            (
                "gulf_storm",
                {
                    "read_objective": "Track Gulf storm",
                    "structured_intent": {"kind": "owner_read"},
                    "allowed_read_tools": ["weather_read"],
                    "provenance": "native_gpt_json_final",
                    "delivery_presentation": "gulf_storm_tracking_map",
                    "weather_operation": "gulf_storm_tracking",
                    "weather_parameters": {
                        "location_label": "Gulf of Mexico",
                        "region": "gulf",
                        "storm_selector": "active_atlantic",
                    },
                },
                "",
                "gulf_storm_tracking",
            ),
        ]
        for label, planning, expect_zip, expect_op in cases:
            prelude = f"""
const req = {{ correlationId: 'c1', gptPlanning: {json.dumps(planning)} }};
const $ = (name) => ({{
  first: () => ({{
    json: name === 'Validate PA Request' ? req : {{ correlationId: 'c1', auditChain: [] }},
  }}),
}});
const $json = {{}};
"""
            script = _run_n8n_code_capture_return(norm_js, prelude)
            script += """
const plan = JSON.parse(items[0].json.body.choices[0].message.content);
console.log(JSON.stringify({ zip: String((plan.weather_parameters||{}).postal_code||''), op: plan.weather_operation }));
"""
            out = _node_run(script)
            self.assertEqual(out["op"], expect_op, label)
            if expect_zip:
                self.assertEqual(out["zip"], expect_zip, label)

    @unittest.skipIf(NODE_BIN is None, "node not on PATH")
    def test_governed_pa_response_native_branch_keeps_weather(self) -> None:
        gov_js = _workflow_js("Governed PA Response")

        def run_governed(plan_obj: dict) -> dict:
            plan_json = json.dumps(plan_obj)
            prelude = f"""
const req = {{ correlationId: 'c1', objective: 'x', auditChain: [] }};
const $ = (name) => ({{ first: () => ({{ json: req }}) }});
const $json = {{ plannerPath: 'native_gpt_plan', body: {{ choices: [{{ message: {{ content: {json.dumps(plan_json)} }} }}] }} }};
"""
            script = _run_n8n_code_capture_return(gov_js, prelude)
            script += """
const row = items[0].json;
console.log(JSON.stringify({
  op: row.weather_operation,
  zip: row.weatherLocation,
  radar: row.radarRequested,
  planOp: row.answer.plan.weather_operation,
  planZip: row.answer.plan.weather_parameters.postal_code,
}));
"""
            return _node_run(script)

        plan = {
            "intent": "owner_read",
            "required_tools": ["weather"],
            "read_objective": "Seattle forecast",
            "weather_operation": "regional_forecast",
            "weather_parameters": {"postal_code": "98101", "location_label": "Seattle, WA"},
            "delivery_presentation": "weather_summary_card",
        }
        out = run_governed(plan)
        self.assertEqual(out["op"], "regional_forecast")
        self.assertEqual(out["zip"], "98101")
        self.assertEqual(out["planOp"], "regional_forecast")
        self.assertEqual(out["planZip"], "98101")
        self.assertFalse(out["radar"])

        plan2 = {
            **plan,
            "weather_operation": "gulf_storm_tracking",
            "delivery_presentation": "gulf_storm_tracking_map",
            "weather_parameters": {"region": "gulf", "storm_selector": "active"},
        }
        out2 = run_governed(plan2)
        self.assertEqual(out2["op"], "gulf_storm_tracking")
        self.assertTrue(out2["radar"])


class N8nNativeCalendarPipelineTests(unittest.TestCase):
    _CALENDAR_PLANNING = {
        "read_objective": "Read calendar for today in America/Chicago",
        "structured_intent": {"kind": "calendar_daily_agenda", "needs_evidence": True, "write_requested": False},
        "allowed_read_tools": ["calendar_read"],
        "provenance": "native_gpt_json_final",
        "calendar_window": {
            "time_min": "2026-10-08T05:00:00-05:00",
            "time_max": "2026-10-09T05:00:00-05:00",
            "timezone": "America/Chicago",
            "expression": "today, October 8, 2026",
        },
    }

    def _normalize(self, planning: dict) -> dict:
        prelude = f"""
const req = {{ correlationId: 'cal-pipe-1', gptPlanning: {json.dumps(planning)}, auditChain: [] }};
const $ = (name) => ({{ first: () => ({{ json: req }}) }});
"""
        return _run_node_json("Normalize Native GPT Plan", prelude)

    def _governed(self, normalized: dict) -> dict:
        prelude = """
const req = { correlationId: 'cal-pipe-1', objective: 'calendar', auditChain: [] };
const $ = (name) => ({ first: () => ({ json: req }) });
"""
        return _run_node_json("Governed PA Response", prelude, normalized)

    @unittest.skipIf(NODE_BIN is None, "node not on PATH")
    def test_native_pipeline_preserves_planner_path_and_agenda(self) -> None:
        normalized = self._normalize(self._CALENDAR_PLANNING)
        self.assertEqual(normalized.get("plannerPath"), "native_gpt_plan")
        governed = self._governed(normalized)
        self.assertEqual(governed.get("plannerPath"), "native_gpt_plan")
        self.assertEqual(governed.get("calendarWindow", {}).get("timezone"), "America/Chicago")

        prepare = _run_node_json(
            "Prepare Calendar Window",
            "const $ = () => ({ first: () => ({ json: {} }) });",
            governed,
        )
        self.assertEqual(prepare.get("calendarWindow", {}).get("timezone"), "America/Chicago")
        self.assertEqual(prepare.get("time_min"), "2026-10-08T10:00:00.000Z")
        self.assertEqual(prepare.get("time_max"), "2026-10-09T10:00:00.000Z")

        retrieve_body = {
            "time_min": prepare["time_min"],
            "time_max": prepare["time_max"],
            "calendar_window": prepare.get("calendarWindow"),
            "native_agenda": True,
        }
        self.assertEqual(retrieve_body["calendar_window"]["expression"], "today, October 8, 2026")

        evidence = {
            "outcome": "conflicts",
            "agenda_text": "Calendar for today:\n9:00 AM – 10:00 AM: Stand-in event",
            "spoken": "Calendar for today:\n9:00 AM – 10:00 AM: Stand-in event",
            "events": [{"summary": "Stand-in event", "status": "confirmed"}],
            "window": prepare.get("calendarWindow"),
            "coverage": {"complete": True},
            "timings": {},
        }
        merge = _run_node_json(
            "Merge Calendar Evidence",
            f"""
const base = {json.dumps(prepare)};
const $ = (name) => ({{ first: () => ({{ json: name === 'Prepare Calendar Window' ? base : base }}) }});
""",
            evidence,
        )
        self.assertIn("Stand-in event", merge.get("spokenText", ""))
        self.assertNotIn("busy calendar event", merge.get("spokenText", "").lower())
        self.assertEqual(merge.get("calendar_evidence", {}).get("agenda_text"), evidence["agenda_text"])

    @unittest.skipIf(NODE_BIN is None, "node not on PATH")
    def test_native_pipeline_rejects_missing_calendar_window(self) -> None:
        missing = dict(self._CALENDAR_PLANNING)
        missing.pop("calendar_window", None)
        governed = self._governed(self._normalize(missing))
        with self.assertRaises(AssertionError):
            _run_node_json(
                "Prepare Calendar Window",
                "const $ = () => ({ first: () => ({ json: {} }) });",
                governed,
            )

    @unittest.skipIf(NODE_BIN is None, "node not on PATH")
    def test_trip_calendar_merge_keeps_trip_spoken_text(self) -> None:
        trip_base = {
            "plannerPath": "native_gpt_plan",
            "requestedTools": ["calendar_read", "maps"],
            "spokenText": "Trip base spoken",
            "status": "TOOL_PENDING",
        }
        evidence = {
            "spoken": "I found 1 busy calendar event in that date window.",
            "events": [{"summary": "Busy"}],
            "outcome": "conflicts",
            "timings": {},
        }
        merge = _run_node_json(
            "Merge Calendar Evidence",
            f"""
const base = {json.dumps(trip_base)};
const $ = (name) => ({{ first: () => ({{ json: name === 'Prepare Calendar Window' ? base : base }}) }});
""",
            evidence,
        )
        self.assertEqual(merge.get("spokenText"), "Trip base spoken")
        self.assertIn("busy calendar event", evidence["spoken"].lower())


if __name__ == "__main__":
    unittest.main()
