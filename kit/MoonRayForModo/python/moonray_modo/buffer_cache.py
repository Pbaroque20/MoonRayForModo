# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Retain completed linear preview buffers and convert views independently of rendering."""
import hashlib
import json
import os
import shutil
import tempfile
import threading
import uuid
from pathlib import Path
from . import terminal
from PySide2 import QtCore,QtGui
_retired_workers=set()

class _WorkerRetirement(QtCore.QObject):
    """Own worker and input files until the native thread has fully exited."""
    def __init__(self,worker,directory):
        super().__init__()
        self.worker=worker;self.directory=directory
        worker.setParent(None)
        self.timer=QtCore.QTimer(self);self.timer.setInterval(100)
        self.timer.timeout.connect(self.reap)
        _retired_workers.add(self);self.timer.start()

    @QtCore.Slot()
    def reap(self):
        if not self.worker.wait(0):return
        self.timer.stop();self.worker.deleteLater()
        try:self.directory.cleanup()
        except OSError:pass
        _retired_workers.discard(self);self.deleteLater()

from . import disk_work, native, options, outputs
from .buffers import conversion


class BufferCache(QtCore.QObject):
    image_ready=QtCore.Signal(str)
    image_object=QtCore.Signal(object)
    selected=QtCore.Signal(str)
    notice=QtCore.Signal(str)

    def __init__(self,parent=None):
        super().__init__(parent)
        # (Named for this Modo: one that ends without putting its pictures away leaves them to the next, takes.clear_left.)
        self.directory=tempfile.TemporaryDirectory(prefix='MoonRayBuffers-%d-'%os.getpid())
        self.root=Path(self.directory.name)
        # The pictures' folders there are on the disk (_on_disk), and whether the converter has written a view into one since
        # they were last counted (_prune).
        self.folders=set();self.converted=False
        self.removing=None      # the thread deleting folders of pictures no longer held (_remove)
        self.process=QtCore.QProcess(self)
        terminal.watch(self.process,'Buffers')
        self.process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.process.readyReadStandardOutput.connect(self._read)
        self.frame=None;self.progressive=None;self.progressive_frames={};self.progressive_scene=None;self.job=None;self.displayed=None
        self.worker=None
        # A picture sent from memory while the display converter was busy: the newest only, shown once it is free
        # (publish_memory). Dropped, a picture sent once (MoonLightIPR's denoised beauty after a Render, asked for when
        # its buffer is chosen) was never shown.
        self.held_memory=None
        self.worker_poll=QtCore.QTimer(self);self.worker_poll.setSingleShot(True)
        self.worker_poll.setInterval(10);self.worker_poll.timeout.connect(self._memory_finished)
        # Pictures in memory converted through Qt's process pipes, on Modo's own thread (display_async), not a Python
        # thread that first waits for Python's lock: made when first used.
        self.stream=None
        # A picture shown ready to draw (show_ready): nothing converted is shown over it until the next picture comes.
        self.ready_shown=False
        from .cached_denoise import CachedDenoise
        self.denoiser=CachedDenoise(self)
        from .cached_composite import CachedComposite
        self.compositor=CachedComposite(self)
        # The display filters' pictures over the denoised beauty, once there is one (denoised_filters).
        from .cached_filters import CachedFilters
        self.films=CachedFilters(self)
        self.key='beauty';self.display={};self.serial=0;self.closed=False;self.log=''
        # A realtime preview's (render.submit): its picture comes on as it renders, so there is nothing to say while no
        # pass has finished yet ("Buffers will be available..." stood in the status line all through MoonRay's realtime).
        self.quiet=False
        # Whether a buffer the frame lacks is being made for it at this moment (render._moonlightipr_making): nothing to say then.
        self.making=lambda key:False
        # The renders kept as takes (takes.STORE): their folders are left alone, and moved out of this window's as it closes.
        from .takes import STORE
        self.takes=STORE

    def ready(self,words):
        """Something made after a render is there: said, but in realtime, which goes back to what it says at rest."""
        self.notice.emit('Following the scene' if self.quiet else words)

    def select(self,key,display):
        if not isinstance(key,str) or not key or not all(c.isalnum() or c=='_' for c in key):raise ValueError('Unknown preview buffer')
        before=self.display
        self.key=key;self.display=dict(display);self.serial+=1
        self.compositor.off_screen()
        self.selected.emit(key)
        self._request()
        # A film over the denoised beauty that no render's end asked for yet.
        self.films.again()
        # A film in the Composite is taken back through the view (film_view): another view, another Composite.
        if any(before.get(k)!=self.display.get(k) for k in ('view','config','source','display','ocio_view')):self.compositor.again()

    def forget(self):
        """Let go of the last render's pictures: a render begun afresh shows nothing of the one before."""
        self.frame=None;self.progressive=None;self.progressive_frames.clear();self.progressive_scene=None;self.displayed=None
        self.compositor.end()
        self.serial+=1;self._prune()

    def _on_disk(self,folder):
        """A picture's folder, there for a file to go into. One that came in memory and is shown from it has none: each had
        one made and deleted on Modo's own thread, at every step of a drag, and the pictures' folder listed to find it, which
        held Modo for more than a second while the disk was busy (2026-12-26)."""
        if folder not in self.folders:folder.mkdir(exist_ok=True);self.folders.add(folder)
        return folder

    def keep(self,pictures,runtime,snapshot,backend):
        """Make pictures handed over in memory the kept frame: a render stopped part way, with its beauty and the
        denoiser's guides as they stood. Each buffer's name has its takes, (width, height, float RGB pixels), one
        after another; the last is the one shown, and all are kept for the denoiser to take the middle of."""
        folder=self._on_disk(self.root/uuid.uuid4().hex);files={};takes={}
        try:
            for key,taken in pictures.items():
                takes[key]=[]
                for index,(width,height,pixels) in enumerate(taken):
                    if len(pixels)!=width*height*12 or (width,height)!=taken[0][:2]:raise ValueError('Invalid shared image size')
                    path=folder/('%s-%d.pfm'%(key,index))
                    with path.open('wb') as stream:stream.write(('PF\n%d %d\n-1.0\n'%(width,height)).encode('ascii'));stream.write(pixels)
                    takes[key].append(path)
                files[key]=takes[key][-1]
        except (OSError,ValueError,IndexError):
            shutil.rmtree(folder,ignore_errors=True);return False
        self.frame={'folder':folder,'files':files,'takes':takes,'linear':{key:taken[-1] for key,taken in pictures.items()},
                    'runtime':Path(runtime),'snapshot':snapshot,'backend':backend,'partial':False}
        self.progressive=None;self.progressive_frames.clear();self.progressive_scene=None
        self.serial+=1;self._request();self._prune()
        self.compositor.again()
        self.films.again()
        return True

    def busy(self):
        """True while a display conversion is running; publish_memory holds the newest frame meanwhile."""
        return self.worker is not None or self.process.state()!=QtCore.QProcess.NotRunning

    def _release_held(self):
        """The picture held while the converter was busy, shown now that it is free; and the next composite of a graph being
        edited made, which waited for the one before it to be shown (cached_composite.shown)."""
        if self.closed or self.busy():return
        held=self.held_memory;self.held_memory=None
        if held is not None:
            try:self.publish_memory(*held)
            except ValueError:pass
        self.compositor.shown()

    def show_ready(self,width,height,data):
        """A picture that came ready to draw (8-bit RGBA, rows top to bottom: MoonLightIPR's drag steps, display_table), its
        bytes or the image that holds them already (picture_room), shown as it is. A conversion under way is dropped (the serial moves on), and none is begun until a picture to
        convert comes (ready_shown). None for its bytes: a window of its own shows it (live_window)."""
        if data is None:
            if not self.closed:self.ready_shown=True;self.serial+=1;self.held_memory=None;self.compositor.on_screen=False
            return
        made=isinstance(data,QtGui.QImage)
        if self.closed or not made and len(data)!=width*height*4:return
        from . import drag_timing
        began=drag_timing.now()
        self.ready_shown=True;self.serial+=1;self.held_memory=None
        self.compositor.on_screen=False
        image=data if made else QtGui.QImage(data,width,height,width*4,QtGui.QImage.Format_RGBA8888).copy()
        drag_timing.add('ready',drag_timing.now()-began)
        self.image_object.emit(image)

    def publish_memory(self,key,width,height,pixels,runtime,snapshot,backend,beside=None):
        """A picture in memory, shown where it is of the buffer chosen. beside: others that belong with it, {key: (width,
        height, pixels)}, kept and not shown (the beauty a display filter's picture was made from, live_filters)."""
        if self.closed:return
        self.ready_shown=False
        if self.worker is not None or self.process.state()!=QtCore.QProcess.NotRunning:
            # Held, the newest in place of any before it, and shown when the converter is done (_release_held).
            self.held_memory=(key,width,height,pixels,runtime,snapshot,backend,beside)
            return
        if not 0<len(pixels) or len(pixels)!=width*height*12:raise ValueError('Invalid shared image size')
        folder=self.root/uuid.uuid4().hex
        from . import drag_timing
        frame={'folder':folder,'files':{},'linear':{key:(width,height,pixels)},'runtime':Path(runtime),'snapshot':snapshot,'backend':backend,'partial':True,
               'arrived':drag_timing.now()}
        if self.progressive_scene is not snapshot:self.progressive_frames.clear()
        self.progressive_scene=snapshot;self.progressive=frame
        for other,held in (beside or {}).items():
            if other!=key and len(held[2])==held[0]*held[1]*12:
                frame['linear'][other]=tuple(held);self.progressive_frames.pop(other,None);self.progressive_frames[other]=frame
        self.progressive_frames.pop(key,None);self.progressive_frames[key]=frame
        # Bound float AOV storage. Re-selecting an evicted AOV requests another snapshot. Never what was just given: a display
        # filter's picture comes with the beauty it was made from, and past 5.6 Mpx the two were let go of at once, never shown.
        others=[other for other,held in self.progressive_frames.items() if held is not frame]
        while others and self._held_bytes()>128*1024*1024:self.progressive_frames.pop(others.pop(0))
        self.serial+=1;self._request();self._prune()

    def _held_bytes(self):
        """What the pictures held in numbers take; one that belongs with another is counted with it, once."""
        frames={id(frame):frame for frame in self.progressive_frames.values()}
        return sum(len(held[2]) for frame in frames.values() for held in frame.get('linear',{}).values())

    def publish(self,files,runtime,snapshot,backend,partial=False,filter_inputs=None,readings=None):
        """Keep a render's buffers (files: {key: file}). filter_inputs: the file MoonRay wrote what its display filters
        take in to (rdla.filter_inputs_file), kept where a filter made again over the denoised beauty also reads
        another of the render's outputs (denoised_filters). readings: what the renderer says of its samples (render_noise), kept for
        the render's take: what XPU2 made of them ('dots', how many stand across a spot), else the file with them."""
        # A film the renderer makes itself is none of these files: the last one it drew stays up, its numbers to follow.
        self.ready_shown=self.ready_shown and not partial and self.making(self.key)
        if partial and (self.worker is not None or (self.job and self.process.state()!=QtCore.QProcess.NotRunning)):return
        folder=self._on_disk(self.root/uuid.uuid4().hex);copied={}
        try:
            for key,source in files.items():
                if not Path(source).is_file() or Path(source).stat().st_size<16:
                    raise ValueError('Missing rendered buffer: '+key)
                copied[key]=folder/(key+Path(source).suffix)
                shutil.copyfile(str(source),str(copied[key]))
        except Exception:
            shutil.rmtree(folder);raise
        frame={'folder':folder,'files':copied,'runtime':Path(runtime),'snapshot':snapshot,'backend':backend,'partial':partial}
        if filter_inputs and not partial and Path(filter_inputs).is_file():
            try:
                from .denoised_filters import reads_others
                if reads_others(snapshot):
                    frame['filter_inputs']=folder/'filter-inputs.exr';shutil.copyfile(str(filter_inputs),str(frame['filter_inputs']))
            except (OSError,KeyError,ValueError):frame.pop('filter_inputs',None)
        if readings and not partial:
            made,fine=readings.get('dots') or ('',None)
            for source,kept,fine in ((made,folder/'readings.dots',fine),(readings['file'],folder/'readings.exr',None)):
                if not source or not Path(source).is_file():continue
                try:
                    # A second name for the file, which the renderer's folder then lets go of: nothing is copied.
                    try:os.link(str(source),str(kept))
                    except OSError:shutil.copyfile(str(source),str(kept))
                    frame['readings']=dict(readings,file=kept,dots=fine);break
                except OSError:pass
        if partial:
            if self.progressive_scene is not snapshot:self.progressive_frames.clear()
            self.progressive_scene=snapshot;self.progressive=frame
            for key in copied:self.progressive_frames[key]=frame
        else:
            # And with them the pictures the renderer made of itself: a denoised beauty, and films (film_told).
            from .entities import filter_buffer
            carried={key:held['linear'][key] for key,held in self.progressive_frames.items()
                     if (key=='denoised_beauty' or filter_buffer(key)) and key not in copied and key in held.get('linear',{})}
            if carried and self.progressive_scene is snapshot:frame['linear']=carried
            self.frame=frame;self.progressive=None;self.progressive_frames.clear();self.progressive_scene=None
        self.serial+=1;self._request();self._prune()
        if not partial:self.compositor.again();self.films.again()

    def _request(self):
        if self.closed or self.ready_shown:return
        if self.worker is not None:return
        if self.process.state()!=QtCore.QProcess.NotRunning:
            # Only stop our display converter; never stop the renderer or denoiser.
            self.process.kill();return
        if self.frame is None and self.progressive is None:
            if not self.quiet:self.notice.emit('Buffers will be available after the first preview pass completes.')
            return
        self._start()

    def _display_of(self,snapshot,key=None):
        """How a render's pictures are shown: the display chosen, with the colours the scene is rendered in; a buffer named
        by key that is a film's, in plain sRGB (film_view)."""
        display=dict(self.display,working_space=snapshot.get('asset_settings',{}).get('working_space','rec709'))
        if display['working_space']=='acescg' and display.get('view')=='ocio' and display.get('source')=='Linear Rec.709 (sRGB)':display['source']='ACEScg'
        if key is None:return display
        from .film_view import shown
        return shown(display,snapshot,key)

    def expect(self,runtime,snapshot):
        """A render begins: the display converter its first picture goes through, started while the renderer reads the scene
        (display_async.Stream.expect). What it cannot be started for, the picture says when it comes."""
        if self.closed or self.worker is not None or (self.stream is not None and self.stream.running()):return
        try:
            from .display_stream import available
            kind=outputs.display_kind(snapshot,self.key)
            if kind=='cryptomatte' or not available(runtime):return
            from .display_async import Stream
            if self.stream is None:self.stream=Stream(self)
            self.stream.expect(kind,self._display_of(snapshot,self.key),runtime)
        except Exception:pass

    def _start(self):
        from . import drag_timing
        from .entities import filter_buffer,over_denoised
        started=drag_timing.now()
        key=self.key
        if key=='denoised_beauty' and key not in self.progressive_frames and 'beauty' in self.progressive_frames:
            # While a render goes on there is no denoised picture of it yet: the beauty as it comes on is shown,
            # not the denoised picture of the render before.
            key='beauty'
        if over_denoised(key) and key not in self.progressive_frames:
            # A display filter over the denoised beauty: while a render goes on, and until this one's is made, as the
            # render itself makes it, for the same reasons.
            if self.progressive_frames or self.frame is None or (key not in self.frame['files'] and (
                    filter_buffer(key) in self.frame['files'] or filter_buffer(key) in self.frame.get('linear',{}))):
                key=filter_buffer(key)
        frame=self.progressive_frames.get(key,self.frame)
        if frame is not None and key not in frame['files'] and (
                (key=='denoised_beauty' and self.denoiser.job is not None)
                or (over_denoised(key) and (self.denoiser.job is not None or self.films.job is not None))):
            # Being made: shown when the denoiser, and the display filter over its picture, are done with it.
            if frame.get('arrived') is not None:frame.setdefault('starts',[]).append((started,'denoising'))
            self.notice.emit('Denoising...');return
        if frame is None or (key not in frame['files'] and key not in frame.get('linear',{})):
            if self.making(key):return
            if key=='composite' and self.compositor.coming():return
            self.notice.emit('Choose a Denoiser in Render Settings to process the completed pass.' if key=='denoised_beauty' or over_denoised(key)
                             else 'The composite is made when a MoonRay render has finished.' if key=='composite'
                             else 'Selected output will be available after a preview with these outputs completes.');return
        # A buffer made after the render is another picture whenever it is made anew.
        made=frame.get('denoise_engine') if key=='denoised_beauty' else frame.get('composite_signature') if key=='composite' else None
        if over_denoised(key):made=frame.get('denoised_filters')
        signature=hashlib.sha256(json.dumps([key,self.display,made],sort_keys=True).encode('utf-8')).hexdigest()
        destination=frame['folder']/(signature+'.png')
        # Where MoonLightIPR shows the beauty for a filter it cannot run (live_filters), that very picture is under the
        # filter's name: no film, and shown as the beauty is.
        held=frame.get('linear',{})
        beauty=key in held and 'beauty' in held and held[key][2] is held['beauty'][2]
        display=self._display_of(frame['snapshot'],'beauty' if beauty else key)
        film=display!=self._display_of(frame['snapshot'])
        self.job=dict(frame=frame,key=key,serial=self.serial,destination=destination,film=film)
        # A drag's picture, from its arrival to this choice of what to show (drag_timing 'chosen').
        if frame.get('arrived') is not None and 'chosen' not in frame:frame['chosen']=started
        if frame.get('arrived') is not None:frame.setdefault('starts',[]).append((started,'chosen'))
        # (A picture converted into the frame's folder before, where the runtime has no display processor.)
        if frame.get('converted') and destination.is_file():self._show();self.job=None;self._prune();return
        try:
            kind=outputs.display_kind(frame['snapshot'],key)
            from .display_stream import available
            if kind=='cryptomatte' and not available(frame['runtime']):
                raise ValueError('Cryptomatte ID display requires the updated native display processor')
            if frame['snapshot'].get('_draft') and key in frame.get('linear',{}) and disk_work.there(frame['runtime']/'modo_display.dll'):
                # A draft's lines are shown as they are drawn, without the display's transform, and at once.
                from .memory_display import Worker
                width,height,pixels=frame['linear'][key]
                self.worker=Worker(pixels,width,height,'beauty',{},frame['runtime'],self,plain=True)
                self.worker.finished.connect(self._memory_finished);self.worker.start();return
            if available(frame['runtime']):
                from .memory_display import Worker
                width,height,pixels=frame.get('linear',{}).get(key,(0,0,None))
                if pixels is not None and kind!='cryptomatte':
                    from .display_async import Stream
                    if self.stream is None:self.stream=Stream(self)
                    self.worker=self.stream.convert(pixels,width,height,kind,display,frame['runtime'],self._converted);return
                self.worker=Worker(pixels,width,height,kind,display,frame['runtime'],self,source=frame['files'].get(key) if pixels is None else None)
                self.worker.finished.connect(self._memory_finished);self.worker.start();return
            if key in frame.get('linear',{}):
                from .memory_display import supported,Worker
                width,height,pixels=frame['linear'][key]
                if not frame.get('memory_display_failed') and supported(kind,display,frame['runtime']):
                    self.worker=Worker(pixels,width,height,kind,display,frame['runtime'],self)
                    self.worker.finished.connect(self._memory_finished);self.worker.start();return
                if key not in frame['files']:
                    path=self._on_disk(frame['folder'])/(key+'.pfm')
                    with path.open('wb') as stream:stream.write(('PF\n%d %d\n-1.0\n'%(width,height)).encode('ascii'));stream.write(pixels)
                    frame['files'][key]=path
            self._on_disk(frame['folder']);self.converted=frame['converted']=True
            args=conversion(kind,frame['files'][key],destination,display)
            env=QtCore.QProcessEnvironment()
            for key,value in native.environment(frame['runtime']).items():env.insert(key,value)
            self.process.setProcessEnvironment(env)
            self.process.setProgram(str(frame['runtime']/'oiiotool.exe'))
            self.process.setArguments(args);self.log='';self.process.start()
        except Exception as exc:
            if frame is not None and frame.get('arrived') is not None:frame.setdefault('starts',[]).append((drag_timing.now(),'failed: '+str(exc)[:120]))
            self.job=None;self.notice.emit('Cannot display buffer: '+str(exc));self._prune()

    def _converted(self,job):
        """A picture back from the display stream (display_async), taken as a worker's is."""
        if self.worker is job:self._memory_finished()

    @QtCore.Slot()
    def _memory_finished(self):
        worker=self.worker
        if worker is None:return
        # finished may arrive while QThread is still unwinding native cleanup.
        # Keep its Python/Qt wrapper and buffers alive until wait confirms exit.
        if not worker.wait(0):
            self.worker_poll.start();return
        self.worker_poll.stop()
        self.worker=None;job=self.job;self.job=None
        QtCore.QTimer.singleShot(0,self._release_held)
        data,width,height,error=getattr(worker,'outcome',(None,0,0,'Display worker produced no image'))
        worker.deleteLater()
        if self.closed:return
        if job and job['serial']==self.serial:
            if error:
                from .display_stream import available
                if available(job['frame']['runtime']):
                    self.notice.emit('Cannot display buffer; render continues: '+error)
                    self._prune();return
                job['frame']['memory_display_failed']=True
                self.notice.emit('Using file display fallback: '+error);self._request()
            else:
                self.displayed=dict(job['frame'],key=job['key'],film=job['film'])
                image=QtGui.QImage(data,width,height,width*4,QtGui.QImage.Format_RGBA8888).copy()
                # A drag's picture from its arrival to ready to draw (drag_timing): its folder, the display process, the polls.
                arrived=job['frame'].get('arrived')
                if arrived is not None:
                    from . import drag_timing
                    now=drag_timing.now()
                    drag_timing.add('ready',now-arrived)
                    # Where that time went: before the conversion began, the conversion, and after it ended.
                    began,ended=getattr(worker,'began',None),getattr(worker,'ended',None)
                    chosen=job['frame'].get('chosen')
                    if chosen is not None and began is not None:
                        drag_timing.add('to_start',chosen-arrived);drag_timing.add('in_start',began-chosen)
                    # A picture that waited long: each time the display took it up, and why it stopped (the drag log).
                    if began is not None and began-arrived>0.05 and drag_timing.logging():
                        drag_timing.log('picture waited %.0f ms: %s; converted after %.0f ms'%(1000*(began-arrived),
                            ', '.join('%.0f ms %s'%(1000*(when-arrived),why) for when,why in job['frame'].get('starts',[])) or 'never taken up',1000*(began-arrived)))
                    if began is not None and ended is not None:
                        drag_timing.add('queued',began-arrived);drag_timing.add('convert',ended-began);drag_timing.add('handover',now-ended)
                self.image_object.emit(image)
        else:self._request()
        self._prune()

    def _read(self):
        self.log=(self.log+self.process.readAllStandardOutput().data().decode('utf-8',errors='replace'))[-4096:]

    def _show(self):
        self.displayed=dict(self.job['frame'],key=self.job['key'],film=self.job['film'])
        self.image_ready.emit(str(self.job['destination']))

    def _finished(self,code,status):
        self._read()
        if self.closed:return
        job=self.job;self.job=None
        QtCore.QTimer.singleShot(0,self._release_held)
        if not job:return
        if job['serial']!=self.serial:
            self._discard(job['destination'])
            self._request();self._prune();return
        if code==0 and status==QtCore.QProcess.NormalExit and job['destination'].is_file():
            self.job=job;self._show();self.job=None
        else:
            self._discard(job['destination'])
            self.notice.emit('Cannot display buffer; render continues. '+self.log[-500:])
        self._prune()

    @staticmethod
    def _discard(path):
        try:path.unlink()
        except OSError:pass

    def _error(self,error):
        if error==QtCore.QProcess.FailedToStart and not self.closed:
            self.job=None;self.notice.emit('Cannot start buffer display converter: '+self.process.errorString());self._prune()

    def _prune(self):
        keep={entry['folder'] for entry in list(self.progressive_frames.values())+[self.frame,self.job['frame'] if self.job else None] if entry}|self.takes.folders()
        gone=self.folders-keep
        if gone:self.folders-=gone;self._remove(gone)
        # Bound converted views too; retain the current displayed image and in-flight file.
        if self.frame and self.converted:
            self.converted=self.job is not None
            keep_png={self.job['destination']} if self.job else set()
            pngs=sorted(self.frame['folder'].glob('*.png'),key=lambda path:path.stat().st_mtime,reverse=True)
            for path in pngs[24:]:
                if path not in keep_png:
                    try:path.unlink()
                    except OSError:pass

    def _remove(self,folders):
        """Folders of pictures no longer held deleted, on a thread: a render's buffers are 25 MB each at 1920 by 1080, and with the
        disk busy their deletion held Modo for 3.6 s (2026-12-26). One in use still is counted again, for the next time."""
        def remove():
            for folder in folders:
                try:shutil.rmtree(folder)
                except FileNotFoundError:pass
                except OSError:self.folders.add(folder)
        self.removing=threading.Thread(target=remove,name='MoonRay pictures removed',daemon=True)
        self.removing.start()

    def close(self):
        if self.closed:return
        self.closed=True;self.worker_poll.stop();self.denoiser.close();self.compositor.close();self.films.close()
        if self.stream is not None:self.stream.stop()
        retired=False
        if self.worker is not None:
            worker=self.worker;self.worker=None
            worker.finished.disconnect(self._memory_finished)
            if not worker.wait(2000):
                _WorkerRetirement(worker,self.directory);retired=True
            else:worker.deleteLater()
        if self.process.state()!=QtCore.QProcess.NotRunning:
            self.process.kill();self.process.waitForFinished(2000)
        if self.removing is not None:self.removing.join(2)
        self.takes.leave(self.root)
        if not retired and self.process.state()==QtCore.QProcess.NotRunning:
            try:self.directory.cleanup()
            except OSError:pass
