# Active trip context

Biggy derives session-local short-term trip context from the saved conversation and completed A.R.G.U.S. map results. No separate cache or model call owns this state. Reopening the same saved chat reconstructs the context; a different chat does not inherit it.

The context includes route endpoints, the initiating request, later owner corrections, dates/traveler counts/preferences as quoted conversation, and ordered recommendation choices. Native GPT and Realtime receive the same projection. Typed and transcribed travel follow-ups use the existing governed handoff rather than treating a newer native map reply as an unrelated Biggy turn.

The PA Core tool-continuation request carries `trip_context` with schema `biggy.pa.active-trip.v1`. Core checks session identity, source marker, shape and size, exposes it as `tripContext`, and supplies it to its planner context. This is retained conversation data, not execution permission or fresh source evidence. Native GPT still makes the governed plan; Core owns approved retrieval. The existing process-local ten-turn PA buffer is preserved for older non-trip continuations.

A new completed destination replaces the old trip. Explicit cancel/forget/end or start-new-trip language prevents reuse of the prior trip. Refreshing results for the same destination retains earlier preferences and option ordering. Context is bounded (22,000 characters of recent turns, initiating request separately, up to twelve option groups); `history_truncated` signals dropped older turns. Exact older corrections beyond that bound are not guaranteed.

Current travel sources provide public POIs. Remembering a hotel selection does not implement room availability, reservations or payments. Fresh governed research is required for changing information; booking execution remains separate.

Core finals now acknowledge the native planning history only after the exact matching final text and Core request/session/operation/execution receipt are saved in the GUI transcript. This also reconciles already-saved finals before the next native turn, without replaying inference or tool execution.

## GPT-selected Core handoff

Browser Realtime and CENTER pedal advertise `handoff_to_pa_core`. GPT can choose
it for a current tool-backed job or a contextual follow-up without an exact
ARGUS command phrase. This function accepts no arguments: the transport forwards
the bound turn's original owner text, and Core receives its existing saved
conversation context and retains planning, capability and authorization checks.
The Realtime turn must save successfully before transfer. Cancelled, interrupted,
foreign-response, malformed and repeated tool calls cannot start another job.
Explicit ARGUS requests retain their existing direct Core shortcut. General
conversation remains in the fast voice lane. The tool does not add booking,
payment or other unsupported capabilities, nor does tool selection prove execution.

Travel-panel hydration retains the loaded map and selected category when the
same session, correlation and visual payload are refreshed during speech or
progress polling. A changed result invalidates the previous visual generation;
HOME, explicit dismissal and non-travel ownership keep their existing teardown.
