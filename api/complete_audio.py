"""Bounded complete HTTP audio read; never reframe a known short body as full."""
import time
def read_complete(stream,*,max_bytes,check=lambda:None,read_size=8192,deadline=None,clock=time.monotonic):
    headers=getattr(stream,'headers',None);declared=None
    if headers is not None:
        values=headers.get_all('Content-Length') if hasattr(headers,'get_all') else [headers.get('Content-Length')]
        values=[part.strip() for value in (values or []) if value is not None for part in str(value).split(',')]
        if values:
            if any(not value.isdecimal() or len(value)>20 for value in values) or len(set(values))!=1:raise ValueError('Invalid or conflicting upstream audio length.')
            declared=int(values[0])
            if declared<=0 or declared>max_bytes:raise ValueError('Upstream audio length outside bounded contract.')
    result=bytearray()
    while True:
        check()
        if deadline is not None:
            remaining=deadline-clock()
            if remaining<=0:raise TimeoutError('Complete audio download deadline exceeded.')
            # urllib HTTPResponse exposes its existing socket through fp.raw.
            # Bound each blocking read by the *remaining total* budget rather
            # than refreshing a full timeout for every slow-drip chunk.
            fp=getattr(stream,'fp',None);sock=getattr(getattr(fp,'raw',None),'_sock',None)
            if sock is not None:
                old=sock.gettimeout();sock.settimeout(min(remaining,old) if isinstance(old,(int,float)) and old>0 else remaining)
            elif fp is not None:raise ValueError('HTTP audio socket deadline cannot be enforced.')
        data=stream.read(read_size)
        if not data:break
        result.extend(data)
        if len(result)>max_bytes or declared is not None and len(result)>declared:raise ValueError('Upstream audio exceeds declared or bounded length.')
    check()
    if deadline is not None and clock()>=deadline:raise TimeoutError('Complete audio download deadline exceeded.')
    if not result or declared is not None and len(result)!=declared:raise ValueError('Upstream audio is empty or incomplete.')
    return bytes(result)
