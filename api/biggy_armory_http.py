"""Routes called behind existing auth and (for POST) existing CSRF checks."""
from api.biggy_armory_connections import Refused, Service


def service():
    from api.profiles import get_active_profile_name, get_active_hermes_home
    from api.biggy_armory import curated
    if get_active_profile_name() != 'biggy':
        raise Refused('Biggy profile required.',403)
    return Service(get_active_hermes_home()/'webui'/'armory-remote.json',curated())


def handle(handler,parsed,method,body,respond):
    try:
        armory=service()
        operation=parsed.path.removeprefix('/api/biggy/armory/')
        if method=='GET' and operation in {'catalog','connections'}:result=armory.catalog()
        elif method=='POST' and operation=='search':result=armory.search(body.get('query'))
        elif method=='POST' and operation=='add':result=armory.add_search_result(body)
        elif method=='POST' and operation in {'custom','edit','remove','validate','pause','resume','disconnect'}:result=armory.mutate(operation,body)
        else:raise Refused('Unknown Armory operation.',404)
        return respond(handler,result)
    except Refused as error:return respond(handler,{'error':str(error)},status=error.status)
    except (KeyError,TypeError):return respond(handler,{'error':'Invalid Armory request.'},status=400)
    except OSError:return respond(handler,{'error':'Armory storage is unavailable; no success was recorded.'},status=503)
