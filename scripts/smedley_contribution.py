#!/usr/bin/env python3
"""One explicit contribution/read/receipt operation; never creates a scheduler."""
import argparse,json,sys
from pathlib import Path
from _prime_webui_path import prime
from _bootstrap_cron_webui_env import apply_cron_subprocess_webui_env

def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--request',type=Path,help='Retained exact JSON contribution request; never regenerate a pending operation UUID')
    group.add_argument('--read-date')
    group.add_argument('--inventory',action='store_true',help='Read current fixed task/project sources without writing')
    group.add_argument('--receipt',nargs=2,metavar=('OPERATION_ID','PAYLOAD_HASH'))
    args=parser.parse_args();prime(__file__);home,_=apply_cron_subprocess_webui_env(profile_name='biggy')
    from api.profiles import set_request_profile,clear_request_profile,cron_profile_context_for_home,get_hermes_home_for_profile
    if home.resolve()!=Path(get_hermes_home_for_profile('biggy')).resolve(): raise PermissionError('Configured Biggy profile required')
    set_request_profile('biggy')
    try:
        with cron_profile_context_for_home(str(home)):
            from api.daily_goal_http import captured,contribute,collect_sources
            store=captured()
            if args.inventory: result=collect_sources(home)
            elif args.read_date: result=store.read(args.read_date)
            elif args.receipt: result=store.receipt(*args.receipt)
            else:
                if args.request.stat().st_size>128000: raise ValueError('Contribution request too large')
                result=contribute(json.loads(args.request.read_text()),store=store)
            print(json.dumps(result,ensure_ascii=False))
    finally: clear_request_profile()
    return 0

if __name__=='__main__': raise SystemExit(main())
