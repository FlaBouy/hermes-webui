"""Explicit local main-model trial compatibility for already-open tabs."""
def resolve_trial_selection(model, provider, config):
    cfg=config if isinstance(config,dict) else {}
    trial=cfg.get('local_main_model_trial') or {}
    main=cfg.get('model') or {}
    if (trial.get('enabled') is not True or trial.get('from')!='openai/gpt-oss-120b'
            or trial.get('to')!='openai/gpt-oss-20b' or main.get('default')!='openai/gpt-oss-20b'
            or main.get('provider')!='lmstudio' or provider not in (None,'','default','lmstudio')):
        return None
    if model not in ('openai/gpt-oss-120b','lmstudio/openai/gpt-oss-120b','@lmstudio:openai/gpt-oss-120b','gpt-oss-120b'):
        return None
    return 'openai/gpt-oss-20b','lmstudio',True
