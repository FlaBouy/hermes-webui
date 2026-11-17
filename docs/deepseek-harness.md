# DeepSeek Harness in Biggy

Biggy's composer has a **Runtime** selector: Hermes (default) or DeepSeek Harness.
Choose it in an empty conversation. Each conversation persists its runtime; use
New conversation to choose a different runtime. Existing conversations remain
Hermes. Responses, live reasoning, tool calls, Stop and saved history use Biggy's
existing interface and SSE/replay channel. There is no separate Harness Web UI.

Harness uses the existing official `@deepseek-ai/dsh` 0.2.1-rc.2 installation and
its full `sdk` profile. Biggy forwards the upstream live assistant stream and
translates durable root tool events. The native Harness log owns model context,
tools, compaction and session resume. Biggy's sidecar owns visible conversation
history and runtime identity. The selected Biggy profile's normal resolver owns
model, endpoint, context and reasoning settings; an ephemeral adapter declaration
passes those values to the SDK. It does not edit LM Studio or Harness settings.
The existing `dsh` launcher and platform policy remain the permission owners.

No custom turn quota, input cap, output-token cap, inference deadline, tool
suppression, fixed-model list, filesystem policy or network policy is added.
Upstream package behavior and existing platform permissions still apply.
At installation verification, Biggy resolved GPT-OSS 120B / medium reasoning /
32,768 effective context. That existing context remains below the owner's
historical 64k Hermes requirement. This integration does not reload or change it.

The SDK has no cancel RPC. Biggy Stop signals only its owned runtime process
group, following the SDK contract; the normal Biggy cancel path preserves the
visible prefix. A subsequent turn resumes the exact persisted Harness session.
Missing native history is reported as an error rather than silently replaced.
No background Harness Web service is created or required.

Verification must include an actual Biggy conversation: select Harness, stream a
reply, perform an authorized harmless tool action, Stop, reload, and resume.
HTTP health and initialization alone are insufficient. Existing menus remain
independent Biggy controls. Acoustic playback and a physical pedal press require
separate physical evidence; availability indicators are not that evidence.

Specialized Hermes ephemeral aside commands retain their existing Hermes path;
the selected Harness runtime owns ordinary conversation turns. Existing Biggy
voice/PTT controls retain their established path. Physical audio and pedal
operation were not exercised by this integration.

Managed Workspace discussions and original-directory recovery keep their existing
authorization owners and refusal semantics. Runtime selection does not bypass
those governed routes.
