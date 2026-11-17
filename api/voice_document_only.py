"""The current GUI's explicit Library document-only selection contract."""
import re
def eligible(text):
 if not isinstance(text,str) or not 1<=len(text.strip())<=8000:return False
 location=re.sub(r'^\s*(?:ask\s+(?:argus|jarvis)\s*(?::|to\b)|have\s+(?:argus|jarvis)(?:\s+to)?\b)\s*','',text,flags=re.I)
 named=(re.search(r'^\s*(?:please\s+)?(?:open|show|find|locate|display|pull)\b',location,re.I)
        and re.search(r'\.pdf\b',location,re.I)
        and not re.search(r'\b(?:how|why|should|must|connect|wire|calculate|compatible|compatibility|pairing|clearance|diameter|explain|interpret)\b',location,re.I))
 question=re.search(r'^\s*(?:according\s+to|from|in)\s+["“]?[^\n?]+?\.(?:pdf|docx?)["”]?\s*[,;:]?\s+(?:what|which|where|when|why|how|is|are|does|do|can)\b.+',text,re.I)
 return bool(named or question)
