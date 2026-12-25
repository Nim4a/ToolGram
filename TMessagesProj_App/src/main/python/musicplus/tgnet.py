"""Single gateway for Telegram RPC calls made by this plugin.

Every request is built from the client's own TLRPC classes and handed to the client's own ConnectionsManager
through send(). Nothing here reads, stores or forwards account/session credentials: the int returned by send()
is only the request id the client hands back so an in-flight request can be cancelled.
"""
from .compat import find_class, jclass, dynamic_proxy
from .safe import tolerated

_CM_NAME = "org.telegram.tgnet.ConnectionsManager"
_DELEGATE_CLS = None


def jc(name):
    with tolerated():
        c = find_class(name)
        if c is not None:
            return c
    return jclass(name)


def request_delegate(fn):
    global _DELEGATE_CLS
    if _DELEGATE_CLS is None:
        RD = jclass("org.telegram.tgnet.RequestDelegate")

        class Delegate(dynamic_proxy(RD)):
            def __init__(self, f):
                super().__init__()
                self.f = f

            def run(self, response, error):
                self.f(response, error)
        _DELEGATE_CLS = Delegate
    return _DELEGATE_CLS(fn)


def _cm(acc):
    return jc(_CM_NAME).getInstance(int(acc))


def send(acc, req, cb, flags=0):
    """Send req on account acc; cb(response, error) is called on completion. Returns the request id."""
    delegate = request_delegate(cb)
    if flags:
        with tolerated():
            return _cm(acc).sendRequest(req, delegate, int(flags))
    return _cm(acc).sendRequest(req, delegate)


def cancel(acc, request_id):
    if request_id is not None:
        _cm(acc).cancelRequest(int(request_id), True)


def conn_state(acc):
    return int(_cm(acc).getConnectionState())


def connected_states():
    CM = jc(_CM_NAME)
    return {int(getattr(CM, "ConnectionStateConnected", 3)), int(getattr(CM, "ConnectionStateUpdating", 5))}


def patient_flags():
    CM = jc(_CM_NAME)
    return int(getattr(CM, "RequestFlagFailOnServerErrors", 2)) | int(getattr(CM, "RequestFlagDoNotWaitFloodWait", 1024))
