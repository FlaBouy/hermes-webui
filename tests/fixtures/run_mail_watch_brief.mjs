import {createRequire} from 'node:module';
import assert from 'node:assert/strict';
const require=createRequire(import.meta.url),{mailWatchDisplayProjection:project}=require('../../static/pa_daily_brief_preview.js');
const at=Date.parse('2026-10-22T15:00:00Z');
const row={kind:'inference',expected_mail:true,source_id:'usps:mailpiece:'+'a'.repeat(64),source_message_id:'abc123',source_issued_at:'2026-10-22T12:24:35Z',source_url:'https://mail.google.com/mail/u/?authuser=fixture%40example.com#all/abc123',text:'Possibly important expected physical mail; contents, urgency and arrival unconfirmed.'};
const packet={schema:'pa.brief.mail-watch-display.v1',profile:'biggy',authority:'current-mail-watch-saved-evidence-not-Core-receipt',read_at:'2026-10-22T15:00:00Z',coverage:{state:'ready'},rows:[row,row]};
assert.equal(project(packet,at).rows.length,1);
for(const state of ['quiet','paused','stale','unavailable']){const value=project({...packet,coverage:{state}},at);assert.equal(value.state,state);assert.equal(value.rows.length,0);}
assert.equal(project({...packet,read_at:'2026-10-21T15:00:00Z'},at).state,'unavailable');
assert.equal(project({...packet,profile:'default'},at).state,'unavailable');
assert.equal(project({...packet,rows:[{...row,source_url:'https://evil.example/#all/abc123'}]},at).rows.length,0);
assert.equal(project({...packet,rows:[{...row,source_issued_at:'2026-10-19T12:24:35Z'}]},at).rows.length,0);
assert.equal(project({...packet,rows:[]},at).rows.length,0);
console.log('PASS: Daily Brief current mail-watch projection deduplicates, validates evidence/source links, suppresses quiet/paused/stale/failed rows and keeps empty idle display hidden.');
