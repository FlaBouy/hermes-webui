"""Callback-inactive-before-close boundary. Import has no audio/device effects."""
import threading

class InputBoundaryError(RuntimeError):
    pass

class QuiescentInput:
    def __init__(self,factory,callback,abort_exception,*,timeout=1.5,**parameters):
        self.factory,self.delegate,self.abort_exception=factory,callback,abort_exception
        self.timeout,self.parameters=timeout,parameters
        self.stop_requested=threading.Event();self.finished=threading.Event();self.first=threading.Event()
        self.stream=None;self.closed=False;self.close_attempted=False;self.close_error=None
    def callback(self,*args):
        # Must precede the existing callback's state_lock and all audio processing.
        if self.stop_requested.is_set():raise self.abort_exception
        self.delegate(*args)
        self.first.set()
    def open(self):
        if self.stream is not None:raise InputBoundaryError('Input owner already exists')
        self.stream=self.factory(callback=self.callback,finished_callback=self.finished.set,**self.parameters)
        self.stream.start()
        if not self.first.wait(self.timeout) or self.finished.is_set():
            self.stop_requested.set();raise InputBoundaryError('No live input callback; stream remains owned')
        return self
    def quiesce(self,timeout=None):
        self.stop_requested.set()
        return self.finished.wait(self.timeout if timeout is None else timeout)
    def close_finished(self):
        if self.closed:return True
        if not self.finished.is_set():raise InputBoundaryError('Refusing active input stop/close')
        if self.close_attempted:raise InputBoundaryError('Previous input close failed; owner retained')
        self.close_attempted=True
        try:
            self.stream.stop(ignore_errors=False)
            self.stream.close(ignore_errors=False)
            if not self.stream.closed:raise InputBoundaryError('Input close was not confirmed')
        except Exception as error:
            self.close_error=type(error).__name__
            raise InputBoundaryError('Input close failed; no release ACK') from error
        self.closed=True;return True


def run_input_cycle(boundary, keep_open, on_open, on_closed, on_fault, wait):
    """One owner until confirmed close. Faults cannot ACK or open a replacement."""
    try:
        boundary.open()
    except Exception:
        if boundary.stream is None:
            raise
        on_fault('input open incomplete; owned stream retained')
    else:
        on_open()
        while keep_open():
            wait(0.2)
    if not boundary.quiesce():
        on_fault('input callback did not finish; owned stream retained')
        while not boundary.finished.wait(0.2):
            pass
    try:
        boundary.close_finished()
    except Exception:
        on_fault('input close failed; owned stream retained')
        while True:
            wait(0.2)
    on_closed()
