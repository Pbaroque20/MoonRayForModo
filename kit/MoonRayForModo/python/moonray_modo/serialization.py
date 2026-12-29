# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Bounded reuse of immutable geometry arrays across camera/light updates."""
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
import threading
import weakref
# A snapshot is made into what a renderer reads on a thread of its own while a scene is followed, and on Modo's own
# for everything else. What is kept between one writing and the next is shared, so one is written at a time.
WRITING=threading.RLock()
_active=ContextVar('moonray_serialization_revision',default=None)
_revision=None
_cache=OrderedDict()
_bytes=0
# Enough for a heavy scene's geometry as binary (rdlb.py), so that a render of it again finds it all kept: a sixteenth
# of the machine's memory, 512 MB at least and 4 GB at most. 512 MB alone held most of a car's 763 MB, and each write of
# its text after a move found little of it kept: 6.5 s, where with all of it kept it took 0.85 s.
def _limit():
    try:
        import ctypes
        class Status(ctypes.Structure):
            _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong),('total',ctypes.c_ulonglong),('free',ctypes.c_ulonglong),
                      ('page_total',ctypes.c_ulonglong),('page_free',ctypes.c_ulonglong),('virtual_total',ctypes.c_ulonglong),
                      ('virtual_free',ctypes.c_ulonglong),('extended',ctypes.c_ulonglong)]
        status=Status();status.length=ctypes.sizeof(Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return max(512*1024*1024,min(4*1024*1024*1024,status.total//16))
    except Exception:
        pass
    return 512*1024*1024
LIMIT=_limit()

@contextmanager
def revision(value):
    # Kept from one reading of the scene to the next: an entry is used only for the very list it was made from (it
    # holds the list, so no other can take its place), and a mesh that has not changed comes back as the same lists
    # (evaluated._row). What is no longer asked for goes as the cache fills.
    global _revision
    _revision=value
    token=_active.set(value)
    try:yield
    finally:_active.reset(token)

def keeping():
    """Whether the scene being written is one that is written again and again (a followed preview's), what is made for it kept."""
    return _active.get() is not None

# What is kept for a list is kept for as long as something else has the list: a run of numbers (rows.Rows) is held weakly. Held
# as it was, every list a scene ever had stayed in memory with what was kept for it: a mesh's of 250,000 polygons after each
# edit, 20 MB, and a closed scene's all, until Modo was closed. (A plain list cannot be held so, and is as it was.)
_gone=[]    # the keys of encodings whose lists are gone, told by any thread, let go at the next writing (_let_go)

def _held(source,gone=None):
    try:return weakref.ref(source,gone)
    except TypeError:return source

def _same(held,source):
    return (held() if type(held) is weakref.ref else held) is source

def _let_go():
    global _bytes
    while _gone:
        key,held=_gone.pop();entry=_cache.get(key)
        if entry is not None and entry[0] is held:del _cache[key];_bytes-=entry[2]

def array(kind,source,encode):
    global _bytes
    if _active.get() is None:return encode()
    if _gone:_let_go()
    key=(kind,id(source));entry=_cache.get(key)
    if entry is not None and _same(entry[0],source):_cache.move_to_end(key);return entry[1]
    text=encode();size=len(text)*2 if isinstance(text,str) else len(text)
    # A list whose numbers are the source's own (rdlb.Held): nothing was made that would have to be kept.
    if getattr(text,'own',True) is False:return text
    if size<=LIMIT:
        if entry is not None:del _cache[key];_bytes-=entry[2]
        while _cache and _bytes+size>LIMIT:
            _,old=_cache.popitem(last=False);_bytes-=old[2]
        _cache[key]=(_held(source,lambda held,key=key:_gone.append((key,held))),text,size);_bytes+=size
    return text


class ByLists:
    """Answers kept by the very lists they were made from, for as long as those lists are there: the newest most. (An answer that
    holds one of its lists keeps itself, until it is the oldest of that many.) A mesh kept from one reading to the next comes back as the same lists, and finds them; one
    edited comes back as others, and its answers go with the old ones. For any thread: a scene's meshes are worked out by several
    while it is read (ahead). (Reentrant: letting go of an answer may end anything it held.)"""
    def __init__(self,most=1<<16):
        self.most,self.held,self.gone,self.lock=most,OrderedDict(),[],threading.RLock()

    def get(self,key,lists):
        """(the answer,) kept by key and made from just these lists, or None."""
        with self.lock:
            while self.gone:
                old,mark=self.gone.pop();entry=self.held.get(old)
                if entry is not None and entry[0] is mark:del self.held[old]
            entry=self.held.get(key)
            if entry is None or len(entry[1])!=len(lists) or not all(_same(a,b) for a,b in zip(entry[1],lists)):return None
            self.held.move_to_end(key)
            return entry[2:]

    def put(self,key,lists,answer):
        mark=object();told=lambda _,gone=self.gone:gone.append((key,mark))
        entry=(mark,tuple(_held(each,told) for each in lists),answer)
        with self.lock:
            self.held[key]=entry
            self.held.move_to_end(key)
            while len(self.held)>self.most:self.held.popitem(last=False)

    def clear(self):
        with self.lock:self.held.clear()

    def __len__(self):
        return len(self.held)


class ByContent:
    """Answers kept by what a list holds (key says what), for as long as one of the lists that asked for them is there: the newest
    most. A scene read whole again brings other lists of the same numbers, which find the answer while the reading before is still
    held; an edited mesh's answer goes with the last reading that had it. For any thread, as ByLists is."""
    def __init__(self,most):
        self.most,self.held,self.gone,self.lock=most,OrderedDict(),[],threading.RLock()

    def _let_go(self):
        while self.gone:
            key,name,mark=self.gone.pop();entry=self.held.get(key)
            if entry is not None and entry[1].get(name) is mark:
                del entry[1][name]
                if not entry[1]:del self.held[key]

    def _add(self,key,entry,source):
        name=id(source);mark=entry[1].get(name)
        if mark is None or not _same(mark,source):
            entry[1][name]=_held(source,lambda mark,gone=self.gone,name=name:gone.append((key,name,mark)))

    def get(self,key,source):
        """(the answer,) kept by key, or None. source: the list asked for, which holds it from now on."""
        with self.lock:
            self._let_go();entry=self.held.get(key)
            if entry is None:return None
            self._add(key,entry,source);self.held.move_to_end(key)
            return entry[:1]

    def put(self,key,source,answer):
        with self.lock:
            self._let_go();entry=(answer,{});self._add(key,entry,source)
            self.held[key]=entry;self.held.move_to_end(key)
            while len(self.held)>self.most:self.held.popitem(last=False)

    def clear(self):
        with self.lock:self.held.clear()

    def __len__(self):
        return len(self.held)


# What is small about a list (its fingerprint, whether its corners are within its points), kept by the list apart from
# the encoded lists: with those, a heavy scene's encodings filled the cache and pushed these out, and every write of a
# car's text after a move fingerprinted and looked over every list again. The newest SMALL_KEPT, the oldest let go first.
_small=OrderedDict()
SMALL_KEPT=200000

def small(kind,source,make):
    if _active.get() is None:return make()
    key=(kind,id(source));entry=_small.get(key)
    if entry is not None and _same(entry[0],source):_small.move_to_end(key);return entry[1]
    value=make()
    _small[key]=(_held(source),value)
    while len(_small)>SMALL_KEPT:_small.popitem(last=False)
    return value
