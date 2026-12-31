# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Qt OpenGL image viewer hosted by Modo's CustomView, independent of PView."""
from PySide2 import QtCore, QtGui, QtWidgets

# How far a press may move and still be a click that selects (the panel's ALT_CLICK_PIXELS).
CLICK_PIXELS = 6

# Whether the crest has come in once in this Modo session: it does so the first time a preview is seen, and a window
# opened after that shows it still, as it rests.
_crest_shown = False


class _PreviewBody:
    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = QtGui.QImage()
        self.buckets=None
        self.workers=None
        self.gpu_workers=None  # XPU2: the cells the GPU's launches hold
        # XPU2: where the GPU has handed samples on and they still wait, by kind ('deferred' to the CPU, 'provisional'):
        # (width, height, rectangles) as last told, filled over the picture until they are rendered (HANDOFF_COLOURS).
        self.handoff={}
        self.show_workers=True
        self.show_buckets=True
        self.show_handoff=True     # Options > Show Handoff Tiles
        self.bucket_timeout=QtCore.QTimer(self)
        self.bucket_timeout.setSingleShot(True)
        self.bucket_timeout.timeout.connect(lambda:self.set_buckets(None))
        # The outlines on screen, each with when it was first and last told of, and how long it is held for.
        self._fading={}
        self._fade_clock=QtCore.QElapsedTimer();self._fade_clock.start()
        self._outline_frame=None
        self._xpu_tiles=None
        self._xpu_boxes={}
        self._xpu_projection=None
        self._fade_timer=QtCore.QTimer(self)
        self._fade_timer.setTimerType(QtCore.Qt.PreciseTimer)
        self._fade_timer.setInterval(16)
        self._fade_timer.timeout.connect(self._fade_step)
        self.zoom = 1.0
        self.pan = QtCore.QPointF()
        self._drag = None
        # Where the left button went down, to tell a click from a drag; and a picture laid over the render, such as
        # the Cryptomatte mattes picked, at the render's size.
        self._press = None
        # Set by the panel as the left button goes down: True where a click selects the mesh under it (Camera
        # Navigation in RT), so the press shows a pointing hand, not the grabbing one, until it becomes a pan.
        self.click_selects = False
        self.overlay = None
        # Modo's transform tool over the picture (transform_tool.TransformTool), and the outline of what a click has selected
        # (selection_outline.Outline), painted last.
        self.transform = None
        self.outline = None
        # A drag's picture moved on with the camera (moved_picture): (the camera it was made with, the one it is seen from now), None for a
        # picture shown as it is; where the camera a drag moves stands; and the card's part, False where there is none to be had.
        self.moving = self.standing = self.drawing = None
        self.readied = False
        # Which of the picture is shown: all of it, or one of red, green and blue as greys.
        self.channel = 'rgb'
        self._single = None
        # A gamma for looking at the picture, over and above its view transform: 1 leaves it as it is.
        self.gamma = 1.0
        self._curved = None
        # The part of the frame that is rendered, as (left, top, right, bottom) from 0 to 1, where a region is on; and
        # whether a drag of the left button draws a new one, in place of moving the picture.
        self.region = None
        self.region_tool = False
        # Set by the panel while its Focus tool is on: a click is meant for one point, so the pointer is a cross (rest).
        self.aiming = False
        # Where the pointer is while the note of a picture of the Diagnostics is beside it (tell); None: no note.
        self._told_at = None
        # The region's outline is dotted and its dots move round it, as a selection's do, for as long as there is a
        # region: it says a part of the picture is marked, whether or not anything has been rendered of it.
        self._ants = 0
        self._ants_timer = QtCore.QTimer(self)
        self._ants_timer.setInterval(90)
        self._ants_timer.timeout.connect(self._march)
        # Whether the whole frame stays in view when a region is set, as it does over the draft's lines.
        self.whole = False
        # The draft's paper: two colours the frame is filled with, head to foot, under a picture that is then
        # lines with nothing between them. None for the ordinary dark surround.
        self.paper = None
        # The size the picture is spoken of at, where it is drawn finer than it is rendered: a draft's. None for its own.
        self.nominal = None
        self._drawing = None
        # The crest's motion (crest.py): its clock, when it came in, when a render began waiting with nothing to show
        # and when it stopped, and a fade of the whole crest (when it began, from, to). A timer repaints while it moves.
        self._crest_clock = QtCore.QElapsedTimer()
        self._crest_clock.start()
        self._crest_entered = None
        self._crest_waiting = None
        self._crest_settling = None
        self._crest_fade = None
        self._crest_timer = QtCore.QTimer(self)
        self._crest_timer.setInterval(16)
        self._crest_timer.timeout.connect(self._crest_step)
        # Another picture beside this one, or in its place (compare_view), while takes are compared.
        from .compare_view import Compare
        self.compare = Compare(self)
        self.setMouseTracking(True)
        self.setMinimumSize(256, 192)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

    def showEvent(self, event):
        super().showEvent(event)
        if self._crest_entered is None:
            # The crest comes in the first time a preview is seen in this Modo session; after that it rests.
            global _crest_shown
            if _crest_shown:
                self._crest_entered = self._crest_now() - 3600.0
            else:
                _crest_shown = True
                self._crest_entered = self._crest_now()
                self._crest_timer.start()

    def _crest_now(self):
        return self._crest_clock.elapsed() / 1000.0

    def set_waiting(self, waiting):
        """A render is on its way (True) or not: with nothing yet to show, the crest breathes meanwhile."""
        now = self._crest_now()
        if waiting and self._crest_waiting is None:
            self._crest_waiting, self._crest_settling = now, None
        elif not waiting and self._crest_waiting is not None:
            self._crest_settling = (now, self._crest_depth(now))
            self._crest_waiting = None
        self._crest_timer.start()

    def _crest_depth(self, now):
        """How deep the crest breathes: eased in over half a second of waiting, and out again once the wait is over."""
        if self._crest_waiting is not None:
            return min(1.0, (now - self._crest_waiting) / 0.5)
        if self._crest_settling is not None:
            began, depth = self._crest_settling
            return max(0.0, depth * (1.0 - (now - began) / 0.4))
        return 0.0

    def _crest_pose(self, now):
        from . import crest
        if self._crest_entered is not None and not crest.entered(now - self._crest_entered):
            return crest.entrance(now - self._crest_entered)
        depth = self._crest_depth(now)
        if depth > 0.0:
            # The breath runs on one clock, so that easing it in and out does not jump the wave along.
            return crest.breathing(now, depth)
        return crest.still

    def _crest_shown(self, now):
        """How much of the crest shows as a whole: all of it, but while it fades over a picture or back in."""
        from . import crest
        if self._crest_fade is None:
            return 1.0
        began, start, end = self._crest_fade
        x = min(1.0, (now - began) / crest.FADE)
        return start + (end - start) * (1.0 - (1.0 - x) ** 2)

    def _crest_step(self):
        from . import crest
        now = self._crest_now()
        if self._crest_fade is not None and now - self._crest_fade[0] >= crest.FADE:
            self._crest_fade = None
        moving = (self._crest_entered is not None and not crest.entered(now - self._crest_entered)) or self._crest_depth(now) > 0.0
        fading = self._crest_fade is not None and now - self._crest_fade[0] < crest.FADE
        if not (fading or (moving and self.looked().isNull())):
            self._crest_timer.stop()
            if self._crest_settling is not None and self._crest_depth(now) <= 0.0:
                self._crest_settling = None
        self.update()

    @QtCore.Slot(str)
    def load(self, path):
        image = QtGui.QImage(str(path))
        self.set_image(image)

    @QtCore.Slot(object)
    def set_image(self,image):
        if image.isNull():
            raise ValueError('MoonRay output could not be decoded as an image.')
        # The view is set to the picture anew only when its shape is another than the last picture's. Zoom and place
        # are kept as shares of the picture, so one of another size and the same shape (a region's, a coarser one
        # while the scene is followed) is looked at just as the last was, and so is a view cleared for a new render.
        sized = getattr(self, '_sized', None)
        if not sized or abs(image.width() * sized[1] - image.height() * sized[0]) > 2 * max(sized):
            self.fit()
        self._sized = (image.width(), image.height())
        if self.image.isNull():
            # The first picture: the crest fades out over it.
            self._crest_fade = (self._crest_now(), self._crest_shown(self._crest_now()), 0.0)
            self._crest_timer.start()
        # Beauty includes camera-visible environment RGB even where coverage
        # alpha is zero. Display RGB without compositing over the widget; keep
        # the renderer output and its alpha channel untouched on disk.
        # (One that came ready to draw has no alpha, and is drawn from where it is: picture_room.)
        self.image = image if not self.paper and image.format() == QtGui.QImage.Format_RGBX8888 else image.convertToFormat(
            QtGui.QImage.Format_ARGB32 if self.paper else QtGui.QImage.Format_RGB32)
        self._single = None
        self._curved = None
        # A drag's picture that says how deep it lies and from where it was made is moved on with the camera until the next (seen_from).
        self.moving = None
        if self.image is image and getattr(image, 'depths', None) is not None and getattr(image, 'camera', None):
            from . import moved_picture
            then = moved_picture.seen(image.camera, image.width(), image.height())
            if then is not None:
                now = moved_picture.seen(self.standing, image.width(), image.height()) if self.standing else None
                self.moving = (then, now or then)
        if self.moving is None:
            self.standing = None
        self.update()

    def get_ready(self):
        """Realtime follows drags: the card's part is made with the next painting, not at a drag's first move, which it would hold up for 0.1 s."""
        if self.drawing is None and not self.readied:
            self.readied = True
            self.update()

    def _card(self):
        """The card's part, made here the first time (in native painting); RuntimeError where there is none to be had."""
        if self.drawing is None:
            from . import moved_picture
            self.drawing = moved_picture.Drawing()
        return self.drawing

    def _no_drawing(self, why):
        # (No OpenGL that does it: from now on each picture as it comes.)
        self.drawing = False
        from . import drag_timing
        drag_timing.log('a drag\'s pictures are not moved on with the camera here: %s' % why)

    def lies(self, held):
        """How deep the picture at rest that is shown lies, and the camera it was made with (render.picture_lies): a drag that begins moves it on until
        its own first picture is there."""
        if held is None or self.moving is not None or self.image.isNull():
            return
        from . import moved_picture
        then = moved_picture.seen(held[1], self.image.width(), self.image.height())
        if then is None:
            return
        self.image.depths, self.image.camera, self.image.place = held[0], held[1], None
        self.moving = (then, then)

    def seen_from(self, camera):
        """Where the camera that a drag moves is now (as a scene has it): the picture there is is shown as it is seen from there until the next
        one comes. Whether it is another view of it. Forgotten with the first picture that is not a drag's."""
        self.standing = camera
        if self.moving is None:
            return False
        from . import moved_picture
        now = moved_picture.seen(camera, self.image.width(), self.image.height())
        if now is None or now == self.moving[1]:
            return False
        self.moving = (self.moving[0], now)
        self.update()
        return True

    def _draw_moved(self, painter):
        """Draw the picture as it is seen from where the camera is now. False where it is to be drawn as it is."""
        if (self.moving is None or self.drawing is False or self.paper or self.channel != 'rgb' or abs(self.gamma - 1.0) >= 1e-6 or self.compare.mode is not None
                or not isinstance(self, QtWidgets.QOpenGLWidget)):
            return False
        depths, area, scale = self.image.depths, self.image_rect(), self.devicePixelRatioF()
        painter.beginNativePainting()
        try:
            drawing = self._card()
            if self.image.place is None:
                import ctypes
                self.image.place = ctypes.addressof(ctypes.c_char.from_buffer(self.image.bits()))
            drawing.give(self.image.cacheKey(), self.image.place, self.image.width(), self.image.height(), depths, self.image.format() == QtGui.QImage.Format_RGBX8888)
            tall = round(self.height() * scale)
            window = (round(area.x() * scale), tall - round((area.y() + area.height()) * scale), round(area.width() * scale), round(area.height() * scale))
            drawing.draw(window, self.moving[0], self.moving[1], depths.nearest)
        except Exception as exc:
            self._no_drawing(exc)
            return False
        finally:
            painter.endNativePainting()
        return True

    def clear(self):
        """Show no picture, as before the first render."""
        if not self.image.isNull():
            # The crest fades back in.
            self._crest_fade = (self._crest_now(), 0.0, 1.0)
            self._crest_timer.start()
        self.image = QtGui.QImage()
        self._single = None
        self._curved = None
        self.update()

    def looked(self):
        """The picture the view is fitted to: the window's own, or the one compared with it where that takes its place."""
        return self.compare.frame()

    def set_channel(self, channel):
        """Show all of the picture ('rgb') or one of its channels ('r', 'g', 'b') as greys."""
        self.channel = channel if channel in ('r', 'g', 'b') else 'rgb'
        self._single = None
        self.update()

    def set_gamma(self, gamma):
        """Brighten or darken the middle of the picture for looking at: above 1 lifts it, below 1 lowers it."""
        self.gamma = min(5.0, max(.1, float(gamma)))
        self._curved = None
        self._single = None
        self.update()

    def looked_at(self):
        """The picture with the viewing gamma on it."""
        if abs(self.gamma - 1.0) < 1e-6 or self.image.isNull():
            return self.image
        if self._curved is None:
            try:
                from .compare_view import curved
                self._curved = curved(self.image, self.gamma)
            except (TypeError, ValueError, RuntimeError):
                return self.image
        return self._curved[1]

    def shown(self):
        """The picture as it is drawn: itself, or the one channel asked for."""
        if self.channel == 'rgb' or self.image.isNull():
            return self.looked_at()
        if self._single is None:
            try:
                from .compare_view import single
                self._single = single(self.looked_at(), self.channel)
            except (TypeError, ValueError, RuntimeError):
                return self.looked_at()
        return self._single[1]

    def _march(self):
        """Move the dots of the region's outline on by one."""
        self._ants = (self._ants + 1) % 8
        self.update()

    def set_region(self, region, tool):
        """Show the region that is rendered, or none; and say whether a left drag draws a new one."""
        self.region = tuple(region) if region else None
        self.region_tool = bool(tool)
        marked = self.region is not None and tuple(self.region) != (0.0, 0.0, 1.0, 1.0)
        if marked and not self._ants_timer.isActive():
            self._ants_timer.start()
        elif not marked:
            self._ants_timer.stop()
        # The view stays as it is being looked at.
        self.update()

    def pixel_at(self, point):
        """The pixel of the picture under a point of the widget, from its top left, or None outside it."""
        area, image = self.image_rect(), self.looked()
        if image.isNull() or area.width() <= 0 or not area.contains(QtCore.QPointF(point)):
            return None
        width, height = self.nominal or (image.width(), image.height())
        x = int((point.x() - area.left()) / area.width() * width)
        y = int((point.y() - area.top()) / area.height() * height)
        return min(width - 1, max(0, x)), min(height - 1, max(0, y))

    def fit(self):
        """Fill the view with the picture. A region does not change how the picture is looked at: zooming in on it
        is for whoever is looking to do."""
        self.zoom = 1.0
        self.pan = QtCore.QPointF()
        self.update()

    def actual_size(self):
        image=self.looked()
        if not image.isNull():
            scale=min(self.width()/image.width(),self.height()/image.height())
            if scale>0:self.zoom=1./scale;self.pan=QtCore.QPointF();self.update()

    # Timings are in seconds. Workers move between small film tiles much faster than
    # the larger scheduling buckets change. Only fade actual reported positions.
    APPEAR=.045
    HOLD=.20
    HOLD_WORKER=.075
    FADE=.18

    def _outlines(self):
        """The outlines now being told of: the workers' own where there are any, else the tiles'."""
        return self.workers if self.show_workers and self.workers is not None else self.buckets

    def _note_outlines(self,told=None,kind='cpu'):
        """Take in what MoonRay last told of: each outline is new, or has been seen again just now. XPU2's GPU cells
        (kind 'gpu') are told of apart from the rest."""
        told=told if told is not None else self._outlines()
        if not told or not self.show_buckets:return
        generation,width,height,rectangles=told
        frame=(generation,width,height)
        if self._outline_frame!=frame:
            self._fading.clear()
            self._outline_frame=frame
        now=self._fade_clock.elapsed()/1000.
        if told is self.buckets:kind='bucket'
        hold=self.HOLD if kind=='bucket' else self.HOLD_WORKER
        for rectangle in rectangles:
            key=(width,height,rectangle,kind)
            seen=self._fading.get(key)
            # One that had begun to fade and is come back to comes up again from where it had got to.
            if seen is None or now-seen[1]>seen[2]+self.FADE:self._fading[key]=[now,now,hold]
            else:
                faded=max(0.0,now-seen[1]-seen[2])/self.FADE
                if faded>0:seen[0]=now-self.APPEAR*(1.0-faded)
                seen[1]=now;seen[2]=hold
        if len(self._fading)>4096:
            for key in sorted(self._fading,key=lambda key:self._fading[key][1])[:len(self._fading)-4096]:del self._fading[key]
        if self._fading and not self._fade_timer.isActive():self._fade_timer.start()

    def _fade_step(self):
        now=self._fade_clock.elapsed()/1000.
        if self._xpu_tiles is not None:
            self._xpu_tiles.expire(now, self.show_workers, self.isVisible())
            if not self._xpu_tiles.active():self._fade_timer.stop()
            self.update()
            return
        self._fading={key:seen for key,seen in self._fading.items() if now-seen[1]<seen[2]+self.FADE}
        if not self._fading:self._fade_timer.stop()
        self.update()

    @QtCore.Slot(object)
    def set_buckets(self,packet):
        if self._xpu_tiles is not None:
            self._fade_timer.stop()
            self._xpu_tiles=None
            self._xpu_boxes.clear()
            self.update()
        self.buckets=packet
        if packet is None:
            self._outline_frame=None
            self.workers=self.gpu_workers=None
            if self.handoff:self.handoff={};self.update()
        if packet:self.bucket_timeout.start(1500)
        else:self.bucket_timeout.stop()
        # Only what is new is taken in: while the workers' squares are shown, that is not the tiles.
        if self._outlines() is self.buckets:self._note_outlines()

    # XPU2's tiles where the GPU has handed samples on, filled half seen through until the samples are rendered:
    # orange where it deferred them to the CPU, blue where its provisional samples wait to be rendered again in full.
    HANDOFF_COLOURS={'deferred':(255,140,0,128),'provisional':(40,120,255,128)}

    def set_workers(self,packet):
        if packet and packet[0] in ('xpu','xpu_history'):
            if not self.show_buckets:return
            discrete=packet[0]=='xpu_history'
            if self._xpu_tiles is None or self._xpu_tiles.discrete!=discrete:
                from .buckets import XpuTileHistory
                # The actual packet selects the clock, even during a session restart.
                # Windows keeps the original worker and grouped-bucket timings.
                self._xpu_tiles=(XpuTileHistory(discrete=True) if discrete else
                                 XpuTileHistory(appear=.120, worker_hold=.120, bucket_hold=.700,
                                                fade=.450, occupied=True))
                self._xpu_boxes.clear()
                self.bucket_timeout.stop()
                self._fading.clear()
                self._fade_timer.stop()
                self.buckets=self.workers=self.gpu_workers=None
            now=self._fade_clock.elapsed()/1000.
            previous=self._xpu_tiles.frame
            if self._xpu_tiles.add(*packet[1:],now=now):
                if self._xpu_tiles.discrete:
                    # Clear a stale overlay if the stream ends without a final reset.
                    self.bucket_timeout.start(1500)
                elif self._xpu_tiles.active() and not self._fade_timer.isActive():
                    self._fade_timer.start()
                self.update()
            elif previous!=self._xpu_tiles.frame:
                self.update()  # Clear the previous generation even while the first update is incomplete.
            return
        if packet and packet[0] in self.HANDOFF_COLOURS:
            # Exactly what was last told: a tile not in it any more has been rendered, and goes.
            kind,(_,width,height,rectangles)=packet[0],packet[1:]
            had=kind in self.handoff
            if rectangles:self.handoff[kind]=(width,height,tuple(rectangles))
            else:self.handoff.pop(kind,None)
            if (had or rectangles) and self.show_handoff:self.update()
            return
        if packet and packet[0]=='gpu':
            # XPU2: the GPU's cells, beside the CPU's workers.
            self.gpu_workers=packet[1:]
            if self.show_workers:self._note_outlines(self.gpu_workers,'gpu')
            return
        if packet is not None and self.show_workers and self.workers is None:
            # TILES precedes WORKERS on the pipe. Drop the temporary coarse
            # outlines before painting the first worker sample.
            self._fading={k:v for k,v in self._fading.items() if k[3]!='bucket'}
        self.workers=packet
        if self._outlines() is self.workers:self._note_outlines()

    def handoff_rects(self):
        """The handed-on tiles to fill, as (colour, widget rectangles), where Show Handoff Tiles is on and the picture is
        the size they were told of."""
        if not self.show_handoff or not self.handoff:return []
        out=[]
        for kind in ('provisional','deferred'):
            told=self.handoff.get(kind)
            if not told:continue
            width,height,rectangles=told
            if not (self.image.isNull() or (self.image.width(),self.image.height())==(width,height)):continue
            scale=min(self.width()/width,self.height()/height)*self.zoom
            left=(self.width()-width*scale)/2+self.pan.x()
            top=(self.height()-height*scale)/2+self.pan.y()
            colour=QtGui.QColor(*self.HANDOFF_COLOURS[kind])
            out.extend((colour,QtCore.QRectF(left+x0*scale,top+(height-y1)*scale,(x1-x0)*scale,(y1-y0)*scale))
                       for x0,y0,x1,y1 in rectangles)
        return out

    def set_worker_overlay(self,enabled):
        if self.show_workers!=enabled:
            self.show_workers=enabled
            self._fading.clear()
            self._note_outlines()
            if enabled and self.gpu_workers:self._note_outlines(self.gpu_workers,'gpu')
            self.update()

    def set_show_handoff(self,enabled):
        """Options > Show Handoff Tiles: XPU2's hand-offs filled over the picture, or not."""
        self.show_handoff=bool(enabled)
        self.update()

    def set_show_buckets(self,enabled):
        self.show_buckets=enabled
        if not enabled:
            self._fading={}
            if self._xpu_tiles is not None:self._fade_timer.stop()
            self._xpu_tiles=None
            self._xpu_boxes.clear()
        self.update()

    def image_rect(self):
        image = self.looked()
        if image.isNull():
            return QtCore.QRectF()
        scale = min(self.width() / image.width(), self.height() / image.height()) * self.zoom
        size = QtCore.QSizeF(image.width() * scale, image.height() * scale)
        center = QtCore.QPointF(self.width() / 2, self.height() / 2) + self.pan
        return QtCore.QRectF(center - QtCore.QPointF(size.width() / 2, size.height() / 2), size)

    def paintGL(self):
        # QPainter uses Qt's OpenGL paint engine on this widget. Qt owns the
        # context and framebuffer; no dependency on Modo's external-render queue.
        painter = QtGui.QPainter(self)
        try:
            if self.readied and self.drawing is None and isinstance(self, QtWidgets.QOpenGLWidget):
                painter.beginNativePainting()
                try:
                    self._card()
                except Exception as exc:      # (whatever it is: the picture is painted all the same)
                    self._no_drawing(exc)
                finally:
                    painter.endNativePainting()
            if self.paper:
                # The draft's paper is the frame the camera renders, and no more: what of the view lies outside the
                # frame is black, so that where the picture ends is plain to see.
                painter.fillRect(self.rect(), QtGui.QColor('#000000'))
                frame = self.image_rect()
                if not frame.isEmpty():
                    paper = QtGui.QLinearGradient(0, frame.top(), 0, frame.bottom())
                    paper.setColorAt(0.0, QtGui.QColor(self.paper[0]))
                    paper.setColorAt(1.0, QtGui.QColor(self.paper[1]))
                    painter.fillRect(frame, paper)
            else:
                painter.fillRect(self.rect(), QtGui.QColor('#191b20'))
            comparing = self.compare.mode is not None
            if self.looked().isNull():
                # No picture yet: MoonRay's crest, half seen through, which a click on the view starts a render from. It
                # stays while a first render is on its way: how that is going is for the status line below to say.
                # Words take its place only where the crest cannot be drawn.
                from . import crest
                now = self._crest_now()
                if not crest.draw(painter, QtCore.QRectF(self.rect()), opacity=.5 * self._crest_shown(now), pose=self._crest_pose(now)):
                    painter.setPen(QtGui.QColor('#b9bec9'))
                    painter.drawText(self.rect(), QtCore.Qt.AlignCenter, 'Click here to render the scene.')
            else:
                painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
                if comparing:
                    self.compare.paint(painter)
                elif not self._draw_moved(painter):
                    painter.drawImage(self.image_rect(), self.shown())
                if self.overlay is not None and not self.overlay.isNull() and not comparing:
                    painter.drawImage(self.image_rect(), self.overlay)
                if self._crest_fade is not None and self._crest_fade[2] <= 0.0 and not comparing:
                    # The crest fading out over the first picture.
                    from . import crest
                    now = self._crest_now()
                    shown = self._crest_shown(now)
                    if shown > 0.0:
                        crest.draw(painter, QtCore.QRectF(self.rect()), opacity=.5 * shown, pose=self._crest_pose(now))
                area = self.image_rect()
                box = None
                if self._drawing is not None:
                    box = QtCore.QRectF(QtCore.QPointF(self._drawing[0]), QtCore.QPointF(self._drawing[1])).normalized()
                elif self.region is not None and tuple(self.region) != (0.0, 0.0, 1.0, 1.0):
                    left, top, right, bottom = self.region
                    box = QtCore.QRectF(area.left() + left * area.width(), area.top() + top * area.height(), (right - left) * area.width(), (bottom - top) * area.height())
                if box is not None:
                    # The region: a dotted outline whose dots move round it, light on dark so that it shows over
                    # any picture. While it is being dragged out the dots stand still.
                    painter.setBrush(QtCore.Qt.NoBrush)
                    under = QtGui.QPen(QtGui.QColor('#101010'))
                    under.setWidthF(1.0)
                    painter.setPen(under)
                    painter.drawRect(box)
                    pen = QtGui.QPen(QtGui.QColor('#ffffff'))
                    pen.setWidthF(1.0)
                    pen.setDashPattern([4, 4])
                    pen.setDashOffset(0 if self._drawing is not None else -self._ants)
                    painter.setPen(pen)
                    painter.drawRect(box)
                    if self._drawing is not None and area.width() > 0:
                        # How many pixels of the picture the rectangle takes in, written by the pointer.
                        kept = box.intersected(area)
                        width, height = self.nominal or (self.image.width(), self.image.height())
                        text = '%d x %d' % (round(kept.width() / area.width() * width), round(kept.height() / area.height() * height))
                        at = QtCore.QPointF(self._drawing[1]) + QtCore.QPointF(14, 18)
                        plate = QtCore.QRectF(painter.fontMetrics().boundingRect(text)).adjusted(-5, -3, 5, 3)
                        plate.moveTopLeft(QtCore.QPointF(min(at.x(), self.width() - plate.width() - 2), min(at.y(), self.height() - plate.height() - 2)))
                        painter.fillRect(plate, QtGui.QColor(0, 0, 0, 190))
                        painter.setPen(QtGui.QColor(255, 255, 255))
                        painter.drawText(plate, QtCore.Qt.AlignCenter, text)
            if self.compare.own():
                painter.save()
                # (Beside another picture, over the window's own alone.)
                if comparing:self.compare.clip(painter,'b')
                # XPU2's tiles where the GPU has handed samples on, half seen through, under the outlines.
                for colour,box in self.handoff_rects():painter.fillRect(box,colour)
                if self.show_buckets and (self._xpu_tiles is not None or self._fading):
                    self._paint_outlines(painter)
                painter.restore()
            if comparing:
                self.compare.paint_over(painter)
            elif self.transform is not None:
                self.transform.paint(painter)
            if self.outline is not None:
                self.outline.paint(painter)
        finally:
            painter.end()

    def _paint_xpu_tiles(self, painter):
        history = self._xpu_tiles
        _, width, height = history.frame
        if not self.image.isNull() and (self.image.width(), self.image.height()) != (width, height):
            return
        # Work in physical pixels. Two touching squares must use the same grid
        # line, even with fractional pan, zoom or Windows display scaling.
        dpr = painter.device().devicePixelRatioF()
        scale = min(self.width()/width, self.height()/height)*self.zoom*dpr
        left = (self.width()*dpr-width*scale)/2 + self.pan.x()*dpr
        top = (self.height()*dpr-height*scale)/2 + self.pan.y()*dpr
        projection = (width, height, scale, left, top)
        previous = self._xpu_boxes if projection == self._xpu_projection else {}
        self._xpu_projection = projection
        self._xpu_boxes = {}
        vw, vh = round(self.width()*dpr), round(self.height()*dpr)
        x0, y0, xmax, ymax = vw, vh, -1, -1
        groups = []
        for light, tiles in sorted(history.outlines(self.show_workers, self._fade_clock.elapsed()/1000.)):
            boxes = []
            for tile in tiles:
                geometry = previous.get(tile)
                if geometry is None:
                    x, y, x1, y1 = tile
                    l, r = round(left+x*scale), round(left+x1*scale)
                    t, b = round(top+(height-y1)*scale), round(top+(height-y)*scale)
                    # A one-pixel Qt pen covers both endpoints. Only the outer
                    # film boundaries need to move inside the image.
                    if x1 == width and r > l: r -= 1
                    if y == 0 and b > t: b -= 1
                    geometry = (l, t, r, b, QtCore.QRect(l, t, r-l, b-t))
                self._xpu_boxes[tile] = geometry
                l, t, r, b, box = geometry
                if r < 0 or b < 0 or l >= vw or t >= vh:
                    continue
                # Bound the temporary layer without allocating Qt rectangles
                # for clipping on every fade tick.
                if l < x0: x0 = l
                if t < y0: y0 = t
                if r > xmax: xmax = r
                if b > ymax: ymax = b
                boxes.append(box)
            if boxes:
                groups.append((light, boxes))
        if not groups:
            return

        # Replace dimmer edges with brighter ones in a transparent layer.
        # Composite just once so adjacent edges and four-way corners never
        # accumulate opacity. A cosmetic pen stays one pixel wide at every zoom.
        x0, y0 = max(0, x0), max(0, y0)
        layer = QtGui.QImage(min(vw, xmax+1)-x0, min(vh, ymax+1)-y0,
                             QtGui.QImage.Format_ARGB32_Premultiplied)
        layer.fill(QtCore.Qt.transparent)
        grid = QtGui.QPainter(layer)
        try:
            grid.translate(-x0, -y0)
            grid.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
            grid.setBrush(QtCore.Qt.NoBrush)
            for light, boxes in groups:
                color = QtGui.QColor('#a9cdf2')
                color.setAlpha(light)
                grid.setPen(QtGui.QPen(color, 0))
                grid.drawRects(boxes)
        finally:
            grid.end()
        layer.setDevicePixelRatio(dpr)
        painter.save()
        try:
            painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, False)
            painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
            painter.drawImage(QtCore.QPointF(x0/dpr, y0/dpr), layer)
        finally:
            painter.restore()

    def _paint_outlines(self,painter):
        if self._xpu_tiles is not None:
            self._paint_xpu_tiles(painter)
            return
        # A sample's tiles share one age. Draw those rectangles in one Qt call.
        now=self._fade_clock.elapsed()/1000.
        groups={}
        image_size=None if self.image.isNull() else (self.image.width(),self.image.height())
        for (width,height,rect,kind),(first,last,hold) in self._fading.items():
            if image_size and image_size!=(width,height):continue
            strength=min(1.,(now-first)/self.APPEAR,1.-(now-last-hold)/self.FADE)
            if strength<=0:continue
            # Ease both ends. Backdating first on a revisit keeps opacity continuous.
            alpha=round(255*strength*strength*(3.-2.*strength))
            if alpha:groups.setdefault((width,height,kind,alpha),[]).append(rect)
        painter.setBrush(QtCore.Qt.NoBrush)
        for (width,height,kind,alpha),rectangles in groups.items():
            scale=min(self.width()/width,self.height()/height)*self.zoom
            left=(self.width()-width*scale)/2+self.pan.x()
            top=(self.height()-height*scale)/2+self.pan.y()
            colour=QtGui.QColor('#bfaef5' if kind=='gpu' else '#a9cdf2')
            colour.setAlpha(alpha)
            painter.setPen(QtGui.QPen(colour))
            painter.drawRects([QtCore.QRectF(left+x0*scale,top+(height-y1)*scale,(x1-x0)*scale,(y1-y0)*scale)
                               for x0,y0,x1,y1 in rectangles])

    def wheelEvent(self, event):
        if self.looked().isNull():
            return
        old = self.zoom
        self.zoom = max(.1, min(32.0, old * 1.2 ** (event.angleDelta().y() / 120.0)))
        anchor = QtCore.QPointF(event.pos()) - QtCore.QPointF(self.width() / 2, self.height() / 2)
        self.pan = anchor - (anchor - self.pan) * (self.zoom / old)
        self.update()
        if self._told_at is not None:
            self.tell(event.pos())
        event.accept()

    def rest(self):
        """The pointer as it is while nothing is dragged: a cross where the point under it matters, with the Focus tool (aiming) and
        over a picture of the Diagnostics, whose note goes with it (tell); else the usual one."""
        if self._drag is not None or self._drawing is not None:
            return
        if self.aiming or self.compare.diagnostic is not None:
            self.setCursor(QtCore.Qt.CrossCursor)
        else:
            self.unsetCursor()
        if self._told_at is not None:
            self.tell(self._told_at)

    def tell(self, point):
        """What a picture of the Diagnostics says of the place under the pointer, in a note beside it, as the Focus tool's distance;
        point None: no longer."""
        found = self.pixel_at(point) if point is not None and self.compare.diagnostic is not None and not self.aiming else None
        words = self.compare.told(*found) if found is not None else None
        if words:
            # (Qt leaves a note where it is while its words stay the same and its place is inside the part of the window it is said
            # to be for: given one outside the window, it goes with the pointer.)
            QtWidgets.QToolTip.showText(self.mapToGlobal(point + QtCore.QPoint(18, 18)), words, self, QtCore.QRect(-9, -9, 1, 1))
        elif self._told_at is not None:
            QtWidgets.QToolTip.hideText()
        self._told_at = point if words else None

    def mousePressEvent(self, event):
        if self.looked().isNull() and not self.buckets and event.button()==QtCore.Qt.LeftButton:
            self.start_requested.emit();event.accept();return
        if self.compare.press(event):
            event.accept();return
        if self.region_tool and event.button() == QtCore.Qt.LeftButton and not self.image.isNull():
            # With the region tool on, the left button draws the region; the middle one still moves the picture.
            self._drawing = (event.pos(), event.pos())
            self.setCursor(QtCore.Qt.CrossCursor)
            event.accept()
            return
        if event.button() in (QtCore.Qt.LeftButton, QtCore.Qt.MiddleButton):
            self._drag = event.pos()
            self._press = event.pos() if event.button() == QtCore.Qt.LeftButton else None
            # A click that selects points (the user, 2026-12-18: an index pointer, not a grabbing hand, for Camera
            # Navigation in RT); a pan grabs.
            pointing = self._press is not None and self.click_selects
            self.setCursor(QtCore.Qt.PointingHandCursor if pointing else QtCore.Qt.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drawing is not None:
            self._drawing = (self._drawing[0], event.pos())
            self.update()
            return
        held = self.compare.move(event)
        found = self.pixel_at(event.pos())
        self.hovered.emit(*(found or (-1, -1)))
        self.tell(event.pos() if event.buttons() == QtCore.Qt.NoButton else None)
        if held:
            return
        if self._drag is not None:
            if (self._press is not None and self.click_selects and (event.pos() - self._press).manhattanLength() > CLICK_PIXELS
                    and self.cursor().shape() == QtCore.Qt.PointingHandCursor):
                # Moved too far to be a click: a pan, which grabs.
                self.setCursor(QtCore.Qt.ClosedHandCursor)
            self.pan += QtCore.QPointF(event.pos() - self._drag)
            self._drag = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        if self._drawing is not None:
            # The rectangle ends where the button came up.
            area, drawn = self.image_rect(), QtCore.QRectF(QtCore.QPointF(self._drawing[0]), QtCore.QPointF(event.pos())).normalized()
            self._drawing = None
            self.rest()
            kept = drawn.intersected(area)
            # A click, or a rectangle too small to be meant, is no region.
            if area.width() > 0 and kept.width() >= 4 and kept.height() >= 4:
                self.region_drawn.emit((kept.left() - area.left()) / area.width(), (kept.top() - area.top()) / area.height(),
                                       (kept.right() - area.left()) / area.width(), (kept.bottom() - area.top()) / area.height())
            self.update()
            return
        if self.compare.release(event):
            return
        # A press and release with the picture hardly moved is a click on the pixel under it.
        if self._press is not None and event.button() == QtCore.Qt.LeftButton and (event.pos() - self._press).manhattanLength() < 4:
            found = self.pixel_at(event.pos())
            if found is not None:
                self.clicked.emit(found[0], found[1], int(event.modifiers()))
        self._press = None
        self._drag = None
        self.rest()

    def set_overlay(self, image):
        """Lay a picture over the render, at its size, or take it away with None."""
        self.overlay = image
        self.update()

    def leaveEvent(self, event):
        self.hovered.emit(-1, -1)
        self.tell(None)

    def mouseDoubleClickEvent(self, event):
        if self.region_tool and event.button() == QtCore.Qt.LeftButton:
            return
        self._drag = None
        self.rest()
        self.fit()


class Preview(_PreviewBody,QtWidgets.QOpenGLWidget):
    start_requested=QtCore.Signal()
    region_drawn=QtCore.Signal(float,float,float,float)
    hovered=QtCore.Signal(int,int)
    clicked=QtCore.Signal(int,int,int)

    def initializeGL(self):
        # (Another window, another context: what was made in the last one is gone with it.)
        self.drawing=None


class SoftwarePreview(_PreviewBody,QtWidgets.QWidget):
    """Embedded graph thumbnails need no additional OpenGL context in Modo."""
    start_requested=QtCore.Signal()
    region_drawn=QtCore.Signal(float,float,float,float)
    hovered=QtCore.Signal(int,int)
    clicked=QtCore.Signal(int,int,int)

    def paintEvent(self,event):
        self.paintGL()
