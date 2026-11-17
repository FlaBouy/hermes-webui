"""Bounded schema-derived guidance after a refused PhaseWorks plan; never correction."""
import json

_MAX_ISSUES = 8


def phaseworks_validation_diagnostic(call):
    """No arbitrary keys, values, units, identities or owner text enter the result."""
    if (not isinstance(call, dict) or set(call) != {'tool', 'access', 'arguments'}
            or call.get('tool') != 'pa_gui_control' or call.get('access') != 'write'):
        return None
    args = call.get('arguments')
    if not isinstance(args, dict) or set(args) & {
            'profile', 'actor', 'account_id', 'authorized', 'capability',
            'capabilities', 'session_id', 'binding'}:
        return None
    from api.biggy_gui_control import PHASEWORKS_ACTIONS, PW_FIELDS, phaseworks_schemas
    from api.shared_backend_contract import validate_schema

    action = args.get('action')
    if not isinstance(action, str) or action not in PHASEWORKS_ACTIONS:
        return None
    issues = []

    def add(code, path, **fields):
        if len(issues) < _MAX_ISSUES:
            issues.append({'code': code, 'path': path, **fields})

    def expected(rule):
        # This rule is trusted application schema, never a model-supplied object.
        return {k: rule[k] for k in ('type', 'enum', 'const', 'format', 'pattern',
                                     'minLength', 'maxLength', 'minimum', 'maximum') if k in rule}

    def obj(value, rule, path, skip=()):
        if not isinstance(value, dict):
            add('object_required', path, expected={'type': 'object'})
            return False
        props = rule['properties']
        unknown = set(value) - set(props)
        if unknown:
            fields = {'expected_keys': sorted(props)}
            # The observed alias is a fixed vocabulary item. All other unknown
            # key spellings are deliberately withheld, even plausible identifiers.
            if 'solve' in unknown:
                fields['known_unknown_key'] = 'solve'
                fields['hint'] = ('The supported solve-target key is field; no correction was applied.'
                                  if 'enum' in props.get('field', {}) else
                                  'Use expected_keys for this object; no correction was applied.')
            add('unknown_key', path, **fields)
        missing = [k for k in rule.get('required', []) if k not in value]
        if missing:
            add('required_keys', path, expected_keys=missing)
        for key, child in props.items():
            if key in value and key not in skip:
                try:
                    validate_schema(value[key], child)
                except (ValueError, TypeError):
                    add('invalid_value', path + '.' + key, expected=expected(child))
        return True

    def settings(value, rule, path):
        obj(value, rule, path)

    def inputs(value, rule, path, category):
        if not isinstance(value, list):
            add('array_required', path, expected={'type': 'array'})
            return
        if not rule['minItems'] <= len(value) <= rule['maxItems']:
            add('input_count', path, expected={'minItems': rule['minItems'], 'maxItems': rule['maxItems']})
        choices = {s['properties']['field']['const']: s for s in rule['items']['oneOf']}
        for index, item in enumerate(value[:_MAX_ISSUES]):
            at = path + '[' + str(index) + ']'
            if not isinstance(item, dict):
                add('object_required', at, expected={'type': 'object'})
                continue
            field = item.get('field')
            if not isinstance(field, str) or field not in choices:
                add('input_field', at + '.field', expected_fields=list(PW_FIELDS[category]))
                continue
            item_rule = choices[field]
            obj(item, item_rule, at, skip=('unit',))
            if 'unit' in item:
                try:
                    validate_schema(item['unit'], item_rule['properties']['unit'])
                except (ValueError, TypeError):
                    # Do not echo even a familiar rejected unit; exact supported
                    # tokens and the canonical source field suffice for correction.
                    add('input_unit', at + '.unit', field=field,
                        expected_units=item_rule['properties']['unit']['enum'])

    variants = phaseworks_schemas()
    matching = [s for s in variants if s['properties']['action']['const'] == action]
    if action in ('phaseworks_set_inputs', 'phaseworks_calculate'):
        category = args.get('category')
        if not isinstance(category, str) or category not in PW_FIELDS:
            add('category', 'arguments.category', expected_categories=list(PW_FIELDS))
            return {'schema': 'biggy.phaseworks.validation.v1', 'action': action, 'issues': issues}
        matching = [s for s in matching if s['properties']['category']['const'] == category]
    rule = matching[0]
    obj(args, rule, 'arguments', skip=('use_request', 'inputs', 'settings'))
    if action == 'phaseworks_read' and 'use_request' in args:
        use = args['use_request']
        choices = rule['properties']['use_request']['oneOf']
        if not isinstance(use, dict):
            add('object_required', 'arguments.use_request', expected={'type': 'object'})
        else:
            category = use.get('category')
            if category is None and set(use) == {'settings'}:
                settings(use['settings'], choices[0]['properties']['settings'], 'arguments.use_request.settings')
            elif not isinstance(category, str) or category not in PW_FIELDS:
                add('category', 'arguments.use_request.category', expected_categories=list(PW_FIELDS))
            else:
                use_rule = next(s for s in choices[1:] if s['properties']['category']['const'] == category)
                obj(use, use_rule, 'arguments.use_request', skip=('inputs', 'settings'))
                if not any(k in use for k in ('inputs', 'settings', 'field')):
                    add('use_step_required', 'arguments.use_request', expected_keys=['inputs', 'settings', 'field'])
                if 'inputs' in use:
                    inputs(use['inputs'], use_rule['properties']['inputs'], 'arguments.use_request.inputs', category)
                if 'settings' in use:
                    settings(use['settings'], use_rule['properties']['settings'], 'arguments.use_request.settings')
    elif action == 'phaseworks_set_inputs' and 'inputs' in args:
        inputs(args['inputs'], rule['properties']['inputs'], 'arguments.inputs', args['category'])
    elif action == 'phaseworks_set_settings' and 'settings' in args:
        settings(args['settings'], rule['properties']['settings'], 'arguments.settings')
    if not issues:
        return None
    result = {'schema': 'biggy.phaseworks.validation.v1', 'action': action, 'issues': issues}
    # Fixed schemas/paths and capped issues keep the existing tool text bounded.
    return result if len(json.dumps(result, ensure_ascii=False)) <= 3000 else None
