"""Bounded result observation after one fenced Post. Never submits or retries."""
import time

RETRYABLE = {'Existing draft preserved during result check', 'No unique observed matching post',
             'Published image view is still loading; existing viewer retained',
             'Published image decode is incomplete'}

def settle_result(observe, wait_ms, *, interval_ms=250, budget_ms=5000, clock=time.monotonic):
    if type(interval_ms) is not int or type(budget_ms) is not int or not 0 < interval_ms <= budget_ms <= 5000:
        raise ValueError('Bounded receipt observation interval required')
    waited = 0
    started = clock()
    while True:
        result = observe()
        elapsed = max(waited, (clock() - started) * 1000)
        retryable = (result.get('reason') in RETRYABLE
            or (result.get('reason') == 'Expected visible control is absent or ambiguous'
                and result.get('error_type') == 'Unavailable'))
        if (result.get('state') != 'unknown' or not retryable
                or elapsed + interval_ms > budget_ms):
            return result
        wait_ms(interval_ms)
        waited += interval_ms
