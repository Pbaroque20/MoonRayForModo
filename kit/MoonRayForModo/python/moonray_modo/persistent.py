# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A private persistent MoonRay process, with acknowledged/coalesced scene edits."""
import json
import hashlib
import mmap,os,uuid
import tempfile
from pathlib import Path
from PySide2 import QtCore
from . import terminal
from . import native
from .scene_delta import change, difference, live
from .session_files import swap_in



# What was last written to each of the session's small files (important.txt, draft.txt), by path: written again only where
# it changes. Written at every submit, each step of a drag XPU2 RT follows swapped them in while the session read them,
# and Windows refused the swap until it had (session_files.swap_in tries for up to 0.4 s): a step held Modo's thread up to
# 0.5 s, on the user's Render Boolean scene through a MoonRay camera (2026-12-18).
_WRITTEN = {}


def _write_small(root, name, text, encoding='ascii'):
    """A small file the session reads as a whole (name, in its folder root), staged and swapped in, only where its text is
    not what was last written there (a session started again in the same folder has none: _none_written)."""
    target = Path(root) / name
    key = str(target)
    if _WRITTEN.get(key) == text:
        return
    staged = target.with_suffix('.tmp')
    staged.write_text(text, encoding=encoding)
    swap_in(staged, target)
    _WRITTEN[key] = text


def _none_written(root):
    """The folder of a session emptied, as one starts in it: its small files are to be written anew."""
    for key in [key for key in list(_WRITTEN) if Path(key).parent == Path(root)]:
        _WRITTEN.pop(key, None)


def _clear_scenes(root,first):
    """The scene files of requests before this one deleted (on a thread: disk_work)."""
    for path in Path(root).glob('*.rdla'):
        number=path.name.split('.')[0]
        if number.isdigit() and int(number)<first:
            try:path.unlink()
            except OSError:pass


def write_outlines(root):
    """Rhea's outlines and style (Preferences: Rhea style, outlines with Vector gradient alone: "on live", "on hybrid",
    "on vector", "off vanilla") for XPU2 RT, read by its session in folder root as each frame begins
    (draft.txt): a change shows at the next picture, not only once the scene is opened again (it was a setting XPU2
    started with). Nothing where there is no folder yet."""
    if root is None:
        return
    try:
        _write_small(root,'draft.txt',('on' if native.xpu2_rhea_outlines() else 'off')+' '+native.xpu2_rhea_style())
    except (OSError,AttributeError,TypeError):pass


def say_choices(root,important):
    """What a session reads as each frame begins, in files of its folder root: whether the tiles with the most in them are
    rendered first (MoonRay), and Rhea's style and outlines. Nothing where there is no folder yet."""
    if root is None:return
    try:_write_small(root,'important.txt','1' if important else '0')
    except OSError:pass
    write_outlines(root)


def write_region(root,where):
    """The region of the picture that XPU2's realtime refines alone (left, top, right, bottom, 0 to 1 from the picture's upper left corner; None: all of
    it), read by its session in folder root as a frame at rest begins (region.txt)."""
    if root is None:return
    try:_write_small(root,'region.txt',' '.join('%.5f'%v for v in where) if where else 'none')
    except (OSError,AttributeError,TypeError):pass


# What supported found, by the runtime's files as they stood (their sizes and times): moonray.exe hashed again at every
# submit took about 7 ms twice a step of a camera drag (2026-12-14, the Christmas Tree).
_SUPPORTED={}


def supported(runtime):
    """Whether the runtime's MoonRay can be kept loaded: its moonray.exe the one its note (modo-session.json) was written for."""
    from . import disk_work
    return disk_work.known(('session',str(runtime)),lambda:_supported(runtime))


def _supported(runtime):
    try:
        root=Path(runtime);exe,meta=root/'moonray.exe',root/'modo-session.json'
        key=(str(root),)+tuple((s.st_size,s.st_mtime_ns) for s in (exe.stat(),meta.stat()))
    except (OSError,TypeError):return False
    held=_SUPPORTED.get(key)
    if held is None:
        try:
            metadata=json.loads(meta.read_text(encoding='utf-8'))
            held=metadata.get('protocol')==1 and metadata.get('executable_sha256')==hashlib.sha256(exe.read_bytes()).hexdigest()
        except (OSError,ValueError,TypeError):held=False
        if len(_SUPPORTED)>=64:_SUPPORTED.clear()
        _SUPPORTED[key]=held
    return held


# Told where XPU2 is chosen and MoonRay cannot be kept loaded, without which neither XPU2 nor a session renders: the preview
# rendered with MoonRay XPU, begun anew each time, and nothing said why (2026-12-25, a moonray.exe put in without its note).
NOT_KEPT=('XPU2 is not used, and MoonRay starts anew for each render: the moonray.exe in use is not the one its note '
          "(modo-session.json) was written for. Close Modo and install the kit again, or choose the kit's own runtime as the "
          'MoonRay folder in the preferences.')


def tell_not_kept(snapshot,runtime):
    """NOT_KEPT among a preview's notices, once, where XPU2 is to render it and this runtime cannot be kept loaded."""
    if supported(runtime) or not native.xpu2_renders(snapshot.get('execution_mode','auto')):return
    said=snapshot.setdefault('warnings',[])
    if NOT_KEPT not in said:said.append(NOT_KEPT)


# The most MoonRay takes of a scene through shared memory: the loaded renderer refuses more.
SHARED_LIMIT=256*1024*1024
class _Rewrite(QtCore.QThread):
    """A scene written again, its text and its geometry's binary file, for a session started again once it had been applied."""

    def __init__(self,request,parent=None):
        super().__init__(parent)
        self.request=request;self.prepared=None;self.failure=''

    def run(self):
        try:
            from . import rdla,rdlb
            with rdlb.collecting() as sink:
                text=rdla.scene_text(*self.request['again'])
            self.prepared=dict(base=None,delta=None,delta_bytes=None,text=text,full_bytes=text.encode('utf-8'),heavy=sink.text_of,sink=sink,
                               binary=sink.pieces() if sink.objects else None,again=self.request['again'])
        except Exception as exc:
            self.failure=str(exc) or type(exc).__name__


def _complete(request):
    """Whether a request holds the whole of its scene: a text naming lists of the geometry's binary file ('-- rdlb') does only
    with that file. Not once it was applied (its prepared parts are let go then), nor where it was made for a move of the
    camera alone (render.SceneWriter, camera_text; a drag's step)."""
    prepared=request.get('prepared') or {}
    return bool(prepared.get('binary') or prepared.get('split')) or '-- rdlb' not in request['text']


class Room(mmap.mmap):
    """Shared memory that a session reads a step from, by its name."""


# So many of a drag's are kept for the steps to come, none larger than that.
SPARE,SPARE_MOST=4,64*1024*1024


def _put(payload,out):
    """A scene's binary file (rdlb.Pieces, or its bytes) into a file, or into the memory XPU2 reads."""
    if hasattr(payload,'write_to'):payload.write_to(out)
    else:out.write(payload)


def _change(applied,request,beside,why=None,booleans=True,grown=None):
    """scene_delta.change from the scene a session has applied to a request's, whose lists are its sink's, or as text where it
    has none (prepared's heavy)."""
    prepared=request.get('prepared') or {}
    if beside and prepared.get('sink') is not None:
        delta,lists=change(applied['text'],request['text'],prepared['sink'],True,why=why,booleans=booleans,grown=grown)
    else:delta,lists=difference(applied['text'],request['text'],prepared.get('heavy'),why=why,booleans=booleans),None
    if applied.get('places') is not None and request.get('again'):
        # Right after a drag's steps: what they moved is not where the text has it.
        from .scene_moves import settled
        delta=settled(delta,applied,request['again'][0])
    return delta,lists


class _Rediff(QtCore.QThread):
    """A delta made again off Modo's thread (_dispatch): a request's text against the scene the session has applied,
    where the writer made it against an earlier one and the text is too large to compare on Modo's thread. delta: the
    difference, or None where there is none to make (the structure changed: a reload), and why there is none.
    report: made only for why (the Render Log's line when the whole scene goes). beside, lists: the long lists beside the
    text (scene_delta.change)."""
    def __init__(self,applied,request,parent=None,report=False,booleans=True,beside=False,grown=None):
        super().__init__(parent)
        self.applied,self.request,self.delta,self.why,self.report,self.booleans=applied,request,None,[],report,booleans
        self.beside,self.lists,self.grown=beside,None,grown
    def run(self):
        try:self.delta,self.lists=_change(self.applied,self.request,self.beside,why=self.why,booleans=self.booleans,grown=self.grown)
        except Exception as error:self.delta=self.lists=None;self.why.append(str(error) or type(error).__name__)


# The most scene text a delta is made from on Modo's own thread (_dispatch), where the one the writer made is against
# a scene since replaced: a few thousandths of a second where the meshes are in the binary file.
DIFF_HERE=4*1024*1024
# For trying the other way with a small scene: MOONRAY_MODO_SHARED_LIMIT, in bytes, lowers it.
try:SHARED_LIMIT=max(0,min(SHARED_LIMIT,int(os.environ.get('MOONRAY_MODO_SHARED_LIMIT',SHARED_LIMIT))))
except ValueError:pass

def saves(runtime):
    """Whether this runtime's MoonRay, kept loaded, can save its picture as it renders and take a render up from a
    save: what Safe Denoising and Continue need, with the picture still shown as it comes on."""
    return _said(runtime,'saves')


def _said(runtime,what):
    """What the note beside a runtime's MoonRay (modo-session.json) says it can do."""
    from . import disk_work
    try:return bool(disk_work.record(Path(runtime)/'modo-session.json').get(what))
    except TypeError:return False


def important(runtime):
    """Whether this runtime's MoonRay can take the tiles with the most in them first."""
    return _said(runtime,'important')


def drains(runtime):
    """Whether this runtime's MoonRay can be asked to finish with what it has in hand: the tiles its workers are on
    rendered to the end and the frame ended there as a finished one."""
    return _said(runtime,'drains')

def holds(runtime):
    """Whether this runtime's MoonRay, kept loaded, can hand over several views of a render at one asking: what
    lets a stop keep its picture without asking for each view in turn."""
    return _said(runtime,'holds')


# Why an XPU2 built before it traced a dwVintageCamera's lens (native.xpu2_traces_glass) leaves such a scene to MoonRay
# (vintage_optics).
VINTAGE_OPTICS="this XPU2 does not trace a *dwVintageCamera's lens"
# What is said of it: nothing has failed, and nothing is to be put right (panel._xpu2_fell_back).
VINTAGE_SAID="MoonRay XPU renders this preview: this kit's XPU2 does not trace a *dwVintageCamera's glass. Look through another camera and XPU2 renders it again."


def vintage_optics(text):
    """Whether a scene's text holds a dwVintageCamera (vintage/) whose glass the kit's XPU2 does not trace."""
    return not native.xpu2_traces_glass() and 'VintageCamera(' in (text or '')


def refusal(session,vintage):
    """Why XPU2 leaves a scene about to be written to MoonRay, or None where it renders it: for a dwVintageCamera whose glass
    it does not trace (native.xpu2_traces_glass) as long as the scene is seen through one (vintage), whatever the scene
    before it was seen through (submit starts the other renderer), else why it left this session's scene."""
    if vintage and not native.xpu2_traces_glass():return VINTAGE_OPTICS
    refused=getattr(session,'xpu2_refused',None)
    return None if refused==VINTAGE_OPTICS else refused


def takes(session,what):
    """Whether the renderer a session runs takes something of the newer kinds: XPU2 says what as it starts, one built before it could
    does not. 'lists': takes_lists; 'cuts': Render Booleans' cuts moved in a drag's steps (cut_steps); 'poses': a joint's (pose_steps);
    'region': a region refined alone, what is rendered kept (Session.region)."""
    return what in getattr(session,'_takes',()) and bool(getattr(session,'xpu2_active',False) and session.scene_memory)


def takes_lists(session):
    """Whether the renderer a session runs takes a change's long lists as a binary scene beside its text (scene_delta.change)."""
    return takes(session,'lists')


def taken_away(session):
    """What the changes told object by object took away of the scene a session has loaded (scene_objects.grown), for the next one; None where its
    renderer takes none told so. MOONRAY_MODO_OBJECTS=0: none, to compare."""
    if os.environ.get('MOONRAY_MODO_OBJECTS')=='0' or not takes_lists(session) or not takes(session,'objects'):return None
    return session.__dict__.setdefault('gone',{})


def xpu2_chosen(session):
    """Whether XPU2 is a session's to try: chosen in the preferences, or, for the material widget (always_xpu2),
    whatever the preview's choice, where its shaders are compiled (else MoonRay renders the widget, as before). A
    Render Animation with MoonRay (XPU2) as its engine (output_xpu2, render.py) is XPU2's where the kit holds it. Part
    of the session's signature too: a change of it starts the session again with the other renderer."""
    if getattr(session,'output_xpu2',False):return native.xpu2_available()
    if native.xpu2():return True
    return bool(getattr(session,'always_xpu2',False) and (native.xpu2_devices()=='cpu' or native.xpu2_shaders_compiled()))


class Session(QtCore.QObject):
    output=QtCore.Signal(str)
    ready=QtCore.Signal(int)
    image=QtCore.Signal(int,str,str)
    memory_image=QtCore.Signal(object)
    stepped=QtCore.Signal(int,float,float) # a drag's step is done, how many seconds it took and how long it had been waited for (drag_pace)
    taken=QtCore.Signal(int,float)         # and when it was taken up, by the system's clock (drag_pace.here)
    acknowledged=QtCore.Signal(int)
    failed=QtCore.Signal(str)
    status=QtCore.Signal(str)
    notice=QtCore.Signal(str)
    # XPU2 left this scene to MoonRay XPU (its reason), or took it again (''): MoonRay's own sampling settings, greyed
    # while XPU2 renders, are what the preview uses (xpu2_sampling.active).
    fallback=QtCore.Signal(str)
    # Whether it renders something apart from the preview (the material widget, the node editor's pictures): what XPU2 does
    # with that says nothing of the preview's sampling settings.
    apart=False

    @property
    def xpu2_refused(self):
        return self.__dict__.get('_xpu2_refused')

    @xpu2_refused.setter
    def xpu2_refused(self,reason):
        before=self.__dict__.get('_xpu2_refused')
        self.__dict__['_xpu2_refused']=reason or None
        if not self.apart:
            from . import xpu2_sampling
            xpu2_sampling.fell_back(reason)
        if bool(before)!=bool(reason) or (reason and reason!=before):self.fallback.emit(reason or '')

    def __init__(self,parent=None):
        super().__init__(parent)
        self.process=QtCore.QProcess(self)
        self.process.started.connect(lambda:native.lower_priority(self.process.processId()))
        # Named in the MoonRay Terminal by the mode it starts in (native.engine_name), as each start may be another.
        terminal.watch(self.process,self.engine_name,resident=True)
        self.process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._exit)
        self.process.errorOccurred.connect(self._error)
        self.workspace=tempfile.TemporaryDirectory(prefix='MoonRaySession-')
        self.root=Path(self.workspace.name)
        self.latest=None;self.sent=None;self.applied=None;self.signature=None
        # A small render made of the scene that is loaded (measure); what puts that scene back, till a change has carried it there; the
        # request whose picture was finished last; and what the renderer counted of the scene it holds (@@MODO_XPU2 GEOMETRY).
        self.measuring=None;self.undo='';self.finished=None;self.counted=''
        self.scene_memory=False;self.mappings={};self.command_channel=None
        self.xpu2_isa=None
        self.partial='';self.stopping=False;self.closed=False;self.view='beauty'
        from .idle_release import IdleRelease
        self.idle=IdleRelease(self,self._release_idle,lambda:self.running() and not self.stopping and self.sent is None)
        # Whether its process may start now: told by the renderer that runs it, so that two of its processes are never on
        # the graphics card at once (render.Renderer._clear_to_start). A session of its own (the node previews') starts.
        self.clear_to_start=lambda:True

    def engine_name(self):
        """What the Terminal calls this MoonRay: MoonRay XPU2 where XPU2 renders, else by the execution mode it starts in."""
        if getattr(self,'xpu2_active',False):return 'MoonRay XPU2'
        return native.engine_name((self.sent or self.latest or {}).get('mode'))

    def select_view(self,key):
        # A display filter over the denoised beauty is made after the render (denoised_filters): as the render has it till then.
        from .entities import filter_buffer
        key=filter_buffer(key) or key
        if not key or not key.isascii() or len(key)>64 or not all(c.isalnum() or c=='_' for c in key):return
        self.view=key
        # XPU2's realtime denoises its pictures where Denoised Beauty is chosen; MoonRay kept loaded hands over its beauty.
        if key=='denoised_beauty' and not getattr(self,'xpu2_active',False):key='beauty'
        # Written only when it changes: it was written again at every picture of a drag, each time a chance to meet the
        # session reading it (swap_in).
        if getattr(self,'_view_written',None)==key:return
        staged=self.root/'view.tmp';staged.write_text(key,encoding='ascii');swap_in(staged,self.root/'view.txt')
        self._view_written=key

    def drain(self):
        """Have the render now going finish with what it has in hand and end as a finished one."""
        if not self.latest or not self.running():return False
        staged=self.root/'drain.tmp';staged.write_text(str(self.latest['id']),encoding='ascii');swap_in(staged,self.root/'drain.txt')
        return True

    def hold(self,keys):
        """Have these views of the render now going handed over, one after another, in the order given."""
        if not self.latest:return False
        staged=self.root/'hold.tmp';staged.write_text('%d %s'%(self.latest['id'],' '.join(keys)),encoding='ascii');swap_in(staged,self.root/'hold.txt')
        return True

    def running(self):return self.process.state()!=QtCore.QProcess.NotRunning

    def xpu2_chosen(self):
        return xpu2_chosen(self)

    def retry_xpu2(self):
        """A render started by hand (Render, or RT switched on) gives XPU2 another try: where it left this session to
        MoonRay XPU (@@MODO_XPU2 FALLBACK, or it ended), the next submit starts the session again, with XPU2. A refusal
        held for the whole session, its cause passed or not, until a preference changed."""
        if getattr(self,'xpu2_refused',None):self._retry_xpu2=True

    def hold_work(self,on):
        """XPU2's work on its frame at rest held while an edit is read and written in Modo (session_channel.Channel.hold), or let
        go on. The edit's own sending ends the hold; so does time, should nothing be sent."""
        channel=self.command_channel
        if channel is None or not getattr(self,'xpu2_active',False):return
        try:channel.hold(on)
        except (OSError,ValueError):pass

    def press(self,pull=None):
        """XPU2's session told that the mouse went down in Modo (session_channel.Channel.press; pull: as it does, whether something may be pulled by it)."""
        channel=self.command_channel
        if channel is not None and getattr(self,'xpu2_active',False) and self.running():channel.press(pull)

    def submit(self,text,runtime,threads,mode,generation,bucket_size=0,prepared=None,important=False,moonray_mode=None,drag=False):
        """moonray_mode: the mode MoonRay starts in where XPU2 does not render the scene (left to MoonRay, or not chosen),
        in place of mode: scalar for a scene that XPU2 draws rightly and this build of MoonRay only in scalar (a cookie).
        drag: a step of a drag XPU2 RT follows, told XPU2 as such (the command's fifth line): Rhea's first phase alone, XPU2
        waiting for the release."""
        self.idle.cancel()
        say_choices(getattr(self,'root',None),important)
        write_region(getattr(self,'root',None),self.__dict__.get('region_now'))
        # written: what the text was written from, where that is not what the request is for: a drag's steps send the camera's
        # place alone and keep the text there was before the drag (render.Renderer._begin_pass; camera_text).
        request=dict(text=text,runtime=Path(runtime),threads=threads,mode=mode,id=generation,bucket_size=bucket_size,prepared=prepared,
                     again=(prepared or {}).get('again'),written=(prepared or {}).get('written'),moonray_mode=moonray_mode,drag=bool(drag),
                     important=bool(important))
        # What a drag's first step moves, where it is known already (scene_moves.Known), or what the steps before a camera's had moved: it
        # is not where the text has it, as after every later step (step).
        if (prepared or {}).get('places') is not None:request['places']=prepared['places']
        # The drag's steps, whose pictures are handed on though a newer step was sent since (Renderer._picture_snapshot).
        steps=self.__dict__.setdefault('steps',[])
        if drag:steps.append(generation);del steps[:-32]
        if self.__dict__.get('measuring'):self._measured(False)      # (what is asked for now goes first)
        # A change of the toon preference is read by MoonRay only as it starts: it starts again.
        # An animation asking for XPU2 by name (output_xpu2) where MoonRay XPU renders the preview, or the preview after
        # it, starts it again with the other; where XPU2 renders the preview, nothing changes.
        # (Not looked at for a drag's step: 2 ms of its picture's way, and a session begun anew would leave the pull without one. The scene sent once the
        # mouse is let go is held against it.)
        signature=(self.signature if drag and self.running() else
                   (str(runtime),threads,mode,bucket_size,moonray_mode)+native.source_switches()+(xpu2_chosen(self),))
        self.latest=request
        retry=getattr(self,'_retry_xpu2',False);self._retry_xpu2=False
        # XPU2 has its own pair even if the selected MoonRay folder is AVX-only.
        isa_changed=(getattr(self,'xpu2_active',False) and self.xpu2_isa!=native.cpu_instruction_set())
        # Only a native XPU process reads these startup settings. A preview
        # override change matters only when Linux scheduling is selected.
        schedule_changed=False
        if (not getattr(self,'xpu2_active',False) and (moonray_mode or mode) in ('xpu','auto')
                and getattr(self,'xpu_scheduling',None) is not None):
            schedule_changed=(self.xpu_scheduling!=native.xpu_scheduling() or
                              (self.xpu_scheduling=='linux' and
                               getattr(self,'linux_xpu_previews',native.DEFAULT_LINUX_XPU_PREVIEWS)!=native.linux_xpu_previews()))
        # A dwVintageCamera made while an XPU2 that does not trace its glass renders the preview: MoonRay takes it over (as
        # _launch leaves such a scene).
        if self.running() and getattr(self,'xpu2_active',False) and not self.stopping and vintage_optics(text):
            self.xpu2_refused=VINTAGE_OPTICS
            self.status.emit(VINTAGE_SAID)
            self.stopping=True;self.process.kill();return
        vintage=False
        if getattr(self,'xpu2_refused',None)==VINTAGE_OPTICS:
            # Left to MoonRay for its dwVintageCamera: no use in XPU2 trying it again by hand, which only loaded the scene
            # anew, and seen through another camera it is XPU2's again without being asked.
            vintage=vintage_optics(text);retry=not vintage
            if retry and not self.running():self.xpu2_refused=None
        if self.running() and (signature!=self.signature or isa_changed or (retry and getattr(self,'xpu2_refused',None))):
            # A preference changed (XPU2's among them), or a render started by hand (retry_xpu2): XPU2 may try again.
            if not vintage:self.xpu2_refused=None
            self.stopping=True;self.process.kill();return
        if self.stopping:return
        if schedule_changed and self.running():
            # Keep any XPU2 refusal for this scene when restarting only native XPU.
            self.stopping=True;self.process.kill();return
        if not self.running():self._launch()
        elif self.sent is None:
            from . import drag_timing
            sending=drag_timing.now()
            self._dispatch()
            drag_timing.add('dispatch',drag_timing.now()-sending)

    def step(self,generation,prepared):
        """A drag's next step (submit, drag): the request of the step before it with another place for the camera, or for what the drag
        moves (prepared), what the process was started with not compared again. False where there is no such request to go on from."""
        latest=self.latest
        if self.closed or self.stopping or not latest or not latest.get('drag') or not self.running():return False
        self.idle.cancel()
        if self.__dict__.get('measuring'):self._measured(False)
        self.latest=dict(latest,id=generation,prepared=prepared,again=prepared['again'],written=prepared['written'],
                         places=prepared.get('places') or latest.get('places'))
        steps=self.__dict__.setdefault('steps',[]);steps.append(generation);del steps[:-32]
        from . import drag_timing
        sending=drag_timing.now()
        if self.sent is None:self._dispatch()
        elif self.sent.get('drag') and (self.sent.get('prepared') or {}).get('absolute') and self.command_channel and self.scene_memory:
            # The step before it is not taken yet: this one in its place (each holds the whole of what it sets, the camera's
            # place), so that XPU2 goes on from where the mouse is. Queued behind it, a step was one of XPU2's own old when
            # its turn came (0.1 s on a car). Taken meanwhile, this one is sent as that is applied (_read).
            request=self.latest
            undo=self.__dict__.get('undo','')
            if undo:request['undone']=True
            path=self._write_scene(request,'delta',undo+prepared['delta'])
            if prepared.get('lists'):path='%s|%s'%(path,self._write_binary(request,prepared['lists'],True))
            if self.command_channel.replace('%d\ndelta\n%s\nnone\ndrag\n'%(generation,path)):self.sent=request
        drag_timing.add('dispatch',drag_timing.now()-sending)
        return True

    def region(self,where):
        """Every sample of XPU2's realtime into a region of the picture from now on (left, top, right, bottom, 0 to 1 from its upper left corner; None: into
        the whole picture again), with what is rendered so far kept, there and about it. The frames that come find it in region.txt; the picture
        there is goes on with it at once, done or not, by a command of its own: nothing of the scene is read or sent, and its pictures come as
        the same render's."""
        where=tuple(float(v) for v in where) if where else None
        if where==self.__dict__.get('region_now'):return
        self.region_now=where
        write_region(getattr(self,'root',None),where)
        self._tell_region()

    def _tell_region(self):
        """The command for the picture there is (region). One sent while a scene is on its way comes after that (_read)."""
        self._region_late=False
        if self.closed or self.stopping or not self.running() or not getattr(self,'xpu2_active',False) or not takes(self,'region'):return
        if self.sent is not None or self.applied is None or self.latest is not self.applied:
            self._region_late=True;return
        if self.__dict__.get('measuring'):self._measured(False)
        self.idle.cancel()
        command='%d\nregion\nnone\nnone\n'%self.applied['id']
        try:
            if self.command_channel:self.command_channel.send(command)
            else:
                staged=self.root/'command.tmp';staged.write_text(command,encoding='utf-8');swap_in(staged,self.root/'command.txt')
        except (OSError,ValueError):pass

    def measurable(self,generation):
        """Whether the scene of this request is the one loaded, its picture finished and nothing newer asked for: measure()."""
        applied=self.applied
        return bool(applied and self.running() and not self.stopping and not self.closed and self.sent is None and self.measuring is None
                    and self.latest is applied and applied['id']==generation and self.finished==generation)

    def measure(self,delta,undo,done,first=True,within=40000):
        """A small render of the scene the process holds, changed by delta, for what the Diagnostics ask of it (light_shares): done(True)
        once its files are written, done(False) where something else was asked for meanwhile, which goes first, and done(None) where
        nothing came of it. The scene stays as it was changed until the next change goes to it, undo before that (_dispatch): so
        nothing is loaded again, either way. first: the first of several, which goes from the scene as it is; the others go on from the
        one before them.
        Returns whether it was asked for: only of a finished picture (measurable). within: the milliseconds after which it ends with
        what it has."""
        if not self.applied or not self.measurable(self.applied['id']):return False
        self.idle.cancel()
        serial=self.__dict__['_measure_serial']=self.__dict__.get('_measure_serial',0)-1      # (no picture's: those count up)
        request=dict(id=serial,measures=True,mode=self.applied['mode'],runtime=self.applied['runtime'])
        # (Measured once already, with nothing asked for since: its outputs are there still, to be written where nothing is any more.)
        if first and self.undo:delta=self.undo+delta
        try:
            path=self._write_scene(request,'delta',delta)
            command='%d\ndelta\n%s\nnone\n'%(serial,str(path) if self.scene_memory else str(path).replace('\\','/'))
            if self.command_channel:self.command_channel.send(command)
            else:
                staged=self.root/'command.tmp';staged.write_text(command,encoding='utf-8');swap_in(staged,self.root/'command.txt')
        except (OSError,ValueError):
            self.idle.arm();return False
        self.sent=request;self.undo=undo;self.measuring=dict(id=serial,done=done)
        def late():
            # Too long: it ends with the samples it has, and where it does not, it is given up.
            if not self.measuring or self.measuring['id']!=serial or self.closed:return
            try:
                staged=self.root/'drain.tmp';staged.write_text(str(serial),encoding='ascii');swap_in(staged,self.root/'drain.txt')
            except OSError:pass
            QtCore.QTimer.singleShot(20000,lambda:self._measured(None) if self.measuring and self.measuring['id']==serial else None)
        QtCore.QTimer.singleShot(within,late)
        return True

    def _measured(self,whole):
        """The small render under way is over: whole (True), given up for something else (False), or come to nothing (None)."""
        measuring,self.measuring=self.measuring,None
        if measuring:measuring['done'](whole)

    def show_through(self,table):
        """The display transform as a table (display_table: its file; '': none), for XPU2 to draw a drag's pictures through and
        hand them over ready to be shown (display.txt in its folder)."""
        self.display_table=str(table or '')
        root=getattr(self,'root',None)
        if root is None:return
        try:_write_small(root,'display.txt',self.display_table,'utf-8')
        except (OSError,AttributeError,TypeError):pass

    def look_through(self,line):
        """The film XPU2 is to develop its realtime pictures with (film_told.line; '': none), which it hands over drawn, and in
        numbers once they rest (film.txt in its folder). Told at any time: the picture there is goes through it at once."""
        before,self.film=getattr(self,'film',''),str(line or '')
        root=getattr(self,'root',None)
        if root is None or not (self.film or before):return      # (none looked at, nor before: no file of it)
        try:_write_small(root,'film.txt',self.film,'utf-8')
        except (OSError,AttributeError,TypeError):pass

    def _write_scene(self,request,suffix,text,payload=None):
        if self.scene_memory:
            if payload is None:payload=text.encode('utf-8')
            if not payload:raise ValueError('The scene to hand to MoonRay is empty')
        if self.scene_memory and len(payload)<=SHARED_LIMIT:
            name='Local\\MoonRayForModoScene_%d_%s'%(os.getpid(),uuid.uuid4().hex)
            mapping=mmap.mmap(-1,len(payload),tagname=name,access=mmap.ACCESS_WRITE)
            mapping.write(payload)
            self.mappings.setdefault(request['id'],[]).append(mapping)
            return 'modo-memory:%d:%s'%(len(payload),name)
        # A scene too large to hand over in memory (MoonRay takes at most SHARED_LIMIT that way) is handed over as a
        # file, as every scene is where the runtime has no shared memory: slower, and no scene is refused for its size.
        path=self.root/('%d.%s.rdla'%(request['id'],suffix))
        if payload is None:path.write_text(text,encoding='utf-8')
        else:path.write_bytes(payload)
        if self.scene_memory:return path.as_posix()
        return path

    def _write_binary(self,request,payload,memory):
        """The geometry's binary scene (rdlb.py): in shared memory where XPU2 is to read it (modo-memory-rdlb), else a
        file beside the text."""
        if memory and payload:
            size=len(payload);mapping=self._room(size,bool(request.get('drag')))
            _put(payload,mapping)
            self.mappings.setdefault(request['id'],[]).append(mapping)
            return 'modo-memory-rdlb:%d:%s'%(size,mapping.name)
        binary=self.root/('%d.full.rdlb'%request['id'])
        with open(str(binary),'wb') as out:_put(payload,out)
        return binary

    def _room(self,size,step):
        """Shared memory of that size. For a drag's step, that of one before it which the session has read by now: Windows clears each page of a new one as it
        is written to, which took as long as writing a dragon's skin there."""
        if not step:self._none_spare()
        spare=self.__dict__.setdefault('_spare',[])
        mapping=next((room for room in spare if len(room)==size),None)
        if mapping is not None:spare.remove(mapping);mapping.seek(0);return mapping
        name='Local\\MoonRayForModoScene_%d_%s'%(os.getpid(),uuid.uuid4().hex)
        mapping=Room(-1,size,tagname=name,access=mmap.ACCESS_WRITE);mapping.name=name;mapping.step=step and size<=SPARE_MOST
        return mapping

    def _let_go(self,mapping):
        """One that the session has read."""
        spare=self.__dict__.setdefault('_spare',[])
        if getattr(mapping,'step',False) and len(spare)<SPARE and not self.closed:spare.append(mapping)
        else:mapping.close()

    def _none_spare(self):
        for mapping in self.__dict__.pop('_spare',()):mapping.close()

    def _write_again(self,request):
        """A request's scene written again whole on a thread of its own, its binary file with it, then started or sent."""
        writing=getattr(self,'_rewrite',None)
        if writing is not None and writing.isRunning():return  # its end takes the latest request up
        self._rewrite=_Rewrite(request,self)
        self._rewrite.finished.connect(lambda rewrite=self._rewrite:None if self.closed else self._rewritten(rewrite))
        self.status.emit('Preparing the scene again')
        self._rewrite.start()

    def _rewritten(self,rewrite):
        prepared,rewrite.prepared=rewrite.prepared,None  # the thread keeps none of the scene: gigabytes on a heavy one
        if self._rewrite is rewrite:self._rewrite=None
        rewrite.deleteLater()
        if rewrite.failure:
            self.failed.emit('The scene could not be written again: '+rewrite.failure);return
        rewrite.request['text']=prepared.pop('text')
        rewrite.request['prepared']=prepared
        if self.running() and not self.stopping:self._dispatch()
        else:self._launch()

    def _release_mappings(self):
        for mappings in self.mappings.values():
            for mapping in mappings:mapping.close()
        self.mappings.clear();self._none_spare()
        if self.command_channel:self.command_channel.close();self.command_channel=None

    def _launch(self):
        request=self.latest
        # Started meanwhile (a newer scene, while the one below was written again): nothing to start.
        if not request or self.closed or self.running():return
        # Another process of the same renderer still ending (MoonLightIPR told to quit as this was chosen) is ended first,
        # and this one tried again a moment later: never two on the graphics card at once.
        if not self.clear_to_start():
            self._launch_later();return
        # A dwVintageCamera's glass that the kit's XPU2 does not trace (vintage_optics): it is not started for a scene that
        # holds one, which it would refuse as it read it, and the preview says why. Decided first: the scene is written for
        # the renderer that takes it (XPU2 reads its binary geometry from shared memory, MoonRay from a file).
        if self.xpu2_chosen() and request['mode'] in ('xpu','auto') and not getattr(self,'xpu2_refused',None) and vintage_optics(request['text']):
            self.xpu2_refused=VINTAGE_OPTICS
            self.status.emit(VINTAGE_SAID)
        # A scene already applied has given up its prepared parts (APPLIED), its text holding its meshes' fingerprints alone:
        # started from that text, MoonRay taking over from XPU2 rendered every mesh empty. Written again first.
        # Nor does one made for a move of the camera alone hold them.
        if request.get('again') and not _complete(request):
            self._write_again(request);return
        self._release_mappings()
        for path in self.root.iterdir():
            if path.is_file():path.unlink()
        # (With what submit had written there: the first frame of a session was drawn in Rhea's default style, whatever was
        # chosen, until an edit had it written again.)
        _none_written(self.root);self._view_written=None
        say_choices(self.root,request.get('important'))
        write_region(self.root,self.__dict__.get('region_now'))
        self.select_view(self.view)
        self.partial='';self.applied=None;self.sent=request;self._takes=frozenset();self._poses=set();self.undo='';self.finished=None;self.counted='';self.__dict__.pop('gone',None)
        self.steps=[request['id']] if request.get('drag') else []  # (none of the process before it: submit)
        self.signature=(str(request['runtime']),request['threads'],request['mode'],request['bucket_size'],request.get('moonray_mode'))+native.source_switches()+(xpu2_chosen(self),)
        metadata=json.loads((request['runtime']/'modo-session.json').read_text(encoding='utf-8'))
        self.scene_memory=metadata.get('scene_memory',False)
        prepared=request.get('prepared') or {}
        split=prepared.get('split') or ((prepared['full_bytes'],prepared['binary']) if prepared.get('binary') else None)
        if split:
            # Its first scene with the geometry as binary (rdlb.py): the text, then the binary file it sets.
            scene=self._write_scene(request,'full',None,split[0])
            # Whether XPU2 takes it (as below), which reads the binary scene from shared memory.
            xpu2=bool(self.xpu2_chosen() and request['mode'] in ('xpu','auto') and not getattr(self,'xpu2_refused',None))
            binary=self._write_binary(request,split[1],xpu2)
        else:
            scene=self._write_scene(request,'full',request['text'],(request.get('prepared') or {}).get('full_bytes'));binary=None
        env=QtCore.QProcessEnvironment()
        launch_env=native.environment(request['runtime'])
        self.xpu_scheduling=launch_env.get('MOONRAY_MODO_XPU_SCHEDULING')
        self.linux_xpu_previews=native.linux_xpu_previews_from_env(launch_env)
        for key,value in launch_env.items():env.insert(key,value)
        env.insert('MOONRAY_MODO_BUCKETS','1')
        env.insert('MOONRAY_MODO_BUCKET_SIZE',str(request['bucket_size']))
        env.insert('MOONRAY_MODO_SHARED','1')
        from . import live_window
        live_window.tell(env)
        if metadata.get('command_memory'):
            from .session_channel import Channel
            self.command_channel=Channel()
            env.insert('MOONRAY_MODO_COMMAND',self.command_channel.name)
        env.insert('MOONRAY_MODO_SESSION',str(self.root))
        # So that the renderer ends itself should this process end without telling it to.
        env.insert('MOONRAY_MODO_HOST',str(os.getpid()))
        env.insert('MOONRAY_MODO_GENERATION',str(request['id']))
        # XPU2 renders in MoonRay's place where it is chosen, the render's execution mode is
        # XPU or Auto, and XPU2 has not left this scene to MoonRay (@@MODO_XPU2 FALLBACK).
        program=request['runtime']/'moonray.exe'
        self.xpu2_active=bool(self.xpu2_chosen() and request['mode'] in ('xpu','auto') and not getattr(self,'xpu2_refused',None))
        if self.xpu2_active and native.xpu2_devices()!='cpu' and not native.xpu2_shaders_compiled():
            # XPU2 chosen, its shaders not compiled: nothing is rendered (MoonRay XPU in its place hid that it was not XPU2),
            # and the preview says where to compile them.
            self.sent=None;self.failed.emit(native.xpu2_shaders_unavailable());return
        # The view again, now that it is known whose: Denoised Beauty is XPU2's own (realtime), the beauty MoonRay's.
        self.select_view(self.view)
        self.show_through(getattr(self,'display_table',''))      # (the folder was emptied above)
        self.look_through(getattr(self,'film',''))
        if self.xpu2_active:
            self.xpu2_isa=native.cpu_instruction_set()
            program=native.xpu2_program()
            for key,value in native.xpu2_environment(request['runtime']).items():env.insert(key,value)
            # What it reads from the disk as it starts, noted for the next time the scene is opened (opening.py).
            from . import opening
            env.insert('XPU2_SESSION_FILES_NOTE',opening.files_note())
        self.process.setProcessEnvironment(env);self.process.setWorkingDirectory(str(self.root))
        self.process.setProgram(str(program))
        # MoonRay, where XPU2 does not render it, in the mode the scene needs from it (submit's moonray_mode).
        mode=request['mode'] if self.xpu2_active else (request.get('moonray_mode') or request['mode'])
        args=native.arguments(self.root/'bootstrap.rdla',self.root/'main.exr',request['threads'],mode)
        args[args.index('-in')+1]=str(scene)
        if binary:args[2:2]=['-in',str(binary)]
        self.process.setArguments(args)
        if not request.pop('_avx_retry', False):
            self.status.emit('Starting persistent MoonRay session')
        # What it is about to read, read into Windows' memory beside it where it is not there yet, and its textures noted for the next
        # opening. (Not those of a picture apart from the scene, a node's in the editor.)
        if not getattr(self,'apart',False):
            from . import read_ahead
            read_ahead.started(request['text'],own=self.xpu2_active)
        self.process.start()

    def _dispatch(self):
        request=self.latest
        if not request or (self.applied and request['id']==self.applied['id']):return
        prepared=request.get('prepared')
        delta_bytes=(prepared or {}).get('delta_bytes')
        # An edit that holds whatever it sets whole (render.py: an XPU2 RT drag's camera alone): sent as it is, whatever
        # was applied since it was made, and no whole scene written beside it (the session reads that only to load a scene).
        absolute=bool(prepared and prepared.get('absolute') and self.applied)
        lists=None
        if absolute:delta,lists=prepared['delta'],prepared.get('lists')
        elif prepared is not None and prepared['base'] is self.applied:delta,lists=prepared['delta'],prepared.get('lists')
        else:
            # APPLIED may advance while the writer runs, as it does through a drag of the camera: a delta made against
            # another scene is unsafe. It is made again against the one applied: here where the scene's text is small
            # (its meshes in the binary file), else on a thread of its own (_Rediff), the request sent once it is made
            # (a fast drag of the camera on a car reloaded the whole scene every few turns, its text too large to
            # compare here). Where no delta can be made (the structure changed), the full scene goes (a reload).
            small=self.applied and len(request['text'])<=DIFF_HERE and len(self.applied['text'])<=DIFF_HERE
            if self.applied and not small:
                rediff=getattr(self,'_rediff',None)
                if rediff is not None and rediff.isRunning():return  # its end dispatches the latest request
                if rediff is None or rediff.request is not request or rediff.applied is not self.applied:
                    rediff=self._rediff=_Rediff(self.applied,request,self,beside=takes_lists(self),grown=taken_away(self))
                    rediff.finished.connect(lambda:None if self.closed else self._dispatch())
                    rediff.start()
                    return
                delta,lists=rediff.delta,rediff.lists
            else:delta,lists=_change(self.applied,request,takes_lists(self),grown=taken_away(self)) if small else (None,None)
            delta_bytes=None
        # A delta that changes Render Booleans (a move of one, or of a part it cuts) goes to XPU2's session alone, which
        # reads them again at each edit; MoonRay reads them only as its structures are built, and is sent the whole scene
        # (scene_delta.LIVE).
        if delta is not None and not absolute and live(delta) and not getattr(self,'xpu2_active',False):
            delta=delta_bytes=None
        # One told object by object, to a renderer that takes it; and where it could not make the last change of the kind, the whole scene.
        from .scene_objects import told
        if request.get('whole') or delta is not None and told(delta) and taken_away(self) is None:delta=delta_bytes=lists=None
        if delta is None and self.applied and request.get('again') and not _complete(request):
            # The whole scene must go, and the request was made for a move of the camera alone.
            self._write_again(request);return
        if delta is None and self.applied:
            # The whole scene goes: why, in the Render Log, found on a thread of its own (a drag of the camera should
            # only ever update the scene; one that reloads says what changed besides).
            teller=_Rediff(self.applied,request,self,report=True,booleans=getattr(self,'xpu2_active',False),beside=takes_lists(self),
                           grown=None if taken_away(self) is None else dict(taken_away(self)))
            teller.finished.connect(lambda told=teller:None if self.closed else self.output.emit(
                'MoonRay session: the whole scene is loaded again: %s\n'%(told.why[0] if told.why else 'its text is the one loaded')))
            # Every one kept until it ends (an earlier one may still run when the next reload comes): close() sees them all.
            telling=self.__dict__.setdefault('_telling',[]);telling[:]=[t for t in telling if t.isRunning()];telling.append(teller)
            self._told=teller;teller.start()
        # No whole scene is written beside a change for XPU2's session, which reads it only for a 'full' command (a car's 122 MB
        # were copied into shared memory, on Modo's thread, at every edit). MoonRay's does where it could not prepare a change.
        alone=absolute or (delta is not None and bool(getattr(self,'xpu2_active',False)))
        full='none' if alone else self._write_scene(request,'full',request['text'],(prepared or {}).get('full_bytes'))
        if (prepared or {}).get('binary') and not alone:
            # Its geometry's binary file, read after the text when MoonRay reloads (rdlb.py).
            binary=self._write_binary(request,prepared['binary'],getattr(self,'xpu2_active',False))
            full='%s|%s'%(full,binary)
        if delta is not None and self.__dict__.get('undo'):
            # What a small render left changed in the scene (measure) is put back before anything else.
            delta,delta_bytes=self.undo+delta,None;request['undone']=True
        path=self._write_scene(request,'delta',delta,delta_bytes) if delta is not None else full
        # The change's long lists beside its text, as the numbers they are (takes_lists).
        if delta is not None and lists:path='%s|%s'%(path,self._write_binary(request,lists,True))
        mode='delta' if delta is not None else 'full'
        if mode=='full':self.__dict__.pop('gone',None)      # (nothing is gone of a scene loaded anew)
        staged=self.root/'command.tmp'
        command='%d\n%s\n%s\n%s\n'%(request['id'],mode,str(path).replace('\\','/') if not self.scene_memory else str(path),str(full).replace('\\','/') if not self.scene_memory else str(full))
        # A drag's step XPU2 follows: a fifth line XPU2's session reads (MoonRay's reads four lines; it is never sent there).
        if request.get('drag') and getattr(self,'xpu2_active',False) and mode=='delta':command+='drag\n'
        # Sent: what waited for the edit (hold_work) is given up for it, and the next frame is not held.
        if self.command_channel:self.command_channel.send(command);self.command_channel.hold(False)
        else:
            staged.write_text(command,encoding='utf-8');swap_in(staged,self.root/'command.txt')
        self.sent=request
        # Nothing is said of it: "Reloading scene structure" told nothing the picture does not, and took the place of what
        # the status says of the engine rendering (a tester's report).

    def _read(self):
        text=self.process.readAllStandardOutput().data().decode('utf-8',errors='replace')
        self.output.emit(text)
        self.partial+=text
        while '\n' in self.partial:
            line,self.partial=self.partial.split('\n',1)
            if line.startswith('@@MODO_LIVE '):
                # A drag's picture, on the screen without this thread (live_window): counted and noted as any other.
                try:
                    from .shared_image import shown
                    packet=shown(line)
                    if not self.stopping and not self.closed and self.latest and (packet[0]==self.latest['id'] or packet[0] in self.__dict__.get('steps',())):self.memory_image.emit(packet)
                except ValueError:pass
                continue
            if line.startswith('@@MODO_SHARED '):
                try:
                    from .shared_image import receive
                    from . import drag_timing
                    reading=drag_timing.now()
                    if line.startswith('@@MODO_SHARED -'):
                        # A small render's own (measure): the memory is given back, and nothing of it shown.
                        try:receive(line,self.process.processId())
                        except (ValueError,OSError):pass
                        continue
                    room=self.__dict__.get('room')
                    if ' display8_' in line:
                        # (Copied once, to where the window draws it from; let go of as a picture comes that is not ready to draw.)
                        if room is None:
                            from .picture_room import Room
                            room=self.room=Room()
                    elif room is not None:room.let_go();room=None
                    packet=receive(line,self.process.processId(),room)
                    drag_timing.add('read',drag_timing.now()-reading)
                    if not self.stopping and not self.closed and self.latest and (packet[0]==self.latest['id'] or packet[0] in self.__dict__.get('steps',())):self.memory_image.emit(packet)
                except (ValueError,OSError) as exc:
                    # A frame already taken back (shared_image.Withdrawn) is passed over without a word: newer ones follow.
                    from .shared_image import Withdrawn
                    if not isinstance(exc,Withdrawn):self.status.emit('Progressive image skipped: '+str(exc))
                continue
            if line.startswith('@@MODO_XPU2 TAKES '):
                self._takes=frozenset(line.split()[2:])
                continue
            if line.startswith('@@MODO_XPU2 POSES '):
                # A geometry that XPU2 can follow through a drag's poses, by its points alone (pose_steps).
                self.__dict__.setdefault('_poses',set()).add(line[len('@@MODO_XPU2 POSES '):].strip())
                continue
            if line.startswith('@@MODO_XPU2 GEOMETRY '):
                # What the scene comes to as it is rendered (facts.counted): not the small render's, which is cut for a small picture.
                if not (self.__dict__.get('measuring') or self.__dict__.get('undo')) or (self.sent and self.sent.get('undone')):
                    self.counted=line[len('@@MODO_XPU2 GEOMETRY '):].strip()
                continue
            if line.startswith('@@MODO_XPU2 NOTICE ') and not self.__dict__.get('measuring'):
                # Something the artist has to know of this picture (Texture overflow mode): among the preview's notices.
                self.notice.emit(line[len('@@MODO_XPU2 NOTICE '):].strip())
                continue
            if line.startswith('@@MODO_XPU2 FALLBACK') and (self.__dict__.get('measuring') or (self.sent or {}).get('measures')):
                # The small render alone was too much for it (measure): the picture stands, and nothing takes the preview over. What was
                # asked for meanwhile is rendered by a new process of its own.
                if self.__dict__.get('measuring'):self.latest=None
                self.stopping=True;self._measured(None)
                if native.gpu_program_failed(line):self._end_failed_xpu2()
                continue
            if line.startswith('@@MODO_XPU2 FALLBACK'):
                reason=line[len('@@MODO_XPU2 FALLBACK'):].strip() or 'it does not render this scene'
                # One of XPU2's GPU programs failed (CUDA error 700 to 719), what a GPU stack too small for the card ends in:
                # XPU2 started again with safe GPU stacks, once in a Modo session (native.use_xpu2_safe_stacks), before MoonRay
                # takes the preview over. A new process: CUDA's state after the error is the whole process's (a GPU lane made
                # anew in the same one failed again). A tester's RTX 4090 left two scenes to MoonRay XPU with error 719.
                failed=native.gpu_program_failed(reason)
                if failed and not native.xpu2_safe_stacks():
                    native.use_xpu2_safe_stacks()
                    said=("XPU2's GPU program failed (%s): XPU2 started again with larger GPU stacks. If it fails again, "
                          "MoonRay XPU renders this preview."%reason.rstrip('.'))
                    self.notice.emit(said)
                    self.status.emit('MoonRay XPU2: '+said)
                    if not self.closed:self._end_failed_xpu2()
                    continue
                # XPU2 does not render this scene: MoonRay is started in its place with the scene, as after a restart.
                self.xpu2_refused=reason
                self.status.emit('MoonRay XPU2: %s. MoonRay XPU renders this preview instead.'%self.xpu2_refused)
                if not self.closed:
                    if failed:self._end_failed_xpu2()
                    else:self.stopping=True
                continue
            if not line.startswith('@@MODO_SESSION '):continue
            parts=line.strip().split()
            if len(parts)==4 and parts[1]=='TAKEN':
                try:self.taken.emit(int(parts[2]),float(parts[3]))
                except ValueError:pass
                continue
            if len(parts) in (4,5) and parts[1]=='STEP':
                try:self.stepped.emit(int(parts[2]),float(parts[3])/1000,float(parts[4])/1000 if len(parts)>4 else 0.0)
                except ValueError:pass
                continue
            if len(parts)!=3:continue
            try:generation=int(parts[2])
            except ValueError:continue
            if self.stopping or self.closed:continue
            if generation<0:
                # A small render's (measure). Once the scene is changed for it, what was asked for meanwhile goes.
                if parts[1]=='APPLIED' and self.sent and generation==self.sent['id']:
                    self.sent=None
                    for mapping in self.mappings.pop(generation,()):mapping.close()
                    try:self._dispatch()
                    except (OSError,ValueError) as exc:self.failed.emit('Cannot send scene update: '+str(exc));return
                elif parts[1] in ('DONE','CANCELED') and self.sent is None:
                    self.idle.arm()
                    if self.measuring and generation==self.measuring['id']:self._measured(parts[1]=='DONE' or None)
                continue
            if parts[1]=='APPLIED' and self.sent and generation==self.sent['id']:
                self.applied=self.sent;self.sent=None
                self.applied.pop('prepared',None)
                if self.applied.pop('undone',False):self.undo=''
                for identity in list(self.mappings):
                    if identity<=generation:
                        for mapping in self.mappings.pop(identity):self._let_go(mapping)
                self.acknowledged.emit(generation)
                try:self._dispatch()
                except (OSError,ValueError) as exc:
                    self.failed.emit('Cannot send scene update: '+str(exc));return
                if self.__dict__.get('_region_late'):self._tell_region()
                # Keep current/queued source files only; the native loader has closed older ones.
                from . import disk_work
                disk_work.later(_clear_scenes,self.root,min(v['id'] for v in (self.applied,self.sent,self.latest) if v))
            elif parts[1]=='WHOLE' and self.sent and generation==self.sent['id']:
                # XPU2 could not make a change told object by object: the newest scene goes whole. (Its picture is of the scene as it was.)
                request=self.latest or self.sent
                self.sent=None;request['whole']=True
                self.output.emit('MoonRay session: XPU2 could not make a change: the whole scene goes\n')
                try:self._dispatch()
                except (OSError,ValueError) as exc:
                    self.failed.emit('Cannot send scene update: '+str(exc));return
            elif parts[1]=='FRAME' or parts[1].startswith('FRAME_'):
                key=parts[1][6:] if parts[1].startswith('FRAME_') else 'beauty'
                if not key or not all(c.isalnum() or c=='_' for c in key):continue
                path=self.root/('preview_%d_%s.pfm'%(generation,key) if parts[1]!='FRAME' else 'preview_%d.pfm'%generation)
                try:
                    if self.latest and generation==self.latest['id'] and path.is_file():
                        # Too large to hand over in memory, the picture comes as a file with its rows top first.
                        from .pfm import upright
                        upright(path)
                        self.image.emit(generation,key,str(path))
                except (OSError,ValueError) as exc:self.status.emit('Progressive image skipped: '+str(exc))
                finally:
                    try:path.unlink()
                    except OSError:pass
            elif parts[1]=='DONE' and self.latest and generation==self.latest['id']:
                self.finished=generation
                self.idle.arm()
                self.ready.emit(generation)
        self.partial=self.partial[-65536:]

    def _end_failed_xpu2(self):
        """XPU2 ended at once after one of its GPU programs failed, for the next start (_exit): left to end by itself, it went
        on for minutes (6.5 on the Hyundai, a stack made too small, 2026-12-21), the preview waiting with it, and nothing in
        it is of use, CUDA's state being the whole process's."""
        self.stopping=True
        try:self.process.kill()
        except RuntimeError:pass

    def _retry_avx(self, code):
        if self.closed or self.stopping or not self.latest or not self.signature:
            return False
        if getattr(self, 'xpu2_active', False):
            if not native.retry_xpu2_avx(self.process.program(), code):
                return False
            # The fallback scene renderer and PATH must follow General as well.
            from .cpu_isa import portable_root
            fallback = portable_root(self.latest['runtime'])
        else:
            fallback = native.retry_avx(self.signature[0], code)
            if fallback is None:
                return False
        self.latest['runtime'] = fallback
        self.latest['_avx_retry'] = True
        self.sent = self.applied = None
        self._release_mappings()
        # Relaunch the latest complete request with the same mode, including XPU.
        QtCore.QTimer.singleShot(0, self._launch)
        return True

    def _error(self,error):
        if error==QtCore.QProcess.FailedToStart and not self.stopping and not self.closed:
            if self._retry_avx(None):
                return
            self._release_mappings()
            self.failed.emit('Cannot start persistent MoonRay: '+self.process.errorString())

    def _exit(self,code,status):
        self.idle.cancel()
        self._read()
        if self.__dict__.get('measuring'):
            # Ended in the middle of a small render (measure): the picture stands, and nothing is started for it.
            if not self.stopping:self.latest=None
            self.stopping=True;self._measured(None)
        if code and self._retry_avx(code):
            return
        if getattr(self,'xpu2_active',False) and not self.stopping and not self.closed:
            # XPU2 ended without saying why: MoonRay takes the preview over.
            self.xpu2_refused='ended unexpectedly (0x%08X; see Render Log)'%(code&0xffffffff)
            self.status.emit('MoonRay XPU2 %s. MoonRay XPU renders this preview instead.'%self.xpu2_refused)
            self.stopping=True
        self.sent=None;self.applied=None
        self._release_mappings()
        if self.stopping:
            self.stopping=False
            if self.latest and not self.closed:self._launch()
        elif not self.closed:
            # A MoonRay Windows could not start: which DLL it lacked (dll_check), where Windows showed nothing.
            from .dll_check import explain
            why=explain(code,self.process.program())
            self.failed.emit(why or 'Persistent MoonRay exited (0x%08X). Refresh to start a new session; see Render Log.'%(code & 0xffffffff))

    def _release_idle(self):
        self.stop()
        self.status.emit("Idle MoonRay released its memory. Cached images are kept; the next render reloads the scene.")

    def stop(self):
        self.idle.cancel()
        if self.__dict__.get('measuring'):self._measured(False)
        self.xpu2_refused=None
        self.latest=None;self.sent=None;self.applied=None
        if self.running():self.stopping=True;self.process.kill()

    def end_now(self):
        """Ended at once, killed rather than asked to quit (release), and not started again after it: another scene is
        current in Modo (render.Renderer._scene_switched), or another process of its renderer is to start
        (Renderer._clear_to_start)."""
        self.stop()

    def _launch_later(self):
        def again():
            try:
                if not self.closed:self._launch()
            except RuntimeError:pass   # deleted meanwhile
        QtCore.QTimer.singleShot(100,again)

    def pause(self):
        """The preview stopped by hand, the process kept: the frame now going ends with what it has in hand (drain), and
        MoonRay or XPU2 waits, its scene and its GPU's structures held and no work given to the card, for the next
        preview, which hands it only what changed since (_dispatch against applied). A scene still on its way is let
        arrive, and nothing newer is sent after it. Returns whether the process is kept; where it cannot be (not
        running, a scene queued to be compared on a thread, a runtime that cannot drain), stop() ends it as before."""
        if not self.running() or self.stopping or self.closed:return False
        small=self.__dict__.get('measuring') or (self.sent if self.sent and self.sent.get('measures') else None)
        if small:
            # Nothing but a small render was going (measure): it ends with what it has, unread, and what waited for it is not sent.
            self._measured(False);self.latest=self.applied
            try:
                staged=self.root/'drain.tmp';staged.write_text(str(small['id']),encoding='ascii');swap_in(staged,self.root/'drain.txt')
            except OSError:pass
            return True
        frame=self.sent or self.applied
        if frame is None:return False
        if self.latest is not None and self.latest is not frame and self.sent is None:return False
        self.latest=frame
        if self.idle.since is not None:return True   # its last frame ended: idle already
        if not drains(frame['runtime']):return False
        try:
            staged=self.root/'drain.tmp';staged.write_text(str(frame['id']),encoding='ascii');swap_in(staged,self.root/'drain.txt')
        except OSError:return False
        return True

    def release(self,grace=10000):
        """The process ended and its memory freed (the scene it holds closed, or the kit closing): told to quit, so that
        it ends as it would of itself (XPU2 finishing the geometry it is writing to the Cache folder; a kill lost it), and
        ended outright if it has not within grace milliseconds."""
        self.idle.cancel()
        if self.__dict__.get('measuring'):self._measured(False)
        self.xpu2_refused=None
        self.latest=None;self.sent=None;self.applied=None
        if not self.running():return
        self.stopping=True
        command='0\nquit\n\n\n'
        try:
            if self.command_channel:self.command_channel.send(command)
            else:
                staged=self.root/'command.tmp';staged.write_text(command,encoding='utf-8');swap_in(staged,self.root/'command.txt')
        except (OSError,ValueError,AttributeError):
            self.process.kill();return
        # Ended outright only if it is still the run told to quit (as moonlightipr_session.overdue): the process object
        # is kept for the next run, which a scene switch may already have started.
        process=self.process;run=process.processId()
        QtCore.QTimer.singleShot(grace,lambda:process.kill() if process.state()!=QtCore.QProcess.NotRunning and process.processId()==run else None)

    def close(self):
        self.closed=True
        # Its helper threads (a scene written again, a delta made again, why the whole scene went) are not deleted with
        # it while they run: Qt would end Modo (threads.outlive).
        from .threads import outlive
        for thread in [getattr(self,'_rewrite',None),getattr(self,'_rediff',None)]+list(getattr(self,'_telling',[])):outlive(thread,1000)
        self.release(3000)
        if self.running():self.process.waitForFinished(3000)
        if self.running():self.process.kill();self.process.waitForFinished(2000)
        if not self.running():self._release_mappings();self.workspace.cleanup()
