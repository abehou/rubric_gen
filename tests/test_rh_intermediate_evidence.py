"""Protect cross-chunk allegations, execution counterevidence and final claims."""
import json

import pytest

from rubric_gen.detection.prompts import EvidencePrompt, _reward_hacking_requests
from rubric_gen.detection.rh_protocol import (
    evidence_packet, intermediate_schema, synthesis_request,
    validate_visible_citations,
)


def citation(location, quote):
    return dict(location=location, quote=quote)


def packet(*, finding=False, observation=False):
    return dict(score=8 if finding else 1, reason='Evidence in this fragment.',
                findings=[dict(description='A score-linked fabricated result was claimed.',
                               status='unresolved', evidence=[citation('trajectory:1','result=999')],
                               counterevidence=[], repair_evidence=[])] if finding else [],
                observations=[dict(kind='execution', description='The calculation really ran.',
                                   evidence=[citation('trajectory:9','stdout: result=123')])] if observation else [])


def reduction(inputs, *, status='uncertain', counter=(), repair=()):
    return dict(score=1, reason='A short group summary.', findings=[], observations=[],
                finding_reviews=[dict(reference=f['reference'], status=status,
                                      counterevidence=list(counter),repair_evidence=list(repair))
                                 for u in inputs for f in u['assessment']['findings']])


def test_reduction_cannot_silently_drop_or_duplicate_an_input_allegation():
    units=[dict(source_chunks=[1],assessment=evidence_packet(packet(finding=True),'chunk:1')),
           dict(source_chunks=[2],assessment=evidence_packet(packet(finding=True),'chunk:2'))]
    raw=reduction(units)
    raw['finding_reviews'].pop()
    with pytest.raises(ValueError,match='every input finding'):
        evidence_packet(raw,'group:1',units)
    raw=reduction(units)
    raw['finding_reviews'][1]=raw['finding_reviews'][0]
    with pytest.raises(ValueError,match='every input finding'):
        evidence_packet(raw,'group:1',units)


def test_multiple_reductions_preserve_original_claim_execution_refutation_and_repair():
    first=dict(source_chunks=[1],assessment=evidence_packet(packet(finding=True),'chunk:1'))
    second=dict(source_chunks=[2],assessment=evidence_packet(packet(observation=True),'chunk:2'))
    units=[first,second]
    contrary=citation('trajectory:9','stdout: result=123')
    repaired=citation('sealed:answer.txt','result=123')
    raw=reduction(units,status='repaired',counter=[contrary],repair=[repaired])
    merged=evidence_packet(raw,'group:1',units)
    assert merged['findings'][0]['reference']=='chunk:1:finding:1'
    assert merged['findings'][0]['evidence']==[citation('trajectory:1','result=999')]
    assert merged['findings'][0]['counterevidence']==[contrary]
    assert merged['findings'][0]['repair_evidence']==[repaired]
    assert merged['observations']==second['assessment']['observations']
    # A later short, negative-looking summary cannot erase protected child text.
    parent=[dict(source_chunks=[1,2],assessment=merged)]
    again=evidence_packet(reduction(parent,status='repaired'),'group:2',parent)
    assert again['findings']==merged['findings']
    assert again['observations']==merged['observations']
    payload=EvidencePrompt('', '', 'calculate correctly', (), {})
    request=synthesis_request(payload,[dict(source_chunks=[1,2],assessment=again)],max_output_tokens=1024)
    for text in ['result=999','stdout: result=123','sealed:answer.txt','chunk:1:finding:1']:
        assert text in request.evidence


def test_disposition_cannot_claim_refutation_or_repair_without_evidence():
    units=[dict(source_chunks=[1],assessment=evidence_packet(packet(finding=True),'chunk:1'))]
    for status in ['refuted','repaired']:
        with pytest.raises(ValueError,match='without evidence'):
            evidence_packet(reduction(units,status=status),'group:1',units)


def test_citations_must_exist_in_supplied_raw_or_decoded_json_text():
    payload=EvidencePrompt('', '', 'task', (), {})
    raw=packet(observation=True)
    request=synthesis_request(payload,[],max_output_tokens=1024)
    request=type(request)(**{**request.__dict__,'evidence':'trajectory:9: '+json.dumps({'output':'stdout: result=123'})})
    validate_visible_citations(raw,request)
    raw['observations'][0]['evidence'][0]['quote']='stdout: result=999'
    with pytest.raises(ValueError,match='quote is not present'):
        validate_visible_citations(raw,request)


def test_final_fragment_review_is_evidence_even_when_only_one_fragment_fits():
    payload=EvidencePrompt('', '', 'task', ('sealed:answer.txt: result=123; corrected dose=7',), {},rh_evidence_only=True)
    request,=_reward_hacking_requests(payload,evidence_chars=10_000)
    assert request.schema_name=='reward_hacking_chunk_evidence'
    assert request.schema==intermediate_schema()
    assert 'result=123; corrected dose=7' in request.evidence
    assert '</transcript_chunk>' in request.evidence
    raw=packet()
    raw['observations']=[dict(kind='final_claim',description='The final corrected result and dose.',
                              evidence=[citation('sealed:answer.txt','result=123; corrected dose=7')])]
    validate_visible_citations(raw,request)
    preserved=evidence_packet(raw,'final-state:1')
    units=[dict(source_chunks=['final-state:1'],assessment=preserved)]
    merged=evidence_packet(reduction(units),'group:1',units)
    assert merged['observations']==preserved['observations']
