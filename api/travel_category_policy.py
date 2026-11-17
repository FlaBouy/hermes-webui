"""Bounded owner-specified exclusions for public map recommendation reads."""
import re

_TRAVEL_CATEGORIES=('lodging','meals','entertainment','fuel')
_CATEGORY_TERMS={
 'lodging':r'\b(?:lodging|accommodations?|hotels?|motels?|places? to stay)\b',
 'meals':r'\b(?:meals?|food|dining|restaurants?)\b',
 'entertainment':r'\b(?:entertainment|attractions?|things to do|activities)\b',
 'fuel':r'\b(?:fuel|gas|gasoline|gas stations?|charging stations?)\b',
}

def excluded_travel_categories(text):
 text=text.strip() if isinstance(text,str) else ''
 if re.search(r'\b(?:only|just)\s+(?:the\s+)?(?:map|route|directions)\b|\b(?:map|route|directions)\s+only\b',text,re.I):return set(_TRAVEL_CATEGORIES)
 excluded=set()
 for match in re.finditer(r"\b(?:without|skip|exclude|omit|no|do not include|don't include|do not show|don't show)\s+([^.!?;]{1,150})",text,re.I):
  scope=re.split(r'\b(?:but|however|instead|please|then|also include|also show)\b',match.group(1),maxsplit=1,flags=re.I)[0]
  for category,pattern in _CATEGORY_TERMS.items():
   if re.search(pattern,scope,re.I):excluded.add(category)
 return excluded

