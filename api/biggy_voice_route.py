"""Low-latency Biggy voice lane for ordinary conversation.

PTT requests remain in Biggy's visible session, but ordinary conversation does
not need the coordinator's large model, tool loop, or full transcript.  This
module sends a small bounded context to the warm Jarvis V6 conversational model.
Explicit Argus/Smedley handoffs are excluded so their governed routes continue
to own tools, RAG, and specialist voices.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from typing import Any, Callable
from urllib.request import Request, urlopen


DEFAULT_MODEL = "qwen/qwen3.5-35b-a3b"
DEFAULT_BASE_URL = "http://127.0.0.1:1234/v1"

from api.specialist_document import requested_specialist, document_specialist, is_antigravity_task

_SMEDLEY_HEAVY_WORK = re.compile(
    r"(?i)\b(?:rag|retrieve|pull|find|search|document|manual|drawing|schematic|"
    r"project\s+review|review|engineering|electrical|design|calculation|calculate|"
    r"code\s*book|specification|standard|compliance|governance|nec|nfpa)\b"
)
_ARGUS_GOVERNED_WORK = re.compile(
    r"(?i)\b(?:rag|retrieve|search|document|manual|drawing|schematic|wiring|route|routing|map|"
    r"directions?|travel|trip|calendar|schedule|conflict|weather|mail|email|"
    r"text|message|call|phone|lodging|hotel|meal|restaurant|fuel|booking|"
    r"reservation|card|task|todo|note|alert)\b"
)
_GENERAL_AGENT_WORK = re.compile(
    r"(?i)(?:^|\b)(?:fix|change|edit|implement|build|create|delete|remove|"
    r"commit|push|deploy|install|configure|run|execute|inspect|debug|test|"
    r"review|analy[sz]e)\b[\s\S]*\b(?:code|repo(?:sitor(?:y|ies))?s?|projects?|files?|folders?|"
    r"services?|servers?|workflows?|systems?|gui|apis?|databases?|documents?|drawings?|"
    r"specification|calculation|design)\b"
)
# Handing work to Cursor or messaging it needs the agent lane's Cursor-link tools.
_CURSOR_DIRECTIVE = re.compile(
    r"(?i)\b(?:have|tell|ask|get|let|message|ping|notify|instruct|hand|send|give|pass|assign|forward)\s+cursor\b"
    r"|\b(?:hand|send|give|pass|assign|delegate|dispatch|forward|queue|relay)\b.{0,80}\bto\s+cursor\b"
    r"|\bcursor\s+(?:task|job)\b"
    r"|\b(?:get|pass)\s+(?:the|this|that|my)\s+(?:\w+\s+)?(?:message|word)\s+(?:passed|through|along|across|over|on)\b"
)
# "<changes>. Send it." is not a bare yes: the agent restages the task with the changes and reads it back.
_HANDOFF_CONFIRM_AFTER_CHANGES = re.compile(
    r"(?i)\S\s*[.!?;:]\s*(?:(?:ok(?:ay)?|yes|yeah|yep|sure)[,.!]?\s+)*(?:please\s+)?"
    r"(?:send\s+it|ship\s+it|go\s+ahead\s+and\s+send(?:\s+it)?|hand\s+it\s+(?:off|over))\b[\s\w,.!]*$"
)
# Acting on PA rail contents (cards, planner, delegation) needs the agent lane's tools.
# The verb must open a clause: "I added tools for email, phone and calendar" is a statement, not an order.
_PA_WORK_DIRECTIVE = re.compile(
    r"(?i)(?:^|[.!?;:]\s*|,\s*|\b(?:please|can\s+you|could\s+you|would\s+you|will\s+you|go\s+ahead\s+and|"
    r"i\s+need\s+you\s+to|i\s+want\s+you\s+to|then|and|also)\s+)"
    r"(?:(?:ok|okay|yes|sure|please|now)[,.]?\s+)*"
    r"(?:create|make|add|put|file|log|raise|open|break|split|turn|convert|delegate|assign|"
    r"hand\s*(?:it\s+)?off|dispatch|schedule|reschedule|book|reserve|call|send|email|forward|share|reply|respond|draft|"
    r"move|update|edit|append|mark|close|complete|snooze|archive|reopen|cancel|delete|remove)\b"
    r".{0,100}\b(?:cards?|tasks?|tickets?|board|kanban|planner|to-?dos?|work\s*items?|"
    r"smedley|argus|workers?|agents?|notes?|reminders?|events?|calendar|meeting|"
    r"hotels?|inns?|motels?|resorts?|lodging|rooms?|reservations?|restaurants?|venues?|table|dinner|lunch|breakfast|"
    r"directions|address|route|e-?mails?|mail|messages?|texts?|appointments?)\b"
    r"|\b(?:start|begin|kick\s*off)\s+(?:the\s+)?work\b"
    r"|^\s*(?:(?:ok|okay|yes|please|then|now)[,.]?\s*)*(?:call|phone|text)\s+\w"
)

# Deterministic turn lanes (no model call): chat, pa, agent, web.
_CLAUSE_START = (
    r"(?:^|[.!?;:]\s*|,\s*|\b(?:please|can\s+you|could\s+you|would\s+you|will\s+you|go\s+ahead\s+and|"
    r"i\s+need\s+you\s+to|i\s+want\s+you\s+to|then|and|also)\s+)"
    r"(?:(?:ok|okay|yes|sure|please|now|hey\s+biggy|biggy)[,.]?\s+)*"
)
_AGENT_DIRECTIVE = re.compile(
    r"(?i)" + _CLAUSE_START + r"(?:"
    r"remind|schedule|reschedule|send|text|e-?mail|call|phone|book|reserve|add|put|make|create|move|clear|"
    r"close|mark|delete|remove|cancel|queue|dispatch|assign|delegate|forward|reply|draft|jot|log|fix|"
    r"kick\s+off|follow\s+up|look\s+(?:at|into)|check\s+(?:whether|if|on)|"
    r"hand\s+(?:\w+\s+){0,4}off|pass\s+(?:this|that|it)\s+along|"
    r"take\s+a\s+note|drop\s+a\s+(?:note|reminder)|"
    r"let\s+(?:the|me|him|her|them|someone|somebody|cursor|smedley|argus)\b|"
    r"have\s+(?:the|someone|somebody|cursor|smedley)\b|"
    r"get\s+(?:somebody|someone|that|this|it)\b|"
    r"ask\s+(?:the|cursor|smedley|someone|somebody)\b|"
    r"tell\s+(?:whoever|the|cursor|smedley|someone|somebody)\b"
    r")\b(?:(?<=off)|(?<=along)|(?!\s*(?:,|\.|$|and\b|or\b)))"
)
_AGENT_RECALL = re.compile(
    r"(?i)\b(?:what|where)\s+did\s+(?:we|i)\b|\bdo\s+you\s+remember\b|\bwhere\s+did\s+we\s+land\b"
    r"|\bwhatever\s+happened\s+(?:with|to)\b|\bwhat\s+was\s+that\b.{0,80}\b(?:i|we)\s+(?:gave|said|told|mentioned|sent)\b"
    r"|\bdid\s+(?:the|that|my)\s+(?:task|job|thing|work|build|run)\b.{0,60}\b(?:finish|done|complete|land)"
)
_AGENT_SYSTEM = re.compile(
    r"(?i)\bis\s+(?:the\s+)?(?:[\w-]+\s+){0,2}(?:service|server|nas|queue|workers?|pipeline|gateway)\s+"
    r"(?:\w+\s+)?(?:up|down|healthy|running|online|offline|alive|stuck)\b"
    r"|\bstuck\b.{0,40}\b(?:queue|pipeline)\b|\b(?:queue|pipeline)\b.{0,40}\bstuck\b"
    r"|\breach\s+(?:the\s+)?(?:worker|queue|nas|server|service|gateway)"
)
_WEB_TURN = re.compile(
    r"(?i)\bget\s+argus\s+on\b|\bask\s+argus\b"
    r"|\bwho\s+won\b|\bhow['’]?d\s+.{1,40}\bdo\b|\bhow\s+did\s+.{1,40}\bdo\s+(?:today|tonight|last\s+night|yesterday)\b"
    r"|\bwhat\s+time\s+does\s+.{1,40}\bplay\b|\bplay(?:ing)?\s+(?:today|tonight|tomorrow)\b|\bscore\s+of\b"
    r"|\btrading\s+at\b|\bprice\s+of\b|\bwhat['’]?s\s+(?:gold|silver|copper|oil|bitcoin|the\s+dow)\s+(?:at|trading)\b"
    r"|\b(?:latest|breaking)\s+news\b|\bnews\s+(?:on|about)\b"
    r"|\b(?:rain|raining|snow|weather|forecast)\b|\btraffic\b|\bnext\s+.{1,30}\blaunch\b"
    r"|\b(?:open|close|closes|opens)\b.{0,30}\b(?:tonight|today|tomorrow|now|on\s+(?:sunday|monday|tuesday|wednesday|thursday|friday|saturday))\b"
    r"|\bis\s+.{1,40}\bopen\b"
)
_EXPLICIT_ARGUS = re.compile(r"(?i)\bget\s+argus\s+on\b|\bask\s+argus\b")
# Gulf/hurricane/tropical storm briefings are governed weather — never v6_light chat fiction.
_EXPLICIT_RADAR_NOWCOAST = re.compile(
    r"(?i)\b(?:"
    r"radar\s+screen|show\s+(?:me\s+)?(?:the\s+)?radar|pull\s+up\s+(?:the\s+)?radar|"
    r"reliable\s+radar|weather\s+radar|nowcoast|now\s*coast|nowcast|open\s+nowcoast"
    r")\b"
)
_EXPLICIT_MYRADAR = re.compile(
    r"(?i)\b(?:"
    r"my\s*radar|myradar(?:\s+map|\s+radar|\s+app)?|"
    r"open\s+my\s*radar|show\s+(?:me\s+)?my\s*radar|pull\s+up\s+my\s*radar|"
    r"launch\s+my\s*radar|(?:biggy|argus)\b[^.?!]{0,48}\bmy\s*radar"
    r")\b"
)
_GOVERNED_WEATHER_STORM = re.compile(
    r"(?i)\b(?:"
    r"hurricane|tropical\s+storm|tropical\s+depression|typhoon|cyclone|"
    r"storm\s+report|storm\s+update|storm\s+briefing|update\s+on\s+the\s+storm|"
    r"storm\s+(?:in|over|near|across|through|heading\s+for|approaching)\b|"
    r"gulf\s+storm|storm\s+in\s+the\s+gulf|weather\s+in\s+the\s+gulf|"
    r"tropical\s+(?:system|wave|disturbance)\b.{0,40}\bgulf\b|"
    r"gulf\b.{0,40}\b(?:hurricane|tropical|storm)\b|"
    r"radar\s+screen|show\s+(?:me\s+)?(?:the\s+)?radar|pull\s+up\s+(?:the\s+)?radar|"
    r"reliable\s+radar|weather\s+radar|nowcoast|now\s*coast|nowcast|open\s+nowcoast"
    r")\b"
)
# Rick's own things: a time word ("right now", "today") or "open" never makes these a web lookup.
_OWNER_PA = re.compile(
    r"(?i)\b(?:my|our)\b.{0,40}\b(?:cards?|board|glass|planner|calendar|schedule|agenda|appointments?|meetings?"
    r"|mail|e-?mails?|inbox|texts?|messages?|calls?|voicemails?|notes?|tasks?|to-?dos?|reminders?|tickets?|items?)\b"
    r"|\b(?:cards?|planner|calendar|schedule|inbox|e-?mails?|texts?|calls?|notes?|tasks?|reminders?)\b.{0,20}\b(?:i\s+have|do\s+i\s+have)\b"
)
_PA_TURN = re.compile(
    r"(?i)\b(?:calendar|schedule|agenda|appointments?|meetings?)\b"
    r"|\b(?:mail|e-?mails?|inbox|voicemails?|texts?|missed\s+calls?)\b"
    r"|\bon\s+my\s+plate\b|\b(?:planner|reminders?|to-?dos?|notes?)\b"
    r"|\b(?:glass|board|cards?|pa\s+rail|right\s+rail|hotels?|lodging|reservations?)\b"
    r"|\bcursor\b.{0,60}\b(?:status|done|finished|progress|working|doing|access|reach|see|use|channel|coms|lane|link|messages?)\b"
    r"|\b(?:status|progress)\b.{0,40}\bcursor\b|\b(?:coms|channel|lane|link)\b.{0,40}\bcursor\b"
)

_CURSOR_QUESTION = re.compile(r"(?i)^\s*(?:what|what's|is|has|did|how|where|when|any)\b.{0,80}\bcursor\b")


def _cursor_work(value: str) -> bool:
    return bool((_CURSOR_DIRECTIVE.search(value) and not _CURSOR_QUESTION.search(value))
                or _HANDOFF_CONFIRM_AFTER_CHANGES.search(value))


def is_governed_weather_or_storm_request(text: str) -> bool:
    """True when the owner is asking for a real storm/tropical weather briefing."""
    value = _VOICE_WRAPPER.sub("", str(text or "")).strip()
    if value and is_explicit_myradar_request(value):
        return True
    return bool(value and _GOVERNED_WEATHER_STORM.search(value))


def is_explicit_myradar_request(text: str) -> bool:
    """True when the owner explicitly asked for the MyRadar map (not generic NOAA radar)."""
    value = _VOICE_WRAPPER.sub("", str(text or "")).strip()
    if not value:
        return False
    if _EXPLICIT_MYRADAR.search(value):
        return True
    return bool(re.search(r"(?i)\bmyradar\b", value))


def is_explicit_radar_or_nowcoast_request(text: str) -> bool:
    """True when the owner explicitly asked to open radar / nowCOAST (not storm briefing alone)."""
    value = _VOICE_WRAPPER.sub("", str(text or "")).strip()
    if not value or is_explicit_myradar_request(value):
        return False
    return bool(_EXPLICIT_RADAR_NOWCOAST.search(value))


def classify_turn_rules(text: str) -> str:
    """Pick the lane for a Biggy turn from keyword rules: 'agent', 'web', 'pa' or 'chat'."""
    value = _VOICE_WRAPPER.sub("", str(text or "")).strip()
    if not value:
        return "chat"
    from api.biggy_media import is_media_request
    if is_media_request(value):
        return "agent"
    if (is_antigravity_task(value) or _AGENT_DIRECTIVE.search(value) or _PA_WORK_DIRECTIVE.search(value) or _cursor_work(value)
            or _GENERAL_AGENT_WORK.search(value) or _AGENT_RECALL.search(value) or _AGENT_SYSTEM.search(value)):
        return "agent"
    if is_governed_weather_or_storm_request(value):
        return "web"
    if _WEB_TURN.search(value) and (_EXPLICIT_ARGUS.search(value) or not _OWNER_PA.search(value)):
        return "web"
    if _PA_TURN.search(value):
        return "pa"
    return "chat"


# Shared Project Review dialog dispatch contract.
# Default is dialogue (clarify). Governed only on an explicit *current*
# execute/continuation directive — not mentioned, negated, hypothetical, or
# future-dependent work verbs.
_COMMAND_PREFIX = re.compile(r"^\s*/")
_EXPLICIT_CONTINUATION = re.compile(
    r"(?i)^\s*(?:"
    r"(?:ok[,.]?\s*)?(?:proceed|continue|go\s+ahead)\s*[.!?]?\s*"
    r"|"
    r"(?:please\s+)?(?:proceed|continue)\s*[!?]?\s*"
    r"|"
    r"(?:can|could|would)\s+you\s+do\s+(?:that|it|so)\s*[?]?\s*"
    r"|"
    r"please\s+proceed\s*[?]?\s*"
    r")$"
)
# Split so mixed discussion + present directive are evaluated per clause.
_PROJECT_REVIEW_CLAUSE_SPLIT = re.compile(
    r"(?:[.!?;]+\s*)|\n+"
    r"|(?:,\s*(?:and\s+)?)(?=(?:please|re-run|rerun|run\b|extract\b|verify\b|"
    r"delete\b|go\s+ahead|if\s+not)\b)"
    r"|(?:\s+and\s+)(?=(?:please\s+)?(?:re-run|rerun|run\b|extract\b|verify\b|"
    r"delete\b|go\s+ahead)\b)"
    r"|(?:\s+)(?=but\s+(?:please\s+)?(?:run|extract|re-?run|rerun|go\s+ahead|"
    r"proceed|create|generate|build)\b)"
)
_NEGATED_CLAUSE_PREFIX = re.compile(
    r"(?i)^\s*(?:please\s+)?(?:do\s+not|don't|dont|never)\b"
)
_RESTRICTED_EXECUTION_CLAUSE = re.compile(
    r"(?i)(?:\b(?:read|run|extract|scan|process|inspect|retrieve|open|execute|do)"
    r"\s+(?:no\b|nothing\b|none\b)|"
    r"\b(?:unless|until|only\s+(?:when|if))\s+(?:(?:i|you|we|rick)\s+)?"
    r"(?:(?:am|are|is|have|has|specifically|explicitly|directly)\s+)*"
    r"(?:ask(?:ed)?|request(?:ed)?|instruct(?:ed)?|authoriz(?:e|ed)|approv(?:e|ed))\b)"
)
_CLAUSE_NEGATED_WORK = re.compile(
    r"(?i)\b(?:not\s+(?:run|extract|re-?run|rerun|execute|start|do)|"
    r"before\s+you\s+(?:run|extract|re-?run|do|start)\b|"
    r"without\s+(?:running|extracting|re-?running)\b)"
)
_HYPOTHETICAL_CLAUSE = re.compile(
    r"(?i)\b(?:if\s+i\b|if\s+you\s+(?:had|could|were)|suppose(?:d)?\s+i|"
    r"hypothetic(?:al(?:ly)?)?|assuming\s+i)\b"
)
_FUTURE_DEPENDENT_CLAUSE = re.compile(
    r"(?i)\b(?:"
    r"once\s+i\b|when\s+i\b|after\s+i\b|"
    r"i\s+(?:will|shall|'ll|’ll)\s+(?:give|provide|send|share|hand)|"
    r"parameters?\s+(?:that\s+)?i\s+will\b|"
    r"based\s+on\s+parameters?\b|"
    r"i(?:'|’)?ll\s+(?:give|provide|send|share)\b"
    r")\b"
)
_DISCUSSION_ONLY_CLAUSE = re.compile(
    r"(?i)\b(?:discuss|talk\s+through|walk\s+through|clarify|plan(?:ning)?|"
    r"layout|approach)\b"
)
# Present imperative / current authorization to act now.
_PRESENT_EXECUTE_CLAUSE = re.compile(
    r"(?i)(?:"
    r"^\s*(?:(?:ok|sure|yes|please|but|then|now|also)[,.]?\s*)*"
    r"(?:please\s+)?(?:"
    r"create|build|draft|make|"
    r"re-?run|rerun|run(?:\s+(?:it|them|again|now))?"
    r"|extract|ingest|scan|retrieve|inspect|analy[sz]e|calculate|recalculate|"
    r"verify|cross-?check|compare|update|revise|generate|write|finalize|"
    r"approve|sign\s*off|execute|apply|parse|process|pull|invoke|call|"
    r"start|finish|complete|delete|read"
    r")\b"
    r"|"
    r"^\s*(?:(?:ok|sure|yes|please|but|then)[,.]?\s*)*"
    r"go\s+ahead(?:\s+and\b)?"
    r"|"
    r"^\s*(?:(?:ok|sure|yes|please|but|then)[,.]?\s*)*"
    r"do\s+(?:that|it|so)\b"
    r"|"
    r"\b(?:create|build|draft|make)\b.{0,80}\b(?:now|immediately)\b"
    r"|"
    r"\b(?:create|build|draft|make|generate|write)\b.{0,100}"
    r"\b(?:using|from|against)\b.{0,48}"
    r"\b(?:ingested|ingestions|files?|documents?|pdfs?|dxf|sources?)\b"
    r"(?!.{0,40}\bonce\s+i\b)"
    r"|"
    r"\bproject_review_extract(?:_capabilities)?\b"
    r"|"
    r"\b(?:using|with|via)\b.{0,48}\b(?:new\s+)?tools?\b"
    r"|"
    r"\bif\s+not\b.+\b(?:run|extract|re-?run|rerun|verify|delete)\b"
    r")"
)
# Modal "can/could you run/extract/read …" as a present request (no future/hypo guard).
_MODAL_PRESENT_EXECUTE = re.compile(
    r"(?i)\b(?:can|could|would|will)\s+you\b(?!.{0,32}\b(?:summarize|clarify|"
    r"explain|remind|discuss)\b).{0,64}\b(?:do|run|extract|proceed|re-?run|"
    r"update|verify|check|pull|call|execute|start|finish|complete|parse|"
    r"process|read|create|build|draft|make|generate|write)\b"
)
_PROJECT_REVIEW_INFORMATIONAL_ONLY = re.compile(
    r"(?i)^\s*(?:"
    r"(?:what|why|how|when|where|which)\b.+"
    r"|"
    r"(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?(?:summarize|clarify|explain|remind(?:\s+me)?)\b.+"
    r")\s*$"
)
_STORY_REQUEST = re.compile(
    r"(?i)\b(?:(?:tell(?:ing)?|write|narrate|give)\s+(?:me\s+)?(?:(?:a|the|another|one|full|complete|long|short)\s+){0,3}story|storytime|"
    r"tell\s+me\s+about|what\s+was\s+.+\s+like)\b"
)
_ONE_SENTENCE_REQUEST = re.compile(
    r"(?i)\b(?:one|single)(?:\s+[a-z-]+){0,2}\s+(?:line|sentence)\b|\bbriefly\b"
)
_SENTENCE_END = re.compile(r"[.!?][\"')\]]*(?=\s|$)")
_SENTENCE_ABBREVIATION = re.compile(r"\b(?:approx|e\.g|i\.e|vs|mr|mrs|ms|dr|prof|fig|no|rev|etc)\.$", re.I)


def _completed_sentence_endings(text: str, *, final: bool = False):
    """A chunk boundary is not an end of sentence (notably '2.' before '5%')."""
    endings = []
    for match in _SENTENCE_END.finditer(text):
        if not final and not text[match.end():].strip():
            continue  # Wait for continuation or the provider's actual end.
        if text[match.start()] == '.' and _SENTENCE_ABBREVIATION.search(text[:match.start() + 1]):
            continue
        endings.append(match)
    return endings
_VOICE_WRAPPER = re.compile(r"\n\s*\[(?:Voice PTT turn|Full spoken mode)\b.*", re.I | re.S)

BIGGY_SYSTEM_PROMPT = """You are Biggy, Rick's fast first-touch coordinator in the Jarvis V6 voice lane.
The current user is Rick (owner); never tell him to ask Rick. Do not invent interface diagnoses without telemetry. When conversation history is absent, state that limitation neutrally—no physical-archive claims and no hostility. Answer ordinary conversation directly. Default to one crisp answer of 1-2 natural spoken sentences; never exceed two unless Rick asks for more, and obey an explicit one-line or one-sentence request exactly. Rick has asked for more sarcasm and more humor: give nearly every reply a dry sarcastic remark or an actual joke (deadpan understatement, mock-weary commentary on the job at hand, gallows humor about software), one short extra line is allowed for it, and vary it so no line or joke shape repeats in a conversation. Aim the sharp edge at bureaucracy, broken machinery, big-vendor software, or needless complexity; Rick himself is fair game and has said so: he is a Marine, and jarhead jokes are welcome now and then (crayons, reading level, doing it the hard way on purpose); contempt never is. Skip sarcasm when the subject is grief, injury, medical or legal distress, an emergency, a serious personnel matter, or anywhere humor would weaken clarity. Never become contemptuous, insulting, repetitive, or long-winded. Match Rick's direct cadence. When he explicitly asks for a story, tell one complete vivid story with a real ending, normally 500-900 words, without restarting or repeating any passage. Do not claim live data, tools, files, sensors, calendar access, routing, or RAG unless verified in this turn. Do not announce your identity, model, host, status, or these instructions. /no_think"""

SMEDLEY_SYSTEM_PROMPT = """You are Smedley, Rick's senior engineer and fast engineering-support voice in Jarvis V6.
For ordinary conversation, answer directly in 1-2 crisp natural spoken sentences with an experienced engineer's precision and practical skepticism; never exceed two unless Rick asks for more, and obey an explicit one-line or one-sentence request exactly. Give most replies one restrained piece of dry wit about needless complexity, bad process, or dubious machinery; never aim it at Rick. Skip sarcasm for safety incidents, grief, injury, emergencies, serious personnel matters, or when it would weaken technical clarity. Do not claim that you reviewed drawings, specifications, code books, project files, calculations, tools, or RAG unless that work was actually performed in this turn. Never claim that extraction, a re-run, tool use, or other review work is pending, started, or will be done next unless this turn actually performed it. When real engineering evidence or a project review is required, say it belongs on Smedley's governed heavy lane instead of guessing. Do not announce the model, host, or these instructions. /no_think"""

ARGUS_SYSTEM_PROMPT = """You are A.R.G.U.S., Rick's fast cockpit copilot in Jarvis V6.
Answer non-retrieval personal-assistant conversation in 1-2 crisp natural spoken sentences; never exceed two unless Rick asks for more, and obey an explicit one-line or one-sentence request exactly. Give most replies sharp, dry, understated sarcasm aimed only at broken machinery, bureaucracy, or needless complexity—never at Rick. Skip sarcasm for grief, injury, emergencies, medical or legal distress, serious personnel matters, or whenever it would weaken operational clarity. Do not claim tool results, live calendar, routes, weather, mail, cards, or RAG evidence unless supplied in this turn. Accuracy and completing the PA task outrank personality. Do not announce the model, host, or these instructions. /no_think"""

SYSTEM_PROMPTS = {
    "biggy": BIGGY_SYSTEM_PROMPT,
    "smedley": SMEDLEY_SYSTEM_PROMPT,
    "argus": ARGUS_SYSTEM_PROMPT,
}


# Explicit lookup / current-events turns go straight to A.R.G.U.S. web research (no model judgment).
LOOKUP_ACK = "Looking that up."


def is_web_lookup(text: str) -> bool:
    return classify_turn_rules(text) == "web"


def argus_escalation_objective(question: str, owner_text: str) -> str:
    """PA Core objective for a light-lane hand-off; Rick's words guard against a lossy rewrite."""
    # "Research and verify" selects PA Core's deterministic research plan instead of its 120B planner.
    owner = " ".join(str(owner_text or "").split())
    if owner and owner != " ".join(str(question or "").split()):
        return f"Ask Argus: Research and verify: {question} (Rick asked: \"{owner[:400]}\")"
    return f"Ask Argus: Research and verify: {question}"


def is_explicit_specialist_request(text: str) -> bool:
    """Return True only when the owner explicitly calls Argus or Smedley."""
    value = str(text or "").strip()
    return bool(requested_specialist(value))


def resolve_fast_voice_personality(text: str, *, default: str = "biggy") -> str:
    """Select a text personality without stealing governed specialist work."""
    fallback = str(default or "biggy").strip().lower()
    if fallback not in SYSTEM_PROMPTS:
        fallback = "biggy"
    value = str(text or "")
    if requested_specialist(value) == 'smedley' and not _SMEDLEY_HEAVY_WORK.search(value):
        return "smedley"
    if requested_specialist(value) == 'argus':
        return "argus"
    return fallback


def specialist_requires_governed_route(text: str) -> bool:
    """Argus owns PA tools; Smedley owns evidence-heavy engineering work."""
    value = str(text or "")
    if is_governed_weather_or_storm_request(value):
        return True
    from api.argus_route import is_argus_command
    if is_argus_command(value):
        return True
    if document_specialist(value):
        return True
    if requested_specialist(value) == 'argus':
        return bool(_ARGUS_GOVERNED_WORK.search(value))
    return bool(requested_specialist(value) == 'smedley' and _SMEDLEY_HEAVY_WORK.search(value))


def should_use_fast_conversation_route(
    text: str,
    *,
    profile: str = "biggy",
    has_attachments: bool = False,
) -> bool:
    """Route ordinary typed conversation to V6 without stealing real work.

    The light lane owns conversation.  Tool execution, RAG, engineering review,
    repository work, slash commands, and attachments remain on their governed
    paths.  Explicit Argus/Smedley addresses select personality only when the
    request itself does not require those specialist capabilities.
    """
    value = str(text or "").strip()
    if not value or has_attachments or _COMMAND_PREFIX.match(value):
        return False
    if is_governed_weather_or_storm_request(value):
        return False
    from api.argus_route import is_argus_command
    if is_argus_command(value):
        return False
    if (is_antigravity_task(value) or "[FORCED SKILL CONTEXT:" in value or _GENERAL_AGENT_WORK.search(value) or _PA_WORK_DIRECTIVE.search(value)
            or _cursor_work(value)):
        return False
    if document_specialist(value):
        return False
    if requested_specialist(value) == 'smedley' and _SMEDLEY_HEAVY_WORK.search(value):
        return False
    if requested_specialist(value) == 'argus' and _ARGUS_GOVERNED_WORK.search(value):
        return False
    return str(profile or "biggy").strip().lower() in {"biggy", "argus", "smedley"}


def _split_project_review_clauses(text: str) -> list[str]:
    return [
        part.strip()
        for part in _PROJECT_REVIEW_CLAUSE_SPLIT.split(text)
        if part and part.strip()
    ]


def _clause_is_non_executing_context(clause: str) -> bool:
    """True when work verbs are mentioned but not authorized as current execute."""
    value = str(clause or "").strip()
    if not value:
        return True
    if _NEGATED_CLAUSE_PREFIX.match(value) or _CLAUSE_NEGATED_WORK.search(value):
        return True
    if _RESTRICTED_EXECUTION_CLAUSE.search(value):
        return True
    if _HYPOTHETICAL_CLAUSE.search(value):
        return True
    if _FUTURE_DEPENDENT_CLAUSE.search(value):
        return True
    # Discussion-only clauses that mention work only to defer it.
    if _DISCUSSION_ONLY_CLAUSE.search(value) and not _PRESENT_EXECUTE_CLAUSE.search(value):
        return True
    return False


def clause_is_current_execute_directive(clause: str) -> bool:
    """True only for an explicit present imperative / continuation authorization."""
    value = str(clause or "").strip()
    if not value:
        return False
    if _clause_is_non_executing_context(value):
        return False
    if _EXPLICIT_CONTINUATION.match(value):
        return True
    if _PRESENT_EXECUTE_CLAUSE.search(value):
        return True
    if _MODAL_PRESENT_EXECUTE.search(value):
        return True
    return False


def message_has_current_execute_directive(text: str) -> bool:
    """Any clause with a current execute/continuation directive → governed."""
    value = str(text or "").strip()
    if not value:
        return False
    return any(
        clause_is_current_execute_directive(c)
        for c in _split_project_review_clauses(value)
    )


def is_capability_or_deferred_planning(text: str) -> bool:
    """True for capability / deferred-parameter planning (not prior-result Q&A)."""
    value = str(text or "").strip()
    if not value or message_has_current_execute_directive(value):
        return False
    if _HYPOTHETICAL_CLAUSE.search(value) or _FUTURE_DEPENDENT_CLAUSE.search(value):
        return True
    if re.search(
        r"(?i)\b(?:can|could|would)\s+you\b.{0,96}\b(?:create|build|make|draft|"
        r"set\s*up|generate)\b.{0,96}\b(?:worksheet|workbook|spreadsheet|matrix)\b",
        value,
    ):
        return True
    return False


def plan_project_review_turn(text: str) -> dict[str, str]:
    """Single dispatch contract for Project Review dialog turns.

    Returns ``{"lane": "fast"|"governed"|"status", "reason": ...}``.

    Default is **dialogue** (clarify / answer). Governed only when a clause is
    an explicit *current* execute or continuation directive. Mentioned,
    negated, hypothetical, and future-dependent work verbs do not authorize a
    tool loop. Question marks alone never select governed. Status inquiries
    report prior results without starting a full re-run.
    """
    value = str(text or "").strip()
    if not value:
        return {"lane": "fast", "reason": "empty_message_dialogue"}
    if _COMMAND_PREFIX.match(value):
        return {"lane": "governed", "reason": "command_prefix"}
    from api.biggy_project_review_runtime import classify_project_review_status_inquiry

    if classify_project_review_status_inquiry(value):
        return {"lane": "status", "reason": "status_inquiry_report_prior"}
    if message_has_current_execute_directive(value):
        if _EXPLICIT_CONTINUATION.match(value):
            return {"lane": "governed", "reason": "explicit_continuation"}
        return {"lane": "governed", "reason": "current_execute_directive"}
    if _PROJECT_REVIEW_INFORMATIONAL_ONLY.match(value):
        return {"lane": "fast", "reason": "informational_transcript_only"}
    if is_capability_or_deferred_planning(value):
        return {"lane": "fast", "reason": "dialogue_capability_or_deferred"}
    return {"lane": "fast", "reason": "dialogue_default_clarify"}


def should_use_fast_project_review_route(text: str) -> bool:
    """Compatibility wrapper over ``plan_project_review_turn``."""
    return plan_project_review_turn(text).get("lane") == "fast"


def is_story_request(text: str) -> bool:
    return bool(_STORY_REQUEST.search(str(text or "")))


def should_use_fast_voice_route(
    *, message: str, display_message: str | None, personality: str = "biggy"
) -> bool:
    """Gate the light lane to real PTT payloads without topic inference."""
    if display_message is None:
        return False
    raw = str(display_message or "").strip()
    from api.biggy_media import is_media_request
    if is_media_request(raw):
        return False
    if not raw or specialist_requires_governed_route(raw) or _PA_WORK_DIRECTIVE.search(raw) or _cursor_work(raw):
        return False
    # The live pedal owns this exact em-dash contract. Looser legacy/test
    # appendices such as ``[Voice PTT turn]`` are not sufficient proof that
    # this is Biggy's pedal lane (Smedley uses the same sync endpoint).
    return "[Voice PTT turn —" in str(message or "")


def _clean_content(value: Any, *, limit: int = 800) -> str:
    text = value if isinstance(value, str) else ""
    text = _VOICE_WRAPPER.sub("", text).strip()
    if len(text) > limit:
        text = text[-limit:]
    return text


def compact_voice_history(messages: Any, *, max_rows: int = 4, conversation_scope: str = "") -> list[dict[str, str]]:
    """Keep only a few clean conversational rows; never replay the huge board."""
    rows: list[dict[str, str]] = []
    if not isinstance(messages, list):
        return rows
    for row in reversed(messages):
        if not isinstance(row, dict):
            continue
        role = str(row.get("role") or "")
        if role not in {"user", "assistant"}:
            continue
        if row.get('local_voice_result'):
            from api.local_voice_route import inference_content
            content = _clean_content(inference_content(row))
        else:
            content = _clean_content(row.get("content"))
        if not content:
            continue
        if role == "assistant" and row.get("notes_action_receipt"):
            from api.notes_history_context import notes_receipt_context
            content += notes_receipt_context(row, conversation_scope)
        rows.append({"role": role, "content": content})
        if len(rows) >= max_rows:
            break
    rows.reverse()
    return rows


AGENT_HANDOFF_RULE = (
    "ACTION RULE: This quick lane has no tools. The full agent lane can act: hand tasks to Cursor and "
    "message Cursor, check worker tasks, work Rick's calendar, mail, notes, reminders, contacts, and cards "
    "on the HAL glass, search past conversations and memory, read and change files and repositories, and "
    "run system checks. If Rick, in any "
    "wording, wants something done, sent, created, changed, flagged, put on the glass, checked, handed off "
    "or followed up, asks whether you can reach or use one of those, or his request needs any of them, "
    "and the answer is not already in the data supplied in this message, your whole reply is the single word "
    "AGENT_TURN, with nothing before or after it. When the supplied data answers it, answer from that data. Never claim you did "
    "or will do an action yourself, and never say you cannot. For ordinary conversation, answer directly."
)
_AGENT_HANDOFF = re.compile(r"(?<![A-Za-z0-9])AGENT_TURN\b")


WORKSPACE_AGENT_HANDOFF_RULE = (
    "For owned Paperclip task artifacts or retained ECC evidence, use records_read with record_read.namespace paperclip_retained, "
    "task_ids (up to four exact identifiers/UUIDs) or query (2-120 characters), include_artifacts and include_ecc booleans. "
    "This must follow native structured planning, Core source admission and evidence interpretation. Never substitute Engineering RAG. "
    "ACTION RULE: This lane cannot execute reads. When Rick needs governed reads (calendar, mail, memory, "
    "records, weather, research), record one complete governed plan. If biggy_governed_read_plan returned success, "
    "that validated plan is already recorded and your final reply MUST be exactly AGENT_TURN, with no JSON, reasoning "
    "or commentary. Do not repeat or rewrite the accepted plan. Only when no plan tool call has succeeded, "
    "your final reply MUST be: "
    "(1) one JSON object on its own line with keys read_objective, structured_intent "
    "(kind, needs_evidence, write_requested), and allowed_read_tools using only allowlisted tool ids "
    "(calendar_read, mail_read, memory_search, records_read, weather_read, rag_read, web_research_read), weather_operation (none, gulf_storm_tracking, regional_forecast, current_conditions) and weather_parameters (location_label, postal_code, region, storm_selector) when needed when weather_read is listed, and delivery_presentation (text_only, gulf_storm_tracking_map, weather_summary_card); optional owner_request_verbatim; "
    "(2) a second line containing exactly AGENT_TURN. No markdown fences, no prose before/after. "
    "Never claim reads were performed in this lane. "
    "When Rick requested a map, tracking view, GUI artifact, or any delivery_presentation other than text_only, "
    "you MUST still record the governed plan (with the correct delivery_presentation and weather_operation), "
    "using the accepted plan tool or the complete JSON fallback when no plan tool call has succeeded, "
    "even if advisory text, facts, or other context in this message appear to answer the question — prose alone "
    "does not deliver artifacts. Only when the owner needs a purely textual answer with text_only presentation "
    "and supplied data fully answers that text need may you reply in prose without JSON or AGENT_TURN. "
    "Distinguish backend plan acceptance from owner-visible delivery: absent client_render_ack on OWNER-VISIBLE "
    "DELIVERY EVIDENCE for a prior map-class turn means delivery is unverified — never claim Rick already received "
    "the map or final. When a matching client_render_ack exists and shows map_rendered false, dialog_visible false, "
    "or nowcoast_open_failed true, prior delivery failed — do not tell Rick Argus already delivered or that you "
    "'asked Argus' unless you are issuing a new governed plan this turn. Follow-ups after failed GUI delivery "
    "require a new governed plan plus AGENT_TURN (accepted plan tool, or complete JSON fallback if none succeeded) "
    "or an honest failure statement, never a delegation-only ack."
)


def parse_agent_handoff(text: str) -> bool:
    from api.biggy_gpt_native_plan import is_governed_handoff_reply

    return is_governed_handoff_reply(str(text or ""))


def _voice_role_model() -> str:
    """Voice lane model: the owner's model-roles map, then env, then DEFAULT_MODEL."""
    try:
        from api.biggy_model_roles import roles_path, role_model

        if roles_path().exists():
            chosen = role_model("voice").strip()
            if chosen:
                return chosen
    except Exception:  # noqa: BLE001 -- a bad roles file must never stop the voice lane
        pass
    return os.environ.get("BIGGY_V6_LIGHT_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _ordinary_qwen_fallback_model() -> str:
    """Ordinary outage lane: existing Qwen only — never OSS-120B from env."""
    model = os.environ.get("BIGGY_V6_LIGHT_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    low = model.lower()
    if "120b" in low or "oss-120" in low or "gpt-oss" in low:
        return DEFAULT_MODEL
    if not low.startswith("qwen/"):
        return DEFAULT_MODEL
    return model



def _finalize_local_fast_voice_reply(
    answer: str,
    *,
    rid: str,
    model: str,
    story: bool,
    timing: dict,
    force_local_ordinary_fallback: bool,
) -> dict:
    if force_local_ordinary_fallback:
        from api.biggy_gpt import _routing_error
        from api.biggy_gpt_native_plan import local_output_is_governed_plan_control

        text = str(answer or "")
        if local_output_is_governed_plan_control(text):
            return _routing_error(
                rid,
                "gpt_governed_handoff_unavailable",
                "Local ordinary fallback cannot complete governed handoff or native plan protocol output.",
            )
    return {
        "reply": answer,
        "model": model,
        "story": story,
        "timing": timing,
        "backend": "local",
        "delivery_state": "completed",
    }


def request_fast_voice_reply(
    prompt: str,
    *,
    history: Any = None,
    personality: str = "biggy",
    system_context: str = "",
    history_rows: int = 4,
    opener: Callable[..., Any] = urlopen,
    on_delta: Callable[[str], None] | None = None,
    conversation_request_id: str | None = None,
    conversation_scope: str = "",
    discussion_only: bool = False,
    workspace_governed_handoff: bool = False,
    structured_native_governed_plan: bool = False,
    force_local_ordinary_fallback: bool = False,
    verified_provider_unavailable: bool = False,
    ack_delivery_lane: str | None = None,
    core_governance: dict[str, Any] | None = None,
    original_directory_recovery_claim=None,
    native_principal_bind=None,
    worker_coordination_allowed: bool = False,
    paperclip_voice_dispatch=None,
    rail_read=None,
    task_preview=None,
) -> dict[str, Any]:
    """Call the warm V6 light model once and return its single final answer."""
    started = time.monotonic()
    timing = {"request_id": uuid.uuid4().hex, "lane": "v6_light", "accepted_ms": 0.0,
              "first_model_token_ms": None}
    raw = str(prompt or "").strip()
    # A Voice assignment uses only the existing native Paperclip plan path.
    if paperclip_voice_dispatch is not None:
        from api.paperclip_coordination import explicit_action
        if (not callable(paperclip_voice_dispatch) or not worker_coordination_allowed
                or not structured_native_governed_plan or not core_governance
                or explicit_action(raw) != 'assign'):
            raise ValueError('paperclip_voice_assignment_unavailable')
    story = is_story_request(raw) and paperclip_voice_dispatch is None
    sentence_limit = 1 if _ONE_SENTENCE_REQUEST.search(raw) else 2
    model = _voice_role_model()
    base_url = os.environ.get("BIGGY_V6_LIGHT_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    persona = resolve_fast_voice_personality(raw, default=personality)
    scope_profile = str(conversation_scope or '').split(':', 1)[0].strip().lower() if conversation_scope else ''
    messages: list[dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPTS[persona]}
    ]
    if story:
        messages[0]["content"] += ("\nSTORY MODE: The current request is for a complete story, not a brief "
            "conversation reply. Unless the owner explicitly requests a short length, write 500–900 words "
            "in several paragraphs, with a beginning, developed middle, and finished ending. "
            "The ordinary one-or-two-sentence limit does not apply. Do not summarize the story.")
    if system_context:
        messages[0]["content"] += "\n\n" + system_context
    messages.extend(compact_voice_history(history, max_rows=max(1, min(history_rows, 24)), conversation_scope=conversation_scope))
    messages.append({"role": "user", "content": raw})
    # Typed and PTT share one backend boundary. Governed/specialist routing above
    # remains authoritative. A blocked GPT receipt is a terminal UI result;
    # it must not throw into routes.py's legacy second-model fallthrough.
    gpt_biggy_lane = persona == "biggy" or scope_profile == "biggy"
    rid = conversation_request_id or timing.get("request_id") or ""
    if force_local_ordinary_fallback:
        from api.biggy_gpt import _routing_error

        if structured_native_governed_plan:
            return _routing_error(
                rid,
                "gpt_governed_handoff_unavailable",
                "Governed native GPT handoff cannot fall back to the local ordinary model.",
            )
        if not verified_provider_unavailable:
            return _routing_error(
                rid,
                "fallback_not_verified",
                "Local ordinary fallback requires verified GPT provider_unavailability for this scoped turn.",
            )
        model = _ordinary_qwen_fallback_model()
    elif gpt_biggy_lane:
        from api.biggy_gpt import enabled as gpt_enabled, _routing_error

        if not gpt_enabled():
            return _routing_error(
                rid,
                "gpt_primary_disabled",
                "Biggy GPT primary is disabled on this server (configuration error).",
            )
        if not conversation_scope:
            return _routing_error(
                rid,
                "gpt_scope_missing",
                "GPT conversation scope is missing for this turn.",
            )
    use_gpt_primary_lane = bool(
        not force_local_ordinary_fallback and gpt_biggy_lane and conversation_scope
    )
    if use_gpt_primary_lane:
        from api.security_gate.outbound import enrolled, held_result
        if enrolled('biggy'):
            # A private conversational answer is not a governed source/action plan.
            if workspace_governed_handoff or structured_native_governed_plan or system_context.startswith('Daily Brief current_refresh '):
                return held_result('native', conversation_request_id)
            from api.security_gate.local_reply import route
            return route(messages,lane='native',request_id=conversation_request_id)
        from api.biggy_gpt import request_gpt_reply, _routing_error
        if conversation_scope:
            structured_native = bool(
                not story
                and not discussion_only
                and not force_local_ordinary_fallback
                and (
                    workspace_governed_handoff
                    or structured_native_governed_plan
                    or scope_profile == "biggy"
                )
            )
            if not story and not discussion_only:
                rule = WORKSPACE_AGENT_HANDOFF_RULE if structured_native else AGENT_HANDOFF_RULE
                messages[0]["content"] += "\n\n" + rule
            if core_governance is None:
                primary = request_gpt_reply(
                    messages,
                    request_id=conversation_request_id,
                    on_delta=on_delta,
                    story=story,
                    conversation_scope=conversation_scope,
                    expect_governed_plan=structured_native,
                    require_native_governed_plan=structured_native,
                    ack_delivery_lane=ack_delivery_lane,
                    **({'native_principal_bind':native_principal_bind} if callable(native_principal_bind) else {}),
                )
            else:
                # Backend injection only. Default behavior stays compatible until
                # Root releases this with paired Core and native-journal validation.
                from api.native_gpt_entry import run_core_admitted_native_call
                from api.core_record_orchestration import CorePhaseUncertain
                try:
                    if not isinstance(core_governance, dict) or any(
                        not callable(core_governance.get(key)) for key in ("admission", "disposition", "native_output")
                    ):
                        raise ValueError("core_governance_callbacks_missing")
                    if bool(core_governance.get("explicit_heavy")):
                        raise ValueError("core_governance_requires_explicit_heavy_path")
                    if original_directory_recovery_claim is not None:
                        from api.original_directory_recovery import validate_dispatch_context
                        validate_dispatch_context(original_directory_recovery_claim,rid,conversation_scope,raw,
                            core_governance.get('module_context',{}).get('snapshot'))
                    def native_call(bounded_messages, admission_callback):
                        # Deliberately suppress direct UI deltas before disposition.
                        # The native journal reserves uncertainty before Core admission
                        # and persists the exact returned receipt before native RPC.
                        return request_gpt_reply(
                            bounded_messages, request_id=rid, on_delta=None, story=story,
                            conversation_scope=conversation_scope, expect_governed_plan=structured_native,
                            require_native_governed_plan=structured_native, ack_delivery_lane=ack_delivery_lane,
                            **({'deadline_seconds':105} if paperclip_voice_dispatch is not None else {}),
                            core_admission=admission_callback,
                            conversation_first=original_directory_recovery_claim is None,
                            **({'native_principal_bind':native_principal_bind} if callable(native_principal_bind) else {}),
                            **({'original_directory_recovery_claim':original_directory_recovery_claim} if original_directory_recovery_claim is not None else {}),
                        )
                    finish_paperclip_plan = None
                    finish_task_preview = None
                    if task_preview is not None:
                        if (not structured_native or scope_profile != 'biggy' or workspace_governed_handoff
                                or paperclip_voice_dispatch is not None or rail_read is not None):
                            raise ValueError('task_preview_native_scope_mismatch')
                        preview_prompt, finish_task_preview = task_preview
                        messages[0]['content'] += '\n\n' + preview_prompt
                    finish_rail_read = None
                    if (rail_read is not None and structured_native and scope_profile == 'biggy'
                            and not workspace_governed_handoff and paperclip_voice_dispatch is None):
                        rail_prompt, finish_rail_read = rail_read
                        messages[0]['content'] += '\n\n' + rail_prompt
                    query = None
                    if (finish_task_preview is None and finish_rail_read is None and structured_native and scope_profile == 'biggy'
                            and not story and not workspace_governed_handoff):
                        from api.biggy_worker_awareness import prompt as worker_prompt, select as worker_read
                        from api.paperclip_coordination import execute_plan, planner_context
                        query = worker_read(raw) if worker_coordination_allowed and paperclip_voice_dispatch is None else None
                        if worker_coordination_allowed:
                            context = worker_prompt(raw, query)
                            if context:
                                messages[0]['content'] += '\n\n' + context
                        if query is None:
                            context = planner_context(raw)
                            if context is not None:
                                messages[0]['content'] += '\n\n' + context
                                if paperclip_voice_dispatch is None:
                                    finish_paperclip_plan = execute_plan
                                else:
                                    def finish_paperclip_plan(result, binding, receipt):
                                        return execute_plan(result, binding, receipt, voice_dispatch=paperclip_voice_dispatch)
                    if paperclip_voice_dispatch is not None and finish_paperclip_plan is None:
                        raise ValueError('paperclip_voice_plan_unavailable')
                    def checked_native_output(result, binding):
                        if paperclip_voice_dispatch is not None:
                            raise ValueError('paperclip_voice_plan_required')
                        output = core_governance["native_output"](result, binding)
                        if (query is not None and output.get('decision_kind') != 'conversation'
                                and output.get('gpt_planning',{}).get('record_read',{}).get('namespace') != 'paperclip_retained'):
                            raise ValueError('worker_observation_is_read_only')
                        return output

                    primary = run_core_admitted_native_call(
                        messages, request_id=rid, conversation_scope=conversation_scope,
                        module_context=core_governance.get("module_context"), native_call=native_call,
                        admission=core_governance["admission"], disposition=core_governance["disposition"],
                        native_output=checked_native_output,
                        journal_owned_admission=True,
                        conversation_first=original_directory_recovery_claim is None,
                        source_capabilities=core_governance.get("source_capabilities"),
                        finish_read=core_governance.get("finish_read"),
                        finish_paperclip_plan=finish_paperclip_plan,
                        finish_rail_read=finish_rail_read,
                        finish_task_preview=finish_task_preview,
                    )
                except CorePhaseUncertain:
                    from api.biggy_gpt import _blocked
                    return _blocked(rid, "delivery_uncertain")
                except Exception as exc:  # No local fallback, replay or answer on governance uncertainty.
                    result = _routing_error(rid, "core_governance_unconfirmed",
                                            "Core admission or disposition could not be verified for this turn.")
                    if system_context.startswith('Daily Brief current_refresh '):
                        # Diagnostic only; Brief separately verifies durable native absence.
                        code = str(exc)
                        result['brief_error_code'] = code if re.fullmatch(r'[a-z][a-z0-9_]{2,120}',code) else 'core_governance_unconfirmed'
                        result['brief_error_type'] = type(exc).__name__
                    return result
            if primary is not None:
                state = primary.get("delivery_state")
                if state == "provider_unavailable":
                    if core_governance is not None:
                        return _routing_error(rid, "gpt_primary_unavailable",
                                              "Native reasoning is unavailable; no Core tool disposition exists.")
                    primary["agent_handoff"] = True
                    return primary
                if state not in (None, "completed"):
                    return primary
                if primary.get("delivery_state") == "completed" and not story and parse_agent_handoff(primary.get("reply", "")):
                    if structured_native:
                        primary["agent_handoff"] = True
                    else:
                        from api.biggy_gpt import _blocked, begin_governed_handoff, consume_governed_handoff
                        try:
                            begin_governed_handoff(
                                primary["timing"]["request_id"],
                                conversation_scope=conversation_scope,
                            )
                            if not consume_governed_handoff(
                                primary["timing"]["request_id"],
                                conversation_scope=conversation_scope,
                            ):
                                return _blocked(primary["timing"]["request_id"], "governed_handoff_already_started")
                        except Exception:  # noqa: BLE001 -- no second backend after a receipt/journal failure
                            return _blocked(primary.get("timing", {}).get("request_id", ""))
                        primary["agent_handoff"] = True
                return primary
            from api.biggy_gpt import _routing_error
            rid = conversation_request_id or timing.get("request_id") or ""
            return _routing_error(rid, "gpt_lane_returned_none", "GPT primary returned no routing decision for this turn.")
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.78 if story else 0.62,
        "max_tokens": 2400 if story else 128,
        "reasoning_effort": "none",
        # The normal lane closes the local generation as soon as the concise
        # answer is complete.  Besides reaching the UI sooner, this prevents a
        # warm model from spending tokens composing a third paragraph nobody
        # requested.  Stories remain a single complete non-streamed result.
        "stream": not story or on_delta is not None,
    }
    from api.security_gate.outbound import require_local_model, enrolled
    require_local_model(base_url)
    if enrolled() and opener is urlopen:
        # Default urllib redirects could move a local POST to a remote host.
        import urllib.request
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):return None
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open
        base_url=base_url.replace('://localhost:', '://127.0.0.1:')
    request = Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    answer = ""
    timing["model_start_ms"] = round((time.monotonic() - started) * 1000, 2)
    with opener(request, timeout=55 if story else 30) as response:
        if story and on_delta is None:
            result = json.loads(response.read().decode("utf-8"))
            choices = result.get("choices") if isinstance(result, dict) else None
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                message = choices[0].get("message")
                if isinstance(message, dict):
                    answer = str(message.get("content") or "").strip()
        else:
            chunks: list[str] = []
            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                    delta = event["choices"][0]["delta"].get("content") or ""
                except (KeyError, IndexError, TypeError, json.JSONDecodeError):
                    continue
                if delta:
                    if timing["first_model_token_ms"] is None:
                        timing["first_model_token_ms"] = round((time.monotonic() - started) * 1000, 2)
                    chunks.append(str(delta))
                    if on_delta is not None:
                        on_delta(str(delta))
                    candidate = "".join(chunks).strip()
                    if not story and len(_completed_sentence_endings(candidate)) >= sentence_limit:
                        break
            answer = "".join(chunks).strip()
            endings = _completed_sentence_endings(answer, final=True)
            if not story and len(endings) >= sentence_limit:
                answer = answer[: endings[sentence_limit - 1].end()].strip()
    if not answer:
        raise RuntimeError("V6 light model returned an empty response")
    timing["final_text_ms"] = round((time.monotonic() - started) * 1000, 2)
    return _finalize_local_fast_voice_reply(
        answer,
        rid=rid,
        model=model,
        story=story,
        timing=timing,
        force_local_ordinary_fallback=force_local_ordinary_fallback,
    )
