const base=$json;
const objective=String(base.routingObjective||base.answer?.plan?.read_objective||base.routingObjective||base.full_native_plan?.read_objective||base.objective||'').replace(/\s+/g,' ').trim();
const owner=(objective.match(/\(Rick asked:\s*"([^"]*)"\)\s*$/i)||[])[1]||'';
const question=objective.replace(/^ask\s+(?:argus|jarvis)\s*[:,]?\s*/i,'').replace(/^research\s+and\s+verify\s*:\s*/i,'').replace(/\s*\(Rick asked:.*$/i,'').replace(/(?:https?|ftp|file):\/\/\S+/gi,'').replace(/\s+/g,' ').trim();
const nativePlan=base.full_native_plan||base.answer?.plan||{};
const ownerText=String(nativePlan.owner_request_verbatim||'');
const followup=(ownerText.match(/Owner request:\s*([\s\S]+)$/i)||[])[1]||ownerText;
// Native GPT resolved the venue and follow-up. Keep that context; the first
// sentence can contain only a generic trip reference and lose the destination.
const lodging=/\b(accommodations?|lodging|hotels?|motels?)\b/i.test(question);
const destination=String(base.map_view_model?.destination?.label||nativePlan.route_parameters?.destination||'').trim();
// Search the unresolved lodging question, not driving directions, old trip
// history, or instructions to the planner. Full constraints remain in question.
const query=lodging&&destination ? `${destination} hotels lodging official reservations parking`.slice(0,280) : question.slice(0,700);
return [{json:{query,max_results:5,objective,question,owner,base}}];