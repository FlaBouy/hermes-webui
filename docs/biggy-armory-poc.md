# Biggy remote Tool Armory

Tools opens Biggy’s own central pane below the Top Rail. Open Tool Armory,
Manage Connections, Find New Tools and Add Custom Tool select real views in
that same pane. The existing Workspace geometry, colors, fonts, resize,
Escape/Home/pagehide and launcher-focus lifecycle remain in use.

## Saved tools and custom endpoints

The curated25cards remain. Add Custom Tool saves a name, description and public
HTTPS remote MCP endpoint; Edit and Remove are available under Manage
Connections. Saved custom entries survive page/server reload. Saving and
browsing do not contact the remote server. Endpoint replacement clears previous
validation. Concurrent edits use revisions; a stale result cannot overwrite a
new edit, pause or disconnect.

Only public endpoints with no embedded credentials are supported. Userinfo,
query/fragment credentials, known personal endpoint forms and private network
destinations are refused. The user confirms the endpoint is public. Endpoint
paths are omitted from browser projections and errors. State is profile-bound
under Biggy's home in `webui/armory-remote.json`, atomic and mode0600, separate
from Hermes/V8/Claude configuration. No credentials are imported or saved.

## Find New Tools

Search sends an explicit bounded request to the official public MCP registry
`/v0.1/servers?version=latest&search=...`; the registry searches server names,
not semantic descriptions. Results show remote public MCP entries only. Details
opens their description; Add to Biggy saves the selected result from a short
server-held selection. Adding does not connect, probe or install software.
Local/package-only results are outside this release; no npx, uvx, Claude CLI or
package installation is performed.

## Manage Connections

Validate Connection is an explicit, authless, read-only protocol test:
`initialize` → `notifications/initialized` → `tools/list`. A successful response
must carry actual JSON-RPC results and complete bounded tool discovery. The
state records Validated, a timestamp and discovered tool count/names. No tool is
invoked and no model call is made. Cloudflare docs uses the current public
`https://docs.mcp.cloudflare.com/mcp` endpoint. Account-authenticated cards show
that sign-in setup is still required; this release has no token/OAuth custody.

Pause clears validation and prevents a new test until Resume. Resume returns
to Saved and requires validation again. Disconnect locally clears Biggy's
validation record; it does not revoke any provider account grant. Failed
revalidation clears old success to Needs attention. A saved or previously
validated card never means enabled for Biggy tool execution: execution remains
unimplemented and no entry is added to the model/API tool lane.

Each remote request uses public DNS validation and a pinned IP with original
TLS hostname verification, no ambient proxy or redirects,3-second bounded DNS
wait,10-second network deadline,256KiB response cap and at most3 tool-list pages.
No background polling, browsing probe or automatic reconnection occurs.

## Verification and limits

Focused tests use synthetic transports and temporary stores for protocol/state,
auth/CSRF/profile gating, malicious destinations, failed validation and races.
The isolated browser preview uses synthetic registry/MCP data and is not proof
of a real external service. Actual public registry/Cloudflare validation must be
recorded separately after the reviewed production release. No account access,
credential storage, tool invocation, local installation or V8 runtime dependency
is included. Existing uncertain Core requests and HA/voice state are untouched.
