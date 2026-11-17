"""Dispatch exact process-local references to one installed admission source."""
class CoordinatorMuxRefused(ValueError):pass
class CoordinatorMux:
 def __init__(self,*sources):
  if not sources or not all(callable(getattr(s,'owns_reference',None)) and callable(getattr(s,'claim',None)) and callable(getattr(s,'dispatch',None)) for s in sources):raise CoordinatorMuxRefused('sources_unavailable')
  self.sources=tuple(sources)
 def _source(self,reference):
  matches=[source for source in self.sources if source.owns_reference(reference)]
  if len(matches)!=1:raise CoordinatorMuxRefused('reference_unknown_or_ambiguous')
  return matches[0]
 def claim(self,reference,secret):return self._source(reference).claim(reference,secret)
 def dispatch(self,reference,secret):return self._source(reference).dispatch(reference,secret)
