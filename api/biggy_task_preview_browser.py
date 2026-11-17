"""Staged task-owned presentation adapter. Never attaches to an existing browser.

All model inputs are finite symbolic actions. No URLs, selectors, JS, credentials,
profile directories, session IDs or host windows can be supplied by the model.
Static source is observed from the installed owner; API data stays unavailable.
This is a presentation test, not backend/action/physical-screen acceptance.
"""

from contextlib import AbstractContextManager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from datetime import datetime, timezone
import hashlib
import json
import uuid
from playwright.sync_api import sync_playwright, expect

ORIGIN = "https://smedley.tail061f03.ts.net:8790"
ORB = (
    "chat",
    "tasks",
    "kanban",
    "skills",
    "memory",
    "spaces",
    "profiles",
    "todos",
    "insights",
    "logs",
    "settings",
    "tools",
)
ARMORY = {
    "catalog": "OPEN TOOL ARMORY",
    "connections": "MANAGE CONNECTIONS",
    "find": "FIND NEW TOOLS",
    "custom": "ADD CUSTOM TOOL",
    "biggy": "BIGGY TOOLS",
}
PA_CATEGORIES = ('phone', 'travel', 'planner', 'calendar', 'mail', 'weather', 'lodging', 'meals', 'entertainment', 'fuel', 'tasks', 'notes', 'alerts')
SETTINGS_SECTIONS = ('conversation', 'appearance', 'preferences', 'providers', 'plugins', 'extensions', 'system', 'help')
ADDED_DESTINATIONS = ('pa_phone', 'pa_travel', 'pa_planner', 'pa_calendar', 'pa_mail', 'pa_weather', 'pa_lodging', 'pa_meals', 'pa_entertainment', 'pa_fuel', 'pa_tasks', 'pa_notes', 'pa_alerts', 'settings_conversation', 'settings_appearance', 'settings_preferences', 'settings_providers', 'settings_plugins', 'settings_extensions', 'settings_system', 'settings_help', 'armory_catalog', 'armory_connections', 'armory_find', 'armory_custom', 'vision_menu')

ACTIONS = (
    ("inspect",)
    + tuple("orb:" + x for x in ORB)
    + tuple("armory:" + x for x in ARMORY)
    + tuple("pa:" + x for x in PA_CATEGORIES)
    + tuple("settings:" + x for x in SETTINGS_SECTIONS)
    + ("vision:menu", "armory:close")
)
SCHEMA = {
    "name": "biggy_task_preview",
    "description": "Navigate only this admitted task-owned isolated Biggy preview and return observed presentation. Backend data is withheld.",
    "parameters": {
        "type": "object",
        "additionalProperties": False,
        "properties": {"action": {"type": "string", "enum": list(ACTIONS)}},
        "required": ["action"],
    },
}


class TaskPreview(AbstractContextManager):
    def __init__(self, evidence: Path):
        self.evidence = evidence.resolve(strict=True)
        self.id = str(uuid.uuid4())
        self.network = []
        self.assets = {}
        self.receipts = []
        self.errors = []
        self.closed = True

    def __enter__(self):
        self.temp = TemporaryDirectory(prefix="biggy-astra27-preview-")
        self.pw = sync_playwright().start()
        self.ctx = self.pw.chromium.launch_persistent_context(
            Path(self.temp.name) / "owned",
            headless=True,
            service_workers="block",
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            args=[
                "--mute-audio",
                "--disable-background-networking",
                "--disable-component-update",
                "--no-first-run",
            ],
            viewport={"width": 1440, "height": 1000},
            accept_downloads=False,
        )
        self.ctx.route("**/*", self._gate)
        self.ctx.route_web_socket("**/*", lambda ws: ws.close())
        self.page = self.ctx.pages[0]
        self.page.on("pageerror", lambda e: self.errors.append(str(e)[:300]))
        self.page.on("popup", lambda page: page.close())
        try:
            assert self.page.goto(
                ORIGIN + "/", wait_until="domcontentloaded", timeout=15000
            ).ok
            self.page.wait_for_function(
                "typeof S==='object'&&document.querySelector('#btnSend')?.onclick",
                timeout=15000,
            )
            # Preview-local state only. No session record or authenticated owner scope.
            self.page.evaluate("S.activeProfile='biggy';S.session=null;S.messages=[]")
            expect(
                self.page.get_by_role("button", name="TOOLS", exact=True)
            ).to_be_visible(timeout=15000)
            self.closed = False
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _gate(self, route):
        req = route.request
        u = urlsplit(req.url)
        path = u.path
        record = {"method": req.method, "path": path, "disposition": "blocked"}
        self.network.append(record)
        if req.method != "GET" or f"{u.scheme}://{u.netloc}" != ORIGIN:
            return route.abort()
        if path == "/" or path.startswith("/static/"):
            response = route.fetch(max_redirects=0, max_retries=0, timeout=15000)
            body = response.body()
            digest = hashlib.sha256(body).hexdigest()
            if path in self.assets and self.assets[path] != digest:
                return route.abort()
            self.assets[path] = digest
            record["disposition"] = "static-read"
            return route.fulfill(response=response)
        if path == "/health":
            # Synthetic readiness for this disposable shell only. No backend
            # health is fetched or established; domain APIs remain withheld.
            record["disposition"] = "synthetic-shell-readiness"
            return route.fulfill(json={
                "status": "ok", "preview_only": True,
                "source": "synthetic_shell_readiness", "live_health_verified": False,
            })
        record["disposition"] = "unavailable-fixture"
        if path == "/api/sessions":
            return route.fulfill(json={"sessions": []})
        if path == "/api/session":
            return route.fulfill(json={"session": None})
        if path == "/api/profile/info":
            return route.fulfill(json={"name": "biggy"})
        if path == "/api/onboarding/status":
            return route.fulfill(json={"needs_onboarding": False})
        if path.startswith("/api/") or path.startswith("/paperclip/api/"):
            return route.fulfill(
                status=503,
                json={"error": "Task preview: backend data deliberately unavailable"},
            )
        return route.abort()

    def perform(self, request):
        if self.closed:
            raise ValueError("preview_closed")
        if (
            not isinstance(request, dict)
            or set(request) != {"action"}
            or request["action"] not in ACTIONS
        ):
            raise ValueError("preview_action_not_allowed")
        if self.page.url != ORIGIN + "/":
            raise ValueError("preview_origin_changed")
        action = request["action"]
        before = self.inspect()
        if action.startswith("orb:"):
            self.page.get_by_role(
                "button", name=action.split(":")[1].upper(), exact=True
            ).click(timeout=7000)
            if action == "orb:tools":
                expect(self.page.locator("#biggyToolsRail")).to_be_visible(
                    timeout=12000
                )
            else:
                target = {"spaces": "workspaces"}.get(
                    action.split(":")[1], action.split(":")[1]
                )
                self.page.wait_for_function(
                    "target=>(document.querySelector('main.main')?.dataset.biggyHermesPanel||'chat')===target",
                    arg=target,
                    timeout=12000,
                )
        elif action in tuple("armory:" + x for x in ARMORY):
            pane = self.page.get_by_test_id("biggy-tool-armory-pane")
            if pane.count():
                pane.get_by_role("button", name="Close Armory", exact=True).click(timeout=7000)
            self.page.locator(".biggy-tool-armory").get_by_role(
                "button", name=ARMORY[action.split(":")[1]], exact=True
            ).click(timeout=7000)
            expect(self.page.get_by_test_id("biggy-tool-armory-pane")).to_be_visible(
                timeout=10000
            )
        elif action.startswith("pa:"):
            # Only the finite category launcher is clicked. All backend requests
            # remain blocked by the existing preview gate.
            toggle = self.page.locator("#biggyPaToggle")
            target = self.page.locator("#biggyCatRail-" + action.split(":")[1])
            if not target.is_visible():
                toggle.click(timeout=7000)
            target.click(timeout=7000)
            expect(target).to_have_attribute("aria-pressed", "true")
        elif action.startswith("settings:"):
            if self.inspect()["panel"] != "settings":
                self.page.get_by_role("button", name="SETTINGS", exact=True).click(timeout=7000)
            section = action.split(":")[1]
            # Biggy's approved brand overlays the original Settings sidebar.
            # Invoke only this existing finite local presentation function;
            # no arbitrary script/selector/function comes from model input.
            self.page.evaluate("section => switchSettingsSection(section, {fromSidebarItem:true})", section)
            expect(self.page.locator("#settingsPane" + section.title())).to_be_visible(timeout=7000)
        elif action == "vision:menu":
            self.page.locator("#biggyVision").click(timeout=7000)
            expect(self.page.get_by_role("menuitem", name="Overview", exact=True)).to_be_visible(timeout=7000)
        elif action == "armory:close":
            self.page.get_by_test_id("biggy-tool-armory-pane").get_by_role(
                "button", name="Close Armory", exact=True
            ).click()
            expect(self.page.get_by_test_id("biggy-tool-armory-pane")).to_have_count(0)
        after = self.inspect()
        receipt = {
            "schema": "biggy.task-preview-observation.v1",
            "preview_id": self.id,
            "sequence": len(self.receipts) + 1,
            "at": datetime.now(timezone.utc).isoformat(),
            "action": action,
            "before": before,
            "after": after,
            "scope": "disposable_task_browser_presentation_only",
            "backend_data": "withheld",
            "owner_screen_access": False,
        }
        self.receipts.append(receipt)
        return receipt

    def inspect(self):
        observed = self.page.evaluate("""()=>({url:location.href,panel:document.querySelector('main.main')?.dataset.biggyHermesPanel||'chat',
          toolsVisible:!!document.querySelector('#biggyToolsRail:not([hidden])'),
          orbActions:Array.from(document.querySelector('#j-orb')?.shadowRoot?.querySelectorAll('.menu-button')||[]).map(x=>x.dataset.action),
          armoryButtons:Array.from(document.querySelectorAll('.biggy-tool-armory button')).map(x=>x.textContent.trim()),
          armoryText:document.querySelector('[data-testid="biggy-tool-armory-pane"]')?.innerText.slice(0,5000)||null,
          paCategory:document.querySelector('.biggy-category-rail-btn[aria-pressed="true"]')?.dataset.category||null,
          paPanelText:document.getElementById('biggyTravelPanel')?.innerText.slice(0,3000)||null,
          settingsSection:document.querySelector('#settingsMenu .side-menu-item.active')?.dataset.settingsSection||null,
          visionMenuVisible:!!document.querySelector('#biggyVisionMenu:not([hidden])'),
          visionEntries:Array.from(document.querySelectorAll('#biggyVisionMenu [role="menuitem"]')).map(x=>x.textContent.trim()),
          sidebarPanels:Array.from(document.querySelectorAll('.rail .nav-tab[data-panel]')).map(x=>x.dataset.panel)})""")
        observed["previewHealth"] = {
            "kind": "synthetic_shell_readiness", "live_health_verified": False,
            "request_count": sum(x.get("disposition") == "synthetic-shell-readiness" for x in self.network),
        }
        return observed

    def __exit__(self, *args):
        self.closed = True
        try:
            if hasattr(self, "ctx"):
                self.ctx.close()
        finally:
            if hasattr(self, "pw"):
                self.pw.stop()
            if hasattr(self, "temp"):
                self.temp.cleanup()
            (self.evidence / "preview-results.json").write_text(
                json.dumps(
                    {
                        "preview_id": self.id,
                        "receipts": self.receipts,
                        "assets": self.assets,
                        "network": self.network,
                        "page_errors": self.errors,
                        "closed": True,
                    },
                    indent=2,
                )
            )


if __name__ == "__main__":
    import sys

    destination = sys.argv[2]
    if destination not in (*ORB, "biggy_tools", *ADDED_DESTINATIONS):
        raise ValueError("preview_destination_invalid")
    with TaskPreview(Path(sys.argv[1])) as preview:
        if destination == "biggy_tools":
            preview.perform({"action": "orb:tools"})
            receipt = preview.perform({"action": "armory:biggy"})
            expect(
                preview.page.get_by_test_id("biggy-tool-armory-pane").get_by_role(
                    "heading", name="Biggy Tools", exact=True
                )
            ).to_be_visible()
        elif destination.startswith("pa_"):
            receipt = preview.perform({"action": "pa:" + destination[3:]})
        elif destination.startswith("settings_"):
            receipt = preview.perform({"action": "settings:" + destination[9:]})
        elif destination.startswith("armory_"):
            preview.perform({"action": "orb:tools"})
            receipt = preview.perform({"action": "armory:" + destination[7:]})
        elif destination == "vision_menu":
            receipt = preview.perform({"action": "vision:menu"})
        else:
            receipt = preview.perform({"action": "orb:" + destination})
        preview.page.screenshot(path=Path(sys.argv[1]) / "preview.png")
        packet = {
            "destination": destination,
            "receipt": receipt,
            "backend_data": "withheld",
            "closed": True,
        }
    packet["static_asset_hashes"] = preview.assets
    packet["evidence_files"] = {
        name: hashlib.sha256((Path(sys.argv[1]) / name).read_bytes()).hexdigest()
        for name in ("preview.png", "preview-results.json")
    }
    print(json.dumps(packet))
