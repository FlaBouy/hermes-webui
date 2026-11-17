import json
import pytest
from api.security_gate.detector_worker import json_projection,source_ranges

@pytest.mark.parametrize('value',['simple private email alice@example.invalid','quote " and backslash \\ and newline\nprivate','Café 😀 private','\t\r\n'])
@pytest.mark.parametrize('ascii_only',[True,False])
def test_every_decoded_character_maps_to_exact_json_source(value,ascii_only):
    raw=json.dumps({'private-key':value},ensure_ascii=ascii_only);projection,mapping=json_projection(raw)
    assert projection=='private-key\n'+value and len(mapping)==len(projection)
    for char,position in zip(projection,mapping,strict=True):
        if position is not None:
            a,b=position
            assert json.loads('"'+raw[a:b]+'"')==char

def test_projected_sensitive_range_masks_only_json_string_content():
    raw=json.dumps({'label':'alice@example.invalid','nested':['alice@example.invalid']})
    text,mapping=json_projection(raw);all_ranges=[]
    import re
    for match in re.finditer('alice@example.invalid',text):all_ranges.extend(source_ranges(mapping,match.start(),match.end()))
    for a,b in reversed(sorted(all_ranges)):raw=raw[:a]+'[PRIVATE]'+raw[b:]
    assert json.loads(raw)=={'label':'[PRIVATE]','nested':['[PRIVATE]']}

def test_span_across_fields_does_not_consume_json_structure():
    raw='{"a":"private","b":"contact"}';text,mapping=json_projection(raw);ranges=source_ranges(mapping,0,len(mapping))
    for a,b in reversed(ranges):raw=raw[:a]+'MASK'+raw[b:]
    assert isinstance(json.loads(raw),dict)

@pytest.mark.parametrize('text',['not JSON text','123','true'])
def test_non_structured_input_still_uses_full_text_scan_only(text):assert json_projection(text)==('',[])

@pytest.mark.parametrize('text',['"\\ud800"','"\\udc00"'])
def test_unpaired_surrogate_is_not_claimed_complete(text):
    with pytest.raises(ValueError):json_projection(text)

def test_known_structured_email_model_miss_has_deterministic_safety_mask():
    from api.security_gate.detector_worker import deterministic_email_spans
    from api.security_gate.policy import Gate
    raw=json.dumps({'headers':[['From','sender@example.invalid']],'body':'Contact alice@example.invalid'})
    projection,mapping=json_projection(raw);spans=deterministic_email_spans(raw,projection,mapping)
    candidate=Gate().prepare(raw,spans,scope='private-pii',destination='synthetic-local-sink')
    assert 'alice@example.invalid' not in candidate.payload and 'sender@example.invalid' not in candidate.payload
    assert isinstance(json.loads(candidate.payload),dict)

def test_email_with_json_unicode_escape_is_masked_in_original_payload():
    from api.security_gate.detector_worker import deterministic_email_spans
    from api.security_gate.policy import Gate
    raw='{"body":"al\\u0069ce@example.invalid"}'
    projection,mapping=json_projection(raw);spans=deterministic_email_spans(raw,projection,mapping)
    candidate=Gate().prepare(raw,spans,scope='private-pii',destination='synthetic-local-sink')
    assert json.loads(candidate.payload)['body'].startswith('[PRIVATE_')
