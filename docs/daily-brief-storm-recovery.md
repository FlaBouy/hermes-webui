# Daily Brief storm and collection recovery

The saved Brief and latest explicit collection request have separate identities
and clocks. A partial saved Brief can satisfy daily morning preparation, but
must not hide a newer failed or unresolved request. A newer explicit committed
result becomes current; older unresolved attempts remain retained and are never
replayed automatically. Daily preparation is not a continuous freshness monitor.

A synchronous native entry failure is recorded as `not_started` only when the
native journal confirms that the exact request has no admission or execution.
Any existing or unverifiable native state remains uncertain. Bounded diagnostic
codes are retained; provider payloads, credentials and arbitrary exception text
are excluded. Failed HTTP requests are not described as active collection.

Active cyclones are read from the existing official NHC CurrentStorms JSON
endpoint inside the retained weather source grant. The full response covers NHC
Atlantic, Eastern Pacific and Central Pacific identifiers without a local/Gulf
filter. Retrieval freshness is 15 minutes; each storm's advisory freshness is
independently limited to seven hours. Stale advisories remain labeled. An empty
response does not establish a quiet formation outlook or local safety.

HAL weather-cache build time cannot qualify NHC freshness. Cache tropical data
without source clocks is explicitly unavailable. A fresh local HAL display must
preserve separately collected NHC rows rather than replacing them with local
weather. Local alert coverage remains a separate point-specific source.

Regression checks use disposable journals, saved historical cache input, fake
public clients and an in-memory DOM. They do not collect live sources or submit
native work.

Security Gate enrollment can hold native/Core outbound processing before native
admission. `privacy_gate_held` is a failed start, not an in-flight collection.
The Brief must state that hold explicitly and preserve the saved snapshot.
This repair neither disables Security Gate nor creates an outbound approval.
