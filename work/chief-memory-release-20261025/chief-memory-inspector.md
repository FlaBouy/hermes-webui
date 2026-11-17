# Chief Memory Inspector

The existing Biggy Memory panel includes **Chief Memory Inspector**, an authenticated same-origin read-only view. It reads an explicit allowlist of Shared Memory Stores sources and requests the existing Workspace lifecycle snapshot through its established owner-session bridge. No POC fixture, test credential, model call, memory writer, worker, queue or native-Chief send is installed.

Views: Working, Incidents and handoff, Knowledge, Procedures and Decisions. Working reports unavailable when the upstream snapshot does not exist or cannot be authorized; it never substitutes an empty desk. Procedures remain unregistered until reviewed content-pinned adoption exists. Shared documents remain source evidence with UNKNOWN claim authority/date/supersession unless separately curated. Source storage time and collection time are shown separately from source date.

Each document read hashes and extracts from the same bounded open descriptor. Only configured IDs can be read; clients cannot select filesystem paths. Excerpts are at most 200 lines, initial excerpts 25, maximum source 2 MB. Content renders as text. No cache of private source content is persisted. Sources, history, application ledgers and credentials are unchanged.

Routes: GET `/chief-memory/` serves the inspector behind existing authentication and Biggy profile checks. GET `/api/biggy/chief-memory?view=semantic` returns a bounded view; source pagination uses configured `source`, `start`, `end`. Duplicate/unknown arguments are rejected. Responses are no-store. POST is refused. Static HTML/JS/CSS contain no source content or credentials.

The UI is embedded in the existing Memory detail area, clears its iframe when Memory reloads, aborts replaced requests and clears fetched content on page teardown. Desktop and narrow screens retain all controls. It does not create a new Chief or assert that Chief currently knows the documents.

Validation uses repository test runner `./scripts/test.sh tests/test_chief_memory_inspector.py -q`, plus relevant auth/profile tests and browser checks. Deployment must compare exact pre-change hashes, retain backups, and attest loaded release and served files. Rollback restores only the files in that release manifest after verifying they have not changed again; it never restores databases or replays uncertain operations.
