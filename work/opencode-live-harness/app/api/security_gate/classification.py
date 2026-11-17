"""Deterministic protected-content rules; detection is not send permission."""
import ipaddress
import re
import unicodedata

RULES={
 'credentials':r'(?i)(?:\b(?:password|passwd|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|client[_ -]?secret|authorization)\s*[:=]|\bBearer\s+[A-Za-z0-9._~-]{12,}|\b(?:sk-(?:proj-|test-)?[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16})\b|-----BEGIN [A-Z ]*PRIVATE KEY-----)',
 'engineering':r'(?im)\b(?:PLC\s+(?:program|configuration|control)|control\s+narrative|electrical\s+(?:drawing|schematic)|instrumentation\s+drawing|industrial\s+network\s+configuration|proprietary\s+(?:design|documentation)|RSLogix|Studio\s*5000|TIA\s+Portal)\b|^\s*(?:XIC|XIO|OTE|OTL|OTU|TON|TOF)\s+[A-Za-z_][\w.]*',
 'financial_record':r'(?i)\b(?:routing\s*(?:number|#)|bank\s+account\s*(?:number|#)|credit\s+card\s*(?:number|#)|social\s+security\s*(?:number|#)|tax\s+return|patient\s+record)\s*[:=]|\b\d{3}-\d{2}-\d{4}\b',
 'internal_hostname':r'(?i)\b(?:[a-z0-9_-]+\.)+(?:local|internal|lan|corp|localhost)\b|smb://|\\\\[a-z0-9_-]+\\',
 'private_source':r'(?i)\b(?:classification\s*[:=]\s*(?:confidential|restricted|secret)|confidential\s+(?:plant|project|customer|document)|private\s+(?:conversation|RAG\s+document))\b',
}
COMPILED={k:re.compile(v) for k,v in RULES.items()}


def local_only_reasons(text,spans=()):
    normalized=unicodedata.normalize('NFKC',text)
    reasons={name for name,rule in COMPILED.items() if rule.search(normalized)}
    if any(span.get('label')=='secret' for span in spans):reasons.add('credentials')
    for token in re.findall(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])|[0-9a-fA-F]*:[0-9a-fA-F:.%]+',normalized):
        try:address=ipaddress.ip_address(token.split('%')[0])
        except ValueError:continue
        if not address.is_global:reasons.add('private_routing')
    return sorted(reasons)
