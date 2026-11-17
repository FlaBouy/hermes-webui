"""One offline inference request over stdin; emits spans only, never source text."""
import os
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',TOKENIZERS_PARALLELISM='false')
from collections import OrderedDict
import importlib.util
import json
import re
import ipaddress
from pathlib import Path
import sys

LIMITS=json.loads(Path(__file__).with_name("inspection_limits.json").read_text())


def load_model(model_dir):
    import torch
    from transformers import PreTrainedTokenizerFast
    torch.set_num_threads(2);torch.set_num_interop_threads(1)
    spec=importlib.util.spec_from_file_location('pinned_local_pii',model_dir/'modeling_pii_masking.py');module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
    model=module.PiiMaskingModel.from_pretrained(str(model_dir),local_files_only=True,dtype=torch.float32,attn_implementation='sdpa').eval()
    tokenizer=PreTrainedTokenizerFast(tokenizer_file=str(model_dir/'tokenizer.json'))
    device='mps' if torch.backends.mps.is_available() else 'cpu'
    if device=='mps':
        # Keep the Metal allocator bounded in addition to supervisor RSS/time.
        torch.mps.set_per_process_memory_fraction(min(1.,4*1024**3/torch.mps.recommended_max_memory()))
        model=model.to(device)
    if next(model.parameters()).device.type!=device or model.dtype!=torch.float32:raise ValueError('Local device policy')
    return model,tokenizer,device


def run(model_dir,text,loaded=None):
    import torch
    model,tokenizer,device=loaded if loaded is not None else load_model(model_dir)
    projected,mapping=json_projection(text)
    variants=[(text,None)]
    if projected:variants.append((projected,mapping))
    encoded=[(value,mapping,tokenizer(value,add_special_tokens=False,return_offsets_mapping=True)) for value,mapping in variants]
    tokens=sum(len(item[2]['input_ids']) for item in encoded)
    if tokens>LIMITS["aggregate_tokens"]:raise ValueError('Aggregate token bound')
    spans=[];seen=set();model_spans=0;predictions=OrderedDict();inference_windows=0;cached_windows=0
    for value,positions,encoding in encoded:
        ids=encoding['input_ids'];offsets=encoding['offset_mapping']
        for start in range(0,len(ids),448):
            stop=min(start+512,len(ids));a=offsets[start][0];b=offsets[stop-1][1];part=value[a:b]
            if len(tokenizer(part,add_special_tokens=False)['input_ids'])>512:raise ValueError('Token bound')
            if part in predictions:
                found=predictions[part];predictions.move_to_end(part);cached_windows+=1
            else:
                predicted,_=model.predict(part,tokenizer=tokenizer,max_length=512)
                found=[(item.start,item.end,item.label) for item in predicted]
                predictions[part]=found;inference_windows+=1
                if len(predictions)>256:predictions.popitem(last=False)
            for relative_start,relative_end,label in found:
                begin,end=a+relative_start,a+relative_end
                if positions is None:ranges=[(begin,end)]
                else:ranges=source_ranges(positions,begin,end)
                for left,right in ranges:
                    span={'start':left,'end':right,'label':label}
                    key=(left,right,label)
                    if key not in seen:spans.append(span);seen.add(key);model_spans+=1
            if stop==len(ids):break
    deterministic=deterministic_email_spans(text,projected,mapping)
    routing=deterministic_routing_spans(text,projected,mapping);deterministic+=routing
    for span in deterministic:
        key=(span['start'],span['end'],span['label'])
        if key not in seen:spans.append(span);seen.add(key)
    return {'complete':True,'spans':spans,'tokens':tokens,'representations':len(variants),'device':device,'mps_driver_bytes':torch.mps.driver_allocated_memory() if device=='mps' else 0,'model_spans':model_spans,'inference_windows':inference_windows,'cached_windows':cached_windows,'deterministic_email_spans':len(deterministic)-len(routing),'deterministic_routing_spans':len(routing)}



def deterministic_email_spans(text,projected='',mapping=None):
    # Conservative ASCII address safety rule for private mail. This complements
    # the model; it is not a complete RFC5322/unicode PII guarantee.
    pattern=re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}\b")
    result=[]
    for value,positions in [(text,None),(projected,mapping)]:
        for match in pattern.finditer(value):
            ranges=[(match.start(),match.end())] if positions is None else source_ranges(positions,match.start(),match.end())
            for a,b in ranges:
                item={'start':a,'end':b,'label':'private_email'}
                if item not in result:result.append(item)
    return result


def deterministic_routing_spans(text,projected='',mapping=None):
    """Mask private routing addresses in every scanned representation."""
    patterns=[r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])',r'[0-9a-fA-F]*:[0-9a-fA-F:.%]+']
    result=[];seen=set()
    for value,positions in [(text,None),(projected,mapping)]:
        for pattern in patterns:
            for match in re.finditer(pattern,value):
                try:address=ipaddress.ip_address(match[0].split('%')[0])
                except ValueError:continue
                if not(address.is_private or address.is_link_local or address.is_loopback):continue
                ranges=[match.span()] if positions is None else source_ranges(positions,*match.span())
                for a,b in ranges:
                    if (a,b) not in seen:result.append({'start':a,'end':b,'label':'private_address'});seen.add((a,b))
    return result


def json_projection(text):
    """Project every JSON string (keys and values), preserving source ranges.

    The entire serialized payload is ALSO scanned. This additional representation
    gives the classifier readable text while retaining exact escaped offsets.
    """
    try:parsed=json.loads(text)
    except ValueError:return '',[]
    if not isinstance(parsed,(dict,list,str)):return '',[]
    chunks=[];positions=[]
    for token in re.finditer(r'"(?:[^"\\]|\\.)*"',text):
        raw=token[0];decoded=json.loads(raw);chars=[];ranges=[];i=1
        while i<len(raw)-1:
            begin=i
            if raw[i]!='\\':char=raw[i];i+=1
            elif raw[i+1]=='u':
                unit=int(raw[i+2:i+6],16);i+=6
                if 0xD800<=unit<=0xDBFF:
                    if raw[i:i+2]!='\\u':raise ValueError('Unpaired surrogate')
                    low=int(raw[i+2:i+6],16)
                    if not 0xDC00<=low<=0xDFFF:raise ValueError('Invalid surrogate')
                    char=chr(0x10000+((unit-0xD800)<<10)+low-0xDC00);i+=6
                elif 0xDC00<=unit<=0xDFFF:raise ValueError('Unpaired surrogate')
                else:char=chr(unit)
            else:
                char={'"':'"','\\':'\\','/':'/','b':'\b','f':'\f','n':'\n','r':'\r','t':'\t'}[raw[i+1]];i+=2
            chars.append(char);ranges.append((token.start()+begin,token.start()+i))
        if ''.join(chars)!=decoded:raise ValueError('Projection mismatch')
        if chunks:positions.append(None)
        chunks.append(decoded);positions.extend(ranges)
    return '\n'.join(chunks),positions


def source_ranges(mapping,start,end):
    if type(start)is not int or type(end)is not int or not 0<=start<end<=len(mapping):raise ValueError('Projected span bound')
    result=[]
    for position in mapping[start:end]:
        if position is None:continue
        a,b=position
        if result and result[-1][1]==a:result[-1]=(result[-1][0],b)
        else:result.append((a,b))
    return result

def serve(model_dir):
    loaded=load_model(model_dir)
    print(json.dumps({'ready':True}),flush=True)
    while True:
        raw=sys.stdin.buffer.readline(LIMITS["pipe_bytes"]+1)
        if not raw:return
        if len(raw)>LIMITS["pipe_bytes"] or not raw.endswith(b'\n'):raise ValueError('Input bound')
        value=json.loads(raw)
        if set(value)!={'id','text'} or not isinstance(value['text'],str) or not isinstance(value['id'],str) or len(value['id'])!=32:raise ValueError('Input type')
        result=run(model_dir,value['text'],loaded)
        print(json.dumps({'id':value['id'],'scan':result}),flush=True)
        del value,result,raw


if __name__=='__main__':
    try:
        if len(sys.argv)==3 and sys.argv[2]=='--serve':serve(Path(sys.argv[1]))
        else:
            raw=sys.stdin.buffer.read(LIMITS["pipe_bytes"]+1)
            if len(raw)>LIMITS["pipe_bytes"]:raise ValueError('Input bound')
            value=json.loads(raw)
            if set(value)!={'text'} or not isinstance(value['text'],str):raise ValueError('Input type')
            result=run(Path(sys.argv[1]),value['text']);print(json.dumps(result),flush=True)
    except Exception:
        print('{"complete":false,"error":"local_inspection_unavailable"}',flush=True);sys.exit(1)
