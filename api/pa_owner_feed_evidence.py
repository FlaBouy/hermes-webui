"""Supplied authorized provider evidence; no fetch, refresh or source writes.

Futures are not spot. Publication dates are not game dates. Caller must carry
the actual provider read timestamp, not a HAL collector/cache receipt clock.
"""
from datetime import datetime, timezone
import hashlib
import json
import math


def _time(value):
    stamp=datetime.fromisoformat(value.replace('Z','+00:00'))
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError('aware source timestamp required')
    return stamp.astimezone(timezone.utc)


def _revision(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def silver_futures_evidence(value, *, qualified):
    if qualified is not True or not isinstance(value,dict):
        raise ValueError('qualified supplied source required')
    if value.get('symbol')!='SI=F' or value.get('instrument_type')!='FUTURE' or value.get('currency')!='USD':
        raise ValueError('explicit reviewed futures identity required')
    price=value.get('price');epoch=value.get('regularMarketTime')
    if (type(price) not in (int,float) or not math.isfinite(price) or price<=0
            or type(epoch) is not int or epoch<=0):
        raise ValueError('quote price and provider quote time required')
    quoted=datetime.fromtimestamp(epoch,timezone.utc)
    read=_time(value['source_read_at'])
    if quoted>read:raise ValueError('quote after provider read')
    evidence={'symbol':'SI=F','instrument_type':'FUTURE','currency':'USD',
              'price':price,'quote_at':quoted.isoformat()}
    return {'observation_kind':'source','source_observed_at':quoted.isoformat(),
            'source_read_at':read.isoformat(),'revision':_revision(evidence),
            'collection_success':True,'complete':False,
            'gaps':['requested_spot_quote_not_qualified'],
            'rows':[{'kind':'fact','source_id':'yahoo:SI=F',
                     'text':f'Silver futures SI=F: {price:g} USD; provider quote {quoted.isoformat()}. This is not a spot quote; a later collection does not make the quote newer.'}]}


def football_publication_evidence(value, *, qualified, row_limit=10):
    if qualified is not True or not isinstance(value,dict) or type(row_limit) is not int or not 1<=row_limit<=20:
        raise ValueError('qualified supplied source and bounds required')
    read=_time(value['source_read_at']);articles=value.get('articles')
    if not isinstance(articles,list):raise ValueError('provider article list required')
    rows=[];gaps={'schedule_coverage_not_qualified'};seen=set()
    if len(articles)>row_limit:gaps.add('article_row_limit')
    for article in articles[:row_limit]:
        if not isinstance(article,dict):raise ValueError('malformed article')
        ident=article.get('source_id');title=article.get('title')
        if (not isinstance(ident,str) or not 1<=len(ident)<=256 or ident in seen
                or not isinstance(title,str) or not title.strip() or len(title)>300
                or any(ord(char)<32 for char in title)):
            raise ValueError('bounded unique article identity/title required')
        published=_time(article['published_at'])
        if published>read:raise ValueError('publication after provider read')
        seen.add(ident)
        rows.append({'kind':'fact','source_id':ident,
                     'text':f'Football article: {title}; published {published.isoformat()}. Publication date is not a game date.'})
    return {'observation_kind':'source','source_observed_at':read.isoformat(),
            'observation_scope':'direct_provider_feed_snapshot_read_not_article_publication',
            'revision':_revision(rows),'collection_success':True,'complete':False,
            'gaps':sorted(gaps),'rows':rows}
