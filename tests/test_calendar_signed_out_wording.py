from urllib.parse import urlsplit
from test_pa_calendar_writes import Handler

def test_calendar_local_signed_out_wording():
 from api.pa_calendar_http import handle
 h=Handler({},path='/api/biggy/pa/calendar-context?calendar_id=primary')
 handle(h,urlsplit(h.path));assert h.status==403
 text=h.wfile.getvalue().decode();assert 'Calendar actions' in text;assert 'email' not in text
