# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A pickle with its long runs of numbers beside it.

A heavy scene's reading is a few megabytes of names and settings, and most of a gigabyte of points, corners and normals, which
its rows hold as they came from Modo (rows.Rows). Pickled whole, those were copied into the pickle on Modo's thread, written,
read back as bytes, taken out of one pickle into another and made into arrays: 1.8 s of a car's every start. Here the pickler
hands them over instead (protocol 5's buffers): a file holds the pickle, then each run as it is, and each is read back straight
into the array that keeps it, by a few threads.

A run is never changed once its rows are made, so a reading frozen before anything is changed in it may share them.

Where the geometry adapter can (native-modo/kept_runs.cpp), a file of any size is packed: a car's 1.8 GB for each time its scene was
saved were a third of it (the user, 2026-12-31). It is written, read back and compared before it counts, and checked again each time it is
read: one that is spoiled is as good as none."""
from array import array, typecodes
import ctypes
import os
import pickle
import struct
import threading
import time

MAGIC = b'MRRUNS1\n'
# A packed file's (kept_runs.cpp), and from how many bytes on one is packed.
PACKED, WORTH = b'MRRUNS2\n', 1024 * 1024
# How runs start in the file, how much of one a thread reads at a time, and how many threads read. How much is read by one
# alone before the others join it, where that went at a gigabyte a second or more: the file is in memory then.
ALIGN, PIECE, HANDS, FIRST = 64, 8 * 1024 * 1024, 6, 16 * 1024 * 1024


class Frozen:
    """A value as it stood: its pickle, and the runs its rows hold (each once, whoever shares it), nothing copied."""
    __slots__ = ('head', 'held', 'order')

    def __init__(self, head, held, order):
        self.head, self.held, self.order = head, held, order

    def __reduce_ex__(self, protocol):
        if protocol < 5:
            raise pickle.PicklingError('a frozen value is kept by runs.dump')
        return _frozen, (self.head, [(pickle.PickleBuffer(run), run.typecode) for run in self.held], self.order)


def _plain(buffer):
    """A pickler's buffer as a run of numbers, its bytes where it is no simple one."""
    run = memoryview(buffer)
    return run if run.ndim == 1 and run.contiguous and run.format in typecodes else buffer.raw()


def _frozen(head, held, order):
    from .rows import taken
    return Frozen(head, [taken(data, kind) for data, kind in held], order)


def freeze(value):
    """A value as it stands now, for thaw or dump."""
    held, places, order = [], {}, []

    def beside(buffer):
        run = memoryview(buffer).obj
        if not isinstance(run, array):
            run = array('B', buffer.raw())
        place = places.get(id(run))
        if place is None:
            place = places[id(run)] = len(held)
            held.append(run)
        order.append(place)
    head = pickle.dumps(value, protocol=5, buffer_callback=beside)
    return Frozen(head, held, order)


def thaw(frozen):
    """The value frozen, its rows on the runs it holds."""
    return pickle.loads(frozen.head, buffers=[frozen.held[place] for place in frozen.order])


def dump(value, stream):
    """A value to a file open for writing, its runs beside its pickle; a plain pickle where it has none."""
    beside = []
    head = pickle.dumps(value, protocol=5, buffer_callback=lambda buffer: beside.append(_plain(buffer)))
    _dumped(head, beside, stream)


def _dumped(head, beside, stream):
    if not beside:
        stream.write(head)
        return
    table = b''.join(struct.pack('<cQ', run.format.encode('ascii'), len(run)) for run in beside)
    at = len(MAGIC) + 16 + len(table) + len(head)
    stream.write(MAGIC + struct.pack('<QQ', len(beside), len(head)) + table + head)
    for run in beside:
        gap = -at % ALIGN
        stream.write(bytes(gap))
        stream.write(run.cast('B') if len(run) else b'')
        at += gap + run.nbytes


def _packer():
    """The adapter, where it packs such files; None for one from before it could, and where there is none."""
    from .rows import _native
    library = _native()
    try:
        if library is None or getattr(library, '_moonray_runs', False):
            return library
        text = [ctypes.c_char_p, ctypes.c_int]
        library.MR_runs_keep.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint64), ctypes.c_char_p] + text
        library.MR_runs_keep.restype = ctypes.c_int
        library.MR_runs_open.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)] + text
        library.MR_runs_open.restype = ctypes.c_void_p
        library.MR_runs_table.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint64), ctypes.c_char_p]
        library.MR_runs_table.restype = None
        library.MR_runs_take.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)] + text
        library.MR_runs_take.restype = ctypes.c_int
        library._moonray_runs = True
        return library
    except AttributeError:
        return None


def write(value, path):
    """A value to a new file of its own, packed where the adapter can and there is enough of it; else as dump has it. OSError where it
    cannot be written, or does not read back as it was."""
    beside = []
    head = pickle.dumps(value, protocol=5, buffer_callback=lambda buffer: beside.append(_plain(buffer)))
    library = _packer() if len(head) + sum(run.nbytes for run in beside) >= WORTH else None
    if library is None:
        with open(path, 'wb') as stream:
            _dumped(head, beside, stream)
        return
    # (held: the memory they stand in, for as long as it is read.)
    held = [ctypes.c_char_p(head)] + [ctypes.c_char_p(bytes(run)) if run.readonly else (ctypes.c_char * run.nbytes).from_buffer(run) if run.nbytes
                                      else ctypes.c_char_p(b'') for run in beside]
    count, why = len(held), ctypes.create_string_buffer(200)
    places = (ctypes.c_void_p * count)(*(ctypes.cast(one, ctypes.c_void_p) for one in held))
    sizes = (ctypes.c_uint64 * count)(len(head), *(run.nbytes for run in beside))
    kinds = b'B' + b''.join(run.format.encode('ascii') for run in beside)
    if not library.MR_runs_keep(str(path), count, places, sizes, kinds, why, len(why)):
        raise OSError('not kept: ' + why.value.decode('utf-8', 'replace'))


def _unpacked(path):
    """What write packed into a file. EOFError for one that is not what it was, or where the adapter here cannot read it."""
    library, count, why = _packer(), ctypes.c_int(), ctypes.create_string_buffer(200)
    if library is None:
        raise EOFError('packed')
    held = library.MR_runs_open(str(path), ctypes.byref(count), why, len(why))
    if not held:
        raise EOFError(why.value.decode('utf-8', 'replace'))
    try:
        sizes, kinds = (ctypes.c_uint64 * count.value)(), ctypes.create_string_buffer(count.value + 1)
        library.MR_runs_table(held, sizes, kinds)
        made = []
        for kind, size in zip(kinds.raw[:count.value].decode('ascii', 'replace'), sizes):
            if kind not in typecodes or size % array(kind).itemsize:
                raise EOFError('a run of another kind')
            made.append(array(kind, [0]) * (size // array(kind).itemsize))
        if not made or made[0].typecode != 'B':
            raise EOFError('no pickle in it')
        places = (ctypes.c_void_p * count.value)(*(run.buffer_info()[0] for run in made))
    except Exception:
        library.MR_runs_take(held, None, why, len(why))
        raise
    if not library.MR_runs_take(held, places, why, len(why)):
        raise EOFError(why.value.decode('utf-8', 'replace'))
    return pickle.loads(made[0], buffers=made[1:])


def load(path):
    """What dump or write wrote to a file. EOFError for one cut short, or longer than it says, or spoiled."""
    with open(path, 'rb') as stream:
        start = stream.read(len(MAGIC))
        if start == PACKED:
            stream.close()
            return _unpacked(path)
        if start != MAGIC:
            # (A pickle begins so. What does not is no file of the kit's, or one whose beginning is spoiled.)
            if start[:1] != b'\x80':
                raise EOFError('not one of these')
            stream.seek(0)
            return pickle.load(stream)
        count, size = struct.unpack('<QQ', stream.read(16))
        table, head = stream.read(9 * count), stream.read(size)
        at, places = stream.tell(), []
        if len(table) != 9 * count or len(head) != size:
            raise EOFError('cut short')
        for index in range(count):
            kind, length = struct.unpack_from('<cQ', table, 9 * index)
            at += -at % ALIGN
            places.append((kind.decode('ascii'), length, at))
            at += length * array(places[-1][0]).itemsize
        if os.fstat(stream.fileno()).st_size != at:
            raise EOFError('cut short')
    return pickle.loads(head, buffers=_read(path, places))


def _read(path, places):
    """The runs at places of a file, (type, how many numbers, where), each read into its array."""
    # (Repeated, not made of as many bytes: that would fill the memory twice.)
    held = [array(kind, [0]) * length for kind, length, _ in places]
    pieces = []
    for run, (_, _, at) in zip(held, places):
        view = memoryview(run).cast('B') if len(run) else b''
        pieces.extend((view[start:start + PIECE], at + start) for start in range(0, len(view), PIECE))
    pieces.reverse()    # taken from the end: the file's order
    failed = []

    def work(least=None):
        """Pieces read until none is left, or until least bytes were; how many were."""
        done = 0
        try:
            with open(path, 'rb', buffering=0) as stream:
                while pieces and not failed and (least is None or done < least):
                    try:
                        view, at = pieces.pop()
                    except IndexError:
                        break
                    stream.seek(at)
                    while len(view):
                        count = stream.readinto(view)
                        if not count:
                            raise EOFError('cut short')
                        view, done = view[count:], done + count
        except (OSError, EOFError) as exc:
            failed.append(exc)
        return done
    # A file that is not in memory yet is read by one thread, in its order (a hard disk).
    began = time.perf_counter()
    first = work(FIRST)
    quick = time.perf_counter() - began < first / 1e9
    others = [threading.Thread(target=work, daemon=True) for _ in range(min(HANDS, len(pieces)) - 1 if quick else 0)]
    for thread in others:
        thread.start()
    work()
    for thread in others:
        thread.join()
    if failed:
        raise failed[0]
    return held
