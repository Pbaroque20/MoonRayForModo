# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the kit has given Modo to hold for good, let go of while Python still stands, as Modo quits.

Modo keeps a listener of the kit's until it is removed, and Modo quits by finalizing Python first and letting go of
what it still holds after. lxPython3.lx's exit code then frees Python objects in a Python that is gone: Modo crashed so
on the way out, python39.dll 0xC0000005 in PyErr_Occurred or PyDict_Pop, under lxPython3.lx in ucrtbase's
execute_onexit_table (debug_modo.py capture of 2026-11-04, RtlExitUserProcess). Those crashes left no session in Modo's
usage log and nothing in the kit's fault log (Python's faulthandler is off by then), and never came with modo_cl.

So each listener the kit adds for good comes through listen(), and is taken out when Qt says the application is about
to quit; the notifiers' tables of Modo's events are emptied then too (forget).

The kit's windows likewise: Modo destroys Qt's application after Python is finalized, and the application destroys the
windows still standing, a graph editor (a child of Modo's window), the asset library, Rhizome or Convert LXO to RDL,
each of them a Python class: their destructors called into the Python that was gone, and Modo crashed (python39
PyErr_Occurred+7 under QtWidgets' wrapper, in QApplication::~QApplication from front3000's WManShutdown;
tools/probe_quit_release.py with PROBE_QUIT_EXTRA, the 0.5.5.1 kit). They are destroyed at Python's own exit
(windows), which comes after every handler of Qt's aboutToQuit and before Python is torn down.

No Qt object of Modo's may be asked for anything on the way (its parent, its windows): that alone wraps it, and the
mark PySide leaves on a wrapped object crashed Modo at the very end (see windows)."""
import atexit
import os

_LISTENERS = []     # what listens, in the order added (_Heard)
_FORGET = []        # callables run as Modo quits, such as a notifier's clients.clear
_hooked = [False]
_up = [False]       # whether doors were opened once: a listener that comes later goes behind its own at once
released = [False]
destroyed = []      # the windows' class names, as windows() destroyed them

# What Modo tells a listener of, of a scene's items and of its own commands, each in the order that the plug-in's door has them in (native-modo/doorman.cpp).
ITEMS = ('SceneCreate', 'SceneDestroy', 'SceneFilename', 'SceneClear', 'ItemPreChange', 'ItemPostDelete', 'ItemAdd', 'ItemRemove', 'ItemParent', 'ItemChild',
         'ItemAddChannel', 'ItemLocal', 'ItemName', 'ItemSource', 'ItemPackage', 'ChannelValue', 'LinkAdd', 'LinkRemBefore', 'LinkRemAfter', 'LinkSet', 'ChanLinkAdd',
         'ChanLinkRemBefore', 'ChanLinkRemAfter', 'ChanLinkSet', 'ItemTag', 'ItemRemoveChannel', 'ItemChannelName', 'ItemChannelDefault', 'ItemChannelMinMax',
         'ItemChannelType')
COMMANDS = ('SystemReady', 'UndoLockout', 'CommandAdded', 'AliasAdded', 'AliasRemoved', 'ExecutePre', 'ExecuteResult', 'ExecutePost', 'BlockBegin', 'BlockEnd',
            'BlockEndedPostMode', 'RefireBegin', 'RefireEnd', 'RefiringNext', 'PostModeBegin', 'PostModeEnd', 'PostModeRestart', 'PostModeUndoNext', 'UserUndo', 'UserRedo')


class _Heard:
    """A listener as Modo has it: itself (com, the COM object Modo was given), or behind a door of the plug-in's."""
    def __init__(self, listener, com, kinds, names):
        self.listener, self.com, self.kinds, self.names, self.door, self.commands, self.tried = listener, com, tuple(kinds), tuple(names), None, 0, False


def listen(listener, kinds=(), names=()):
    """lx.service.Listener().AddListener for good: through one COM object kept for it, as Modo's SDK asks (Modo's Python
    makes a new one at every call, so removing by the listener itself names one Modo never had). The COM object, which
    RemoveListener takes; raises as AddListener does.

    kinds, names: what it waits for, where that is not all: the types of the items whose channels it asks about; the commands of Modo's, one that ends in * for
    all that begin so. It is told of no others once there are doors."""
    import lx
    com = lx.object.Unknown(listener)
    lx.service.Listener().AddListener(com)
    _LISTENERS.append(_Heard(listener, com, kinds, names))
    hook()
    if _up[0]:
        doors()
    return com


def _events(listener):
    """Whether it listens to Modo's commands, and a bit for each event that it does something at: those of its own class, where Modo's (lxifc) do nothing.
    None for a listener of another kind."""
    for commands, prefix, events in ((0, 'sil_', ITEMS), (1, 'cmdsysevent_', COMMANDS)):
        if hasattr(type(listener), prefix + events[0]):
            own = [vars(kind) for kind in type(listener).__mro__ if kind.__module__ != 'lxifc']
            return commands, sum(1 << place for place, event in enumerate(events) if any(prefix + event in names for names in own))
    return None


def doors():
    """Each listener that stands behind none yet put behind a door of the plug-in's, which hands on what it asked for and nothing else. Modo tells every listener
    of every channel that changes and every command that is run: with a dozen of the kit's in Python, 25 to 40 ms at each step of 400 items moved, in any scene
    (2027-01-01). Once Modo is up (moonray_entities), and its plug-ins with it; the listeners stay as they are where there is no such plug-in, or with
    MOONRAY_MODO_DOORS=0. How many stand behind one."""
    _up[0] = True
    waiting = [heard for heard in _LISTENERS if heard.door is None and not heard.tried]
    if waiting and not released[0] and os.environ.get('MOONRAY_MODO_DOORS') != '0':
        try:
            import ctypes
            import lx
            from . import mesh_reader
            call = mesh_reader.bridge().MR_doorman
            call.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ulonglong, ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p]
            call.restype = ctypes.c_void_p
            service, types = lx.service.Listener(), lx.service.Scene()
        except (ImportError, AttributeError, RuntimeError):
            waiting = []
        for heard in waiting:
            heard.tried, asked, kinds = True, _events(heard.listener), []
            if asked is None:
                continue
            for name in heard.kinds:
                try:
                    kinds.append(types.ItemTypeLookup(name))
                except (RuntimeError, LookupError):
                    kinds = []          # (a type Modo does not know: then it is told of all, as before)
                    break
            try:
                door = call(heard.com.__peekobj__(), asked[0], asked[1], (ctypes.c_int * len(kinds))(*kinds), len(kinds), '\n'.join(heard.names).encode('utf-8'))
            except (AttributeError, ctypes.ArgumentError):
                door = None
            if not door:
                continue
            heard.door, heard.commands = door, asked[0]
            try:
                service.RemoveListener(heard.com)
            except (RuntimeError, LookupError):
                pass
    return sum(heard.door is not None for heard in _LISTENERS)


def _taken_out(heard, service):
    if heard.door is not None:
        import ctypes
        from . import mesh_reader
        out = mesh_reader.bridge().MR_doorman_out
        out.argtypes, out.restype = [ctypes.c_void_p, ctypes.c_int], None
        out(heard.door, heard.commands)
        heard.door = None
    elif service is not None:
        service.RemoveListener(heard.com)


def forget(clear):
    """clear() as Modo quits: for a notifier's table of Modo's events, say."""
    _FORGET.append(clear)
    hook()


def hook():
    """Release on Qt's aboutToQuit, once Qt's application stands. True where hooked."""
    if _hooked[0]:
        return True
    try:
        from PySide2 import QtCore
    except ImportError:
        return False
    application = QtCore.QCoreApplication.instance()
    if application is None:
        return False
    application.aboutToQuit.connect(release)
    _hooked[0] = True
    return True


def release():
    """Every listener taken out, newest first, and every table forgotten. Faults are passed over: Modo is quitting."""
    released[0] = True
    try:
        import lx
        service = lx.service.Listener()
    except Exception:
        service = None
    while _LISTENERS:
        try:
            _taken_out(_LISTENERS.pop(), service)
        except Exception:
            pass
    while _FORGET:
        clear = _FORGET.pop()
        try:
            clear()
        except Exception:
            pass


def kits_own(widget):
    """Whether a window is of a class of the kit's (python/moonray_modo, or an lxserv module of the kit's)."""
    module = type(widget).__module__ or ''
    return module.startswith('moonray_')


def windows():
    """At Python's exit: every window of the kit's still standing destroyed, with all it holds, while Python stands."""
    try:
        from PySide2 import QtWidgets
        import shiboken2
    except ImportError:
        return
    release()
    # Found among the wrappers Python holds, never through Qt's list of windows: asking Qt for its windows makes Python
    # wrap each of Modo's, PySide marks every object it wraps, and the mark calls into Python when Modo frees the
    # object at the very end, after Python is gone (shiboken2 0xC0000005 in BindingManager::retrieveWrapper, from a
    # static destructor of front3000's).
    for widget in [w for w in shiboken2.getAllValidWrappers() if isinstance(w, QtWidgets.QWidget)]:
        try:
            if shiboken2.isValid(widget) and kits_own(widget) and widget.isWindow():
                destroyed.append(type(widget).__name__)
                shiboken2.delete(widget)
        except Exception:
            pass


atexit.register(windows)
