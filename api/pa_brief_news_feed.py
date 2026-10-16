"""Fixed BBC general-news RSS/Atom receipt. No import-time I/O/credentials.

The server public factory is instantiated only after retained Core source grant.
This module fetches one official publisher feed, never guessed owner preferences.
"""
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
import re
import xml.etree.ElementTree as ET

FEED_URL='https://feeds.bbci.co.uk/news/rss.xml'
PUBLISHER='BBC News'
MAX_BYTES=500_000
MAX_ITEMS=100
MAX_HEADLINES=8
ATOM='{http://www.w3.org/2005/Atom}'


def _article_url(value):
    if not isinstance(value,str) or not value or len(value)>2000 or any(ord(c)<32 for c in value):raise ValueError('bounded article URL required')
    parsed=urlsplit(value)
    if parsed.scheme!='https' or parsed.hostname not in {'www.bbc.co.uk','www.bbc.com','bbc.co.uk','bbc.com'} or parsed.username or parsed.password or parsed.port not in {None,443} or not parsed.path.startswith('/news/'):
        raise ValueError('official BBC HTTPS article required')
    return value


def _published(value,*,atom=False):
    if not isinstance(value,str) or not value.strip() or len(value)>100:raise ValueError('original publication clock required')
    try:
        stamp=datetime.fromisoformat(value.strip().replace('Z','+00:00')) if atom else parsedate_to_datetime(value.strip())
    except (ValueError,TypeError,OverflowError):raise ValueError('original publication clock invalid') from None
    if stamp.tzinfo is None or stamp.utcoffset() is None:raise ValueError('publication timezone required')
    return stamp.astimezone(timezone.utc)


def parse_news_feed(raw,fetched):
    if not isinstance(fetched,datetime) or fetched.tzinfo is None:raise ValueError('aware retrieval clock required')
    fetched=fetched.astimezone(timezone.utc)
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BYTES:raise ValueError('bounded XML bytes required')
    # UTF-8 only: prevents UTF-16 null padding bypassing DTD/entity checks.
    decoded=raw.decode('utf-8-sig',errors='strict')
    if '\x00' in decoded or re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b',decoded,re.I):raise ValueError('DTD/entities forbidden')
    root=ET.fromstring(decoded)
    if sum(1 for _ in root.iter())>2000:raise ValueError('bounded XML nodes required')
    if root.tag=='rss':
        channels=root.findall('channel')
        if len(channels)!=1:raise ValueError('one RSS channel required')
        items=channels[0].findall('item');atom=False
    elif root.tag==ATOM+'feed':items=root.findall(ATOM+'entry');atom=True
    else:raise ValueError('RSS/Atom root required')
    if not 1<=len(items)<=MAX_ITEMS:raise ValueError('bounded feed items required')
    qualified=[];seen=set(); rejected=0
    for item in items:
        try:
            prefix=ATOM if atom else ''
            title=item.findtext(prefix+'title')
            if not isinstance(title,str) or not title.strip() or len(title)>500:raise ValueError('source headline required')
            if atom:
                links=[link.get('href') for link in item.findall(ATOM+'link') if link.get('rel','alternate')=='alternate']
                if len(links)!=1:raise ValueError('single article link required')
                link=links[0]
            else:link=item.findtext('link')
            url=_article_url(link)
            if url in seen:raise ValueError('duplicate article URL')
            published=_published(item.findtext(prefix+'published') if atom else item.findtext('pubDate'),atom=atom)
            if published>fetched:raise ValueError('future publication time')
            # Publication is mandatory; Atom updated/read time cannot substitute.
            seen.add(url)
            qualified.append({'url':url,'title':title.strip(),'publisher':PUBLISHER,'published_at':published.isoformat()})
        except (ValueError,TypeError):rejected+=1
    if not qualified:raise ValueError('no qualified publication-dated headlines')
    qualified.sort(key=lambda item:item['published_at'],reverse=True)
    recent=[item for item in qualified if (fetched-datetime.fromisoformat(item['published_at'])).total_seconds()<=86400]
    chosen=(recent or qualified)[:MAX_HEADLINES]
    return {'complete':rejected==0,'items':chosen,'source_feed_url':FEED_URL,
            'publisher':PUBLISHER,'coverage_scope':'returned_BBC_general_news_headlines_only',
            'rejected_items':rejected,'older_items_omitted':len(qualified)-len(recent) if recent else 0,
            'source_items':len(items),'qualified_items':len(qualified),'selected_headlines':len(chosen),
            'headline_limit':MAX_HEADLINES,'omitted_headlines':len(qualified)-len(chosen)}


def read_news_feed(*,opener=None,clock=None):
    # The call-site retained grant is mandatory; this is not a public route.
    from urllib.request import Request,build_opener
    if opener is None:
        from api.pa_public_source_reads import NoRedirect
        opener=build_opener(NoRedirect())
    req=Request(FEED_URL,headers={'Accept':'application/rss+xml,application/atom+xml,application/xml','User-Agent':'DailyBrief/2 public source observation'})
    with opener.open(req,timeout=6) as response:
        if response.status!=200:raise ValueError('feed HTTP success required')
        raw=response.read(MAX_BYTES+1)
    fetched=clock() if clock else datetime.now(timezone.utc)
    return parse_news_feed(raw,fetched),fetched
