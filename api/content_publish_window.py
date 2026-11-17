"""Window controls bound to the already-approved dedicated Playwright target.
No desktop inventory, normal Chrome attachment, app activation or new listener.
"""

def control(page,action):
 if action not in {'minimize','restore'}:raise ValueError('Only dedicated minimize/restore is supported')
 if page.is_closed():raise RuntimeError('Dedicated page is closed')
 if action=='minimize' and page.evaluate('document.hasFocus()') is not True:
  return {'state':'owner_foreground_untouched','changed':False,'action':action}
 session=page.context.new_cdp_session(page)
 try:
  target=session.send('Browser.getWindowForTarget')
  window_id=target['windowId']
  previous=session.send('Browser.getWindowBounds',{'windowId':window_id})['bounds']
  desired='minimized' if action=='minimize' else 'normal'
  if previous.get('windowState')!=desired:
   session.send('Browser.setWindowBounds',{'windowId':window_id,'bounds':{'windowState':desired}})
  actual=session.send('Browser.getWindowBounds',{'windowId':window_id})['bounds']
  if actual.get('windowState')!=desired:raise RuntimeError('Dedicated window state unverified')
  return {'state':'dedicated_window_'+desired,'action':action,'window_id':window_id,'changed':previous.get('windowState')!=desired,'other_window_selected':False}
 finally:session.detach()
