# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The MoonRay preview window: the image, and what is used while looking at it.

Render settings live on the scene's Render item and are edited in its MoonRay properties
(scene_settings.py); what the window remembers about previewing on this machine is in
preferences.py; output renders, exports and the scene dialogs are in panel_tools.py.
"""
from PySide2 import QtCore, QtGui, QtWidgets
from . import editor_style, host, options, properties, scene_settings
import functools
import html
import math
import lx
from .render import Renderer
from .viewer import Preview
from .preferences import Preferences, moonlightipr_render_samples
from .panel_tools import Tools

# Camera Navigation in RT: at most one camera step (an undoable command, which RT follows) every so many milliseconds of a
# drag; the last of a drag is always sent (panel._navigation_event).
NAVIGATION_STEP_MS = 30
# The preview's camera list shows the render camera in this yellow (panel._camera_colour).
RENDER_CAMERA_YELLOW = '#f2d24b'

RENDER_TIP = ('Render the current scene. The previous image stays until its replacement is ready. The first render after RT goes on from what RT has '
              'read of the scene and starts sooner; press Render once more to have the scene read anew.')
STOP_TIP = 'Stop the render in progress and stop following scene changes.'
PAUSE_TIP = 'Pause the render: it is saved where it stands, and Continue takes it up from there.'
# Every word the Render button says, its width set from the longest so that it keeps one width whatever it says; the
# RT button is as wide.
START_WORDS = ('Render', 'Continue', 'Stop', 'Pause', 'Stopping', 'Pausing', 'RT On', 'RT Off')


def pauses(engine, xpu2, safe, realtime=False, draft=False, output=False):
    """Whether the Render button pauses a render rather than stopping it: a preview XPU2 renders under Safe Denoising
    saves where a stop leaves it, and Continue takes it up from there. MoonRay's own renders, MoonLightIPR's, realtime,
    a draft and a render to files are stopped, as before."""
    return bool(engine == 'moonray' and xpu2 and safe and not (realtime or draft or output))


def start_word(active, again, pausing=False):
    """What the Render button says, which is what pressing it does: Pause or Stop while a render runs, Continue for a
    stopped render kept to be taken up again, else Render."""
    return ('Pause' if pausing else 'Stop') if active else 'Continue' if again else 'Render'


# What the status says while Modo's thread reads the whole scene, Modo held meanwhile (Render, and realtime alike).
READING = "Reading Modo's scene graph..."
# The preview engine last chosen in this run of Modo: a preview window made anew (a workspace switched to) opens on it.
CHOSEN_ENGINE = [None]
# The Denoisers of Render Settings by name, for what Safe Denoising says it denoises with (denoising.ENGINES).
DENOISER_NAMES = {'optix': 'OptiX', 'oidn_cpu': 'Open Image Denoise'}
# Always offered in the buffer list; choosing one adds the output to the scene if it lacks it.
CRYPTOMATTES = (('object', 'Cryptomatte: Objects'), ('material', 'Cryptomatte: Materials'))
NO_COMPOSITE = "Open the scene's compositor (Options > Compositor) and build a non-default node network."


# The Notices button when there is something to read: a background and the colour of its words.
# The tallest the notices open to, in pixels; less where their text takes less.
NOTICES_TALLEST=150
NOTICE_STYLE = 'QToolButton{background-color:%s;color:%s;border-radius:3px;padding:1px 6px;}'
# Words that make a notice an error and not a remark.
NOTICE_ERRORS = ('error', 'failed', 'could not', 'cannot', 'unavailable', 'unsupported', 'missing', 'not found', 'invalid')


def notice_is_error(message):
    lowered = str(message).lower()
    return any(word in lowered for word in NOTICE_ERRORS)


def scene_display(stored):
    from .display import values
    return values(stored['display'])


# How long the scene's time must stand still before a preview that follows the scene renders it: longer than the gap
# between two frames of an animation played slowly.
PLAYBACK_REST=0.35
# The most pixels a draft is drawn at. A picture is handed over as twelve bytes a pixel, in at most 64 MB.
DRAFT_MOST=4500000
# How long Modo's thread is left alone after an update of a followed scene, in lengths of that update.
LIVE_REST=2.0
# How long after the scene was read its files are looked at (_assets_signed), in seconds: when it has gone to the renderer.
ASSETS_AFTER=.6
# How often a drag that XPU2 RT follows is looked at, in milliseconds (Panel._look_every).
DRAG_LOOK_MS=30
# How long before the renderer is done with its step a drag is looked at anew, in seconds: as good as now; and where the next chance comes only once Modo has
# taken up another move of the mouse and drawn its view for it (_mouse_moved).
ALMOST,FIRST=.004,.020
# How long the pictures of something new are looked for in a window of their own at most, in seconds (_shown_beside).
BESIDE_MOST=6.0
# How long the release of a pull whose only step is on its way to the screen waits for that one at most, in seconds (_step_awaited).
ONLY_STEP=.4
# The longest reading (seconds) a value pulled in MoonLightIPR is followed with, where its material cannot be read alone.
PULL_READ=0.4
# What marks a scene sent as a step of a drag (MoonLightIPR's _drag, XPU2 RT's _xpu2_drag and _camera_delta): left out of
# the scene kept as the one sent (_kept_capture), from which later scenes are made. So is _moved_alone's: the camera alone
# moved, at rest (camera_text).
# What is found out for a pull that may come (_pull_ready) takes Modo's thread no longer at a look, but for a piece of it that does.
READY_MOST=.004
DRAG_MARKS=('_drag','_xpu2_drag','_camera_delta','_moved_alone')
# Where _capture_key names the engine: two readings that differ in it alone may be one (_read_alike).
KEY_ENGINE=3
# (Kept at twice an update for XPU2 RT's camera steps too, and the ticks at 60 ms through a drag: on the Christmas Tree,
# 2026-12-14, a rest of one update sent steps 0.1 s apart, not 0.13, but Modo's thread, which draws the pictures, showed
# half as many; ticks every 16 ms showed no more pictures than every 60.)
# Whether MoonLightIPR follows a drag that only moves things (the camera, a viewport looking through it, items' places)
# step by step is the Preview preference Follow drags (moonlightipr/follow_drags, _ipr_drags), off by default: a drag is
# rendered once the mouse is let go. Followed from 2026-11-06 and switched off as a heavy scene's viewport lagged behind
# (a car, 40 of 100 moves made, 85 not followed); an option since 2026-11-17, each step held at its first sample
# (render.DRAG_SAMPLES): the session renders one sample of a step, shows it and waits for the next, where it used to
# sample on and send up to 30 pictures a second for Modo to show; let go, the scene is sampled to the end. Sampling on
# during a drag, and one sample a pixel drawn again and again while the mouse is held, both tried 2026-11-17, were
# slower and noisier. The drag report (_drag_note) says what each followed drag came to.


class ElidedLabel(QtWidgets.QLabel):
    """A line of words as wide as they are where there is room, and cut short with an ellipsis where there is not: the
    window may be narrower than the picture's details."""

    def minimumSizeHint(self):
        return QtCore.QSize(min(60, super().minimumSizeHint().width()), super().minimumSizeHint().height())

    def paintEvent(self, event):
        text = self.text()
        shown = self.fontMetrics().elidedText(text, QtCore.Qt.ElideRight, self.contentsRect().width())
        if shown == text:
            return super().paintEvent(event)
        painter = QtGui.QPainter(self)
        painter.setPen(self.palette().color(QtGui.QPalette.Disabled if not self.isEnabled() else QtGui.QPalette.Active,
                                            QtGui.QPalette.WindowText))
        painter.drawText(self.contentsRect(), int(self.alignment()) | QtCore.Qt.AlignVCenter, shown)


class CameraEntries(QtWidgets.QStyledItemDelegate):
    """The camera list's entries, drawn as items each in its own colour (the render camera's yellow), with room around
    their words as a menu's entries have. Drawn as plain items they had 4 pixels from the list's edge (the user,
    2026-12-18: the text looked flanked against the edges)."""
    ROOM_ACROSS, ROOM_DOWN = 10, 4

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QtCore.QSize(size.width() + 2 * self.ROOM_ACROSS, size.height() + 2 * self.ROOM_DOWN)

    def paint(self, painter, option, index):
        # The row's ground (and its highlight) across the whole width, its words drawn in from the edges.
        shown = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(shown, index)
        words, shown.text = shown.text, ''
        widget = shown.widget
        style = widget.style() if widget is not None else QtWidgets.QApplication.style()
        style.drawControl(QtWidgets.QStyle.CE_ItemViewItem, shown, painter, widget)
        chosen = bool(shown.state & QtWidgets.QStyle.State_Selected)
        painter.save()
        painter.setFont(shown.font)
        painter.setPen(shown.palette.color(QtGui.QPalette.HighlightedText if chosen else QtGui.QPalette.Text))
        room = shown.rect.adjusted(self.ROOM_ACROSS, 0, -self.ROOM_ACROSS, 0)
        painter.drawText(room, int(QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft),
                         shown.fontMetrics.elidedText(words, QtCore.Qt.ElideRight, room.width()))
        painter.restore()


class CameraList(QtWidgets.QComboBox):
    """The preview's camera list: as wide as its longest entry, with room beside the arrow, where the window has room for
    it, and narrower where it has not (the whole name in its tip). Sized as Qt first saw it, before the scene's cameras
    were listed, it cut "dwPerspectiveCamera: Camera_Studio Original" short at "Camera_Stu" against its arrow with the
    row's room to spare (the user, 2026-12-18: "fix the camera list width")."""
    ROOM = 12
    NARROWEST = 140

    def __init__(self, *args):
        super().__init__(*args)
        self.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)

    def sizeHint(self):
        size = super().sizeHint()
        return QtCore.QSize(size.width() + self.ROOM, size.height())

    def minimumSizeHint(self):
        size = super().minimumSizeHint()
        return QtCore.QSize(min(size.width(), self.NARROWEST), size.height())


def _camera_record_alone(fast, kept):
    """Whether a step's MoonRay items differ from the scene sent last only by the record of the camera rendered through:
    a MoonRay camera item (a dwPerspectiveCamera chosen in the preview's camera list) stands in the scene's entities as
    well as its camera, and its move gives it a new record there (incremental.move_only). Taken for a move of other
    MoonRay items, every step of navigating through it was rendered by XPU2 whole, each abandoning the one before: no
    picture until the release, where the render camera's steps went to Rhea as the camera's place alone (the user,
    2026-12-18: "Rhea cam nav is very sluggish"; his preview looked through such a camera)."""
    identity = (fast.get('camera') or {}).get('identity')
    new, old = fast.get('entities') or [], kept.get('entities') or []
    if not identity or len(new) != len(old):
        return False
    return all(a is b or (a.get('identity') == identity and b.get('identity') == identity) for a, b in zip(new, old))


def _camera_alone(fast, kept):
    """Whether a drag's step (incremental.move_only) differs from the scene sent last by where the camera stands alone."""
    return (fast.get('camera') is not kept.get('camera') and
            all(fast.get(part) is kept.get(part) or (part == 'entities' and _camera_record_alone(fast, kept))
                for part in set(fast) | set(kept) if part != 'camera'))


# The preview windows open, each added as it is made and taken out as it is put away (dispose). Asked for in place of
# QApplication.allWidgets(): looking through every widget gave each of Modo's a Python wrapper, and Modo then crashed as
# it quit (0xC0000005 in its Python plug-in's clean-up, tools/probe_quit_preview.py 'allwidgets').
PANELS = []


def live_panels():
    """The preview windows open and not put away."""
    from shiboken2 import isValid
    PANELS[:] = [panel for panel in PANELS if isValid(panel) and not panel.disposed]
    return list(PANELS)


class Panel(Tools, QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.disposed = False
        PANELS.append(self)
        self.preferences = Preferences()
        self.settings = self.preferences.store
        self.renderer = Renderer(self)
        from .changes import Changes
        self.changes=Changes();self.changes.heard=self._edit_heard;self.changes.came=self._look_added;self._geometry_cache=None;self._last_time=None;self._live_settings=None;self._asset_signature=[];self._asset_scene={};self._last_full_capture=0
        self.last_digest = None
        self._rendered_scene=None
        self._pending_preview=False
        self._surroundings=None
        self._rendering=False
        # IPR is a choice of how Render behaves; following is Render having been pressed with it on.
        self._following=False
        # The meshes a drag was found to give another shape, by what it moves (_draft_tick, _live_tick).
        self._drag_reshaped={}
        self._scene_id=None
        self._shown=None
        self._asset_check_time=0
        self._ipr_refine_scene=None
        self.disposed = False
        self.sequence = None
        self.release_timer=QtCore.QTimer(self);self.release_timer.setSingleShot(True);self.release_timer.setInterval(80)
        self.release_timer.timeout.connect(self._out_of_commands(self._after_drag))
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._out_of_commands(self._live_tick))
        self._look_now=self._out_of_commands(self._look_at_once);self._look_added_now=self._out_of_commands(self._look_at_added)
        self._look_timer=self._shot(self._look_now)
        self.refine_timer=QtCore.QTimer(self);self.refine_timer.setSingleShot(True);self.refine_timer.setInterval(750)
        self.refine_timer.timeout.connect(self._out_of_commands(self._refine_ipr))
        # MoonLightIPR's meshes cut finer once the scene has been left alone this long (moonlightipr_detail).
        self.detail_timer=QtCore.QTimer(self);self.detail_timer.setSingleShot(True);self.detail_timer.setInterval(1000)
        self.detail_timer.timeout.connect(self._out_of_commands(self._refine_detail))
        # Alt+click in the preview window and in Modo's 3D view alike (the user, 2026-12-15: "it should work both ways",
        # "in preview window and modo's 3d view"): a picture held at its first samples refined (_poll_alt_click). Nothing
        # is looked at while none is held.
        self.alt_click_timer=QtCore.QTimer(self);self.alt_click_timer.setInterval(16)
        self.alt_click_timer.timeout.connect(self._poll_alt_click);self.alt_click_timer.start()
        self.alt_click_timer.timeout.connect(self._poll_press)
        # Turns between two moves of the mouse, where Modo is so busy with a drag that no timer comes round.
        from .drag_turns import Turns
        from .deferred_meshops import passed_over
        from . import drag_timing
        self.turns=Turns(self,busy=host.command_running,moved=self._mouse_moved,over=passed_over,apart=lambda seconds:drag_timing.add('move',seconds))
        self._move_waits=False;self._move_done=self._out_of_commands(self._look_after_a_move);self._move_timer=self._shot(self._move_done)
        # A joint is being pulled in Modo's own view, and the preview waits for it to be let go (_live_tick).
        self.left_to_modo=False
        self._due_by=ALMOST
        self.display_timer=QtCore.QTimer(self);self.display_timer.setSingleShot(True);self.display_timer.setInterval(200)
        self.display_timer.timeout.connect(self._out_of_commands(self._commit_exposure))
        self.preview_timer=QtCore.QTimer(self);self.preview_timer.setSingleShot(True);self.preview_timer.setInterval(150)
        self.preview_timer.timeout.connect(self._out_of_commands(lambda:self._preview_changed(0)))
        # Fit to window: a resize of the preview window followed once it has stopped (_fit_resized).
        self.fit_timer=QtCore.QTimer(self);self.fit_timer.setSingleShot(True);self.fit_timer.setInterval(400)
        self.fit_timer.timeout.connect(self._out_of_commands(self._fit_resized))
        # Draft follows the scene by itself, whatever the engine and whether or not realtime is on: its outlines cost
        # next to nothing. This looks, thirty times a second, for something to redraw them for, and finds it at once
        # where Modo has told of nothing: only then is the scene looked into.
        self.draft_timer=QtCore.QTimer(self);self.draft_timer.setInterval(33)
        self.draft_timer.timeout.connect(self._out_of_commands(self._draft_tick))
        self.poll_timer=QtCore.QTimer(self);self.poll_timer.setInterval(500)
        self.poll_timer.timeout.connect(self._out_of_commands(self._poll))

        layout = QtWidgets.QVBoxLayout(self);layout.setContentsMargins(4,4,4,4);layout.setSpacing(3)
        layout.addLayout(self._toolbar())
        self.preview = Preview()
        from .live_window import Live
        self.preview.live = Live(self.preview)
        # When a followed drag is looked at next (drag_pace).
        from .drag_pace import Pace
        self.pace=Pace();self._look_waits=None
        # A line at the foot of the picture, in the middle, for a mode worth knowing of. It takes no clicks: they go
        # to the picture.
        self.hud=QtWidgets.QLabel(self.preview)
        self.hud.setStyleSheet('QLabel{color:#f2e3c4;background-color:rgba(20,22,26,170);border-radius:3px;padding:3px 7px;font-weight:bold;}')
        self.hud.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents);self.hud.hide()
        # The memory the renderer, the machine and the graphics card have, at the bottom right of the picture as the
        # HUD's lines are, while Preview Preferences says (Memory in the picture). Its tip says it in full.
        from .memory_meter import MemoryMeter
        self.memory_meter=MemoryMeter(self._renderer_processes,self.preview,on=lambda:bool(self.preferences.get('memory_hud')),
                                      placed=self._meter_place)
        self.memory_meter.setStyleSheet('QLabel{color:#d8d2c4;background-color:rgba(20,22,26,150);border-radius:3px;padding:2px 6px;}'
                                        'QLabel:disabled{color:#a8a397;}')
        self.preview.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.preview.customContextMenuRequested.connect(lambda point:self._image_menu(point).exec_(self.preview.mapToGlobal(point)))
        self.preview.installEventFilter(self)
        # The picture takes the keyboard when clicked (Shift+A with Camera Navigation in RT: _fit_selected).
        self.preview.setFocusPolicy(QtCore.Qt.ClickFocus)
        self.preview.start_requested.connect(self.start_render)
        self.preview.region_drawn.connect(self._region_drawn)
        self.preview.hovered.connect(self._probe)
        # Over a Cryptomatte buffer: the name under the pointer, and a click picks (cryptomatte_pick).
        self._crypto_picked={};self._crypto_point=None
        self.crypto_timer=QtCore.QTimer(self);self.crypto_timer.setSingleShot(True);self.crypto_timer.setInterval(90)
        self.crypto_timer.timeout.connect(self._crypto_hover)
        self.preview.hovered.connect(self._crypto_hovered)
        self.preview.clicked.connect(self._crypto_clicked)
        self.preview.set_gamma(self.preferences.get('display_gamma'))
        self.preview.set_worker_overlay(self.preferences.get('worker_tiles'))
        self.preview.set_show_buckets(self.preferences.get('show_buckets'))
        self.preview.set_show_handoff(self.preferences.get('handoff_tiles'))
        # The renders kept, and two of them compared: what they differ in at the right of the picture, the strip under it.
        from .takes_view import Board,SPACING
        self.takes=Board(self)
        # Modo's transform tools over the picture: the handles of the one that is on, for the items selected.
        from .transform_tool import TransformTool
        self.transform_tool=TransformTool(self)
        middle=QtWidgets.QHBoxLayout();middle.setContentsMargins(0,0,0,0);middle.setSpacing(SPACING)
        middle.addWidget(self.preview,1);middle.addWidget(self.takes.differences)
        layout.addLayout(middle,1)
        self.render_progress=QtWidgets.QProgressBar()
        self.render_progress.setRange(0,100);self.render_progress.setValue(0)
        self.render_progress.setTextVisible(False);self.render_progress.setFixedHeight(4)
        layout.addWidget(self.render_progress)
        layout.addWidget(self.takes.strip)
        self.takes_button.setChecked(bool(self.preferences.get('takes/open')))
        layout.addLayout(self._status_line())
        self.warnings=QtWidgets.QPlainTextEdit();self.warnings.setReadOnly(True);self.warnings.hide()
        self.warnings.setPlaceholderText('What the renderer could not carry over from the scene is listed here after a render.')
        # As tall as its text and two lines more, up to NOTICES_TALLEST: refitted as the text or its wrapping changes.
        self.warnings.document().documentLayout().documentSizeChanged.connect(lambda size:self._fit_notices())
        self._fit_notices()
        layout.addWidget(self.warnings)

        for session in (self.renderer.session,self.renderer.moonlightipr):
            session.acknowledged.connect(self._renderer_took);session.taken.connect(self._renderer_took);session.stepped.connect(self._renderer_over)
        self.renderer.buckets.connect(self.preview.set_buckets)
        self.renderer.workers.connect(self.preview.set_workers)
        self.renderer.progress.connect(self._render_progress)
        self.renderer.status.connect(self._renderer_status)
        self.renderer.failed.connect(self._failed)
        self.renderer.xpu2_fell_back.connect(self._xpu2_fell_back)
        self.renderer.image_ready.connect(self._image)
        self.renderer.image_object.connect(self._image)
        self.renderer.finished.connect(self._finished)
        self.renderer.stopped.connect(self._stopped_plain)
        self.renderer.kept.connect(self._kept)
        # Another scene current in Modo: the renderers kept for the last one are ended (Renderer._scene_switched), but
        # not under an animation or playblast of the window's own, which go on.
        self.renderer.scene_left.connect(self._scene_left)
        self.renderer.output_elsewhere=lambda:self.sequence is not None and self.sequence.running
        self.renderer.texture_demand.connect(self._texture_demand)
        self.renderer.settled_clean.connect(self._smart_settled)
        self.renderer.notices.connect(self._engine_notices)
        self.renderer.picture_memory.connect(self._picture_memory)
        self._engine_changed(0)
        self._poll()
        self.buffer.setCurrentIndex(max(0,self.buffer.findData(self._settings_values_stored().get('preview_buffer','beauty'))))
        self.buffer.currentIndexChanged.connect(self._buffer_changed)
        # What the user last chose from the list themselves, as against what the panel showed for them.
        self._buffer_picked=None
        self.buffer.activated.connect(lambda index:setattr(self,'_buffer_picked',self.buffer.itemData(index)))
        self._limit_buffers()
        self.preview_engine.currentIndexChanged.connect(self._engine_changed)
        self.preview_engine.currentIndexChanged.connect(self._preview_changed)
        self.ipr_mode.toggled.connect(self._ipr_changed)
        self.poll_timer.start()
        # Where the preferences ask for it, a preview starts as the window opens.
        # The window opens showing the crest and renders nothing, whatever engine it opens on, unless Preferences
        # says to render on opening. A realtime engine is switched on with its button, never by being chosen.
        if self.preferences.get('render_on_open'):QtCore.QTimer.singleShot(800,lambda:None if self.disposed or self._rendering or self._following else self.start_render())
        self._set_rendering(self._rendering)
        # What the first preview asks of the machine, asked now, away from Modo's thread.
        from . import first_start
        first_start.ahead(self.runtime_path())
        # And whether the last install left a file of another version behind (_watch_files).
        from . import install_audit
        # (Asked on a thread: no live_panels there, which tidies the list.)
        install_audit.begin(self.runtime_path(),busy=lambda:any(panel._rendering and not panel.disposed for panel in list(PANELS)))

    # The window's own controls

    def _toolbar(self):
        row = QtWidgets.QHBoxLayout();row.setSpacing(4)
        self.start = QtWidgets.QPushButton('Render')
        self.start.setToolTip(RENDER_TIP)
        # One button: it starts a preview, and while one runs or IPR is watching, it stops it.
        self.start.clicked.connect(self._render_or_stop)
        # Pressed in, as it is while realtime is on, it is lit in Modo's own orange, so that on is told from off at a glance.
        self.start.setStyleSheet('QPushButton:checked{background-color:#f49c1c;color:#1a1a1a;border:1px solid #ffb84d;border-radius:3px;font-weight:bold;}')
        row.addWidget(self.start)
        # Three ways to preview. MoonRay renders the picture once, in full. MoonRay LS renders it once too, small
        # and at few samples: it is too slow to follow a scene of any size. MoonLightIPR is realtime: switched on
        # with the button, it follows the scene as it is edited. Whether the engine chosen is the realtime one is
        # kept in a switch of its own, which is not shown.
        self.preview_engine=QtWidgets.QComboBox()
        self.preview_engine.addItem('MoonRay', 'moonray')
        self.preview_engine.addItem('MoonRay LS', 'moonray_ls')
        self.preview_engine.addItem('MoonLightIPR', 'moonlightipr')
        # The window opens on the engine named in Preferences, MoonRay unless that is changed; within one run of Modo,
        # on the engine last chosen (CHOSEN_ENGINE): switching workspaces makes the window anew, and it came back on
        # MoonRay with MoonLightIPR chosen before (the user, 2026-12-21: "switching workspaces resets the engine to
        # moonray, when, for example, moonlightIPR, was selected before"). Nothing renders for it: realtime is switched
        # on with its button alone.
        stored=CHOSEN_ENGINE[0] or self.preferences.get('open_engine')
        self.preview_engine.setCurrentIndex(max(0,self.preview_engine.findData(stored)))
        self.preview_engine.setToolTip('MoonRay: the full render, once, as an output render would be.\n'
                                       'MoonRay LS (low sample): a quick MoonRay render, once, at fewer samples and a smaller size.\n'
                                       'MoonLightIPR: a fast GPU preview that follows the scene and approximates materials and lighting; Notices lists what it leaves out.\n'
                                       'Output renders always use MoonRay.')
        self._sync_engines()
        self.ipr_mode=QtWidgets.QCheckBox('Live',self);self.ipr_mode.hide()
        # Realtime is off as the window opens: its switch, RT, turns it on.
        self.ipr_mode.setChecked(False)
        # Realtime: a switch of its own left of the engine, the Render button rendering once.
        # On, the preview follows the scene as it is edited: MoonLightIPR, or MoonRay where XPU2 renders the preview.
        # Each is greyed while the other is in use: Render while RT is on, RT while a render runs or stops.
        self.rt=QtWidgets.QPushButton('RT Off');self.rt.setCheckable(True)
        self.rt.setStyleSheet('QPushButton:checked{background-color:#f49c1c;color:#1a1a1a;border:1px solid #ffb84d;border-radius:3px;font-weight:bold;}')
        self.rt.toggled.connect(self._rt_toggled)
        # XPU2's hand-off tiles hidden over realtime, unless the kit's own handoff_tiles_realtime asks (_handoff_shown).
        self.rt.toggled.connect(lambda *_:None if getattr(self,'disposed',False) else self.preview.set_show_handoff(self._handoff_shown()))
        # The preferences RT hangs on (the engine, Realtime with MoonRay XPU) are changed in Modo's Preferences as well as
        # in Preview Preferences: either says so (property_notifications), and RT follows at once.
        from . import property_notifications
        self._preferences_followed=lambda:self._preferences_followed_now() if not getattr(self,'disposed',False) else None
        property_notifications.watchers.append(self._preferences_followed)
        from .native import pbr_validity
        self._validity_held=pbr_validity()
        # Modo quitting puts the window away as its closing does (dispose): its timers stopped and its renderer closed
        # while Qt still stands. A Modo view is not closed on the way out, and after a render Modo crashed as it quit
        # (0xC0000005, tools/probe_quit_preview.py).
        application=QtCore.QCoreApplication.instance()
        if application is not None:application.aboutToQuit.connect(self.dispose)
        # Reference cycles are collected on Modo's main thread from now on, never on one of the kit's worker threads.
        from . import main_thread_gc;main_thread_gc.install()
        row.addWidget(self.rt)
        row.addWidget(self.preview_engine)
        # The preview's own camera (host.through; the user, 2026-12-17: separate from the render camera, and the one Camera
        # Navigation in RT moves): the render camera, or any of the scene's.
        self.camera=CameraList()
        # Its list's entries drawn as items (each in its own colour), not as the menu entries a combo box draws by default,
        # which take the box's own text colour: the box's yellow (_camera_colour) turned every camera of the list yellow
        # (the user, 2026-12-18: "it should only be the one that's actually active").
        self.camera.setItemDelegate(CameraEntries(self.camera))
        self.camera.setToolTip("The camera this preview looks through: the render camera, or any of the scene's cameras. It is the preview's own: the scene's render camera, Render to a File and Render Animation are not changed. Camera Navigation moves it. MoonRay camera items are added from MoonRay > Add MoonRay Item.")
        # A long camera name is cut short in a narrow window: the whole of it is in the tip.
        self.camera.currentTextChanged.connect(lambda text:self.camera.setToolTip((text+'\n' if text else '')+"The camera this preview looks through: the render camera, or any of the scene's cameras. It is the preview's own: the scene's render camera, Render to a File and Render Animation are not changed. Camera Navigation moves it. MoonRay camera items are added from MoonRay > Add MoonRay Item."))
        self.camera.activated.connect(self._camera_chosen)
        self.camera.currentIndexChanged.connect(lambda *args:self._camera_colour())
        row.addWidget(self.camera)
        self.buffer = QtWidgets.QComboBox()
        self.buffer.addItem('Beauty','beauty')
        self.buffer.addItem('Denoised Beauty','denoised_beauty')
        # MoonLightIPR's own light passes, listed only while it is the engine (moonlightipr_aovs): first after the
        # beauty, as the passes a composite starts from.
        from .moonlightipr_aovs import OWN
        for label,key in OWN:self.buffer.addItem(label,key)
        for key,(label,attributes,channel) in options.AOVS.items():
            self.buffer.addItem(label,key)
        self.buffer.setToolTip('The render buffer shown. Switching does not restart the render.')
        row.addWidget(self.buffer)
        row.addSpacing(5)
        # Exposure and gamma: each a button that puts it back as it was, and its value beside it.
        reset=self.exposure_reset=QtWidgets.QToolButton();reset.setText('EV');reset.setToolTip('Exposure, in stops. Click for 0, and again for the exposure you had set.')
        reset.clicked.connect(self._exposure_toggle);row.addWidget(reset)
        # Each changed by dragging across its number as well as by its arrows (scrub_field).
        from .scrub_field import ScrubSpinBox
        self.exposure=ScrubSpinBox();self.exposure.setRange(-20,20);self.exposure.setSingleStep(.25)
        self.exposure.setKeyboardTracking(False)
        self.exposure.setToolTip('Display exposure in stops. The rendered values are not changed.\nDrag on it, number or arrows, to change it: right or up for more; Ctrl for fine steps, Shift for coarse.')
        # Shown at most every 200 ms while it changes, not 200 ms after the last change: a drag, or an arrow held, showed
        # nothing until it stopped.
        self.exposure.valueChanged.connect(lambda value:self.display_timer.isActive() or self.display_timer.start())
        self.exposure.valueChanged.connect(lambda value:self._mark_display())
        row.addWidget(self.exposure)
        reset=self.gamma_reset=QtWidgets.QToolButton();reset.setText('γ')
        reset.setToolTip('Gamma (γ): the viewing gamma. Click for 1, and again for the gamma you had set.')
        reset.clicked.connect(self._gamma_toggle);row.addWidget(reset)
        self.gamma=ScrubSpinBox();self.gamma.setRange(.1,5.0);self.gamma.setSingleStep(.05);self.gamma.setDecimals(2)
        self.gamma.setValue(self.preferences.get('display_gamma'))
        self.gamma.setToolTip('A gamma for looking at the picture, after its view transform: above 1 lifts the shadows, below 1 deepens them.\nIt is kept with this window, not with the scene, and changes neither the render nor a saved EXR.\nDrag on it, number or arrows, to change it: right or up for more; Ctrl for fine steps, Shift for coarse.')
        self.gamma.valueChanged.connect(self._gamma_changed)
        self.gamma.valueChanged.connect(lambda value:self._mark_display())
        row.addWidget(self.gamma)
        self._mark_display()
        row.addSpacing(5)
        # One channel of the picture at a time: its red, green or blue as greys, or its alpha. A button pressed is
        # lit in its own colour; pressed again it goes out and the whole picture is back.
        self.channels={}
        for key,label,lit,ink,tip in (('r','R','#c0392b','#ffffff','Show the red channel alone, as greys. Click again for the whole picture.'),
                                      ('g','G','#2e9e4f','#ffffff','Show the green channel alone, as greys. Click again for the whole picture.'),
                                      ('b','B','#2f6fd0','#ffffff','Show the blue channel alone, as greys. Click again for the whole picture.'),
                                      ('a','α','#e8e8e8','#101010','Show the alpha (α) channel. Click again for the whole picture.')):
            button=QtWidgets.QToolButton();button.setText(label);button.setCheckable(True);button.setToolTip(tip)
            # R, G and B written in their own colours, lighter than when lit so that they read on Modo's grey; alpha as
            # the other buttons are.
            letter={'r':'#ff6b5e','g':'#5fd27c','b':'#6f9dff'}.get(key)
            button.setStyleSheet(('QToolButton:!checked { color: %s; font-weight: bold; } '%letter if letter else '')
                                 +'QToolButton:checked { background-color: %s; color: %s; border: 1px solid %s; border-radius: 3px; }'%(lit,ink,lit))
            button.clicked.connect(functools.partial(self._channel_clicked,key))
            self.channels[key]=button;row.addWidget(button)
        self._before_alpha=None
        row.addSpacing(5)
        # Draft: the scene as plain lines, which costs nothing to show, for a region to be drawn on and rendered.
        self.draft=QtWidgets.QToolButton();self.draft.setText('Draft');self.draft.setCheckable(True)
        self.draft.setStyleSheet('QToolButton:checked { background-color: #b7a6d9; color: #101010; border: 1px solid #b7a6d9; border-radius: 3px; }')
        self.draft.setToolTip('Show the scene as simple outlines, drawn by MoonLightIPR on the graphics card, and render nothing until a region is drawn with Region: then only that region is rendered, by the engine chosen, among the lines.')
        self.draft.toggled.connect(self._draft_toggled)
        self._draft_image=None;self._draft_render=None;self._draft_engine=False;self._draft_size=(0,0);self._draft_fine=(0,0)
        # The last whole frame shown and the last region rendered, to put back without rendering; and whether
        # pictures the engine goes on sending are kept off the view until something is rendered anew.
        self._whole=None;self._part=None;self._held=False
        row.addWidget(self.draft)
        # A button as the channels' are: lit while only a region is rendered and a drag in the picture draws it.
        self.region_enabled=QtWidgets.QToolButton();self.region_enabled.setText('Region');self.region_enabled.setCheckable(True)
        self.region_enabled.setStyleSheet('QToolButton:checked { background-color: #e08a1e; color: #101010; border: 1px solid #e08a1e; border-radius: 3px; }')
        self.region_enabled.setToolTip('Render only a region of the frame: drag in the picture to draw it. Click again for the whole frame.\n'
                                       'With RT on, the region goes on from what is rendered already, and the rest waits until you click again.')
        self.region_enabled.toggled.connect(self._region_toggled)
        row.addWidget(self.region_enabled)
        self.focus_pick=QtWidgets.QToolButton();self.focus_pick.setText('Focus');self.focus_pick.setCheckable(True)
        self.focus_pick.setToolTip('Click, then click a point in the image: the camera focuses on that surface. While it is on, the distance '
                                   'under the pointer shows beside it as you move. Right-click the image for Focus Here.')
        self.focus_pick.toggled.connect(self._focus_armed)
        # While Focus is armed, the distance under the pointer as it moves (the user, 2026-12-18: the Focus tool "should
        # provide the updated distance as the user hovers"): read once the pointer has paused this long (_focus_hover).
        self.focus_hover_timer=QtCore.QTimer(self);self.focus_hover_timer.setSingleShot(True);self.focus_hover_timer.setInterval(40)
        self.focus_hover_timer.timeout.connect(self._focus_hover)
        row.addWidget(self.focus_pick)
        gear=self.options_button=QtWidgets.QToolButton();gear.setText('Options');gear.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        gear.setMenu(self._options_menu())
        # The finished renders, kept to be compared (takes_view): its strip under the picture, shown or not.
        self.takes_button=QtWidgets.QToolButton();self.takes_button.setText('History');self.takes_button.setCheckable(True)
        self.takes_button.setStyleSheet('QToolButton:checked { background-color: #8fb8de; color: #101010; border: 1px solid #8fb8de; border-radius: 3px; }')
        self.takes_button.setToolTip('Show the renders you have finished, each kept with its settings, time and noise: look at two in turn, '
                                     'drag a line between them or see how they differ, and bring the settings of one back.')
        self.takes_button.toggled.connect(lambda on:self.takes.open(on))
        # Everything stands together from the left, in groups; what room is over is at the right.
        row.addSpacing(5)
        row.addWidget(self.takes_button)
        row.addWidget(gear)
        row.addStretch(1)
        # One height for everything in the row, and as wide as each needs as Modo's own style draws it (its padding
        # and a list's arrow as its size hint has them): a button as wide as the longest thing it says, a channel's
        # square. Set from the font alone, words were cut short.
        high=24
        def room(widget):
            text=widget.currentText() if isinstance(widget,QtWidgets.QComboBox) else widget.text()
            return max(8,widget.sizeHint().width()-widget.fontMetrics().horizontalAdvance(text))
        def wide(widget,*texts):return max(widget.fontMetrics().horizontalAdvance(t) for t in texts)+room(widget)
        for i in range(row.count()):
            widget=row.itemAt(i).widget()
            if widget is None:continue
            widget.setFixedHeight(high)
            if isinstance(widget,QtWidgets.QToolButton):
                # A menu's arrow, which the style leaves out of the size it gives, beside the word and not over it.
                widget.setFixedWidth(high if len(widget.text())==1 else wide(widget,widget.text())+(16 if widget.menu() else 0))
            elif isinstance(widget,QtWidgets.QPushButton):
                widget.setFixedWidth(wide(widget,widget.text(),*START_WORDS))
            elif isinstance(widget,QtWidgets.QDoubleSpinBox):widget.setFixedWidth(62)
        # The engines are known now: as wide as the longest. The cameras and buffers are filled later and change, so
        # those lists follow what they hold, within a bound (a long camera name is in the tip).
        self.preview_engine.setFixedWidth(wide(self.preview_engine,*[self.preview_engine.itemText(i) for i in range(self.preview_engine.count())]))
        for combo in (self.camera,self.buffer):
            combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
            combo.setMinimumWidth(110);combo.setMaximumWidth(200)
        return self._flowing(row)

    def _flowing(self,row):
        """The row's groups (as its spacings part them) side by side, a group going on to a new line where the window
        is too narrow for it, in place of every button squeezed and its word cut."""
        from .flow_layout import FlowLayout
        bar=QtWidgets.QWidget(self)
        flow=FlowLayout(bar,spacing=10)
        group=None
        while row.count():
            item=row.takeAt(0)
            widget=item.widget()
            if widget is None:
                # A spacing or the stretch: the group so far is done.
                group=None
                continue
            # The camera and buffer lists apart from the buttons and engine before them, so that in a narrow window
            # they go on to the next line together rather than past its edge.
            if widget is self.camera:group=None
            if group is None:
                group=QtWidgets.QWidget(bar)
                inside=QtWidgets.QHBoxLayout(group);inside.setContentsMargins(0,0,0,0);inside.setSpacing(row.spacing())
                flow.addWidget(group)
            group.layout().addWidget(widget)
        # As tall as its lines are at the width it is given.
        policy=QtWidgets.QSizePolicy(QtWidgets.QSizePolicy.Preferred,QtWidgets.QSizePolicy.Preferred);policy.setHeightForWidth(True)
        bar.setSizePolicy(policy)
        holder=QtWidgets.QHBoxLayout();holder.setContentsMargins(0,0,0,0);holder.addWidget(bar)
        return holder

    def _options_menu(self):
        menu=self.options_menu=QtWidgets.QMenu(self);editor_style.dress(menu)
        def checkable(target,label):
            # Made here and then added: in Modo's Qt the action a menu makes for a label cannot
            # be used afterwards (it reports as deleted), which stopped IPR from starting.
            action=QtWidgets.QAction(label,self);action.setCheckable(True);target.addAction(action)
            return action
        menu.addAction('Render Settings',self.open_settings)
        menu.addAction('Preview Preferences...',self.edit_preferences)
        menu.addSeparator()
        self.preview_lock=checkable(menu,'Lock Preview')
        self.preview_lock.setToolTip('Hold automatic updates; the current render continues.')
        self.preview_lock.toggled.connect(self._lock_changed)
        # RT's own motion blur (the user, 2026-12-16: "a user can have it OFF while RT is on"): on, RT blurs as the scene and
        # the camera rendered through ask, as renders and animations do; off, RT shows none. Renders are not touched.
        self.rt_motion=checkable(menu,'Motion Blur in RT')
        self.rt_motion.setToolTip('On: realtime shows motion blur where the scene asks for it (Motion Blur in Render Settings, or '
                                  'on the camera rendered through). Off: realtime shows none, however the scene is set. Render, '
                                  'Render to a File and Render Animation always blur as the scene asks.')
        self.rt_motion.setChecked(bool(self.preferences.get('rt_motion_blur')))
        self.rt_motion.toggled.connect(self._rt_motion_changed)
        # Navigating the render camera from the picture (the user, 2026-12-17; camera_navigation): with RT on, or in Draft (the
        # user, 2026-12-27), Alt drags as in Modo's viewports. Off by default.
        self.rt_navigation=checkable(menu,'Camera Navigation in RT and Draft')
        self.rt_navigation.setToolTip('On: with RT or Draft on, drag in the picture with Alt held to move the render camera as in a Modo '
                                      'viewport: Alt to tumble, Alt+Shift to pan, Alt+Ctrl to dolly (or the middle and right '
                                      'buttons with Alt). Each move is a step you can undo. A click in the picture selects the light you '
                                      'see there or the mesh under it, as in a Modo viewport, and highlights the mesh\'s material in the '
                                      'item list and the Shader Tree: Shift-click adds to the selection, Ctrl-click takes away. '
                                      'Without Alt, a drag pans and zooms the picture as before.')
        self.rt_navigation.setChecked(bool(self.preferences.get('rt_camera_navigation')))
        self.rt_navigation.toggled.connect(lambda on:self.preferences.set('rt_camera_navigation',bool(on)))
        # Modo's transform tools in the picture (the user, 2026-12-30; transform_tool). On by default: seen only while one is on.
        self.transform_handles=checkable(menu,'Transform Handles in RT and Draft')
        self.transform_handles.setToolTip('On: with RT or Draft on and one of Modo\'s transform tools active, its handles are in the picture '
                                          'too, for the selected items. Your own keys work over the picture (Modo starts with W to move, '
                                          'E to rotate, R to scale, Y for all three, Q to drop the tool), and so do those of the action '
                                          'centers. Drag a handle; Ctrl goes in steps, Esc puts it back. Each drag is one step to undo.')
        self.transform_handles.setChecked(bool(self.preferences.get('transform_handles')))
        self.transform_handles.toggled.connect(lambda on:self.preferences.set('transform_handles',bool(on)))
        from .clay import CHOICES
        clay=self.clay_menu=QtWidgets.QMenu('Preview Material',self);editor_style.dress(clay);menu.addMenu(clay);self.clay_group=QtWidgets.QActionGroup(self)
        for label,key in CHOICES:
            action=checkable(clay,label.replace(' — ',': '));action.setData(key)
            action.setChecked(key==self.preferences.get('clay'));self.clay_group.addAction(action)
        if self.clay_group.checkedAction() is None:self.clay_group.actions()[0].setChecked(True)
        self.clay_group.triggered.connect(self._clay_changed)
        # Solo (solo.py) is in the picture's right-click menu (_solo_menu), where it was asked for; the window still
        # renders again whenever what is soloed changes.
        from . import solo
        solo.LISTENERS.append(self._solo_changed)
        self.show_buckets=checkable(menu,'Show Buckets')
        self.show_buckets.setToolTip('Outline the tiles being rendered.')
        self.show_buckets.setChecked(self.preferences.get('show_buckets'))
        self.show_buckets.toggled.connect(self._overlay_changed)
        self.worker_tiles=checkable(menu,'Show Worker Tiles')
        self.worker_tiles.setChecked(self.preferences.get('worker_tiles'))
        self.worker_tiles.toggled.connect(self._overlay_changed)
        # XPU2's hand-offs (viewer.handoff_rects), a switch of their own as asked, under the other two.
        self.handoff_tiles=checkable(menu,'Show Handoff Tiles')
        self.handoff_tiles.setToolTip('Under XPU2, fill the tiles where the GPU handed samples on, half see-through: orange where it '
                                      'handed them to the CPU, blue where its samples are provisional (textures still loading). Each '
                                      'clears once its samples are rendered in full. Over renders; not over realtime.')
        self.handoff_tiles.setChecked(self.preferences.get('handoff_tiles'))
        self.handoff_tiles.toggled.connect(self._overlay_changed)
        menu.addSeparator()
        menu.addAction('Compositor...',self.open_compositor)
        # MoonLightIPR's realtime texture sizes (texture_manager_dialog), as Render Settings' MoonLightIPR button opens it.
        menu.addAction('MoonLightIPR Texture Manager...',lambda:self.run('moonlightipr_textures'))
        menu.addSeparator()
        menu.addAction('Render EXR...',self.render_final)
        menu.addAction('Render Animation...',self.render_animation)
        menu.addAction('MoonLightIPR Playblast...',self.render_playblast)
        menu.addAction('Convert LXO to RDL...',self.export_moonray_scene)
        menu.addSeparator()
        menu.addAction('Render Log...',self.show_log)
        menu.addAction('Report a Problem...',self.report_problem)
        return menu

    def _image_menu(self,point=None):
        # (What opens from it, Solo, Smart Render and Safe Denoising, has its look from it.)
        menu=QtWidgets.QMenu(self);editor_style.dress(menu)
        # The compositor in probe mode: a note of the values at the pixel under the pointer, which follows the graph and
        # the render.
        from . import compositor_editor
        editor=compositor_editor._open.get('editor')
        if point is not None and editor is not None and getattr(editor,'probing',False) and editor.probe_point is not None:
            probed=editor.probe_point
            menu.addAction('Create Probe Note at %d, %d'%probed,lambda:editor.note_at(probed))
            menu.addSeparator()
        if point is not None:
            menu.addAction('Focus Here',lambda:self.focus_at(point))
            menu.addAction('Select Material Here',lambda:self.material_at(point))
            menu.addAction('Select Mesh Here',lambda:self.mesh_at(point))
            menu.addAction('Select Light Here',lambda:self.light_at(point))
            menu.addAction('Select Volume Here',lambda:self.volume_at(point))
            menu.addSeparator()
        menu.addMenu(self._solo_menu(menu))
        menu.addSeparator()
        menu.addAction('Fit',self.preview.fit)
        menu.addAction('Actual Size',self.preview.actual_size)
        menu.addSeparator()
        # Smart Render, chosen here as in the scene's render settings.
        smart=QtWidgets.QMenu('Smart Render',menu);smart.setToolTipsVisible(True)
        try:level=self._settings_values()['denoising'].get('smart','off')
        except Exception:level='off'
        from .smart_render import CHOICES as SMART_CHOICES
        for words,key in SMART_CHOICES:
            action=QtWidgets.QAction(words,smart);action.setCheckable(True);action.setChecked(key==level)
            action.setToolTip('MoonRay renders to the end.' if key=='off' else 'The render is stopped once its picture is clean enough for the denoiser, and denoised.')
            action.triggered.connect(lambda checked=False,key=key:self._smart_chosen(key));smart.addAction(action)
        # Smart Render is MoonRay's: greyed while XPU2 renders the preview.
        try:
            from . import native
            if self._xpu2_previews():smart.setEnabled(False);smart.setToolTip("Smart Render is MoonRay's; XPU2 renders the preview.")
        except Exception:pass
        # Nor to MoonRay LS, nor to RT with MoonRay XPU (_denoise_switches_away): greyed, saying so.
        away=self._denoise_switches_away()
        if away:smart.setEnabled(False);smart.setToolTip('Smart Render does not apply to %s.'%away)
        menu.addMenu(smart);self._smart_menu=smart
        # Safe Denoising itself: on or off. It denoises with the Denoiser chosen in Render Settings, which is not chosen
        # here (the user, 2026-12-21: "safe denoising, right click menu shoudl be either on/off, because the denoiser
        # method would be driven by render settings"); with that Off, On is greyed, saying so. The foot of the picture
        # says when it is on. (The menu and its actions are made first and then added: what a menu makes for a label
        # cannot be used afterwards in Modo's Qt.)
        safe=QtWidgets.QMenu('Safe Denoising',menu);safe.setToolTipsVisible(True)
        try:chosen=self._settings_values()['denoising']
        except Exception:chosen={}
        denoiser=chosen.get('engine','off')
        now=bool(chosen.get('safe')) and denoiser!='off'
        named=DENOISER_NAMES.get(denoiser)
        for words,value,tip in (('Off',False,'MoonRay renders as usual. A render stopped by hand keeps its beauty and its denoised picture.'),
                                ('On',True,'MoonRay saves its picture as it renders, so that a render stopped by hand is kept with all its buffers and can '
                                 'be continued; denoised with %s, the Denoiser chosen in Render Settings.'%named if named else
                                 'Choose a Denoiser in Render Settings first: Safe Denoising denoises with it.')):
            action=QtWidgets.QAction(words,safe);action.setCheckable(True);action.setChecked(value==now);action.setToolTip(tip)
            if value and not named:action.setEnabled(False)
            action.triggered.connect(lambda checked=False,value=value:self._safe_chosen(value));safe.addAction(action)
        # Under XPU2 too: its renders save between sampling generations, and Stop saves where it stands, to be continued.
        # Not MoonRay LS, nor RT with MoonRay XPU (_denoise_switches_away): greyed, saying so.
        if away:safe.setEnabled(False);safe.setToolTip('Safe Denoising does not apply to %s.'%away)
        menu.addMenu(safe);self._safe_menu=safe
        menu.addSeparator()
        menu.addAction('Copy Image',self.copy_image)
        menu.addAction('Save Image...',self.save_preview)
        # The outputs of the last finished preview, each as a picture of its own: MoonRay's, or MoonLightIPR's picture
        # and its own AOVs (panel_tools._moonlightipr_fetch).
        menu.addAction('Export AOVs as Images...',self.export_buffers)
        if getattr(self,'_continuable',None) is not None and not self._rendering:
            # Continue is what the button offers; this is the other choice. It throws the stopped render away, so it
            # stands last and apart, and asks before it does.
            menu.addSeparator()
            menu.addAction('Restart Render...',self._render_afresh)
        menu.setToolTipsVisible(True)
        return menu

    def _status_line(self):
        # Two lines. The first is the status, across the whole window, so that a long message is read whole. The
        # second is three cells of one width, as a table of one row: the probe, how the render is getting on, and the
        # picture's details. What is written in one never moves another.
        lines=QtWidgets.QVBoxLayout();lines.setSpacing(2);lines.setContentsMargins(0,0,0,0)
        row=QtWidgets.QHBoxLayout();row.setSpacing(10)
        cells=[]
        for index in range(3):
            cell=QtWidgets.QWidget()
            inside=QtWidgets.QHBoxLayout(cell);inside.setContentsMargins(0,0,0,0);inside.setSpacing(8)
            # The picture's details (the last cell) as wide as their words, the other two sharing what is left: as a
            # third, a resolution, sampling and noise line was cut off.
            if index==2:
                cell.setSizePolicy(QtWidgets.QSizePolicy.Preferred,QtWidgets.QSizePolicy.Preferred);row.addWidget(cell,0)
            else:
                cell.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Preferred);row.addWidget(cell,1)
            cells.append(inside)
        left,middle,right=cells
        self.status = QtWidgets.QLabel('Ready')
        # Each thing it says is noted in the MoonRay Terminal too.
        from . import terminal
        terminal.follow_status(self.status)
        # A long message is cut short rather than widening the window.
        self.status.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Preferred)
        # What is under the pointer: its place in the picture and its values, at the row's left end.
        self.probe=QtWidgets.QLabel('');self.probe.setTextFormat(QtCore.Qt.RichText)
        self.probe.setToolTip('The pixel under the pointer: its place from the top left, then red, green, blue and alpha.\nLinear values are the render\'s own, before the view transform; display values are what is on screen.')
        # And its colour as it is on screen, in a small square beside the numbers.
        self.swatch=QtWidgets.QLabel('');self.swatch.setFixedSize(14,14);self.swatch.setVisible(False)
        left.addWidget(self.swatch)
        left.addWidget(self.probe)
        left.addStretch(1)
        self.status.setAlignment(QtCore.Qt.AlignCenter)
        lines.addWidget(self.status)
        lines.addLayout(row)
        # How the render is getting on is in the middle of the second line, between the probe and the picture's details.
        self.render_timing=QtWidgets.QLabel('');self.render_timing.setEnabled(False)
        self.render_timing.setAlignment(QtCore.Qt.AlignCenter)
        self.render_timing.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Preferred)
        middle.addWidget(self.render_timing,1)
        self.image_info=ElidedLabel('');self.image_info.setEnabled(False)
        right.addStretch(1)
        right.addWidget(self.image_info)
        # The mesh lights past lighting.HEAVY_LIGHT_POLYGONS, named while the scene has them (_show_heavy_lights): the
        # status line above is written over at every step of a render.
        self.heavy_lights=ElidedLabel('');self.heavy_lights.setVisible(False)
        self.heavy_lights.setStyleSheet('QLabel{background-color:#f2e3a3;color:#2b2610;border-radius:3px;padding:1px 6px;}')
        right.addWidget(self.heavy_lights)
        self.notice_toggle=QtWidgets.QToolButton();self.notice_toggle.setText('Notices (0)');self.notice_toggle.setCheckable(True);self.notice_toggle.setAutoRaise(True)
        self.notice_toggle.setToolTip('What the renderer could not carry over from the scene')
        self.notice_toggle.toggled.connect(lambda visible:self.warnings.setVisible(visible))
        right.addWidget(self.notice_toggle)
        # Shown where a render failed or XPU2 left the scene to MoonRay XPU (_set_notices): the engine report window.
        self.report_button=QtWidgets.QToolButton();self.report_button.setText('Report...');self.report_button.setAutoRaise(True)
        self.report_button.setToolTip('Report this problem on GitHub: the reason, the Render Log and the Terminal, to read before sending')
        self.report_button.clicked.connect(self.report_problem);self.report_button.setVisible(False)
        right.addWidget(self.report_button)
        return lines

    def _renderer_processes(self):
        """The ids of the renderer's processes running now (a final render, the preview session, MoonLightIPR's), for the
        memory meter."""
        renderer=getattr(self,'renderer',None)
        if renderer is None:return []
        found=[]
        for holder in (renderer,getattr(renderer,'session',None),getattr(renderer,'moonlightipr',None)):
            process=getattr(holder,'process',None) if holder is not None else None
            try:
                if process is not None and process.state()!=QtCore.QProcess.NotRunning:found.append(int(process.processId()))
            except RuntimeError:pass  # its Qt object already gone
        return found

    def _focus_armed(self,armed):
        self.preview.aiming=bool(armed);self.preview.rest()
        if armed:
            # The pointer followed without a button held, for the distance under it (_focus_hover).
            self._focus_tracking=self.preview.hasMouseTracking();self.preview.setMouseTracking(True)
            self.status.setText('Click the point to focus on: the distance under the pointer shows as it moves.')
        else:
            self.focus_hover_timer.stop();QtWidgets.QToolTip.hideText()
            self.preview.setMouseTracking(bool(getattr(self,'_focus_tracking',False)))

    def _focus_reading(self,point):
        """What the Focus tool would set at a point of the picture, in words: the distance to the surface there, as
        focus_at finds it (focus.depth on the scene the picture was rendered from)."""
        rect=self.preview.image_rect()
        if rect.isEmpty() or not rect.contains(QtCore.QPointF(point)):return 'Outside the picture'
        scene=self._picked_scene()
        if not scene or not scene.get('camera'):return 'Render once, then pick the focus point.'
        from .focus import depth
        distance=depth(scene,(point.x()-rect.left())/rect.width(),(point.y()-rect.top())/rect.height())
        return 'Nothing to focus on here' if distance is None else 'Focus distance %.3f m'%distance

    def _focus_hover(self):
        """The distance under the pointer, beside it and in the status line, while Focus is armed."""
        point=getattr(self,'_focus_hover_at',None)
        if not self.focus_pick.isChecked() or point is None:return
        try:text=self._focus_reading(point)
        except Exception as exc:text='Cannot read the distance: %s'%exc
        QtWidgets.QToolTip.showText(self.preview.mapToGlobal(point+QtCore.QPoint(18,18)),text,self.preview)
        self.status.setText(text)

    def _picture_follows(self):
        """Whether the picture follows the scene, as RT's does and a draft's."""
        return bool(self.draft.isChecked() or (self.ipr_mode.isChecked() and getattr(self,'_following',False)))

    def _pull_begins(self,on):
        """A drag begun in the picture (the camera's, or at a transform handle), or let go with nothing moved (off): the preview's work
        at rest waits from now on, not once the first step is there, which else waited for what the graphics card had in hand."""
        hold=getattr(getattr(self,'renderer',None),'hold_work',None)
        if hold is not None and getattr(self,'_following',False):hold(on)

    def _navigating(self):
        """Whether an Alt drag in the picture moves the render camera: Camera Navigation on, and the picture following the scene."""
        return bool(self.preferences.get('rt_camera_navigation')) and self._picture_follows()

    def _navigation_event(self,event):
        """An Alt drag in the picture as a move of the render camera (camera_navigation): its start, its steps (at most one
        every NAVIGATION_STEP_MS, which RT follows as a viewport's drag) and its end, one undo in all (camera_navigation.Drag).
        True where the event was taken."""
        kind=event.type()
        nav=getattr(self,'_nav',None)
        if kind==QtCore.QEvent.MouseButtonPress and event.modifiers()&QtCore.Qt.AltModifier and self._navigating():
            try:
                import modo
                from .host import world_matrix
                # The preview's own camera (its camera list), else the render camera.
                scene=modo.Scene();chosen=self._preview_camera()
                camera=scene.item(chosen) if chosen else scene.renderCamera
                if camera is None:return False
                def channel(name,default):
                    try:return float(camera.channel(name).get())
                    except Exception:return default
                fov=2.0*math.atan(channel('apertureY',.024)/(2.0*max(1e-6,channel('focalLen',.05))))
                distance=channel('targetDistance',0.0) or channel('focusDist',0.0) or 4.0
            except Exception:
                return False
            mods=event.modifiers();button=event.button()
            move=('pan' if (button==QtCore.Qt.MiddleButton or mods&QtCore.Qt.ShiftModifier) else
                  'dolly' if (button==QtCore.Qt.RightButton or mods&QtCore.Qt.ControlModifier) else 'tumble')
            # The selection's centre, the point a tumble turns about wherever panning and dollying have left it (the user,
            # 2026-12-17); nothing selected, the point at the camera's distance ahead.
            from . import camera_navigation
            try:pivot=camera_navigation.selection_centre(scene)
            except Exception:pivot=None
            self._nav={'kind':move,'start':event.pos(),'last':event.pos(),'matrix':world_matrix(camera),'distance':distance,'fov':fov,'camera':camera.id,'pivot':pivot,
                       'pending':False,'moved':False,'drag':None}
            from .interaction import Paced
            self._nav['paced']=Paced(lambda nav:self._navigation_send() if nav is self._nav and nav['pending'] else None,NAVIGATION_STEP_MS,QtCore.QTimer.singleShot)
            self._pull_begins(True)
            return True
        if nav is None:return False
        if kind==QtCore.QEvent.MouseMove:
            from . import camera_navigation
            pos=event.pos();dx,dy=pos.x()-nav['last'].x(),pos.y()-nav['last'].y();nav['last']=pos
            if dx or dy:
                nav['moved']=True
                nav['matrix']=camera_navigation.step(nav['matrix'],nav['kind'],dx,dy,max(1,self.preview.height()),nav['distance'],nav['fov'],nav.get('pivot'))
                if nav['kind']=='dolly' and nav.get('pivot') is None:nav['distance']=max(camera_navigation.NEAREST_PIVOT,nav['distance']-(dx-dy)*2.0*nav['distance']*math.tan(nav['fov']/2.0)*camera_navigation.DOLLY_SHARE/max(1,self.preview.height()))
                nav['pending']=True
                nav['paced'](nav)
            return True
        if kind==QtCore.QEvent.MouseButtonRelease:
            if nav['pending']:self._navigation_send()
            self._nav=None
            if nav['drag'] is not None:
                try:nav['drag'].end()
                except Exception as exc:self.status.setText('Camera navigation stopped: %s'%exc)
            else:self._pull_begins(False)
            # An Alt click that moved nothing: MoonLightIPR's held picture refined, as before navigation.
            if not nav['moved'] and getattr(self,'renderer',None) is not None and self.renderer.moonlightipr_first_held():
                self.renderer.moonlightipr_refine()
            return True
        return False

    def _fit_selected(self):
        """Shift+A with Camera Navigation in RT: the preview's camera (its camera list's, else the render camera) fitted to
        the selection, as Fit Selected does in a Modo viewport (camera_navigation.framed): its turn kept, moved to frame
        the selected items. Placed as a step of navigating is (moonray.preview.placeCamera, undoable), which RT follows."""
        try:
            import modo
            from . import camera_navigation
            from .host import world_matrix
            scene=modo.Scene();chosen=self._preview_camera()
            camera=scene.item(chosen) if chosen else scene.renderCamera
            if camera is None:return
            box=camera_navigation.selection_bounds(scene)
            if box is None:
                self.status.setText('Select what to fit the view to (Shift+A).');return
            def channel(name,default):
                try:return float(camera.channel(name).get())
                except Exception:return default
            high=max(1e-6,channel('apertureY',.024))
            fov=2.0*math.atan(high/(2.0*max(1e-6,channel('focalLen',.05))))
            matrix,distance=camera_navigation.framed(world_matrix(camera),box[0],box[1],fov,channel('apertureX',.036)/high)
            lx.eval('moonray.preview.placeCamera {%s} {%s}'%(' '.join('%.9g'%v for v in matrix),camera.id))
            self.status.setText('Fitted the view to the selection, %.3g m away.'%distance)
        except Exception as exc:
            self.status.setText('Cannot fit the view: %s'%exc)

    def _navigation_send(self):
        nav=getattr(self,'_nav',None)
        if not nav:return
        nav['pending']=False
        try:
            if nav['drag'] is None:
                import modo
                from . import camera_navigation
                from .host import world_matrix
                camera=modo.Scene().item(nav['camera'])
                nav['drag']=camera_navigation.Drag(lx.eval,nav['camera'],world_matrix(camera),camera_navigation.makes_new(camera))
            nav['drag'].to(nav['matrix'])
        except Exception as exc:
            self._nav=None
            self.status.setText('Camera navigation stopped: %s'%exc)

    def eventFilter(self,watched,event):
        # Focus armed: the distance under the pointer as it moves (_focus_hover), the event left to the picture.
        if watched is self.preview and event.type()==QtCore.QEvent.MouseMove and self.focus_pick.isChecked():
            self._focus_hover_at=event.pos();self.focus_hover_timer.start()
        # Modo's transform tool over the picture: a pull at one of its handles is the tool's (transform_tool).
        if watched is self.preview and getattr(self,'transform_tool',None) is not None and self.transform_tool.event_of(event):return True
        # Camera Navigation in RT: an Alt drag in the picture moves the render camera (_navigation_event).
        if watched is self.preview and event.type() in (QtCore.QEvent.MouseButtonPress,QtCore.QEvent.MouseMove,QtCore.QEvent.MouseButtonRelease):
            if self._navigation_event(event):return True
        # And Shift+A fits the view to the selection, as in a Modo viewport (_fit_selected; the user, 2026-12-18): taken
        # before any shortcut of the application's (ShortcutOverride accepted), the picture taking the keyboard when the
        # pointer comes over it, as Modo's viewports do, unless something is being typed into.
        # (And for the keys of Modo's tools, which the picture hands on to Modo: transform_tool.)
        if watched is self.preview and event.type()==QtCore.QEvent.Enter and (self._navigating() or self.takes.comparing() or self.transform_tool.wanted()):
            typing=QtWidgets.QApplication.focusWidget()
            if not isinstance(typing,(QtWidgets.QLineEdit,QtWidgets.QAbstractSpinBox,QtWidgets.QTextEdit,QtWidgets.QPlainTextEdit)):
                self.preview.setFocus(QtCore.Qt.MouseFocusReason)
        if (watched is self.preview and event.type() in (QtCore.QEvent.ShortcutOverride,QtCore.QEvent.KeyPress) and self._navigating()
                and event.key()==QtCore.Qt.Key_A and event.modifiers()&QtCore.Qt.ShiftModifier
                and not event.modifiers()&(QtCore.Qt.ControlModifier|QtCore.Qt.AltModifier)):
            event.accept()
            if event.type()==QtCore.QEvent.KeyPress and not event.isAutoRepeat():self._fit_selected()
            return True
        # A and B: the two takes compared, in turn (takes_view).
        if watched is self.preview and event.type() in (QtCore.QEvent.ShortcutOverride,QtCore.QEvent.KeyPress) and self.takes.key(event):return True
        # The mode's line keeps its place at the foot of the picture as the picture is made larger or smaller.
        if watched is self.preview and event.type()==QtCore.QEvent.Resize and hasattr(self,'hud') and self.hud.isVisible():self._hud_place()
        if watched is self.preview and event.type()==QtCore.QEvent.Resize and hasattr(self,'memory_meter'):self._meter_place()
        # Fit to window: the preview made again at its new size once the window keeps it a moment (_fit_resized).
        if watched is self.preview and event.type()==QtCore.QEvent.Resize and hasattr(self,'fit_timer'):self.fit_timer.start()
        # Alt-click on the picture: MoonLightIPR's realtime picture held at its first samples (Hold at first samples) refined.
        if (watched is self.preview and event.type()==QtCore.QEvent.MouseButtonPress and event.button()==QtCore.Qt.LeftButton
                and event.modifiers()&QtCore.Qt.AltModifier and getattr(self,'renderer',None) is not None
                and self.renderer.moonlightipr_first_held()):
            self.renderer.moonlightipr_refine()
            return True
        # While Focus is armed, the next click in the image picks instead of panning.
        if watched is self.preview and self.focus_pick.isChecked() and event.type()==QtCore.QEvent.MouseButtonPress and event.button()==QtCore.Qt.LeftButton:
            point=event.pos()
            self.focus_pick.setChecked(False)
            self.focus_at(point)
            return True
        # Camera Navigation in RT: a left click in the picture selects the mesh under it (Select Mesh Here), or the light seen there, as a
        # click in Modo's 3D view does: Shift adds it to the selection, Ctrl takes it out (the user, 2026-12-18). A drag is no click
        # (the picture pans as before), nor is an Alt press, which navigates (_navigation_event).
        if watched is self.preview and event.type() in (QtCore.QEvent.MouseButtonPress,QtCore.QEvent.MouseButtonRelease) and event.button()==QtCore.Qt.LeftButton:
            self._click_select(event)
        return super().eventFilter(watched,event)

    def _click_select(self,event):
        """A left press and release in the picture, with Camera Navigation in RT on, close enough in time and place to be a
        click (ALT_CLICK_SECONDS, ALT_CLICK_PIXELS): the light seen there selected (light_at), or the mesh under it (mesh_at), Shift
        adding, Ctrl taking out."""
        import time
        if event.type()==QtCore.QEvent.MouseButtonPress:
            mods=event.modifiers()
            self._select_press=(time.monotonic(),event.pos(),mods) if self._navigating() and not mods&QtCore.Qt.AltModifier else None
            # The picture shows a pointing hand for a press that may select (viewer.click_selects).
            self.preview.click_selects=self._select_press is not None
            return
        pressed=getattr(self,'_select_press',None);self._select_press=None
        if not pressed or not self._navigating():return
        if time.monotonic()-pressed[0]>self.ALT_CLICK_SECONDS or (event.pos()-pressed[1]).manhattanLength()>self.ALT_CLICK_PIXELS:return
        mods=pressed[2];mode='add' if mods&QtCore.Qt.ShiftModifier else 'remove' if mods&QtCore.Qt.ControlModifier else 'set'
        # A light seen shining there, before the mesh behind it.
        if not self.light_at(event.pos(),mode,clicked=True):self.mesh_at(event.pos(),mode,clicked=True)

    # An Alt+click: the left button pressed with Alt held and let go within this long, the pointer moved this little (an
    # Alt-drag that turns the camera is no click, and gives a new picture of its own).
    ALT_CLICK_SECONDS=0.6
    ALT_CLICK_PIXELS=6

    def _poll_press(self):
        """The mouse going down in Modo, its viewports included, with realtime on: a drag may come, for which the renderer wakes its graphics
        card, and for as long as the mouse is down it does nothing more at rest (Renderer.pressed). Modo's own view is drawn by the same card,
        which ends one program's work before it begins another's: each picture of Modo's waited for the renderer's (the user, 2026-12-31: "it
        stutters while the preview in updating in realtime"). In the preview's own window, two seconds at most."""
        from .interaction import dragging,in_modo
        from . import warming
        self.turns.came()
        begun=getattr(self,'_press_from',None);down=dragging()
        if not down:self.left_to_modo=False
        # (What compiles MoonLightIPR's programs ahead leaves the processor to Modo meanwhile, with realtime on or off.)
        warming.give_way(down and in_modo())
        if self.disposed or not getattr(self,'_following',False) or not down:
            self._press_from=None;self.turns.watch(False)
            if begun is not None and begun>0 and not self.disposed:self._press_over()
            return
        import time
        now=time.monotonic();first=begun is None
        if first:
            begun=self._press_from=now if in_modo() else -3600.0
            self._press_told=0.0;self._press_most=2.0 if self.window().isActiveWindow() else 3600.0
            if begun>0:self.turns.watch(True)
        if begun>0 and now-begun>=self._press_most:self._press_from=-3600.0;self._press_over()
        elif begun>0 and now-self._press_told>=0.1:self._press_told=now;self._press_goes_on(first)

    def _press_goes_on(self,first):
        if self._engine()!='moonlightipr':
            self.renderer.pressed(first,pull=first and self._may_pull())
        # (For a drag it follows, MoonLightIPR is stopped by the look at it: _live_tick.)
        elif first and not self._ipr_drags():self._press_held=self.renderer.moonlightipr_hold()

    def _may_pull(self):
        """Whether the mouse that just went down may pull something of the scene, for which XPU2 gets ready at once (xpu2_session.cc, stillAhead): one of Modo's
        transform tools is on and something is selected, or it is on one of the handles in the picture. 'cut': that is a Render Boolean, or something that
        one cuts. Not with Alt, which turns the view. Any other click is one: the graphics card is left to Modo's own view then."""
        from .interaction import left_and_alt
        from .transform_tool import active_tool,items_selected
        from . import deferred_meshops
        try:
            if left_and_alt()[1]:return False
            tool=self.transform_tool
            if self.window().isActiveWindow() and tool.pull is None:return False
            # (Where the handles are shown, it was looked at a tenth of a second ago.)
            items=(tool.stood or ((),()))[1] if tool.wanted() else [item.id for item in items_selected() or ()] if active_tool() else ()
            # A joint of a heavy character in Modo's own view: nothing of that is shown before it is let go (left_to_modo), and Modo has the card to itself.
            if items and tool.pull is None and deferred_meshops.redraws():return False
            return 'cut' if items and self._cuts_followed() and self._touches_booleans(items) else bool(items)
        except Exception:return False

    def _shapes_meshes(self,items):
        """Whether these items are joints, or anything else whose move gives a mesh another shape (shapes.note, of the reading kept)."""
        import modo
        from . import shapes
        return shapes.shaping(modo.Scene(),(self._geometry_cache or {}).get('_shapes'),items)

    def _may_bend(self):
        """Whether one of Modo's transform tools has hold of such items: a drag's first notice may be of something new, and not say what it bends."""
        from .transform_tool import active_tool,items_selected
        try:return bool(active_tool()) and self._shapes_meshes([item.id for item in items_selected() or ()])
        except Exception:return False

    def _modo_redraws(self):
        """Whether Modo draws a heavy skin anew at each step of what is pulled (deferred_meshops): not for a pull by the handles in the preview's picture."""
        from . import deferred_meshops
        return deferred_meshops.redraws() and self.transform_tool.pull is None

    def _press_over(self):
        self.renderer.let_go()
        if self.__dict__.pop('_press_held',False):self.renderer.moonlightipr_resume()

    def _poll_alt_click(self):
        """While MoonLightIPR's picture is held at its first samples (Hold at first samples), an Alt+click anywhere (Modo's
        3D view, which tells the kit nothing of its clicks, as well as the picture) refines it. Read from the mouse and
        keyboard as Windows has them (interaction.left_and_alt), as the drags are."""
        renderer=getattr(self,'renderer',None)
        if self.disposed or renderer is None or not renderer.moonlightipr_first_held():
            self._alt_press=None;return
        import time
        from .interaction import left_and_alt
        left,alt=left_and_alt()
        pressed=getattr(self,'_alt_press',None)
        if left and pressed is None:
            # False: a press made without Alt, which is no Alt+click whatever is held at its release.
            self._alt_press=(time.monotonic(),QtGui.QCursor.pos()) if alt else False
        elif not left and pressed is not None:
            self._alt_press=None
            if pressed and time.monotonic()-pressed[0]<=self.ALT_CLICK_SECONDS and (QtGui.QCursor.pos()-pressed[1]).manhattanLength()<=self.ALT_CLICK_PIXELS:
                renderer.moonlightipr_refine()

    def _picked_scene(self):
        """The scene the picture on screen was made from, for picking in it (Focus, the distance under the pointer, Select
        Material, Mesh or Volume Here, a click with Camera Navigation in RT): the newer of the last whole reading
        (_asset_scene) and the last scene sent to the renderer (_kept_capture, which realtime makes anew at each edit, at
        each step of the camera's move and when another camera is chosen in the list). The whole reading alone kept the
        camera where it stood when the scene was read: after Camera Navigation moved it, or with another camera chosen,
        a click picked through the old one (the user, 2026-12-18: "the mesh selection selects the active camera, not the
        camera that the user is on")."""
        kept=getattr(self,'_kept_capture',None);scene=self._asset_scene
        if kept and kept.get('camera') and getattr(self,'_kept_reading',0)>getattr(self,'_asset_reading',0):scene=kept
        # Every renderer's picture is through a dwVintageCamera's glass, but for a MoonLightIPR's that does not trace it.
        from .focus import through_glass
        seen=through_glass(scene);renderer=getattr(self,'renderer',None)
        if seen is not scene and getattr(renderer,'using_moonlightipr',False):
            from .moonlightipr_session import traces_glass
            if not traces_glass(renderer.moonlightipr.directory):return scene
        return seen

    def focus_at(self,point):
        """Set the focus distance of the camera rendered through to the surface under a point of the image: the setting it
        focuses by (focus.target)."""
        try:
            rect=self.preview.image_rect()
            if rect.isEmpty() or not rect.contains(QtCore.QPointF(point)):
                self.status.setText('Click inside the rendered image to set focus.');return
            scene=self._picked_scene()
            if not scene or not scene.get('camera'):
                self.status.setText('Render once, then pick the focus point.');return
            from .focus import depth,target
            distance=depth(scene,(point.x()-rect.left())/rect.width(),(point.y()-rect.top())/rect.height())
            if distance is None:
                self.status.setText('Nothing to focus on there.');return
            identity,channel,message=target(scene,distance)
            lx.eval('channel.value %.6f channel:{%s:%s}'%(distance,identity,channel))
            self.status.setText(message)
        except Exception as exc:
            self.status.setText('Cannot set focus: '+str(exc))

    def material_at(self,point):
        """Select in Modo the material of the surface under a point of the image, found as Focus Here finds its depth:
        a ray through the scene the picture was rendered from (focus.hit), the face it meets, and that face's material
        tag; the material is then the one the Cryptomatte's material mattes select (_crypto_select)."""
        try:
            rect=self.preview.image_rect()
            if rect.isEmpty() or not rect.contains(QtCore.QPointF(point)):
                self.status.setText('Right-click inside the rendered image to select its material.');return
            scene=self._picked_scene()
            if not scene or not scene.get('camera'):
                self.status.setText('Render once, then pick the material.');return
            from .focus import hit,worn
            found=hit(scene,(point.x()-rect.left())/rect.width(),(point.y()-rect.top())/rect.height())
            if found is None:
                self.status.setText('No surface there.');return
            _,mesh,face=found
            tag,identity=worn(scene,mesh,face)
            if not identity:
                self.status.setText('The material there (%s) is not an item Modo can select.'%(tag or 'the base material'));return
            lx.eval('select.drop item')
            lx.eval('select.item {%s} add'%identity)
            import modo
            self.status.setText('Selected material %s, on %s.'%(modo.Scene().item(identity).name,mesh.get('name') or 'the mesh'))
        except Exception as exc:
            self.status.setText('Cannot select the material: '+str(exc))

    def mesh_at(self,point,mode='set',clicked=False):
        """Select in Modo the mesh under a point of the image, found as Select Material Here finds its surface (focus.hit):
        the mesh item, or the instance of it the ray met where it is placed more than once. mode: 'set' (it alone), 'add'
        (to the selection) or 'remove' (from it). clicked: a left click with Camera Navigation on (_click_select), which says
        nothing where it is outside the picture, and highlights the material clicked on as well, in Modo's item list and Shader
        Tree (the user, 2026-12-27)."""
        try:
            rect=self.preview.image_rect()
            if rect.isEmpty() or not rect.contains(QtCore.QPointF(point)):
                if not clicked:self.status.setText('Right-click inside the rendered image to select its mesh.')
                return
            scene=self._picked_scene()
            if not scene or not scene.get('camera'):
                self.status.setText('Render once, then pick the mesh.');return
            from .focus import hit,items_of,worn
            found=hit(scene,(point.x()-rect.left())/rect.width(),(point.y()-rect.top())/rect.height(),placed=True)
            if found is None:
                self.status.setText('No mesh there.');return
            _,mesh,face,number=found
            material=worn(scene,mesh,face)[1] if clicked else None
            # A Render Boolean's cut face: the mesh it is the cut face of (render_booleans, boolean_owner).
            if mesh.get('boolean_owner') is not None:
                mesh=next((m for m in scene.get('meshes') or [] if m.get('identity')==mesh['boolean_owner']),mesh);number=0
            # The item: the instance met, else the mesh's own.
            import modo
            item=None
            for identity in items_of(mesh,number):
                try:item=modo.Scene().item(identity);break
                except LookupError:continue
            if item is None:
                self.status.setText('The mesh there (%s) is not an item Modo can select.'%(mesh.get('name') or mesh.get('identity')));return
            identity=item.id
            if mode=='remove':
                lx.eval('select.item {%s} remove'%identity)
                # Its material with it, but where a mesh still selected wears it.
                kept={one.id for one in modo.Scene().selected}
                if material in kept and not any(material in worn(scene,one) for one in scene.get('meshes') or [] if kept.intersection(items_of(one))):
                    lx.eval('select.item {%s} remove'%material)
                self.status.setText('Deselected %s.'%item.name)
                return
            # A click with Camera Navigation on: the mesh outlined in orange for a moment, before Modo is busy with the
            # selection (in a heavy scene it may show it a second later).
            outlined=self._outline_selected(scene,mesh,number) if clicked else ''
            if mode!='add':lx.eval('select.drop item')
            # (The material first: Modo shows the properties of what was selected last, the mesh.)
            wearing=''
            if material:
                try:
                    lx.eval('select.item {%s} add'%material)
                    wearing=' and its material '+modo.Scene().item(material).name
                except (RuntimeError,LookupError):pass
            lx.eval('select.item {%s} add'%identity)
            self.status.setText('Selected %s%s.%s'%(item.name,wearing,outlined))
        except Exception as exc:
            self.status.setText('Cannot select the mesh: '+str(exc))

    def light_at(self,point,mode='set',clicked=False):
        """Select in Modo the light at a point of the image (light_pick.at): the one that stands there, else, as most lights stand outside
        the picture or are not seen by the camera, the one whose highlight that is or which lights that place most. mode: as of mesh_at.
        clicked: a left click with Camera Navigation on, for a light the camera sees there alone. Whether one was selected."""
        say=(lambda words:None) if clicked else self.status.setText
        try:
            rect=self.preview.image_rect()
            if rect.isEmpty() or not rect.contains(QtCore.QPointF(point)):
                say('Right-click inside the rendered image to select its light.');return False
            scene=self._picked_scene()
            if not scene or not scene.get('camera'):
                say('Render once, then pick the light.');return False
            from .light_pick import at
            size=(max(1.0,rect.width()),max(1.0,rect.height()))
            found=at(scene,(point.x()-rect.left())/size[0],(point.y()-rect.top())/size[1],size,seen_only=clicked)
            if found is None:
                say('No light reaches that place.');return False
            light,how=found
            import modo
            try:item=modo.Scene().item(str(light['identity']).split('|')[0])
            except LookupError:
                say('The light there (%s) is not an item Modo can select.'%light['name']);return False
            if mode=='remove':
                lx.eval('select.item {%s} remove'%item.id)
                self.status.setText('Deselected %s.'%item.name);return True
            missed=self._outline_light(scene,light)
            if mode!='add':lx.eval('select.drop item')
            lx.eval('select.item {%s} add'%item.id)
            self.status.setText({'highlight':'Selected %s, whose highlight that is.','lights':'Selected %s, which lights that place most.'}.get(
                how,'Selected %s.')%item.name+missed)
            return True
        except Exception as exc:
            say('Cannot select the light: '+str(exc));return False

    def _outline_light(self,scene,light):
        """The orange outline around the light selected, where it stands in the picture, as around a mesh (_outline_selected). One that is
        not seen there, only where the whole of it lies within the picture, faintly filled: the one edge of a softbox before the camera,
        its back to us, went through the middle of the picture like a fault of its own (the user, 2026-12-30: "switching lights makes the
        preview window sort of glitchy")."""
        if light.get('mesh'):return self._outline_selected(scene,light['mesh'],0)
        try:
            from . import light_pick,selection_outline
            rect=self.preview.image_rect()
            size=(max(1,int(round(rect.width()))),max(1,int(round(rect.height()))))
            shape=light_pick.outline(scene,light,size);seen=light_pick.in_view(scene,light)
            if shape is None or not (light_pick.within(shape,size) if seen else all(0<=x<=size[0] and 0<=y<=size[1] for x,y in shape)):return ''
            if getattr(self,'_outline',None) is None:self._outline=selection_outline.outline_class()(self.preview)
            image=selection_outline.outline_image([shape],size)
            if not seen:selection_outline.tinted(image,shape)
            self._outline.show_outline(image,rect)
            return ''
        except Exception as exc:
            return ' (no outline: %s)'%exc

    def select_item(self,identity,name,mode='set',outlined=False):
        """Select in Modo an item the Diagnostics name (takes_view.Board.pick), by its identifier. mode: as of mesh_at. outlined: a mesh or
        a light shows where it is in the picture, as one clicked on there does."""
        try:
            import modo
            try:item=modo.Scene().item(identity)
            except LookupError:
                self.status.setText('%s is no longer in the scene.'%name);return
            if mode=='remove':
                lx.eval('select.item {%s} remove'%item.id)
                self.status.setText('Deselected %s.'%item.name);return
            missed=''
            scene=self._picked_scene() if outlined else None
            if scene and scene.get('camera'):
                from .focus import of_item
                from .light_pick import lights
                found=of_item(scene,item.id);light=None if found else next((one for one in lights(scene) if one['identity']==item.id),None)
                missed=self._outline_selected(scene,*found) if found else self._outline_light(scene,light) if light else ''
            if mode!='add':lx.eval('select.drop item')
            lx.eval('select.item {%s} add'%item.id)
            self.status.setText('Selected %s.%s'%(item.name,missed))
        except Exception as exc:
            self.status.setText('Cannot select %s: %s'%(name,exc))

    def _outline_selected(self,scene,mesh,number):
        """The orange outline around the mesh a click selects (selection_outline), over the picture for a moment, fading
        in and out (the user, 2026-12-18). Where it cannot be drawn the selection stands without it: what to say of that,
        else nothing."""
        try:
            from . import selection_outline
            rect=self.preview.image_rect()
            if rect.isEmpty():return ''
            size=(max(1,int(round(rect.width()))),max(1,int(round(rect.height()))))
            image=selection_outline.picture(scene,mesh,number,size)
            if image is None:return ''
            if getattr(self,'_outline',None) is None:self._outline=selection_outline.outline_class()(self.preview)
            self._outline.show_outline(image,rect)
            return ''
        except Exception as exc:
            return ' (no outline: %s)'%exc

    def volume_at(self,point):
        """Select in Modo the VDB volume under a point of the image, where it is thick (volume_pick): the kit's VDB item,
        or the item of a VDB read with a MoonRay scene."""
        try:
            rect=self.preview.image_rect()
            if rect.isEmpty() or not rect.contains(QtCore.QPointF(point)):
                self.status.setText('Right-click inside the rendered image to select its volume.');return
            scene=self._picked_scene()
            if not scene or not scene.get('camera'):
                self.status.setText('Render once, then pick the volume.');return
            from .volume_pick import volume_at
            depth,*found=volume_at(scene,(point.x()-rect.left())/rect.width(),(point.y()-rect.top())/rect.height())
            if depth is None:
                waiting=found[0] if found else []
                self.status.setText('Reading %s; pick again in a moment.'%', '.join(waiting) if waiting else 'No volume there.');return
            identity,name=found
            import modo
            try:item=modo.Scene().item(identity.split('|')[0])
            except LookupError:
                self.status.setText('The volume there (%s) is not an item Modo can select.'%name);return
            lx.eval('select.drop item')
            lx.eval('select.item {%s} add'%item.id)
            self.status.setText('Selected %s.'%item.name)
        except Exception as exc:
            self.status.setText('Cannot select the volume: '+str(exc))

    def _clay(self):
        action=self.clay_group.checkedAction()
        return action.data() if action is not None else 'materials'

    def _solo_meshes(self,*_):
        import modo
        from . import solo
        chosen=[item for item in modo.Scene().selected if item.type=='mesh']
        if not chosen:self.status.setText('Select one or more meshes to solo them.');return
        solo.solo_meshes([item.id for item in chosen],', '.join(item.name for item in chosen[:3])+(' ...' if len(chosen)>3 else ''))

    def _solo_material(self,*_):
        import modo
        from . import solo,properties
        chosen=[]
        for item in modo.Scene().selected:
            if item.type=='mask':
                chosen+=[child for child in item.children() if properties.is_material(child)]
            elif properties.is_material(item):
                chosen.append(item)
        if not chosen:self.status.setText('Select a material (or its material group) in the Shader Tree to solo it.');return
        solo.solo_materials([item.id for item in chosen],', '.join(item.name for item in chosen[:3]))

    def _solo_stop(self,*_):
        from . import solo
        solo.clear()

    def _solo_menu(self,parent):
        """Solo (solo.py), in the picture's right-click menu: one node of a graph, one material's meshes or the selected
        meshes, in the preview alone. Its title says what is soloed. (The menu and its actions are made first and then
        added: what a menu makes for a label cannot be used afterwards in Modo's Qt.)"""
        from . import solo
        state=solo.current()
        menu=QtWidgets.QMenu('Solo: '+state['label'] if state else 'Solo',parent);menu.setToolTipsVisible(True)
        for label,call,tip in (('Solo Selected Meshes',self._solo_meshes,'Preview only the selected meshes; the rest of the scene is left out of the preview.'),
                               ('Solo Selected Material',self._solo_material,'Preview only the meshes that wear the selected material.'),
                               ('Stop Solo',self._solo_stop,'Preview the whole scene again.')):
            action=QtWidgets.QAction(label,menu);action.setToolTip(tip);action.triggered.connect(call);menu.addAction(action)
            if label=='Stop Solo':action.setEnabled(bool(state))
        return menu

    def _solo_changed(self):
        if self.disposed:return
        from . import solo
        state=solo.current()
        self._preview_changed(0)
        if state:self.status.setText('Solo: '+state['label']+'. Right-click the picture, Solo > Stop Solo, for the whole scene again.')

    def _clay_changed(self,action):
        self.preferences.set('clay',action.data());self._preview_changed(0)

    def _rt_motion_changed(self,on):
        self.preferences.set('rt_motion_blur',bool(on))
        if self.ipr_mode.isChecked():self._preview_changed(0)

    def _rt_blur(self):
        """Whether realtime may show motion blur (Options > Motion Blur in RT): where it is off, RT shows none."""
        return bool(self.preferences.get('rt_motion_blur'))

    def _handoff_shown(self):
        """Show Handoff Tiles where it applies: over a render, and over realtime only where the kit's own setting
        handoff_tiles_realtime asks (preferences: off, as a realtime preview starts again at every edit)."""
        shown=self.handoff_tiles.isChecked() if hasattr(self,'handoff_tiles') else self.preferences.get('handoff_tiles')
        realtime=hasattr(self,'rt') and self.rt.isChecked()
        return bool(shown) and (not realtime or bool(self.preferences.get('handoff_tiles_realtime')))

    def _overlay_changed(self,*args):
        self.preferences.set('show_buckets',self.show_buckets.isChecked())
        self.preferences.set('worker_tiles',self.worker_tiles.isChecked())
        self.preferences.set('handoff_tiles',self.handoff_tiles.isChecked())
        self.preview.set_worker_overlay(self.worker_tiles.isChecked())
        self.preview.set_show_handoff(self._handoff_shown())
        self.preview.set_show_buckets(self.show_buckets.isChecked() and not self._following)

    def _preferences_followed_now(self):
        """A preference changed in Modo's Preferences or Preview Preferences: RT as it can now be, and the buffers. PBR
        validity switched either way changes what MoonRay's renders hold (rdla): a preview following the scene renders
        again with it, or with the standard outputs once it is off."""
        self._sync_rt()
        from .native import pbr_validity
        validity=pbr_validity()
        changed=validity!=getattr(self,'_validity_held',validity)
        self._validity_held=validity
        self._limit_buffers()
        if changed and getattr(self,'_following',False):self.preview_timer.start()

    def _preferences_changed(self):
        self.status.setText('Preview preferences saved.')
        # Realtime with MoonRay XPU on the processor may have been switched: RT is offered or not at once, and Modo's
        # Preferences page, which has the same switch, shows it as it now is.
        self._sync_rt()
        try:
            from . import property_notifications
            property_notifications.notify()
        except Exception:pass
        self.refine_timer.stop()
        if self._following:self.preview_timer.start()

    def _mark_display(self):
        """EV and γ lit, as Render is while on, while their value is one of the user's (not 0, not 1): the picture is
        then not shown as rendered."""
        lit='QToolButton{background-color:#f49c1c;color:#1a1a1a;border:1px solid #ffb84d;border-radius:3px;font-weight:bold;}'
        for button,box,plain in ((getattr(self,'exposure_reset',None),getattr(self,'exposure',None),0.0),
                                 (getattr(self,'gamma_reset',None),getattr(self,'gamma',None),1.0)):
            if button is None or box is None:continue
            changed=abs(box.value()-plain)>1e-9
            if button.property('changed')!=changed:
                button.setProperty('changed',changed);button.setStyleSheet(lit if changed else '')

    def _exposure_toggle(self):
        """EV pressed: the exposure set back to 0, the one it had kept; pressed again while it is 0, that one back."""
        now=self.exposure.value()
        if abs(now)>1e-9:
            self._exposure_kept=now;self.exposure.setValue(0.0)
        elif getattr(self,'_exposure_kept',None) is not None:
            self.exposure.setValue(self._exposure_kept)

    def _gamma_toggle(self):
        """γ pressed: the gamma set back to 1, the one it had kept; pressed again while it is 1, that one back."""
        now=self.gamma.value()
        if abs(now-1.0)>1e-9:
            self._gamma_kept=now;self.gamma.setValue(1.0)
        elif getattr(self,'_gamma_kept',None) is not None:
            self.gamma.setValue(self._gamma_kept)

    def _gamma_changed(self,value):
        self.preferences.set('display_gamma',float(value))
        self.preview.set_gamma(value)

    def _channel_clicked(self,key,*_):
        """A channel's button pressed: lit, it shows that channel; pressed again, the whole picture."""
        self._channel_chosen(key if self.channels[key].isChecked() else 'rgb')

    def _channel_chosen(self,channel):
        """One colour is the picture's own channel shown as greys; alpha is the render's alpha output, shown in the
        picture's place; 'rgb' is the whole picture again."""
        if channel=='a':
            index=self.buffer.findData('alpha')
            if index<0 or self.buffer.view().isRowHidden(index):
                self.status.setText('This engine gives the preview no alpha; choose MoonRay to see it.')
                channel='rgb'
            elif self.buffer.currentData()!='alpha':
                self._before_alpha=self.buffer.currentData()
        # Only the one chosen is lit.
        for key,button in self.channels.items():button.setChecked(key==channel)
        if channel=='a':
            self.buffer.setCurrentIndex(self.buffer.findData('alpha'));self.preview.set_channel('rgb');return
        if self._before_alpha is not None and self.buffer.currentData()=='alpha':
            self.buffer.setCurrentIndex(max(0,self.buffer.findData(self._before_alpha)))
        self._before_alpha=None
        self.preview.set_channel(channel)

    def _region_drawn(self,left,top,right,bottom):
        """A rectangle dragged in the picture is the region to render."""
        region=[round(min(1.0,max(0.0,v)),4) for v in (left,top,right,bottom)]
        if region[2]-region[0]<.005 or region[3]-region[1]<.005:return
        # Realtime goes on with it, from what is rendered already (the user, 2026-12-31: "drawing a region mid-RT doesn't need RT to be stopped
        # and restarted"). MoonRay's own begins the region anew, as any edit, and stays on as well ("it shouldn't turn off RT"). With
        # realtime off, marking a region renders nothing until it is asked for; nor does it over a draft's lines.
        live=self._region_live();full=live and self._region_full()
        if self._following and self.draft.isChecked():self._follow(False)
        self._store(region=region,region_enabled=True)
        self.preview.set_region(region,True,live)
        if live:
            self._settled()
            self.status.setText('Region: it has all %d samples already. Raise RT pixel samples in Preferences to refine it further.'%full if full else
                                'Region: it alone is rendered now. Press Region again for the whole picture.');return
        if self._following:self.status.setText('Region: it alone is rendered now. Press Region again for the whole picture.');return
        self.status.setText('Region set: %d%% to %d%% across, %d%% to %d%% down.'%(region[0]*100,region[2]*100,region[1]*100,region[3]*100))
        # It is only marked, its outline moving round it: Render, or RT, is what renders it.
        self.status.setText('Region marked. Press %s to render it.'%'Render')

    def _draft_toggled(self,enabled):
        """Draft on: lines in place of a render, and the whole frame kept in view. Off: the render again."""
        from . import draft
        self.preview.whole=bool(enabled)
        self.preview.paper=draft.PAPER if enabled else None
        if enabled:
            try:self._draft_time=lx.service.Selection().GetTime()
            except Exception:self._draft_time=None
            self._draft_hasty=True
            self._draft_render=None
            # The meshes cut from the camera as it stands now, and held so while Draft is on (_submit).
            from . import moonlightipr_detail
            moonlightipr_detail._DICING['camera']=None
            self.draft_timer.start()
        else:self.draft_timer.stop()
        if enabled:
            # Draft and realtime are one or the other: Draft switched on takes realtime off, as realtime switched
            # on takes Draft off (_rt_toggled). Realtime's switch goes off with it, and the RT button says so: left on,
            # the button said RT On over the draft and the next render followed the scene again.
            if self._following:
                self.stop()
                if self._following:self._follow(False)
            if self.ipr_mode.isChecked():self.ipr_mode.setChecked(False)
            self._sync_rt()
            self.render_once()
            return
        self._draft_image=self._draft_render=None;self._draft_engine=False;self.preview.nominal=None
        # The render made before the draft is of the scene as it was then. Where the draft has since drawn another
        # scene, or Modo tells of a change not yet looked at, that render is stale and is not put back.
        stale=self._whole is not None and (getattr(self,'_whole_digest',None)!=self.last_digest or self.changes.full or bool(self.changes.items))
        if self._whole is not None and not stale:
            # Shown again as it was; nothing is rendered, the scene being the same.
            self._paste()
            self.status.setText('Draft off.');return
        # Nothing to put back: the lines are not left standing as though they were a render.
        self._whole=None;self._part=None
        self._held=True
        self.preview.clear();self.image_info.setText('')
        if self._following:self.preview_timer.start()
        else:self.status.setText('Draft off. The scene has changed since it was rendered: press Render for the picture.' if stale
                                 else 'Draft off. Press Render for the picture.')

    def _draft_tick(self):
        """While Draft is on: redraw its outlines when the scene changes, without being asked. With realtime on the
        scene is being followed already and this has nothing to do."""
        if self.disposed or not self.draft.isChecked():
            self.draft_timer.stop();return
        if self._following or self.preview_lock.isChecked() or self._output_busy() or not self.changes.registered:return
        try:
            from .interaction import dragging
            # Draft is the interactive view: a drag (the camera navigated, an item moved, points pulled) is drawn step
            # by step as it goes, whatever Follow drags says for realtime. Up to 0.5.5.1.1 a drag was waited out and
            # drawn once the button came up.
            held=dragging()
            # (A joint pulled in Modo's own view, found below: drawn once it is let go.)
            if held and self.left_to_modo or not held and self._skin_awaited():return
            if not held:
                self._draft_drag_read=self.left_to_modo=False;self._drag_reshaped={}
                # The camera looked through, kept watched while the mouse is up, for a drag's steps to be set against:
                # Modo tells of a camera navigated in a viewport only once the mouse is let go (_camera_watch).
                self._camera_watch()
            # One picture at a time: the next is begun when this one is shown, so that each is seen and none piles up
            # behind another. A draft is drawn flat out (_submit), so this is the time the lines take to draw.
            if self._rendering:return
            # Nor is an animation playing in Modo drawn frame by frame: the frame it stops on is. A time dragged by hand
            # is followed as any drag is.
            if not self._time_settled() and not held:return
            time=lx.service.Selection().GetTime()
            moved=time!=getattr(self,'_draft_time',time)
            # Where the camera looked through now stands, while a drag may be moving it.
            polled=self._camera_moved() if held and not self.changes.full else set()
            if polled:self.changes.items.update(polled)
            # The camera this drag has moved (a viewport navigated through it), kept to the release: every step of the drag
            # carries where it now stands, not only those whose poll found it moved further. A step told of something else
            # (the camera item's own notice, a light) was built on the capture kept from the drag's start, its camera where
            # the drag began, or read the camera item, which Modo moves only at the release: the picture snapped back to
            # the drag's start for a step (the user, 2026-12-05).
            carried=self._drag_carried(held,polled)
            if not (self.changes.full or self.changes.items or moved):
                # Nothing new. Outlines drawn in haste during a drag are drawn again with care once it is over.
                if not held and getattr(self,'_draft_hasty',False) and getattr(self,'_kept_capture',None) is not None:
                    self._draft_hasty=False
                    self._draft_submit(self._kept_capture)
                return
            # A draft's lines show no motion blur, whatever the preview's blur and motion vectors are set to: they are not
            # read at the shutter's ends. (Up to 0.5.5.1.1 a blurred preview sent every draft redraw through a whole
            # render read, and none was drawn while a drag went on.)
            # Reading every mesh out of Modo again is most of what a redraw takes (a second of 1.3 on a scene of 266
            # meshes), and most edits leave the meshes as they are. As when a scene is followed, only what the
            # edit touched is read again: where things stand, a material, the meshes named, or all of it.
            import modo
            full,items=self.changes.consume()
            reuse=not full and not moved and bool(items) and self._geometry_cache is not None and self._scene_mark()==self._scene_id
            if reuse:
                from .incremental import classify
                reuse=classify(modo.Scene(),items,self._geometry_cache,self._drag_reshaped if held else None)
            # As realtime has it (_live_tick): what bends a heavy mesh is left to Modo while it is pulled there.
            if held and not polled and self._modo_redraws() and (self._bends(reuse) or reuse is False and self._may_bend()):
                self.left_to_modo=True;self.changes.put_back(full,items);return
            if held and reuse is False:
                if getattr(self,'_draft_drag_read',False):
                    # A drag is followed as it goes, picture after picture: where things now stand, how they are shaded,
                    # or the meshes it changed read again (a draft's lines are of their shapes alone, and points pulled
                    # are drawn as they move). One that needs the whole scene read again waits for the button to come
                    # up: what Modo told of is put back to be looked at then.
                    self.changes.put_back(full,items);return
                # But the first step of a drag often makes something new in the scene (an item's first move gives it
                # a place of its own), which needs the scene read whole. That is done once in a drag, so that the
                # rest of it can be followed.
                self._draft_drag_read=True
            self._draft_time=time
            scene=None
            if held and reuse in (True,'transforms') and getattr(self,'_kept_capture',None) is not None:
                # A step of a drag that only moves things: the scene drawn last with where things stand made new, as
                # realtime's drags are (incremental.move_only). The camera navigated in a viewport that looks through it
                # stands where that viewport looks from (_camera_moved): Modo moves the camera item itself only once the
                # mouse is let go, and read from Modo every step was drawn from where the drag began.
                from .incremental import move_only
                scene=move_only(modo.Scene(),self._kept_capture,[identity for identity in items if identity not in carried],
                                camera_moved=bool(carried),camera_matrix=getattr(self,'_camera_place',None) if carried else None,
                                loose=(self._geometry_cache or {}).get('_loose_items') or (),watched=next(iter(carried),None))
                if scene is not None:self.__dict__.setdefault('_moved_since_read',set()).update(items)
            # In the middle of a drag the outlines are drawn in fewer passes, so that more pictures of it are shown.
            # A change is shown first in a quick, small picture, and then, once that is up and nothing more has
            # changed, in a fine one.
            self._draft_hasty=True
            if scene is None:
                scene=self._capture(reuse)
                # Read the usual way in the middle of a drag: the camera where the drag has brought it (_carry_camera).
                if held and carried:scene=self._carry_camera(scene,carried)
            self._draft_submit(scene)
        except Exception as exc:
            self._draft_quiet=False
            self.status.setText('Draft could not follow the scene: '+str(exc))

    def _draft_submit(self,scene):
        """Redraw the draft for a change it followed by itself. Nothing in the window but the picture changes: no
        status, bar or button comes and goes with each picture, which made following look like starting over."""
        self._draft_quiet_asked=True
        try:self._submit(scene)
        except Exception:
            self._draft_quiet=False;raise

    def _draft_region(self):
        values=self._settings_values()
        region=values['region'] if values['region_enabled'] else None
        return tuple(region) if region and tuple(region)!=(0.0,0.0,1.0,1.0) else None

    def _draft_show(self):
        """The lines, with the last render of the region now set laid on them."""
        from . import draft
        region=self._draft_region()
        rendered=self._draft_render[1] if self._draft_render and self._draft_render[0]==region else None
        self.preview.set_image(draft.over(self._draft_image,rendered,region))
        # A draft is not of a size worth naming: it is drawn small and then finely, and is not the render.
        self.image_info.setText('Draft')

    def _probe(self,x,y):
        """Say what is under the pointer: the render's own linear values where they are held, else what is on screen."""
        # (With two takes compared, of the one there: takes_view.)
        picture,own=self.preview.compare.pointed();seen=self.preview.looked()
        if x<0 or picture.isNull():
            self.probe.setText('');self.swatch.setVisible(False);return
        told=self.preview.compare.told(x,y)
        if told is not None:
            # (A picture of the Diagnostics: its colours stand for what it says.)
            self.probe.setText('<span style="color:#8a8f99">%d, %d</span>&nbsp;&nbsp;%s'%(x,y,html.escape(told)));self.swatch.setVisible(False);return
        # A draft is drawn finer than it is spoken of: the place given is found again in the picture as it is drawn.
        named=self.preview.nominal or (seen.width(),seen.height())
        shown=QtGui.QColor(picture.pixel(min(picture.width()-1,x*picture.width()//named[0]),min(picture.height()-1,y*picture.height()//named[1])))
        self.swatch.setStyleSheet('background-color: %s; border: 1px solid #101010;'%shown.name());self.swatch.setVisible(True)
        import struct
        frame=self.renderer.buffers.displayed or {}
        def linear(key,count):
            # A picture that came drawn (buffer_cache.show_ready): the numbers held are of one before it.
            if self.renderer.buffers.ready_shown or not own:return None
            # A buffer held in memory is rows of three floats, the bottom row first.
            held=(frame.get('linear') or {}).get(key) or ((self.renderer.buffers.progressive_frames.get(key) or {}).get('linear') or {}).get(key)
            if not held or (held[0],held[1])!=(self.preview.image.width(),self.preview.image.height()):return None
            try:return struct.unpack_from('<3f',held[2],((held[1]-1-y)*held[0]+x)*12)[:count]
            except struct.error:return None
        values=linear(frame.get('key','beauty'),3)
        alpha=linear('alpha',1)
        kind='linear'
        if values is None:
            values,kind=(shown.redF(),shown.greenF(),shown.blueF()),'display'
        # Each value in its own colour: red, green, blue, and alpha in white.
        parts=['<span style="color:#8a8f99">%d, %d</span>'%(x,y)]
        parts+=['<span style="color:%s">%s&nbsp;%.4f</span>'%(ink,name,value) for name,ink,value in zip('RGB',('#ff5f52','#55d27a','#5b9bff'),values)]
        if alpha:parts.append('<span style="color:#ffffff">A&nbsp;%.4f</span>'%alpha[0])
        parts.append('<span style="color:#8a8f99">%s</span>'%kind)
        self.probe.setText('&nbsp;&nbsp;'.join(parts))

    def _region_toggled(self,enabled):
        # Switched on, the button only readies the drag: nothing is rendered anew until a region is drawn.
        # Switched off, the region is forgotten, so that the next one is drawn from nothing.
        self._region_armed=bool(enabled)
        # Over a draft's lines the tool takes following off: the region is marked and then rendered when asked, not as it is drawn.
        live=self._region_live()
        if enabled and self._following and self.draft.isChecked():
            self._follow(False)
            self.status.setText('Realtime is off while a region is marked. Press RT Off to render it.')
        self.preview.set_region(None,enabled)
        if enabled or not self._settings_values()['region_enabled']:return
        self._store(region=[0.0,0.0,1.0,1.0],region_enabled=False)
        # (A realtime that cannot go on with a region renders the whole frame as it follows any other setting.)
        if self._following and not live and not self.draft.isChecked():self.status.setText('The whole picture again.');return
        self._settled()
        if self.draft.isChecked():
            # The lines are drawn over where the region was, which costs nothing.
            if self._following:self.preview_timer.start()
            else:self.render_once()
        # Realtime goes on with the whole picture (told of by _settled).
        elif live:self.status.setText('The whole picture again, from where it stood.')
        # Nothing is rendered for it: the whole frame as it last was comes back, with the region as it was rendered.
        else:self._paste()

    def _region_live(self,values=None):
        """Whether realtime goes on with a region as it is drawn: every sample into it from then on, the rest of the picture as it is, nothing begun
        anew (render.Renderer.region)."""
        if not self._following or self.draft.isChecked():return False
        try:return bool(self.renderer.refines_region(self._engine(),self.runtime_path(),(values or self._settings_values()).get('execution_mode','auto')))
        except Exception:return False

    def _followed_settings(self):
        """The scene's settings that realtime follows: another of them is rendered anew. The region is not among them where realtime goes on with one
        (_region_live): it is told of it here, drawn or cleared, typed in the Render Settings or undone."""
        values=self._settings_values();left=('display','preview_buffer','aovs','moonlightipr_aovs','recovery','denoising','compositor')
        if self._region_live(values):
            left+=('region','region_enabled')
            region=self._region_set(values)
            if region!=self.renderer.__dict__.get('region_now'):self.renderer.region(region);self._region_told=True
        return {k:v for k,v in values.items() if k not in left}

    def _region_full(self):
        """The samples a pixel of MoonLightIPR's picture, where it has all that it may have: a region has no more either (the user, 2026-12-31). 0: it
        has not, or what there is of it is a region's."""
        if self._engine()!='moonlightipr' or self.renderer.__dict__.get('region_now'):return 0
        said=getattr(getattr(self.renderer,'moonlightipr',None),'samples_now',None)
        most=int(getattr(self.renderer,'moonlightipr_gathering',None) or self.preferences.get('moonlightipr/samples') or 0)
        return most if said and said[0]==getattr(self.renderer,'moonlightipr_serial',None) and said[1]>=most else 0

    def _region_set(self,values):
        """The region of the scene's settings, None where the whole frame is rendered."""
        region=tuple(float(v) for v in values['region']) if values['region_enabled'] else None
        return None if region==(0.0,0.0,1.0,1.0) else region

    def _settled(self):
        """Take the scene's settings as they now are for seen, so that following does not render for them."""
        self._live_settings=self._followed_settings()

    def _paste(self):
        """Show the last whole frame with the last region rendered laid in it, and keep it until something is rendered."""
        from . import draft
        whole,part=self._whole,self._part
        if whole is None:return
        self._held=True
        self.preview.set_image(draft.over(whole,part[1],part[0]) if part is not None and part[1].size()==whole.size() else whole)
        self.image_info.setText('%d x %d'%(whole.width(),whole.height()))

    def _camera_chosen(self,index):
        # The preview's own camera: nothing in the scene changes (host.through).
        self.preferences.set('preview_camera',str(self.camera.itemData(index) or ''))
        self._sync_cameras();self._fit_kept=None
        if self._following:self.preview_timer.start()
        else:self.status.setText('Applies to the next render in this window.')

    def _camera_colour(self):
        """The camera list's own text in yellow while it shows the render camera; its list keeps each entry's colour: the
        render camera's entry yellow, the others in the application's text colour. palette(text) gave them the box's own
        palette, which the yellow had just become, so every entry turned yellow."""
        render=not (self.camera.currentData() or '')
        if not render:
            self.camera.setStyleSheet('')
            return
        plain=QtWidgets.QApplication.palette(self.camera.view()).color(QtGui.QPalette.Text).name()
        self.camera.setStyleSheet('QComboBox{color:%s;} QComboBox QAbstractItemView{color:%s;}'%(RENDER_CAMERA_YELLOW,plain))

    def _preview_camera(self):
        """The preview's own camera's identity, '' for the render camera (a camera of another scene, or gone: '')."""
        try:chosen=str(self.preferences.get('preview_camera') or '')
        except Exception:return ''
        if not chosen:return ''
        try:
            import modo
            modo.Scene().item(chosen)
            return chosen
        except Exception:
            return ''

    def _sync_cameras(self):
        """List the cameras the preview can look through, with its own chosen."""
        from . import camera_choice
        try:entries,current=camera_choice.preview_choices(),self._preview_camera()
        except Exception:return
        if entries==getattr(self,'_cameras',None) and current==self.camera.currentData():return
        self._cameras=entries;blocker=QtCore.QSignalBlocker(self.camera)
        self.camera.clear()
        for label,identity in entries:
            self.camera.addItem(label,identity)
            # The render camera stands out in yellow (the user, 2026-12-17), the preview's own cameras plain.
            if not identity:self.camera.setItemData(self.camera.count()-1,QtGui.QColor(RENDER_CAMERA_YELLOW),QtCore.Qt.ForegroundRole)
        self.camera.setCurrentIndex(max(0,self.camera.findData(current)));del blocker
        # The list as wide as its longest entry with the room around its words (CameraEntries), however narrow the box.
        try:
            view=self.camera.view()
            scroll=view.verticalScrollBar().sizeHint().width() if self.camera.count()>self.camera.maxVisibleItems() else 0
            view.setMinimumWidth(view.sizeHintForColumn(0)+scroll+2*view.frameWidth())
        except Exception:pass
        self._camera_colour()

    def _commit_exposure(self):
        if self.disposed:return
        display=self._settings_values()['display']
        if abs(display['exposure']-self.exposure.value())<1e-9:return
        self._store(display=dict(display,exposure=self.exposure.value()))
        self._buffer_changed(0)

    # Settings: the scene's, and how the window follows them

    def _view_words(self):
        """How the picture is shown, in a few words: the view transform and the LUT, for the foot of the window. A film's
        buffer is shown in plain sRGB whatever the view (film_view)."""
        try:
            from pathlib import Path
            from . import modo_color
            held=self._settings_values()['display'];view=held.get('view','modo')
            seen=self.renderer.buffers.displayed or {}
            from .entities import filter_buffer
            if seen.get('film') and filter_buffer(seen.get('key'))==filter_buffer(self.buffer.currentData()):
                words='sRGB (film)'
                if held.get('lut_space')=='linear':held=dict(held,lut='')
            elif view=='modo':
                read=modo_color.RESOLVED
                words='Modo: %s, %s'%(read.get('name',''),read['view']) if read else 'sRGB'
            elif view=='ocio':words='OCIO: %s, %s'%(held.get('display',''),held.get('ocio_view',''))
            else:words={'aces':'ACES 1.3','aces2':'ACES 2.0','srgb':'sRGB','reinhard':'Highlight compression','raw':'Raw linear'}.get(view,str(view))
            if held.get('lut'):words+=' + LUT '+Path(held['lut']).name
            return words
        except Exception:return ''

    def _xpu2_previews(self):
        """Whether XPU2 renders this scene's preview: chosen in the preferences as they now stand, and the scene's
        Rendering Mode XPU or Auto (native.xpu2_renders)."""
        from . import native
        try:return native.xpu2_renders(self._settings_values().get('execution_mode','auto'))
        except Exception:return bool(native.xpu2())

    def _pauses(self,output=False):
        """Whether a render begun now is paused by the Render button rather than stopped (pauses): XPU2 renders the
        preview, under Safe Denoising, as the scene's settings and the preferences now stand."""
        from . import denoising
        try:safe=denoising.settings(self._settings_values()['denoising'])['safe']
        except Exception:safe=False
        return pauses(self._engine(),self._xpu2_previews(),safe,realtime=self._following or self.ipr_mode.isChecked(),
                      draft=self.draft.isChecked(),output=bool(output) or self._output_busy())

    def _denoise_switches_away(self):
        """What Smart Render and Safe Denoising do not apply to as the preview now renders, in a few words, or None:
        MoonRay LS, and RT with MoonRay on the standard XPU (render.py leaves both out for them). The user, 2026-12-21:
        "smart render/safe denoise should not apply to RT XPU moonray and moonray LS". XPU2's RT is as it was."""
        try:
            if self._engine()=='moonlightipr':return None
            if self._low():return 'MoonRay LS'
            if (self._following or self.ipr_mode.isChecked()) and not self._xpu2_previews():return 'RT with MoonRay XPU'
        except Exception:return None
        return None

    def _smart_on(self):
        """Whether Smart Render is on for the scene, and applies to the preview as it renders."""
        from . import denoising, native
        try:
            values=self._settings_values()
            if native.xpu2_renders(values.get('execution_mode','auto')):return False
            if self._denoise_switches_away():return False
            return denoising.settings(values['denoising'])['smart']!='off'
        except Exception:return False

    def _settings_values_stored(self):
        # (Read once for a drag's step, by _submit: nothing of them changes while Modo's thread is there.)
        once=self.__dict__.get('_settings_once')
        if once and 'stored' in once:return once['stored']
        try:stored=properties.scene_settings()
        except Exception:stored={}
        if once is not None:once['stored']=stored
        return stored

    def _settings_values(self):
        once=self.__dict__.get('_settings_once')
        if once and 'values' in once:values=dict(once['values'])
        else:
            # Modo's own colour management is read here, where Modo may be asked: the display code takes what was read.
            try:
                from . import modo_color
                modo_color.refresh()
            except Exception:pass
            values=scene_settings.complete(self._settings_values_stored())
            if once is not None:once['values']=dict(values)
        values['preview_buffer']=self.buffer.currentData()
        return values

    def runtime_path(self):
        return self.preferences.get('runtime')

    def _renderer_name(self):
        """The renderer the preview renders with, as what it says of the room left names it."""
        if self._engine()=='moonlightipr':return 'MoonLightIPR'
        try:
            from . import native
            if native.xpu2():return 'XPU2'
        except Exception:pass
        return 'MoonRay'

    def _watch_room(self):
        """Room on the drives a render writes to (disk_room), looked at every few seconds while a render is on: a drive
        nearly full is said among the notices, and where the render has also shown nothing new for a while, in the status,
        as what holds it up. A tester's XPU2 render of a car seemed to hang on a C: drive left with 90 MB free."""
        import time
        from . import disk_room
        rendering=bool(getattr(self,'_rendering',False))
        now=time.monotonic()
        if not rendering and getattr(self,'_disk_notice',None) is None:return
        found=[]
        if rendering:
            # (Looked at beside Modo; what was found is taken up at a poll after.)
            look=self.__dict__.setdefault('_room_look',disk_room.Look())
            if now-getattr(self,'_room_checked',0.0)>=disk_room.EVERY:self._room_checked=now;look.begin()
            found=look.take()
            if found is None:return
        notice,status=disk_room.said(found,rendering,now-getattr(self,'_shown_at',now),self._renderer_name())
        if notice!=getattr(self,'_disk_notice',None):
            self._disk_notice=notice
            self._set_notices(getattr(self,'_notices_given',[]))
        if status and status!=self.status.text():
            self.status.setText(status);self.status.setToolTip(status)

    def _watch_files(self):
        """The kit's files that are not its release's (install_audit), among the notices from when they are found until they
        are put right. (Nothing is looked at here.)"""
        from . import install_audit
        said=install_audit.current() or None
        if said!=getattr(self,'_files_notice',None):
            self._files_notice=said
            self._set_notices(getattr(self,'_notices_given',[]))

    def _shot(self,slot):
        """A timer that calls slot once each time it is started. (QTimer.singleShot has PySide make a timer and tie it up each time, half a millisecond of
        Modo's thread, two or three times a step of a drag.)"""
        timer=QtCore.QTimer(self);timer.setSingleShot(True);timer.setTimerType(QtCore.Qt.PreciseTimer);timer.timeout.connect(slot)
        return timer

    def _out_of_commands(self, slot):
        """slot, for a timer, run only once Modo is out of any command (host.command_running): a command that opens a
        dialog or a menu runs Qt's event loop inside itself, where the timers fire, and the scene was read or written
        halfway through the command (Modo crashed on a light converted, a layer's effect switched, the render camera
        changed with realtime on: a tester, 2026-11-29). Held, it is tried again 50 ms later, once however often the timer
        fires meanwhile."""
        from .host import command_running
        held = {'waiting': False}

        def run():
            if self.disposed:
                return
            if command_running():
                if not held['waiting']:
                    held['waiting'] = True
                    QtCore.QTimer.singleShot(50, again)
                return
            slot()

        def again():
            held['waiting'] = False
            run()
        return run

    def _poll(self):
        """Follow the scene's settings, which are edited in Modo's properties, not here."""
        # (Nor while something of the scene is pulled, which has the mouse: looked at once it is let go.)
        if self.disposed or self._steps_on():return
        try:self._watch_room()
        except Exception:pass
        self._watch_files()
        # And the engines Preferences > MoonRay > XPU2 allows.
        self._sync_engines()
        self._read_again()
        closed,created=self.changes.closed,self.changes.created
        self.changes.closed=self.changes.created=False
        # Closed, the scene rendered is told by another being open in its place, or by a new one made for it when it
        # was the last.
        if closed and self._rendered_scene is not None and (created or self._scene_key()!=self._rendered_scene):
            self._scene_closed()
        elif closed and self.ipr_mode.isChecked() and (created or self._scene_key()!=getattr(self,'_rt_scene',None)):
            # RT on with nothing rendered yet: switched off all the same, the next scene opened not followed unasked.
            self._rt_off_for_closed()
        try:
            scene_id=self._scene_mark()
            values=self._settings_values()
        except Exception:return
        opened=scene_id!=self._scene_id
        self.takes.look_at_scene(scene_id[0])
        if opened:
            from .moonlightipr_detail import forget_sea
            self._scene_id=scene_id;self._geometry_cache=None;self._shown=None;forget_sea()
        self._sync_cameras()
        self._hud_update()
        self._planned_follows(opened)
        from . import modo_color
        # With what was read of Modo's own colour management: changed in Modo, the picture is shown again by it.
        filters=self._display_filter_buffers()
        watched=(values['display'],values['denoising'],values['custom_aovs'],values['asset_settings'].get('working_space'),values['region_enabled'],repr(values['compositor']),repr(modo_color.RESOLVED),filters,
                 (tuple(values.get('aovs') or ()),tuple(values.get('moonlightipr_aovs') or ())))
        if watched==self._shown:return
        previous,self._shown=self._shown,watched
        self._sync_output_menu(values['custom_aovs'],filters)
        # The Composite buffer is made again by the graph as it now is, of the render that is kept.
        self.renderer.buffers.compositor.stored(values['compositor'])
        if not self.display_timer.isActive():
            blocker=QtCore.QSignalBlocker(self.exposure);self.exposure.setValue(values['display']['exposure']);del blocker
            # Set quietly: lit by hand, as its signal is held.
            self._mark_display()
        # The button is lit by a region being rendered, or by its being ready for one to be drawn.
        armed=values['region_enabled'] or getattr(self,'_region_armed',False)
        blocker=QtCore.QSignalBlocker(self.region_enabled);self.region_enabled.setChecked(armed);del blocker
        self.preview.set_region(values['region'] if values['region_enabled'] else None,armed,self._region_live(values))
        if previous is None:return
        if previous[1]!=watched[1]:self._denoising_changed()
        # An AOV ticked or unticked in Render Settings: listed, or not, at once (rendered from the next render).
        if previous[8]!=watched[8]:self._limit_buffers()
        # The graph changed while the Composite is the buffer chosen: it is shown, or said to be nothing yet.
        if previous[0]!=watched[0] or previous[3]!=watched[3] or previous[6]!=watched[6] or (previous[5]!=watched[5] and self.buffer.currentData()=='composite'):self._buffer_changed(0)

    def _smart_chosen(self,level):
        """Smart Render chosen from the picture's menu: written to the scene's settings."""
        try:
            from .denoising import one_or_other
            stored=dict(self._settings_values()['denoising']);was=stored.get('safe');stored['smart']=level
            one_or_other(stored,'smart')
            # Smart Render stops a render for the denoiser to finish (denoising.settings): with the Denoiser Off it was
            # stored and never applied. Chosen here, it brings a denoiser: OptiX on an NVIDIA graphics card, Open Image
            # Denoise where there is none (hardware.denoiser).
            given=level!='off' and stored.get('engine','off')=='off'
            if given:
                from .hardware import denoiser
                stored['engine']=denoiser()
            if not self._store(denoising=stored):return
        except Exception as exc:
            self.status.setText('Cannot set Smart Render: '+str(exc));return
        self._hud_update()
        self.status.setText('Smart Render is off.' if level=='off' else 'Smart Render is on: a MoonRay render stops once it is clean enough for the denoiser.'
                            +(' Safe Denoising is switched off.' if was else '')+(' The Denoiser is set to %s.'%('OptiX' if stored['engine']=='optix' else 'Open Image Denoise') if given else ''))

    def _safe_chosen(self,on):
        """Safe Denoising switched on or off from the picture's menu, written to the scene's settings as its render
        settings write it. The Denoiser is Render Settings' own, left as it is: switched on with it Off, nothing is
        written and the status says to choose one. (A denoiser's name, as the menu once offered, is taken as on.)"""
        on=bool(on) and on!='off'
        try:
            from .denoising import one_or_other
            stored=dict(self._settings_values()['denoising']);was=stored.get('smart','off')!='off'
            named=DENOISER_NAMES.get(stored.get('engine','off'))
            if on and not named:
                self.status.setText('Choose a Denoiser in Render Settings first: Safe Denoising denoises with it.');return
            stored['safe']=on
            one_or_other(stored,'safe')
            if not self._store(denoising=stored):return
        except Exception as exc:
            self.status.setText('Cannot set Safe Denoising: '+str(exc));return
        self._hud_update()
        self.status.setText('Safe Denoising is on, with %s (the Denoiser in Render Settings).'%named+(' Smart Render is switched off.' if was else '')
                            if on else 'Safe Denoising is off.')

    def _hud_words(self):
        """The modes worth saying at the foot of the picture: each a line."""
        words=[]
        try:
            values=self._settings_values()
            # Motion blur where the camera rendered through or the render settings ask for it: MoonLightIPR's (read for
            # its motion vectors whatever it shows, said only where it blurs) and MoonRay's realtime under XPU2.
            if self._preview_blurred() and not (self._engine()=='moonlightipr' and not self._moonlightipr_blur()):words.append('Motion Blur')
            from . import native
            xpu2=native.xpu2_renders(values.get('execution_mode','auto'))
            # Neither said under RT with MoonRay XPU, where neither applies (_denoise_switches_away).
            away=self._denoise_switches_away()
            if self.preview_engine.currentData()=='moonray' and values['denoising'].get('safe') and values['denoising'].get('engine','off')!='off' \
                    and not xpu2 and not away:
                words.append('Safe Denoiser')
            level=values['denoising'].get('smart','off')
            # Not while XPU2 renders the preview: Smart Render is MoonRay's, and is not applied then (render.py).
            # With the Denoiser Off it is not applied either (denoising.settings): said, not shown as if it were.
            if self.preview_engine.currentData()=='moonray' and level!='off' and not xpu2 and not away and values['denoising'].get('engine','off')=='off':
                words.append('Smart Render: needs a Denoiser')
            elif self.preview_engine.currentData()=='moonray' and level!='off' and not xpu2 and not away:
                from .smart_render import LEVELS
                watch=getattr(self.renderer,'smart',None)
                read=getattr(watch,'noise',None) if self._rendering else None
                # While it renders: how noisy the picture reads now, and at what it will be stopped.
                # Before there is a reading (a pass's first seconds, while the picture is still coarse), it says so.
                words.append('Smart Render: noise %.1f%%, stops at %.1f%%'%(100*read,100*LEVELS[level]) if read is not None
                             else 'Smart Render: stops at %.1f%% noise'%(100*LEVELS[level]) if self._rendering and watch is not None
                             # A render under way with no watcher: this one is not stopped by it (render.py says why).
                             else 'Smart Render: not watching this render' if self._rendering
                             else 'Smart Render')
        except Exception:pass
        return words

    def _hud_update(self):
        if self.disposed or not hasattr(self,'hud'):return
        words=self._hud_words()
        text='\n'.join(words)
        if text!=self.hud.text():self.hud.setText(text);self.hud.adjustSize()
        self.hud.setVisible(bool(words))
        if words:self._hud_place();self.hud.raise_()
        self._meter_place()
        live=getattr(self.preview,'live',None)
        if live is not None and live.shows():self.preview.update()

    def _meter_place(self):
        """The memory meter at the bottom right of the picture, above the HUD's own line where they would meet."""
        meter=getattr(self,'memory_meter',None)
        if meter is None or not meter.isVisible():return
        x=max(0,self.preview.width()-meter.width()-10);y=max(0,self.preview.height()-meter.height()-12)
        if self.hud.isVisible() and self.hud.geometry().intersects(QtCore.QRect(x,y,meter.width(),meter.height())):
            y=max(0,self.hud.y()-meter.height()-6)
        meter.move(x,y);meter.raise_()

    def _hud_place(self):
        """At the foot of the picture, in the middle."""
        self.hud.move(max(0,(self.preview.width()-self.hud.width())//2),max(0,self.preview.height()-self.hud.height()-12))

    def open_compositor(self):
        """The scene's compositor: a graph over the buffers of a finished render, whose output is the Composite buffer."""
        try:
            from .compositor_editor import open_editor
            open_editor(self)
        except Exception as exc:
            self.status.setText('Cannot open the compositor: '+str(exc))

    def _display_filter_buffers(self):
        """The scene's display filters that render, as (name, buffer): each is a picture of its own, with a second one over
        the denoised beauty where it is made from the beauty ("dwVintageFilter + Denoise", denoised_filters.buffers)."""
        import modo
        from . import denoised_filters, entities
        from .host import render_visible
        found=[]
        for name in entities.classes('displayfilter'):
            try:found+=[(item.name,item.id,name,denoised_filters.item_inputs(name,item)) for item in entities.items_of(modo.Scene(),name) if render_visible(item)]
            except (LookupError,RuntimeError,TypeError,AttributeError):pass
        # Asked for at every look at the scene's settings: worked out again only where the filters or their inputs changed.
        if found!=getattr(self,'_filters_found',None):
            self._filters_listed=denoised_filters.buffers(found);self._filters_found=found
        return self._filters_listed

    def _denoised_chosen(self):
        """Whether the buffer chosen is a denoised picture: the denoised beauty, or a display filter over it."""
        from .entities import over_denoised
        key=self.buffer.currentData()
        return key=='denoised_beauty' or over_denoised(key)

    def _undenoised_row(self):
        """The list's row that stands for the buffer chosen where nothing is denoised: a display filter as the render makes
        it for that filter over the denoised beauty, while it is listed, else the beauty."""
        from .entities import filter_buffer,over_denoised
        key=self.buffer.currentData()
        row=self.buffer.findData(filter_buffer(key)) if over_denoised(key) else -1
        return row if row>=0 and not self.buffer.view().isRowHidden(row) else self.buffer.findData('beauty')

    def _sync_output_menu(self,custom_aovs,filters=()):
        names=[(v['name'],v['name']) for v in custom_aovs if v['kind']!='cryptomatte']
        names+=list(filters)
        held={v.get('category','object'):v['name'] for v in custom_aovs if v['kind']=='cryptomatte'}
        names+=[(label,held.get(category,'crypto_'+category)) for category,label in CRYPTOMATTES]
        # The compositor's picture, first after MoonRay's own buffers. It is always listed; chosen while the scene's
        # graph does nothing, it says where to make one that does.
        names.insert(0,('Composite','composite'))
        if 'asset' in held:names.append(('Cryptomatte: Assets',held['asset']))
        from .moonlightipr_aovs import OWN
        base=2+len(options.AOVS)+len(OWN)
        if names==[(self.buffer.itemText(i),self.buffer.itemData(i)) for i in range(base,self.buffer.count())]:return
        key=self.buffer.currentData();blocker=QtCore.QSignalBlocker(self.buffer)
        while self.buffer.count()>base:self.buffer.removeItem(self.buffer.count()-1)
        from .entities import filter_buffer,over_denoised
        for label,name in names:
            self.buffer.addItem(label,name)
            if over_denoised(name):
                self.buffer.setItemData(self.buffer.count()-1,"This filter over the denoised picture: the render's noise is taken out first, and a film's grain stays.",QtCore.Qt.ToolTipRole)
        row=self.buffer.findData(key);gone=row<0
        # A display filter no longer made from the beauty has no picture over the denoised one: it is shown as rendered.
        if gone and over_denoised(key):row=self.buffer.findData(filter_buffer(key))
        self.buffer.setCurrentIndex(max(0,row));del blocker
        # The buffer that was shown is no longer in the list (the Composite, its graph emptied): the beauty is shown.
        if gone:self._buffer_changed(self.buffer.currentIndex())
        self._limit_buffers()

    def _engine(self):
        """The renderer behind the engine chosen: MoonRay LS is MoonRay."""
        chosen=self.preview_engine.currentData()
        return 'moonray' if chosen=='moonray_ls' else chosen

    def _rhea_rt(self):
        """Whether realtime is XPU2 RT with Rhea (Preferences: XPU2 RT engine)."""
        if self._engine()!='moonray':return False
        try:
            from . import native, xpu2_sampling
            return bool(xpu2_sampling.active()) and native.xpu2_rt_engine()=='rhea'
        except Exception:return False

    def _sync_engines(self):
        """The engines in the list, as Preferences > MoonRay > XPU2 has it: with XPU2, MoonRay and
        MoonLightIPR; with XPU, MoonRay LS between them. MoonRay LS chosen as XPU2 comes on becomes MoonRay, an engine
        changed as any other; the list otherwise changes without changing the engine chosen."""
        try:
            from . import native
            xpu2=bool(native.xpu2())
        except Exception:xpu2=False
        if xpu2==getattr(self,'_engines_xpu2',None):return
        self._engines_xpu2=xpu2
        if not hasattr(self,'_engine_tip'):self._engine_tip=self.preview_engine.toolTip()
        row=self.preview_engine.findData('moonray_ls')
        if xpu2 and row>=0:
            if self.preview_engine.currentData()=='moonray_ls':self.preview_engine.setCurrentIndex(self.preview_engine.findData('moonray'))
            blocker=QtCore.QSignalBlocker(self.preview_engine)
            self.preview_engine.removeItem(self.preview_engine.findData('moonray_ls'))
            del blocker
        elif not xpu2 and row<0:
            blocker=QtCore.QSignalBlocker(self.preview_engine)
            self.preview_engine.insertItem(self.preview_engine.findData('moonray')+1,'MoonRay LS','moonray_ls')
            del blocker
        self.preview_engine.setToolTip('\n'.join(line for line in self._engine_tip.split('\n') if not (xpu2 and line.startswith('MoonRay LS'))))
        # RT is MoonRay's with XPU2, or with the standard XPU on the processor where opted into (_rt_capable).
        if hasattr(self,'_sync_rt'):self._sync_rt()

    def _rt_capable(self):
        """Whether the engine chosen can follow the scene in realtime: MoonLightIPR, or MoonRay
        where XPU2 renders the preview (Preferences > MoonRay > XPU2), or MoonRay on the processor where that is
        opted into (Preferences > MoonRay > XPU (graphics card) > Realtime with MoonRay XPU, on the processor), MoonRay
        LS's quick renders among them: with Draft, the same either-or as XPU2's (_rt_toggled, _draft_toggled)."""
        engine=self.preview_engine.currentData()
        if engine=='moonlightipr':return True
        if self._engine()!='moonray':return False
        if self.preferences.get('xpu_realtime_mode')!='off':return True
        if engine!='moonray':return False
        try:
            from . import native
            return bool(native.xpu2())
        except Exception:return False

    def _rt_toggled(self,on):
        """The RT switch: realtime on, the preview follows the scene from now; off, realtime ends, its picture kept, and
        the Render button is free again. Not while a render runs or stops: Stop it first."""
        if getattr(self,'_rt_syncing',False):return
        if on and self.draft.isChecked():
            # Realtime switched on takes Draft off (as Draft switched on takes realtime off, _draft_toggled). Where the
            # draft's render is under way it is stopped first, and realtime comes on once it has (_set_rendering): a
            # stop may take a moment to keep what it rendered, and realtime does not start over a render.
            self.draft.setChecked(False)
            if self._rendering or getattr(self,'_stopping',False):
                self._rt_after_stop=True
                if not getattr(self,'_stopping',False):self.stop()
                if self._rendering or getattr(self,'_stopping',False):
                    self.status.setText('Draft off: realtime comes on as the draft stops.');self._sync_rt();return
                self._rt_after_stop=False
        if on and (not self._rt_capable() or self._output_busy() or self._rt_blocked()):
            if not self._rt_capable():
                self.status.setText('Realtime is MoonLightIPR\'s, or MoonRay\'s with XPU2 chosen in Preferences > MoonRay > XPU2, or on the '
                                    'processor with Preferences > MoonRay > XPU (graphics card) > Realtime with MoonRay XPU, on the processor.')
            self._sync_rt();return
        if on:
            # The scene realtime follows, which closing ends it (_poll, _rt_off_for_closed).
            self._rt_scene=self._scene_key()
            # Known before the buffers listed are gone over: a film chosen before RT gave way to the beauty.
            self._vintage_seen=self._through_vintage()
            self.ipr_mode.setChecked(True)
            self.start_render()
        else:
            self.ipr_mode.setChecked(False)
            # As MoonLightIPR rests when realtime goes off: the render stops where it stands, its picture kept.
            if self._rendering and not getattr(self,'_stopping',False) and not self._output_busy():self.stop()
        self._sync_rt()
        self._set_rendering(self._rendering)

    def _rt_blocked(self):
        """Whether a render other than realtime's runs, or one stops: RT is greyed until it is done. A draft's lines are
        not such a render: RT stays pressable over them, and takes Draft off (_rt_toggled)."""
        if self.draft.isChecked():return False
        return bool((self._rendering and not self.ipr_mode.isChecked()) or getattr(self,'_stopping',False))

    def _sync_rt(self):
        """Keep the RT switch saying whether realtime is on, and whether it can be with the engine chosen."""
        if not hasattr(self,'rt') or not hasattr(self,'renderer'):return
        self._rt_syncing=True
        try:
            on=bool(self.ipr_mode.isChecked())
            self.rt.setChecked(on);self.rt.setText('RT On' if on else 'RT Off')
            self.rt.setEnabled(self._rt_capable() and not self._output_busy() and not self._rt_blocked())
            self.rt.setToolTip('Realtime is on: the preview follows the scene as you edit it. Press to switch it off.' if on else
                               'A render is under way. Stop it, or let it finish, to switch realtime on.' if self._rt_blocked() else
                               'Realtime is off. Press to have the preview follow the scene as you edit it (MoonLightIPR, or '
                               'MoonRay with XPU2, or on the processor where opted into).' if self._rt_capable() else
                               'Realtime is MoonLightIPR\'s, or MoonRay\'s with XPU2 chosen in Preferences > MoonRay > XPU2, or on the '
                               'processor with Preferences > MoonRay > XPU (graphics card) > Realtime with MoonRay XPU, on the processor.')
        finally:self._rt_syncing=False

    def _live(self):
        """Whether the engine chosen is the realtime one, which follows the scene as it is edited."""
        return self.preview_engine.currentData()=='moonlightipr'

    def _low(self):
        """Whether the engine chosen is MoonRay LS: MoonRay rendering once, small and at few samples."""
        return self.preview_engine.currentData()=='moonray_ls'

    def _engine_changed(self,index):
        # The engine chosen, for a window made anew in this run of Modo (a workspace switched to).
        if not self.disposed:CHOSEN_ENGINE[0]=self.preview_engine.currentData() or CHOSEN_ENGINE[0]
        live=self._live()
        # Whatever was rendering or being followed is stopped: nothing renders for a change of engine. A realtime
        # engine is chosen with realtime off, and is switched on with its button, so that none starts by accident.
        if not self.disposed and not self._output_busy() and (self._following or self._rendering):self.stop()
        # Choosing an engine never switches realtime on, whatever is rendering as it is chosen (a draft's lines may
        # be): only its button does. Chosen with a render still stopping, a realtime engine took that render for
        # one to carry on from, and came on with Draft still on.
        self._choosing_engine=True
        try:
            if self.ipr_mode.isChecked():self.ipr_mode.setChecked(False)
        finally:self._choosing_engine=False
        if self._following and not self.disposed:self._follow(False)
        if live and not self.disposed:self.status.setText('Realtime is off. Press RT Off to switch it on.')
        if not self.disposed and self.draft.isChecked() and not self._output_busy():
            # A draft's region is rendered by the engine chosen: with another engine it is drawn again.
            self._draft_hasty=True
            QtCore.QTimer.singleShot(0,lambda:None if self.disposed or not self.draft.isChecked() else self.render_once())
        self._set_rendering(self._rendering)
        # MoonLightIPR follows edits as they happen, so look for them more often.
        self._look_every()
        self._limit_buffers()
        self._show_planned()

    def _sampling_words(self, engine, settings=None, pixel_samples=None, gathering=None, done=None):
        """How a picture is sampled, as the label beside it says it. MoonRay: uniform with its samples a pixel, or
        adaptive with the fewest and most (LS before it for MoonRay LS); MoonLightIPR: the samples a pixel it gathers,
        after those the picture holds so far (done) where they are known."""
        if engine=='moonlightipr':
            most=gathering or self.preferences.get('moonlightipr/samples')
            return '%d / %d ps'%(done,most) if done else '%d ps'%most
        from .options import render_values
        settings=render_values(settings or {})
        # XPU2 renders the preview: how it samples it (xpu2_sampling), not MoonRay's Uniform or Adaptive.
        from . import xpu2_sampling
        if engine=='moonray' and xpu2_sampling.active():
            # XPU2 RT with Rhea: Rhea's own words (its store, learning, in the status line: native.execution_status), not
            # XPU2's sampling (the user, 2026-11-22: the indicator "would replace the XPU2 render status, like its sampling").
            from . import native
            realtime=bool(getattr(self,'_following',False))
            if realtime and native.xpu2_rt_engine()=='rhea':
                said=str(getattr(self.renderer,'backend_status','') or '')
                return said if native.says_rhea(said) else 'Rhea'
            try:return xpu2_sampling.words(self._settings_values(),realtime=realtime)
            except Exception:pass
        return ('LS ' if engine=='ls' else '')+('Adaptive %d-%d ps'%(settings['min_adaptive_samples'],settings['max_adaptive_samples'])
                                               if settings['sampling_mode']==2 else 'Uniform %d ps'%pixel_samples)

    def _offer_denoised(self,offered):
        """Denoised Beauty in the buffer list, or not: MoonRay's realtime under XPU2 has none (its denoised pictures
        looked bad), and shows Beauty where it was chosen."""
        index=self.buffer.findData('denoised_beauty')
        if index<0:return
        view=self.buffer.view()
        if hasattr(view,'setRowHidden'):view.setRowHidden(index,not offered)
        if not offered and self.buffer.currentData()=='denoised_beauty':self.buffer.setCurrentIndex(self.buffer.findData('beauty'))

    def _planned_size(self):
        """The size the scene renders at: that of the camera it is rendered through (the preview's own, the Camera Sequence's
        for the frame, a MoonRay camera chosen, or else Modo's render camera), as the reading takes it."""
        import modo
        scene=modo.Scene()
        with host.through(self._preview_camera()):return host.picture_size(scene,host.rendered_camera(scene))

    def _planned_follows(self,opened):
        """While nothing is rendering, the label says the size the scene now renders at: a scene opened says its own
        camera's at once (it kept the one before, or the window's first), and a resolution or camera changed says the
        new one. Looked at twice a second, and at once when a scene is opened."""
        # A scene opened is said once nothing renders, whatever was said before (a render still stopping holds it).
        if opened:self._planned_said=None
        if self.disposed or self._rendering or getattr(self,'_following',False) or self.draft.isChecked():return
        try:
            if self._output_busy():return
        except Exception:return
        import time
        now=time.monotonic()
        if not opened and now-getattr(self,'_planned_looked',0.0)<0.5:return
        self._planned_looked=now
        try:size=tuple(self._planned_size())
        except Exception:return
        if opened or size!=getattr(self,'_planned_said',None):self._show_planned()

    def _show_planned(self):
        """The size and samples the engine chosen renders at, said beside the picture as soon as it is chosen, before
        anything is rendered with it. A draft says what it is, and keeps saying it."""
        if self.disposed or self.draft.isChecked():return
        try:
            scene_w,scene_h=self._planned_size()
            self._planned_said=(scene_w,scene_h)
            values=self._settings_values();get=self.preferences.get
            width,height=self._dimensions({'width':scene_w,'height':scene_h})
            engine=self._engine()
            if engine=='moonlightipr':
                # Realtime's samples a pixel while RT is on; a Render's (Render samples) while it is off.
                words=self._sampling_words('moonlightipr',gathering=None if self.ipr_mode.isChecked()
                                           else moonlightipr_render_samples())
            elif self._low():
                # As MoonRay LS has a scene prepared: no larger than its share of the render, and sampled to its own limit.
                from .ipr import prepare
                prepared,width,height=prepare({'width':scene_w,'height':scene_h,'render_settings':values['render']},width,height,
                                              values['samples'],None,get('ipr/samples'),get('ipr/error'),get('ipr/sampling'),share=self._preview_share({'width':scene_w,'height':scene_h}))
                words=self._sampling_words('ls',prepared['render_settings'],pixel_samples=prepared.get('_uniform_grid',1)**2)
            else:
                words=self._sampling_words('moonray',values['render'],pixel_samples=int(values['samples'])**2)
        except Exception:return
        text='%d x %d | %s'%(width,height,words)
        shown=self._view_words()
        if shown:text+=' | '+shown
        self.image_info.setText(text)

    def _order_buffers(self,only):
        """MoonLightIPR's list in a composite's order: the beauty, the light passes that add up to it (Diffuse,
        Glossy, Emission, Environment background), then what the camera sees first, Albedo among them. MoonRay's
        list keeps its own order, Albedo first."""
        if getattr(self,'_buffers_ordered_for',None)==only:return
        self._buffers_ordered_for=only
        row=self.buffer.findData('albedo')
        after=self.buffer.findData('environment_background' if only else 'moonlightipr_glossy')
        if row<0 or after<0:return
        target=after if row<after else after+1
        if row==target:return
        key=self.buffer.currentData();blocker=QtCore.QSignalBlocker(self.buffer)
        model=self.buffer.model();items=model.takeRow(row);model.insertRow(target,items)
        self.buffer.setCurrentIndex(max(0,self.buffer.findData(key)));del blocker

    def _xpu2_realtime(self):
        """Whether the preview is XPU2's realtime: MoonRay chosen, realtime following the scene, XPU2 rendering it. Not where
        it left the scene to MoonRay XPU, whose realtime has every buffer: a film could not be looked at in realtime, the
        scene seen through a dwVintageCamera whose glass XPU2 did not trace (_vintage_seen) being MoonRay's and the list
        XPU2's."""
        from . import native
        from .persistent import refusal
        return bool(self._engine()=='moonray' and getattr(self,'_following',False) and native.xpu2()
                    and not refusal(self.renderer.session,getattr(self,'_vintage_seen',False)))

    def _xpu2_films(self):
        """The dwVintageFilters whose film XPU2's realtime is seen through, by their buffers (film_told), where the preview is
        that and the kit's XPU2 makes them (native.xpu2_shows_film); none anywhere else."""
        from . import denoised_filters,native
        if not self._xpu2_realtime() or not native.xpu2_shows_film():return set()
        return denoised_filters.films(getattr(self,'_filters_found',None) or ())

    def _through_vintage(self):
        """Whether the camera the preview looks through is a dwVintageCamera, asked of Modo: before its scene is read."""
        try:
            import modo
            from . import entities
            with host.through(self._preview_camera()):return entities.class_of(host.rendered_camera(modo.Scene()))=='VintageCamera'
        except Exception:return False

    def _limit_buffers(self):
        """MoonLightIPR makes the beauty and, where it is asked for, a denoised beauty, and the AOVs of its own
        (moonlightipr_aovs): the list then holds those. It shows the beauty unless another is chosen by hand, and choosing
        the denoised one is what has MoonLightIPR denoise. The other buffers are MoonRay's."""
        from .moonlightipr_aovs import AOVS as MOONLIGHTIPR_AOVS,OWN_KEYS
        from .entities import filter_buffer,over_denoised
        only=self._engine()=='moonlightipr'
        self._order_buffers(only)
        denoises=self._moonlightipr_denoises()
        self.buffer.setItemText(0,'Beauty')
        # MoonRay LS is a quick look: the beauty alone.
        low=self._low()
        # The Denoiser set to Off in Render Settings is off everywhere: the denoised beauty is not in the list, nor a
        # display filter over it.
        on=self._denoiser_on()
        # PBR validity is a diagnostic, listed while the preferences have it on (Diagnostics).
        from .native import pbr_validity
        validity=pbr_validity()
        # While it is on, MoonRay's renders hold it in the standard outputs' place (rdla): the list is the beauty and it,
        # and it is what is shown from the moment it is switched on, the beauty again once it is off. MoonLightIPR does
        # not make it.
        checking=validity and not only
        # XPU2's realtime: the beauty alone; the other buffers are a render's. No denoised beauty (the user, 2026-11-22:
        # "we should remove denoised beauty in realtime XPU2": its first passes, a few samples a pixel, came out of the
        # denoiser as blotches). PBR validity is the exception: while it is on, realtime renders it beside the beauty
        # (outputs.preview), in MoonRay XPU's realtime and XPU2's alike. And a dwVintageFilter's film is looked at in it, as
        # when realtime is off (the owner, 2026-12-25), which XPU2 makes of the beauty itself (_xpu2_films); over the denoised
        # beauty too, where the picture is that very one: realtime's is clean, and the choice stands as realtime goes off.
        xpu2_realtime=self._xpu2_realtime();films=self._xpu2_films()
        # The AOVs ticked in Render Settings, each engine's own: XPU and XPU2 Outputs (AOVs), MoonLightIPR Outputs (AOVs).
        # A buffer not ticked is not listed (nor rendered, outputs.rendered); Alpha alone in a new scene.
        from . import moonlightipr_aovs,outputs
        try:values=scene_settings.complete(self._settings_values_stored(),copied=False)
        except Exception:values={}
        ticked=moonlightipr_aovs.listed(values) if only else outputs.listed(values)
        for row in range(1,self.buffer.count()):
            key=self.buffer.itemData(row)
            denoised=key=='denoised_beauty' or over_denoised(key)
            if checking:hidden=key!='pbr_validity'
            elif xpu2_realtime:hidden=filter_buffer(key) not in films or (denoised and not on)
            else:hidden=(low or (denoised and not on) or (only and not ((denoises and denoised) or key in MOONLIGHTIPR_AOVS or (not denoised and filter_buffer(key))))
                         or (not only and key in OWN_KEYS) or (key=='pbr_validity' and not validity)
                         or ((key in MOONLIGHTIPR_AOVS if only else key in options.AOVS) and key not in ticked))
            self.buffer.view().setRowHidden(row,hidden)
        was=getattr(self,'_validity_checked',False);self._validity_checked=checking
        if checking:
            if not was or self.buffer.currentData() not in ('beauty','pbr_validity'):
                self.buffer.setCurrentIndex(self.buffer.findData('pbr_validity'))
            return
        # A buffer no longer listed (its tick taken off) gives way to the beauty, a display filter over the denoised beauty
        # to that filter as rendered.
        row=self.buffer.currentIndex()
        if row>0 and self.buffer.view().isRowHidden(row):self.buffer.setCurrentIndex(self._undenoised_row())
        if was and self.buffer.currentData()=='pbr_validity':self.buffer.setCurrentIndex(self.buffer.findData('beauty'))
        if not on and self.buffer.currentData()=='denoised_beauty':self.buffer.setCurrentIndex(self.buffer.findData('beauty'))
        if xpu2_realtime and self.buffer.currentData()!='beauty' and filter_buffer(self.buffer.currentData()) not in films:
            self.buffer.setCurrentIndex(self.buffer.findData('beauty'))
            return
        if low:
            if self.buffer.currentData()!='beauty':self.buffer.setCurrentIndex(self.buffer.findData('beauty'))
            return
        if not only:
            # MoonLightIPR's own passes are not MoonRay's: the beauty is shown in their place.
            if self.buffer.currentData() in OWN_KEYS:self.buffer.setCurrentIndex(self.buffer.findData('beauty'))
            return
        shown=self.buffer.currentData()
        # An AOV MoonLightIPR gathers stays chosen, and a display filter, which is made from its pictures (live_filters).
        if shown in MOONLIGHTIPR_AOVS or filter_buffer(shown):return
        # A playblast or Render Animation with MoonLightIPR chooses the picture itself: the beauty while a frame renders,
        # then the denoised one (playblast._settled). Put back to the denoised picture under it at each frame, the beauty
        # it kept was the denoised picture already, and asking for the denoised one then changed nothing: "Animation
        # stopped (MoonLightIPR) frame 1: MoonLightIPR sent no denoised picture" (a 0.6.3.4.1 report, 2026-12-19),
        # wherever the preview itself was on MoonLightIPR with a Denoiser chosen.
        if self._playblasting() is not None and shown in ('beauty','denoised_beauty'):return
        # With a denoiser chosen the denoised picture is what is shown, as in the other engines (the user, 2026-12-09:
        # a denoiser chosen is used in all engines), unless the beauty is chosen by hand; with none, the beauty.
        wanted='denoised_beauty' if denoises and self._buffer_picked in (None,'denoised_beauty') else 'beauty'
        if shown!=wanted:self.buffer.setCurrentIndex(self.buffer.findData(wanted))

    def _denoiser_on(self):
        """Whether Render Settings > Denoiser names a denoiser. Off is off everywhere: no denoised beauty in the list."""
        try:return scene_settings.complete(self._settings_values_stored(),copied=False)['denoising']['engine']!='off'
        except Exception:return True

    def _moonlightipr_denoises(self):
        """Whether MoonLightIPR's list has the denoised beauty in it: whenever the scene's Denoiser is not Off. It
        denoises with the graphics card's own denoiser, whichever the scene names, when that buffer is the one chosen."""
        return self._denoiser_on()

    def _engine_notices(self,messages):
        """Add what the preview engine left out to the notices of the scene it is showing."""
        snapshot=(self.renderer.active or {}).get('snapshot',{})
        self._set_notices(list(snapshot.get('warnings',[]))+list(messages))

    def _fit_notices(self):
        """The notices' height: the lines their text takes at the width they have (one for the placeholder), two more
        lines of space, and the frame, up to NOTICES_TALLEST."""
        try:
            box=self.warnings
            lines=max(1,int(round(box.document().size().height())))
            frame=box.frameWidth()*2+int(box.document().documentMargin()*2)+box.contentsMargins().top()+box.contentsMargins().bottom()
            box.setFixedHeight(min(NOTICES_TALLEST,(lines+2)*box.fontMetrics().lineSpacing()+frame))
        except Exception:pass

    def _picture_memory(self,said):
        """What this render's pictures take in memory (picture_memory), among the notices while they are large: in a
        place of its own, said again as the memory free changes, gone when a render's pictures are not large."""
        self._memory_notice=said
        self._set_notices(getattr(self,'_notices_given',[]))

    def _xpu2_fell_back(self,reason):
        """Why XPU2 left the preview to MoonRay XPU, among the notices until it takes the preview again: a tester could not
        read the line that flashed by in the status, nor find it in the Render Log."""
        from .persistent import VINTAGE_OPTICS,VINTAGE_SAID
        # Seen through a dwVintageCamera whose glass this XPU2 does not trace the scene is MoonRay's by what it is: said, but
        # no failure, with nothing to put right nor to report (the user reported it twice as one, 2026-12-24).
        self._vintage_notice=VINTAGE_SAID if reason==VINTAGE_OPTICS else None
        self._fallback_notice=('XPU2 left this scene to MoonRay XPU: %s. Fix that and the preview goes back to XPU2.'%reason.rstrip('.')
                               if reason and reason!=VINTAGE_OPTICS else None)
        # Kept for a report (engine_report) once XPU2 has the preview again.
        if self._fallback_notice:self._last_failure=self._fallback_notice
        self._set_notices(getattr(self,'_notices_given',[]))
        # The buffers listed follow (_xpu2_realtime), once the scene being handed over as this is said is on its way.
        QtCore.QTimer.singleShot(0,lambda:None if self.disposed else self._limit_buffers())

    def _set_notices(self,messages):
        # What was given, kept apart from what the preview adds of the room left on the drives (_watch_room) and of the
        # memory its pictures take (_picture_memory), so that each can be said again without the others.
        self._notices_given=list(messages)
        disk=getattr(self,'_disk_notice',None)
        memory=getattr(self,'_memory_notice',None)
        # And a drag the preview could not follow (_drag_unfollowed_notice), until one it follows; and why XPU2 left the
        # scene to MoonRay XPU (_xpu2_fell_back), first, while it has.
        drag=getattr(self,'_drag_notice',None)
        fell=getattr(self,'_fallback_notice',None);first=fell or getattr(self,'_vintage_notice',None)
        # Before all of them the files an update left behind (_watch_files): what else goes wrong may be theirs.
        files=getattr(self,'_files_notice',None)
        unique=list(dict.fromkeys(str(message) for message in ([files] if files else [])+([first] if first else [])+list(messages)+[added for added in (disk,memory,drag) if added] if message))
        text='\n\n'.join(unique)
        if text!=self.warnings.toPlainText():self.warnings.setPlainText(text)
        self.notice_toggle.setText('Notices (%d)'%len(unique))
        # The button says at a glance that there is something to read: pastel yellow for notices, red where one
        # of them is an error or a render has failed.
        failed=bool(getattr(self,'_failure',None) or files) or any(notice_is_error(message) for message in unique)
        self.notice_toggle.setStyleSheet(NOTICE_STYLE%(('#e9938c','#2a0f0d') if failed else ('#f2e3a3','#2b2610')) if unique or failed else '')
        self.notice_toggle.setToolTip('A render failed, or a notice is an error: open to read it.' if failed else
                                      'The renderer has something to say about the scene: open to read it.' if unique else 'Nothing to report.')
        # A render failed or XPU2 left the scene: Report... beside the button, for an engine report (engine_report).
        report=getattr(self,'report_button',None)
        if report is not None:report.setVisible(bool(getattr(self,'_failure',None) or fell))
        # Where the preferences ask for it, the notices open by themselves when there is something to read.
        if unique and not self.notice_toggle.isChecked() and self.preferences.get('notices_open'):self.notice_toggle.setChecked(True)

    def _ipr_changed(self,enabled):
        self.preferences.set('ipr',bool(enabled))
        if enabled:
            if self._rendering and not self._output_busy() and not getattr(self,'_choosing_engine',False):
                # Turned on during a preview: carry on from it.
                self._follow(True)
                self.status.setText('Following the scene.')
            else:self.status.setText('Realtime: the preview follows the scene.')
        else:
            was=self._following
            self._follow(False)
            if was and self._rendering and self._engine()=='moonlightipr' and not self._output_busy():
                # MoonLightIPR rests at once on the graphics card: what it has drawn is kept as the picture, as Stop keeps
                # it, and it frees the card's memory when idle for as long as Preferences says.
                self.stop()
                self.status.setText('Realtime off: MoonLightIPR is resting, its picture kept.')
                return
            self.status.setText('IPR off.' + (' The current pass may finish.' if was and self._rendering else ''))

    def _follow(self,following):
        """Start or stop following the scene's edits."""
        self._following=bool(following);self._fit_kept=None;self._fit_again=self._fit_dragged=False;self._unread=None
        self.refine_timer.stop();self.preview_timer.stop();self.timer.stop()
        self._pending_preview=False;self.release_timer.stop()
        # (The press that switched realtime off was taken for the beginning of a drag, whose end is looked for no more.)
        if not self._following:self._drag_note(False)
        self.preview.set_show_buckets(self.show_buckets.isChecked() and not self._following)
        if self._following:
            # Its seas cut once, from the view as it stands now (moonlightipr_detail.held_sea).
            from .moonlightipr_detail import forget_sea
            forget_sea()
            self.renderer.buffers.denoiser.close()
            if self._denoised_chosen() and self._engine()!='moonlightipr' and not (self.ipr_mode.isChecked() and self._rt_capable()):
                self.buffer.setCurrentIndex(self._undenoised_row())
            if not self.preview_lock.isChecked():self.timer.start()
        # (A region that is set is the realtime's now: nothing else is shown.)
        if self._following and self.preview.region is not None:self.preview.set_region(self.preview.region,self.preview.region_tool,self._region_live())
        # The buffers listed follow: XPU2's realtime has the beauty and the denoised beauty alone.
        self._limit_buffers()
        self._set_rendering(self._rendering)

    def _output_busy(self):
        return (self.sequence is not None and self.sequence.running) or self.renderer.output_busy()

    def _lock_changed(self,locked):
        if locked:
            self.timer.stop();self.preview_timer.stop();self._drag_note(False)
            self.status.setText('Preview locked.')
        else:
            self.status.setText('Preview unlocked.')
            if self._following:self.timer.start();self._live_tick()

    # Capturing the scene

    def _playblasting(self):
        """The playblast that is running, if one is."""
        from .playblast import Playblast
        return self.sequence if isinstance(self.sequence,Playblast) and self.sequence.running else None

    def _time_settled(self):
        """Whether the scene's time has stood still for a moment. While Modo plays an animation it has not, and
        the preview waits: it shows the frame the playing stops on, not each one it passes."""
        import time as clock
        time=lx.service.Selection().GetTime();now=clock.monotonic()
        if time!=getattr(self,'_seen_time',time):self._time_moved=now
        self._seen_time=time
        return now-getattr(self,'_time_moved',0.0)>=PLAYBACK_REST

    def _fit_width(self, scene_w, scene_h):
        """The width a picture of the render's shape takes drawn as large as the preview window shows it, in the screen's
        own pixels, never wider than the render (Fit to window); None where the window is not shown.

        With RT on, the size the picture is made at stands while the window itself keeps its size, whatever comes up in it (the
        History, a line of the status), and the picture is drawn a little smaller for it: until the camera or an item is moved,
        which takes the size there then is (_fit_moved). The user, 2026-12-27: "fit to window shouldn't be disturbed in RT when
        the history panel or status indicator comes up but only until there is a new camera or transform input from the user".
        Of a Render, the History and its Diagnostics count as put away, open or not: the pictures compared there are of one size."""
        try:
            ratio=float(self.preview.devicePixelRatioF())
            across,down=self.preview.width()*ratio,self.preview.height()*ratio
            if across<64 or down<64:return None
            kept=getattr(self,'_fit_kept',None) if self._following else None
            if kept is not None and kept[1:3]!=(scene_w,scene_h):kept=None
            if kept is not None and kept[3]==self._fit_window() and getattr(self,'_fit_again',False) is not True:return kept[0]
            if not self._following:
                beside,under=self.takes.room()
                across+=beside*ratio;down+=under*ratio
        except Exception:return None
        width=max(16,min(int(scene_w),int(across),int(down*scene_w/max(1,scene_h))))
        # (Within what _fit_resized lets pass, the size it was made at: _dimensions.)
        return kept[0] if kept is not None and abs(width-kept[0])<=max(2,0.02*kept[0]) else width

    def _fit_window(self):
        """The preview window's own size, which what comes up in it leaves as it is."""
        return self.width(),self.height(),float(self.preview.devicePixelRatioF())

    def _fit_moved(self,held,moving):
        """An edit realtime follows, looked at: where it moves something or is of a camera (moving: incremental.moved_or_camera), a
        fitted preview takes the size the window now shows it at (_fit_width). A drag does with the first of its steps that is
        sent, and keeps that to its end."""
        self._fit_again=bool(moving and not getattr(self,'_fit_dragged',False))
        if not held:self._fit_dragged=False

    def _preview_share(self, scene):
        """The realtime previews' share of the render's resolution (Realtime preview resolution): a whole share, or with
        Fit to window the render's width over the width the preview window shows it at (_fit_width); a third where
        the window is not shown."""
        from .preferences import FIT
        chosen=self.preferences.get('preview_fraction')
        if chosen==FIT:
            fit=self._fit_width(scene['width'],scene['height'])
            return max(1.0,float(scene['width'])/fit) if fit else 3
        return max(1,int(chosen or 1))

    def _fit_resized(self):
        """The preview window made larger or smaller, Fit to window chosen: the preview made again at the size it now
        shows, once the window has kept its size a moment, where that differs from the size it was made at."""
        from .preferences import FIT
        if self.disposed or self.preferences.get('preview_fraction')!=FIT or not self._following:return
        made=getattr(self,'_fit_made',None)
        if made is None:return
        fit=self._fit_width(*made[1:])
        if fit is None or abs(fit-made[0])<=max(2,0.02*made[0]):return
        self._preview_changed(0)

    def _shared(self):
        """Whether the preview, as it now renders, is made at a share of the render's resolution (_dimensions): not where MoonRay or
        XPU2, chosen as the engine, renders the picture itself."""
        return bool(self._live() or self._low() or (self.ipr_mode.isChecked() and self._rt_capable()))

    def _dimensions(self, scene, final=False):
        """The size a render is made at. MoonRay, chosen as the engine, renders the picture itself: at the camera's
        resolution, or the scene's where the camera does not override it. MoonRay LS, MoonLightIPR and RT are previews, at
        the share of that resolution Realtime preview resolution asks for (a half, a third...), tall or wide alike, or
        as large as the preview window shows it (Fit to window, _preview_share)."""
        scene_w, scene_h = scene['width'], scene['height']
        share=self._preview_share(scene)
        # A MoonLightIPR Render (realtime off) at the active camera's resolution, where Preview Preferences asks for it;
        # realtime keeps its share, as XPU2's does.
        if self._engine()=='moonlightipr' and self.preferences.get('moonlightipr/camera_resolution') and not getattr(self,'_following',False):share=1
        width = scene_w if final or not self._shared() else max(16,round(scene_w/share))
        # Fit to window: the size made at kept while the window shows the picture within what _fit_resized lets pass (2
        # pixels, or 2%), the render's resolution the same. The preview window a pixel narrower after a camera drag made
        # the picture 431 wide where it had been 432, and XPU2 read the Christmas Tree whole again for it (7 s, "image_width
        # changed"; 2026-12-14).
        made=getattr(self,'_fit_made',None)
        if not final and made is not None and made[1:]==(scene_w,scene_h) and width!=made[0] and abs(width-made[0])<=max(2,0.02*made[0]):
            from .preferences import FIT
            if self.preferences.get('preview_fraction')==FIT:width=made[0]
        # The size a fitted preview was made at, for a later resize to be measured against (_fit_resized), and with RT on for
        # the next pictures to keep (_fit_width).
        if not final:
            self._fit_made=(width,scene_w,scene_h)
            if self._following:
                from .preferences import FIT
                self._fit_kept=(width,scene_w,scene_h,self._fit_window()) if self.preferences.get('preview_fraction')==FIT else None
                if getattr(self,'_fit_again',False):self._fit_again=None      # (taken: _live_tick)
        # A playblast has a width of its own, whichever engine is chosen; Render Animation with MoonLightIPR has none, and its
        # frames are as wide as the camera each is seen through renders. (It had the Render item's: a camera with a wider
        # resolution of its own gave smaller frames than MoonRay's.)
        blast=None if final else self._playblasting()
        if blast is not None:width=min(scene_w,blast.width or scene_w)
        return width, max(16, round(width * scene_h / max(1, scene_w)))

    def _reading(self):
        """Said before the whole scene is read: Modo's own thread reads it, and holds still meanwhile (a car's minute).
        Left as it is while a draft redraws by itself."""
        if getattr(self,'_draft_quiet',False):return
        self.status.setText(READING);self.status.setToolTip('');self.status.repaint()

    def _capture(self,reuse=False,transform_items=None):
        # Read as the engine takes the scene: undisplaced for MoonLightIPR, which displaces the meshes itself. Through the
        # preview's own camera (host.through).
        from .render_booleans import places_ahead
        with host.by_engine(self._engine()),host.through(self._preview_camera()),places_ahead(self._xpu2_drags()):
            scene=self._capture_read(reuse,transform_items)
        self._read_settings=self._settings_read();self._read_key=self._reading_key(self._read_settings)
        return scene

    def _reading_key(self,settings=None):
        """What the reading kept (_geometry_cache) is held for (_kept_in_step): _capture_key, through the preview's own camera."""
        with host.through(self._preview_camera()):return self._capture_key(settings)

    def _reading_in_place(self):
        """The reading kept (_geometry_cache) with everything where Modo now has it, before an edit is read from it. A drag
        followed as moves alone never came into that reading where its release was sent as a move alone too (MoonLightIPR's, a
        draft's): the object dragged went back to where the drag began once a material or a light was edited (2026-12-26)."""
        moved=self.__dict__.pop('_moved_since_read',None);bent=self.__dict__.pop('_posed_since_read',None)
        if not (moved or bent) or self._geometry_cache is None:return
        import modo
        from .incremental import refresh_transforms
        cache=self._geometry_cache=dict(self._geometry_cache,meshes=[dict(mesh) for mesh in self._geometry_cache['meshes']])
        if moved:refresh_transforms(modo.Scene(),cache,moved,loose=cache.get('_loose_items') or ())
        if bent:
            # And the meshes a joint gave another pose, their points as they now are (pose_steps); where they cannot be had, the scene is read whole.
            from .pose_steps import posed
            meshes=posed(modo.Scene(),cache['meshes'],bent)
            if meshes is None:self._geometry_cache=None
            else:
                cache['meshes']=meshes
                # (And the fur on them grown on the new pose: the renderers turned the strands with their skin meanwhile.)
                from .extra_geometry import regrown
                cache['extra_geometry'],cache['_extras_told']=regrown(modo.Scene(),cache,bent)

    def _capture_read(self,reuse=False,transform_items=None):
        import modo
        mark=self._scene_mark()
        if mark != self._scene_id:
            from .moonlightipr_detail import forget_sea
            self._scene_id=mark;self._geometry_cache=None;forget_sea()
        # The whole scene read (realtime starting, or an edit that is not one mesh, a move or a material), with RT on as
        # with Render: what the wait is said first. A move or a material reads little, and says nothing.
        # (A mesh read anew may have other points or weights: its skin is made anew, once there is a moment for it.)
        from . import skins
        if not isinstance(reuse,dict):
            if not reuse:skins.forget()
        else:
            for item in reuse.get('dirty_meshes') or ():skins.forget(item)
        if not reuse or self._geometry_cache is None:self._reading();self.__dict__.pop('_moved_since_read',None);self.__dict__.pop('_posed_since_read',None)
        else:self._reading_in_place()
        # A whole reading of a scene with no unsaved changes, as the Scene cache kept it at the last cold start, where
        # one was (scene_reading); else read from Modo, and kept for the next.
        from . import scene_reading
        evaluated=self._settings_values()['surface'] == 2
        held_key=scene_reading.key(evaluated) if not reuse else None
        kept=scene_reading.held(held_key) and not getattr(self,'_draft_quiet',False)
        if kept:
            # A kept reading taken back: the cache's work, said as that, not Modo's scene graph read.
            from . import cache_folder
            self.status.setText(cache_folder.LOADING);self.status.repaint()
        scene=scene_reading.load(held_key)
        if scene is None:
            if kept:self._reading()  # the kept one is not what the scene, its files or the preferences now give
            scene = scene_reading.read(held_key,lambda:host.snapshot(evaluated_geometry=evaluated,reuse_geometry=self._geometry_cache if reuse else None,refresh_materials=reuse=='materials' or isinstance(reuse,dict),edited=transform_items if reuse=='materials' else reuse.get('layers') if isinstance(reuse,dict) else None,dirty_meshes=reuse.get('dirty_meshes') if isinstance(reuse,dict) else None,shading_kept=isinstance(reuse,dict) and bool(reuse.get('shading_kept')),instances_of=reuse.get('instances_of') if isinstance(reuse,dict) else None))
            # An edit of materials alone may have had the meshes that wear them read again (host.asked_of): from here on, an edit of those.
            from . import material_edit
            if reuse and material_edit.AGAIN:reuse=dict(reuse if isinstance(reuse,dict) else {},dirty_meshes=set(reuse.get('dirty_meshes') or () if isinstance(reuse,dict) else ())|set(material_edit.AGAIN[1]))
        # A move: every mesh where its item now stands, but the copies read again with it (incremental.classify).
        if reuse=='transforms' or (isinstance(reuse,dict) and reuse.get('placements')):
            from .incremental import refresh_transforms
            loose=(self._geometry_cache or {}).get('_loose_items') or ()
            refresh_transforms(modo.Scene(),scene,transform_items if reuse=='transforms' else None,loose=loose)
            # Render Booleans' cut faces where the meshes now stand (render_booleans.again).
            if scene.get('render_booleans'):
                from . import render_booleans
                render_booleans.again(scene,scene.setdefault('warnings',[]))
        import time
        from .material_edit import copied
        full_capture=scene.pop('_full_capture',not reuse)
        if not reuse or reuse in ('materials','transforms') or isinstance(reuse,dict):
            # What was found of the meshes when they were last read whole holds while they are only moved or shaded anew.
            held=self._geometry_cache if self._geometry_cache is not None and reuse in ('materials','transforms') else {}
            noted=(self._geometry_cache or {}).get('_shapes')
            # Its notices a list of its own: what the render settings add to the scene's (scene_setup) is theirs, said again
            # with every scene, and went on being said once they were changed.
            self._geometry_cache=dict(scene,warnings=list(scene.get('warnings') or []),meshes=[dict(m) for m in scene['meshes']],materials=copied(scene['materials']),native_materials=copied(scene.get('native_materials',{})))
            for key in ('_item_transforms','_loose_items','_shapes'):
                if key in held:self._geometry_cache[key]=held[key]
            # What it is kept under on the disk, for a render of the scene as it is saved (_reading_as_saved). An edit's reading has none.
            if held_key is not None:self._geometry_cache['_held_key']=held_key
            if '_shown_items' in held:self._geometry_cache['_shown_items']=held['_shown_items']
            if full_capture or isinstance(reuse,dict):
                # Which of its meshes Modo renders, for something hidden or shown again after it (incremental.grown).
                from .incremental import shown_items
                self._geometry_cache['_shown_items']=shown_items(modo.Scene())
                # What shapes each mesh beside itself (a rig's joints, a falloff, an operation's source), for the moves after
                # this reading (incremental.classify). What ties them holds till the scene is read whole.
                from . import shapes
                self._geometry_cache['_shapes']=shapes.note(modo.Scene(),None if full_capture else noted)
        if full_capture or isinstance(reuse,dict):self._last_full_capture=time.monotonic()
        if (full_capture or isinstance(reuse,dict)) and self._geometry_cache is not None and scene.get('_evaluated_data') is not None:
            # Whether each evaluated mesh stands where its item does, which lets a later move of an item be followed
            # without evaluating every mesh again, and which copies (a replicator's, no item's) are read again with it.
            # Found again after a mesh is read again as well: kept only from a whole reading, a car's one edited mesh
            # had every move after it read the whole car again.
            followed,loose=self._standing(modo.Scene(),scene)
            self._geometry_cache['_item_transforms']=followed;self._geometry_cache['_loose_items']=loose
        scene.pop('_evaluated_data',None)
        scene['_geometry_revision']=str(id(self))+':'+str(self._last_full_capture)
        configured=self._configure_snapshot(scene)
        self._show_heavy_lights(configured)
        self._asset_scene=configured;self._readings=getattr(self,'_readings',0)+1;self._asset_reading=self._readings
        # Which files the scene names, and how they stand on disk, is looked into when the scene was read: not when
        # only where things stand was asked again, which names no new file. Looking walks the whole scene and asks the
        # disk of every file, so it is done on a thread of its own (_assets_signed), Modo's left to the edit.
        if reuse not in (True,'transforms') or not self._asset_signature:
            self._asset_signature=None
            self._assets_signed(configured,True)
        return configured

    def _show_heavy_lights(self,scene):
        """The mesh lights past lighting.HEAVY_LIGHT_POLYGONS polygons (heavy_lights), said in the status bar by name while
        the scene read has them, and among its notices (the user, 2026-12-14). They light all the same."""
        from .lighting import HEAVY_LIGHT_POLYGONS,heavy_lights,heavy_lights_notice
        try:
            found=heavy_lights(scene)
        except Exception:
            found=[]
        if found:
            notice=heavy_lights_notice(found)
            warnings=scene.setdefault('warnings',[])
            if notice not in warnings:warnings.append(notice)
            names=', '.join(name for name,count in found)
            self.heavy_lights.setText(('Heavy mesh light: %s' if len(found)==1 else 'Heavy mesh lights: %s')%names)
            self.heavy_lights.setToolTip('Past %s polygons: %s.\nThey still light, but each whole reading of the scene reads and '
                                         'sends their shapes, which slows the preview.'%(format(HEAVY_LIGHT_POLYGONS,','),
                                         '; '.join('%s, %s polygons'%(name,format(count,',')) for name,count in found)))
        self.heavy_lights.setVisible(bool(found))

    def _assets_signed(self,scene,baseline):
        """Which files the scene names and how they stand on disk (assets.signature), found on a thread of its own: on
        Modo's, a textured scene's walk and its files' stats were a small hang at each edit and once a second while
        realtime rested. The finding waits in _asset_results for the live tick, which takes it only for the scene it
        was found of: baseline, what that scene's files are; otherwise a look to compare with it."""
        import _thread,time
        from .assets import changed,signature
        from .textures import facts
        if not baseline:self._asset_busy=True
        results=self.__dict__.setdefault('_asset_results',[])
        # How they stood when the scene was read: an edit's reading takes them as the one before it found them
        # (textures.known_files). One that is another by now is said as a look that finds a change.
        read=facts() if baseline else {}
        # (Once a second while realtime rests: which files those are is known from the first look.)
        names=None if baseline else [name for name,_ in getattr(self,'_asset_signature',None) or ()] or None
        def work():
            try:
                if baseline:
                    # Once the scene has gone to the renderer: the walk through all of it and the scene's writing, on a thread of its own as well,
                    # took turns with Python's lock, and an edit reached the renderer a tenth of a second later. Of a scene read again since, no
                    # more is asked.
                    time.sleep(ASSETS_AFTER)
                    if scene is not self._asset_scene:return
                found=signature(scene,names);results.append((scene,baseline,found))
                if changed(read,found):results.append((scene,False,None))
            except Exception:pass
            finally:
                if not baseline:self._asset_busy=False
        # (threading.Thread.start waits until the new thread runs, some milliseconds of Modo's at each edit.)
        _thread.start_new_thread(work,())

    def _assets_found(self):
        """Whether a file the scene names was found to be another one than when the scene was read (_assets_signed), of what was found since this was
        last asked."""
        results=self.__dict__.get('_asset_results');other=False
        while results:
            found_scene,baseline,found=results.pop(0)
            if found_scene is not self._asset_scene:continue
            if baseline:self._asset_signature=found
            elif self._asset_signature is not None and found!=self._asset_signature:other=True
        return other

    def _files_stand(self):
        """Whether the files the scene names stand as they did when it was read. Realtime looks once a second, on a thread of its own; a render that goes
        on from its reading looks before it does, for a picture painted on and saved since is to be in it."""
        if self._assets_found():return False
        from .assets import changed,signature
        from .textures import facts
        stood=self._asset_signature
        if stood is not None:return signature(None,[name for name,_ in stood])==stood
        read=facts()
        return not changed(read,signature(None,list(read)))

    def _standing(self,document,scene):
        from .incremental import standing
        return standing(document,scene)

    def _motion_wanted(self):
        """Whether the scene asks for motion blur: Motion Blur on the camera rendered through (host.rendered_camera: the
        Camera Sequence's for the frame, a MoonRay camera chosen, else the render camera). Every engine blurs by it, realtime
        too where Motion Blur in RT says so. Render Settings had a Motion Blur of its own, which blurred every camera
        (the user, 2026-12-18: "that is determined by the camera and preview prefs")."""
        try:
            import modo
            from .host import camera_motion_blur
            return camera_motion_blur(modo.Scene())
        except Exception:return False

    def _preview_blurred(self):
        """Whether what follows the scene shows motion blur: where the scene asks for it (_motion_wanted), in MoonLightIPR
        and in MoonRay's realtime where XPU2 renders it, as a render does."""
        # MoonLightIPR's motion vectors read the shutter's ends as well (held at the frame's moment where blur is off).
        if self._engine()=='moonlightipr':return self._moonlightipr_blur() or self._moonlightipr_vectors()
        if self.preview_engine.currentData()!='moonray' or not self.ipr_mode.isChecked() or not self._rt_blur() or not self._motion_wanted():return False
        try:
            from . import native
            return bool(native.xpu2())
        except Exception:return False

    def _ipr_drags(self):
        """Whether MoonLightIPR follows a drag step by step, each step at its first sample (Preview preferences, Follow
        drags, opt-in); off, a drag is rendered once the mouse is let go."""
        return bool(self.preferences.get('moonlightipr/follow_drags'))

    def _xpu2_drags(self):
        """Whether XPU2 RT follows a drag of the viewport's camera step by step (Preview preferences, XPU2 RT follows
        drags, opt-in): realtime with MoonRay's engine where XPU2 renders it. Each step is rendered as it comes, Rhea's
        persistent probes carrying from one to the next; nothing is held at a first sample as MoonLightIPR holds it."""
        if self.preview_engine.currentData()!='moonray' or not self.ipr_mode.isChecked():return False
        return self._in_this_pull('XPU2 follows it',self._xpu2_follows)

    def _xpu2_follows(self):
        if not self.preferences.get('xpu2/follow_drags'):return False
        try:
            from . import native
            return bool(native.xpu2())
        except Exception:return False

    def _value_drags(self):
        """Whether a material's value pulled (a colour, a slider) is followed step by step, each step's picture shown when it
        comes: as XPU2 RT follows the camera (_xpu2_drags), and in MoonRay's own realtime, whose session shows a step's first
        picture before it takes the next (persistent_session.inc)."""
        if self._xpu2_drags():return True
        if self.preview_engine.currentData()!='moonray' or not self.ipr_mode.isChecked():return False
        try:
            from . import native
            return not native.xpu2()
        except Exception:return False

    def _moonlightipr_blur(self):
        """Whether MoonLightIPR shows motion blur: where the scene asks for it (_motion_wanted), and in realtime only where
        Motion Blur in RT is on (_rt_blur)."""
        if self.ipr_mode.isChecked() and not self._rt_blur():return False
        return self._motion_wanted()

    def _shutter_for_vectors_only(self):
        """Whether the shutter's ends would be read for MoonLightIPR's motion vectors alone, none of them on screen: its
        motion blur off and the buffer shown not a motion vector output. An edit then sends the frame's reading as it is."""
        if self._engine()!='moonlightipr' or self._moonlightipr_blur():return False
        key=self.buffer.currentData() or ''
        if key=='motion':return False
        try:
            from . import outputs
            return outputs.display_kind(getattr(self,'_kept_capture',None) or {},key)!='motion'
        except Exception:return False

    def _moonlightipr_vectors(self):
        """Whether the scene is read for MoonLightIPR's motion vectors: always with MoonLightIPR, which gathers every AOV
        with the beauty. Read once, and with the shutter's ends only where something moves during it (shutter_moves),
        held at the frame's moment where blur is off (render.py), so that the vectors are there from the first sample."""
        return self._engine()=='moonlightipr'

    def _capture_output(self):
        # Read as the engine takes the scene: undisplaced for MoonLightIPR, which displaces the meshes itself.
        with host.by_engine(self._engine()):
            return self._capture_output_read()

    def _capture_output_read(self):
        values=self._settings_values()
        if not self._motion_wanted():return self._capture()
        from .animation import capture_current
        return self._configure_snapshot(capture_current(values['surface']==2))

    def _capture_preview(self,frame=None):
        """frame: the scene as just read at this moment (_capture), where it was: the shutter's ends are asked of it, the
        scene not read whole again."""
        # Read as the engine takes the scene: undisplaced for MoonLightIPR, which displaces the meshes itself. Through the
        # preview's own camera (host.through).
        with host.by_engine(self._engine()),host.through(self._preview_camera()):
            return self._capture_preview_read(frame)

    def _capture_preview_read(self,frame=None):
        # Render with MoonRay as the engine is the picture itself, with the scene's Motion Blur as a render to a file has it.
        # Not while realtime follows the scene, where each edit would read the shutter's ends too, nor MoonRay LS or a draft.
        still=self.preview_engine.currentData()=='moonray' and not self._following and not self.draft.isChecked() and self._motion_wanted()
        if not still and not self._preview_blurred():return frame if frame is not None else self._capture()
        # Realtime in MoonLightIPR with blur off and no motion vectors on screen: the frame's reading alone, as an edit
        # (_live_tick, _shutter_for_vectors_only); the shutter's ends read whole as well held Modo seconds more at RT's start.
        if not still and self._following and self._shutter_for_vectors_only():return frame if frame is not None else self._capture()
        if not still and not self._following and self._engine()=='moonlightipr' and not self._moonlightipr_blur():
            # A MoonLightIPR Render without blur, read for its motion vectors alone: once, and the shutter's ends asked of
            # where the items stand; where nothing moves, that reading is the scene (no vectors to gather, the meshes not
            # read again), else it is read with its motion. (Realtime asks the same before it comes here.)
            from .animation import shutter_moves
            first=frame=self._capture() if frame is None else frame
            try:moving=shutter_moves(self._geometry_cache,self._settings_values()['surface']==2) if self._geometry_cache is not None else None
            except Exception:moving=None
            self.changes.consume()
            if moving is False:return first
        from .animation import capture_current
        if frame is None:
            self._reading()
            # Realtime: the scene at the frame's moment read the usual way and kept (_geometry_cache), the shutter's ends
            # asked of it, as an edit does (_live_tick). Read here whole, the first drag after RT was switched on found
            # no reading kept and read a tester's car again in its first step, 5 s with the picture stale.
            if self._following:frame=self._capture()
            # (Else read by itself, what Modo told of up to now taken off the list with it: the reading kept is none to go on from.)
            else:self._read_key=None
        try:
            held=capture_current(self._settings_values()['surface']==2,frame=frame)
        except ValueError as exc:
            # Motion blur off, the shutter's ends read for MoonLightIPR's motion vectors alone: a scene they cannot be
            # matched in still renders, as it stands, without the vectors (a tester's replicator stopped the preview
            # with a motion blur error while blur was off everywhere).
            if still or self._engine()!='moonlightipr' or self._moonlightipr_blur():raise
            self.changes.consume()
            scene=frame if frame is not None else self._capture()
            self._set_notices(list(scene.get('warnings') or [])+['Motion vectors are left out: %s'%exc])
            return scene
        scene=self._configure_snapshot(held)
        # Stepping through the shutter is not an edit for IPR to follow.
        self.changes.consume()
        return scene

    def _configure_snapshot(self, scene):
        from .scene_setup import configure
        configure(scene, self._settings_values())
        # How often MoonLightIPR's On demand textures grew (_texture_demand): a reading after it is a new picture.
        grown=getattr(self,'_texture_grown',0)
        if grown:scene['_texture_grown']=grown
        self._set_notices(scene['warnings'])
        return scene

    # Rendering

    def _render_or_stop(self):
        if self.draft.isChecked() and self._rendering and not self._following and not self._output_busy():
            # The draft's lines are being drawn, the button saying Render over them (_set_rendering leaves it as it is
            # while a draft redraws by itself): Render asks for the render, not a stop. As RT does (_rt_toggled), Draft
            # goes off, the draft is stopped, and the render begins once it has; pressed, it stopped the draft and
            # nothing more, and had to be pressed again once the lines were done.
            self.draft.setChecked(False)
            if self._rendering or getattr(self,'_stopping',False):
                self._render_after_stop=True
                if not getattr(self,'_stopping',False):self.stop()
                if self._rendering or getattr(self,'_stopping',False):
                    self.status.setText('Draft off: the render begins as the draft stops.');return
                self._render_after_stop=False
            self.start_render();return
        if self._rendering or self._following:
            if self.ipr_mode.isChecked():self.ipr_mode.setChecked(False)
            self.stop();self._sync_rt()
        else:self.start_render()

    def start_render(self):
        """What the Render button does: one render, or with IPR on, a render that keeps following."""
        if self._output_busy():
            self.status.setText('Output render is running. Press Stop before starting a preview.');return
        # Render, or realtime switched on, is asking for the picture itself: Draft, where it is on, goes off first.
        if self.draft.isChecked():self.draft.setChecked(False)
        # A render started by hand gives XPU2 another try where it left the session to MoonRay XPU.
        session=getattr(self.renderer,'session',None)
        if session is not None and hasattr(session,'retry_xpu2'):session.retry_xpu2()
        if self.ipr_mode.isChecked():self._follow(True)
        # What failed before is no longer the news.
        self._failure=None
        # A render begun by hand begins from an empty view, unless it turns out to be one continued.
        self._clear_first=True
        # Reading the scene holds Modo's thread, for a minute on a heavy scene: it is said before it begins, and the
        # button is greyed until the render is on its way and Stop can stop it.
        reading=not self._live()
        if reading:
            # Said where the scene will be read whole: realtime switched on again over a reading that still holds reads
            # little (_followed_reading), and a whole reading says so itself as it begins (_reading).
            if not (self._kept_in_step() or self._unchanged_scene() is not None):
                self.status.setText(READING);self.status.setToolTip('')
            self.start.setEnabled(False)
            self.status.repaint();self.start.repaint()
        try:self.render_once()
        finally:
            # A render on its way has set the button already; one that never began gives it back.
            if reading and not self._rendering:self.start.setEnabled(True)

    def _set_rendering(self,rendering):
        """Keep the Render button saying what pressing it will do."""
        was=getattr(self,'_rendering',False)
        self._rendering=bool(rendering)
        if was!=self._rendering:self.takes.turned()
        if self._rendering and not was:
            # A render begun: nothing shown of it yet, and the drives looked at with the next poll (_watch_room).
            import time
            self._shown_at=time.monotonic();self._room_checked=0.0
        # A stop is over once nothing renders any more: the button can be pressed again.
        if not self._rendering:self._stopping=False
        # Realtime asked for over a draft that was rendering (_rt_toggled): on now that the draft's render has stopped.
        if not self._rendering and getattr(self,'_rt_after_stop',False):
            self._rt_after_stop=False
            QtCore.QTimer.singleShot(0,lambda:None if self.disposed else self.rt.setChecked(True))
        # And Render pressed over a draft that was drawing its lines (_render_or_stop): it begins now.
        if not self._rendering and getattr(self,'_render_after_stop',False):
            self._render_after_stop=False
            QtCore.QTimer.singleShot(0,lambda:None if self.disposed or self._rendering else self.start_render())
        self.start.setEnabled(not getattr(self,'_stopping',False))
        # The mattes picked are of the picture there was: a new render takes them away, and they are laid over the new
        # picture when it is finished, where they are still in it.
        if self._rendering:self.preview.set_overlay(None)
        elif was and any(self._crypto_picked.values()):
            QtCore.QTimer.singleShot(500,lambda:None if self.disposed or self._rendering else self._crypto_ready())
        # The crest breathes while a render is on its way and nothing is shown yet.
        if hasattr(self.preview,'set_waiting'):self.preview.set_waiting(self._rendering)
        from . import terminal
        terminal.working(self._rendering)
        if getattr(self,'_draft_quiet',False):return
        active=self._rendering or self._following
        again=not active and getattr(self,'_continuable',None) is not None
        self._sync_rt()
        if self.ipr_mode.isChecked():
            # Realtime is on: this button is greyed, and RT Off gives it back.
            self.start.setChecked(False);self.start.setCheckable(False)
            self.start.setEnabled(False);self.start.setText('Render')
            self.start.setToolTip('Realtime is on. Switch RT off to render once.')
            return
        if False:
            # (Realtime has its switch, RT, left of the engine; this button renders once.)
            # A realtime engine is switched on and off, not started and stopped.
            # RT for realtime. While it is on the button stays pressed in, as a switch that is on does.
            # A draft's lines, or its region, being rendered is not realtime being on: with Draft on the button
            # says only whether the scene is being followed.
            if self.draft.isChecked():active=self._following
            self.start.setText('RT On' if active else 'RT Off')
            self.start.setCheckable(True);self.start.setChecked(active)
            self.start.setToolTip('Realtime is on: the preview follows the scene as you edit it. Press to switch it off.' if active
                                  else 'Realtime is off: the preview is not following the scene. Press to switch it on.')
            return
        self.start.setChecked(False);self.start.setCheckable(False)
        # XPU2 under Safe Denoising, as the render was begun (_submit): Pause, which saves where the render stands, and
        # Continue takes it up. A realtime render following the scene is stopped.
        paused=getattr(self,'_pausing',False)
        if getattr(self,'_stopping',False) and self._rendering:
            # Stopping: greyed until the render has finished with what it has, so that it is not pressed again.
            self._stopping_words(paused);return
        self.start.setText(start_word(active,again,paused and not self._following))
        stopped='paused' if paused else 'stopped'
        self.start.setToolTip((PAUSE_TIP if paused and not self._following else STOP_TIP) if active else
                              'Take the %s render up again from where it was %s. If the scene has changed since, it is rendered from the start. '
                              'Right-click the picture for Restart Render.'%(stopped,stopped) if again else RENDER_TIP)

    def _stopping_words(self,paused):
        """The button, greyed while a render stops or pauses, saying which."""
        self.start.setEnabled(False)
        if paused:self.start.setText('Pausing');self.start.setToolTip('The render is pausing, saved where it stands.')
        else:self.start.setText('Stopping');self.start.setToolTip('The render is stopping, keeping what is rendered.')

    def _step_on(self,scene):
        """A drag's next step (XPU2 RT, MoonLightIPR), of the camera alone or of the lights and objects the one before it moved, handed over as
        that was (render.Renderer.step). Nothing _submit looks up changes while they are dragged: an edit, a setting or the time
        that does is seen by _live_tick, whose reading goes to _submit. False where no such step went before it, or it cannot be
        gone on from."""
        before,self._step_before=getattr(self,'_step_before',None),None
        if before is None or not self.renderer.step(scene,before):return False
        self._step_before=scene
        self.refine_timer.stop();self.detail_timer.start()
        self._kept_capture={key:value for key,value in scene.items() if key not in DRAG_MARKS}
        self._readings=getattr(self,'_readings',0)+1;self._kept_reading=self._readings
        self._ipr_refine_scene=scene
        self._detail_kept=self._detail_fine=self._detail_recut=self._held=False
        if not getattr(self,'_rendering',False):self._set_rendering(True)      # (else it says so already, in a dozen places)
        self.last_digest=('live-drag',object())
        return True

    def _submit(self, scene, output=None, refining=False, digest=None):
        if self.__dict__.get('_settings_once') is None and any(mark in scene for mark in DRAG_MARKS):
            # The first step of a drag, which the hand waits for: what it asks of the scene's settings, ten times over, is read once (7 ms).
            self._settings_once={}
            try:return self._submit(scene,output,refining,digest)
            finally:self._settings_once=None
        self._step_before=None      # (what a drag's step goes on from: _step_on)
        if not output:
            # Realtime that goes on with a region as it is drawn is told of it apart from the scene, which has the whole frame.
            values=self._settings_values();live=self._region_live(values)
            if live and 'region' in scene:scene={key:value for key,value in scene.items() if key!='region'}
            self.renderer.region(self._region_set(values) if live else None)
        # MoonLightIPR denoises when its denoised beauty, or a display filter over it, is the buffer chosen, as of now (said
        # again below, once the list is settled for this render).
        self.renderer.moonlightipr_wanted=self._denoised_chosen()
        # Realtime with MoonRay where XPU2 does not render it (opted into): on MoonRay's processor path, the graphics
        # card left to Modo, or on the graphics card (XPU), as Realtime with standard XPU says, whatever the scene's
        # Rendering Mode says for its renders.
        realtime_mode=self.preferences.get('xpu_realtime_mode')
        if (not output and self.ipr_mode.isChecked() and self._engine()=='moonray' and
                realtime_mode!='off' and not self._xpu2_previews()):
            scene=dict(scene,execution_mode='xpu' if realtime_mode=='xpu' else 'vectorized')
        # And gathers as many samples a pixel as the preferences say; a playblast has its own number.
        self.renderer.moonlightipr_preview_samples=self.preferences.get('moonlightipr/samples')
        # Realtime held at its first samples, for Alt-click to refine (Preview Preferences > Hold at first samples).
        self.renderer.moonlightipr_hold_wanted=bool(self._following and not output and self.preferences.get('moonlightipr/hold_first'))
        # A scene read with the shutter's ends for the motion vectors alone (blur off) is held at the frame's moment.
        self.renderer.moonlightipr_blur=self._moonlightipr_blur()
        # Render with MoonLightIPR (realtime off): Render samples a pixel, as fast as the card can, and it stops.
        once=not output and not self._following and not self.draft.isChecked() and self._engine()=='moonlightipr'
        self.renderer.moonlightipr_once=moonlightipr_render_samples() if once else None
        # Whether this is a draft redrawing by itself, for which the window is left as it is. The region that follows
        # a draft's lines is of the same redraw; anything else asked for is not.
        asked=getattr(self,'_draft_quiet_asked',False);self._draft_quiet_asked=False
        if output or not getattr(self,'_draft_pass',False):self._draft_quiet=bool(asked and not output)
        self.refine_timer.stop()
        if not output and not refining:
            # The newest reading of the scene, whichever way it was come by (a render asked for, or an edit
            # followed): the one that may be used again while nothing changes. Kept only from here, so that it is
            # never an older one than the picture on screen was made from.
            # (Without a drag step's mark: the scenes made from it later are not steps.)
            # MoonLightIPR's mark (_drag: its first samples alone, render.DRAG_SAMPLES) as well as XPU2's: kept on, the release
            # made from this scene (move_only, _drag_scene) went out marked too, and MoonLightIPR stopped at one sample a pixel
            # after a drag, until something else had the scene read again (the user, 2026-12-15: "it freezes at its lowest
            # pixel sample"; "this is a bug since it's incoherent").
            try:self._kept_capture={key:value for key,value in scene.items() if key not in DRAG_MARKS} if any(mark in scene for mark in DRAG_MARKS) else scene;self._kept_key=self._capture_key()
            except Exception:self._kept_capture=None
            self._readings=getattr(self,'_readings',0)+1;self._kept_reading=self._readings
            # Whether realtime made it: the reading kept (_geometry_cache) is then in step with what Modo has told since
            # (_kept_in_step). A render's reading may have been read with its shutter's ends, the scene kept as it was.
            self._kept_followed=bool(self._following)
            # (A draft looks at the scene in a way of its own: realtime after it reads the scene whole, as ever.)
            if self.draft.isChecked():self._read_key=None
        # The render before this one is kept as a take first, if it ended only now (takes_view).
        self.takes.settle()
        # A render to files is shown as it comes, over a picture that was being held as well.
        if output:self._held=False
        if not output:
            self._held=False;self._draft_engine=self._draft_lines=False
            region_pass,self._draft_pass=getattr(self,'_draft_pass',False),False
            if not region_pass:self._draft_then=None
        if not output and not self.draft.isChecked():self._draft_fine=(0,0)
        if not output and self.draft.isChecked() and not region_pass:
            # The draft is always MoonLightIPR's: outlines of what the camera sees first, found on the graphics
            # card at no cost however heavy the scene, and drawn finer than the preview. The lines are drawn
            # first, over the whole frame; the engine chosen then renders the region at the preview's own size,
            # and that is laid on them.
            self._draft_engine=self._draft_lines=True
            # The region is rendered after the fine picture, not after the quick one before it.
            # A region marked on a draft is not rendered by the draft: it waits for Render or RT.
            self._draft_then=None
        if not output:
            from .incremental import surroundings
            self._surroundings=surroundings(scene)
        # Whether the Render button pauses this render rather than stopping it, held for as long as it runs: a change
        # of settings meanwhile is for the next render.
        try:self._pausing=self._pauses(output)
        except Exception:self._pausing=False
        self._set_rendering(True)
        self._ipr_refine_scene=scene if not output else None
        values=self._settings_values();get=self.preferences.get
        width, height = self._dimensions(scene, bool(output))
        original_digest=digest or self._digest(scene,timeless=not output and self._engine()=='moonlightipr')
        if not output:
            from . import solo
            scene=solo.apply(dict(scene,_clay_preview=self._clay()))
        # A preview following the scene (MoonLightIPR, or MoonRay's realtime) cuts its subdivided, displaced and dense
        # meshes by their size on screen, coarser after an edit and finer once the scene is left alone
        # (moonlightipr_detail): the detail timer sends it again then.
        # An edit that leaves the meshes as they were (the camera, a light, a material or where items stand) and a
        # refinement keep the cut as it stands: cut anew, every mesh would be built again twice for each move.
        fine,self._detail_fine=getattr(self,'_detail_fine',False),False
        kept,self._detail_kept=getattr(self,'_detail_kept',False) or refining,False
        # The camera the meshes are cut from is held through every edit, and taken anew only at rest where the view came
        # far enough (_refine_detail: _detail_recut).
        recut,self._detail_recut=getattr(self,'_detail_recut',False),False
        if not output and self._following and self._engine()=='moonray':
            # MoonRay's realtime: the fine cut from the first, no coarse one before it (a cut of other meshes is a reload
            # of the scene: the coarse pass cost a second preparation of a heavy scene); through a move of the camera
            # its dicing camera is held whatever the view (_detail_keep), and looked at again once the view rests
            # (_refine_detail), the meshes cut anew only where it came far enough.
            self._detail_now='fine'
            scene=dict(scene,_geometry_detail='fine',_detail_keep=not recut)
            self.detail_timer.start()
        elif not output and self._following:
            now=getattr(self,'_detail_now',None)
            detail=now if kept and now else 'fine' if fine else 'coarse'
            self._detail_now=detail
            scene=dict(scene,_geometry_detail=detail,_detail_keep=not recut)
            if not (kept and self.detail_timer.isActive()):self.detail_timer.start()
        else:self.detail_timer.stop()
        # A draft's lines are drawn flat out (_flat_out): MoonLightIPR spreads a render's samples over its pace, eight
        # seconds, to leave the card room for realtime's edits, and Draft, which takes the next edit once the lines are
        # drawn, waited those eight seconds for twelve samples of a cube.
        if self._draft_engine:scene=dict(scene,_draft=2,_flat_out=True,_draft_samples=3 if (getattr(self,'_draft_hasty',False) and not self._following) else 12)
        if self._draft_engine and not self._following:
            # A draft's lines are of shapes alone: its subdivided and displaced meshes (an ocean, a displaced dragon) are
            # cut coarse, from the camera held since Draft came on (_draft_toggled), and kept so through every edit and
            # every move of the view. Cut anew from each step of a camera drag, the sea was displaced again on the card
            # each time, and a step of the drag took 2.5 s to draw (the dragon test scene).
            scene=dict(scene,_geometry_detail='coarse',_detail_keep=True)
        if not output and self.draft.isChecked():
            # The picture is spoken of at the size the camera renders it, however finely its lines are drawn.
            self._draft_size=(width,height);self.preview.nominal=(width,height)
        engine='moonray' if output else 'moonlightipr' if self._draft_engine or self._playblasting() is not None else self._engine()
        # Continue: the same scene as the render that was stopped and kept, taken up where it stood.
        resume=bool(not output and not refining and engine=='moonray' and getattr(self,'_continuable',None) is not None and self._continuable==original_digest)
        if not output:self._continuable=None;self._kept_note=''
        if not output and getattr(self,'_clear_first',False):
            self._clear_first=False
            if not resume and not self.draft.isChecked():
                self.preview.clear();self.image_info.setText('');self._whole=None;self._part=None
                self.renderer.buffers.forget()
        if self._draft_engine:
            # A draft is drawn at one size, finely: its quick picture (a change, a drag's steps: fewer samples,
            # _draft_samples above) and its careful one alike. The quick one was small (640 pixels wide, the
            # Preferences' Draft width) and its outlines came out blocky before the fine ones replaced them (the user,
            # 2026-11-29: "remove draft mode's early blocky/low rez outlines and just keep the hi-rez outline").
            # Twice as many pixels across as the picture has in the view: clean lines, and clean still when looked at
            # closely, and no more than that, since every pixel drawn is one to hand over and show. The picture is
            # fitted into the view, so an upright one is narrower there than the view is: sized by the view's
            # width alone it came out several times too tall.
            scale=self.preview.devicePixelRatioF()
            across=min(self.preview.width()*scale,self.preview.height()*scale*width/max(1,height))
            fine=min(3200,max(640,int(2*across)))
            # And never more pixels than MoonLightIPR hands over at one go (DRAFT_MOST): asked for more, it handed
            # over nothing and the window waited on it for good.
            fine=max(64,min(fine,int((DRAFT_MOST*width/max(1,height))**.5)))
            if fine==width:fine+=2
            height=max(16,round(height*fine/width));width=fine
            # The quick picture may still be on its way when the fine one is asked for: it is a draft's too.
            if self._draft_fine!=(width,height):self._draft_quick=self._draft_fine
            self._draft_fine=(width,height)
        # MoonRay LS is MoonRay within its quality limits. A draft's region is not held to them.
        if self._low() and not output and not scene.get('_draft'):
            from .ipr import prepare
            scene,width,height=prepare(scene,width,height,values['samples'],None,get('ipr/samples'),get('ipr/error'),get('ipr/sampling'),share=self._preview_share(scene))
        if refining:
            from .ipr import refine
            scene=refine(scene)
        self.renderer.timeout_seconds = values['timeout']*60
        grid=(4 if refining else scene.get('_uniform_grid',1)) if scene.get('_ipr') and not output else values['samples']
        # Kept with the picture, for its sampling to be said beside its size.
        if engine=='moonray':scene=dict(scene,_pixel_samples=int(grid)**2)
        if engine=='moonray' and self._following and not output:
            scene=dict(scene,_realtime=True)
            # The meshes something of Modo's bends: XPU2 keeps how their surfaces come of their points, for the poses of a drag (pose_steps).
            from .pose_steps import bent
            bends=bent(self._geometry_cache)
            if bends:scene=dict(scene,_posed=bends)
        # (MoonLightIPR's: a hazy vintage lens's glow smooth, moonlightipr_scene.SCENE_GLOW.)
        # And the meshes something of Modo's bends, as for XPU2: the session keeps how their surfaces come of their points (moonlightipr_steps._poses).
        elif engine=='moonlightipr' and self._following and not output:
            from .pose_steps import bent
            scene=dict(scene,_following=True);bends=bent(self._geometry_cache)
            if bends:scene['_posed']=bends
        if not output:
            # Denoised Beauty is offered under XPU2's realtime too (a tester asked for it), and the list there is the
            # beauty and it alone (_limit_buffers), unless XPU2 leaves the scene to MoonRay (a dwVintageCamera's glass that it
            # does not trace: persistent.refusal).
            from .entities import seen_through_vintage
            self._vintage_seen=seen_through_vintage(scene)
            self._offer_denoised(True)
            self._limit_buffers()
            # What is looked at, and how, as of now. A drag's steps and its release are made from the scene sent last
            # (_kept_capture), which says what was chosen as it was read: a buffer or an exposure chosen since gave way to
            # the ones before it at the first step, the list still naming it. (MoonRay LS has the beauty alone: ipr.prepare.)
            from .scene_setup import shown
            # And the compositor's graph, for the buffers it takes: an edit of it has nothing read again (panel_tools._store).
            scene=dict(scene,preview_buffer=scene['preview_buffer'] if scene.get('_ipr') else self.buffer.currentData(),display=shown(values),
                       compositor=values['compositor'])
            # As the list now stands: settling it may have put the beauty back in the denoised beauty's place, and the
            # picture MoonLightIPR sends must be the one the list names (a tester saw the denoised picture under Beauty,
            # and choosing Denoised Beauty then changed nothing).
            self.renderer.moonlightipr_wanted=self._denoised_chosen()
        self.renderer.submit(scene, self.runtime_path(), width, height, grid,
                             values['environment'], values['threads'], output, persistent_preview=get('persistent_preview'), engine=engine, resume=resume)
        self.takes.began(scene,values,output,by_itself=refining or fine,resumed=resume)
        if resume:self.status.setText('Continuing the stopped render.')
        self.last_digest = original_digest
        self._rendered_scene=self._scene_key()
        if self._following and not output and scene.get('render_booleans'):self._cuts_ready_later()

    def _cuts_ready_later(self):
        """What a drag of a Render Boolean needs is made ready once the view rests (render_booleans.make_ready)."""
        timer=getattr(self,'_cuts_timer',None)
        if timer is None:
            timer=self._cuts_timer=QtCore.QTimer(self);timer.setSingleShot(True);timer.setInterval(1500)
            timer.timeout.connect(self._out_of_commands(self._cuts_ready))
        timer.start()

    def _cuts_ready(self):
        from .interaction import dragging
        scene=getattr(self,'_kept_capture',None)
        if self.disposed or not self._following or not scene or not scene.get('render_booleans'):return
        if dragging():self._cuts_timer.start();return
        from . import render_booleans
        render_booleans.make_ready(scene)

    def _texture_demand(self):
        """A texture set to On demand (MoonLightIPR's Texture Manager; normal and bump maps start so) is read finer than it
        was given: the picture sent again, its textures packed at their new size as it is made ready (the chooser reads
        what the camera asked, moonlightipr_textures.DEMANDED), the grown ones converted (only ever larger, so this comes
        a few times at most). Not Modo's scene read again: marked to be read whole, the AC Cobra held Modo 3 s each time
        the camera came closer (the user, 2026-12-15: "this happens when i rotate the car in a large rotation", "it
        happens erratically for no reason"), and, read as it was, it hashed as before and was not sent at all.
        Every reading carries how often textures grew (_texture_grown, _configure_snapshot): an edit or a drag under way
        is sent with them; with nothing under way, the picture on screen is sent again now, its cut kept."""
        import time
        self._texture_grown=getattr(self,'_texture_grown',0)+1
        self.status.setText('MoonLightIPR loads finer textures where the camera is close (Texture Manager: On demand).')
        from .interaction import dragging
        if (self.disposed or not self._following or self._engine()!='moonlightipr' or self.preview_lock.isChecked()
                or self._output_busy() or dragging()):return
        # The picture last sent, nothing told since, for the same settings and time. (Not _unchanged_scene: MoonLightIPR's
        # preview counts as blurred for its motion vectors while realtime keeps its reading without the shutter's ends,
        # and the picture was never sent again: the AC Cobra, 2026-12-15.)
        scene=getattr(self,'_kept_capture',None)
        try:same=self._capture_key()==getattr(self,'_kept_key',None)
        except Exception:same=False
        if scene is None or not same or not self.changes.registered or self.changes.full or self.changes.items:return
        # A picture refined (Alt-click with Hold at first samples) goes on refining with its finer textures.
        renderer=self.renderer
        if getattr(renderer,'using_moonlightipr',False) and not renderer.moonlightipr_first_held():
            from .render import REFINE_KEEP
            renderer.moonlightipr_refine_until=time.monotonic()+REFINE_KEEP
        self._detail_kept=True
        try:self._submit(dict(scene,_texture_grown=self._texture_grown))
        except Exception as exc:self._failed(str(exc))

    def _scene_key(self):
        """What tells the scene open in Modo from every other it has had (scene_watch.identity): not its name, file and
        render item, which two scenes may share (every new scene's render item is polyRender010, and the same file
        opened again is another scene of the same name). None where it cannot be read."""
        from . import scene_watch
        return scene_watch.identity()

    def _scene_mark(self):
        """The scene open in Modo, as what is read of it is kept for (the geometry read, the sea cut): told apart from
        every other by scene_watch.identity, with its render item. Its render item's id alone told scenes apart before,
        and it is polyRender010 in every new scene: switching between two open scenes kept what was read of the one
        for the other."""
        import modo
        from . import scene_watch
        return (scene_watch.identity(),modo.Scene().renderItem.id)

    def _scene_left(self,ended):
        """Another scene came up in Modo, and the renderers kept for the last one were ended at once
        (Renderer._scene_switched, which says so in the Render Log alone): a render under way is over where it stood,
        its picture left until the next render replaces it, and the status line says Stopped as for a stop by hand;
        nothing is said of the renderers ended (the user, 2026-12-22: "keep the status session indications silent, it's
        too verbose"). A tester (2026-12-15) saw every scene after a larger one render without its environment until
        Modo was restarted; nothing a renderer held of one scene is carried into the next."""
        if self.disposed:return
        self._settle_token=None
        if self.sequence is not None:self.sequence.stop()
        if self._rendering:
            self._set_rendering(False)
            self.status.setText('Stopped.')

    def _rt_off_for_closed(self):
        """RT switched off as the scene it followed closes (the button, the mode and the follow alike)."""
        if not self.ipr_mode.isChecked():return
        self.ipr_mode.setChecked(False)
        if self._following:self._follow(False)
        self._sync_rt()

    def _scene_closed(self):
        """The scene the picture was rendered from is closed in Modo. Its render, and the render of it still going,
        are let go of, so that no picture is left standing over a scene it is not of. A render to files goes on."""
        if self._output_busy():return
        self._rendered_scene=None;self._settle_token=None
        # Realtime ends with the scene: RT switched off, so that the scene opened next is not rendered unasked.
        self._rt_off_for_closed()
        if self._following:self._follow(False)
        if self.sequence is not None:self.sequence.stop()
        if self._rendering:self.renderer.stop()
        # The renderers kept loaded between previews hold the closed scene: ended at once, their memory freed with it.
        self.renderer.end_all()
        # So does what was kept of its reading for the next one.
        from . import evaluated
        evaluated.forget();self._geometry_cache=self._kept_capture=self._motion_kept=None
        # And Rhea's radiance cache held in memory by any XPU2 left running (rhea/rhea_cache.h): flushed with the scene. On
        # disk its file stays, for the scene opened again (Clear Radiance Cache removes it).
        try:
            from . import cache_folder, native
            if native.xpu2_available():cache_folder.rhea_flush('memory')
        except Exception:
            pass
        self._set_rendering(False)
        self._continuable=None;self.last_digest=None;self._draft_image=self._draft_render=None
        self.preview.clear();self.image_info.setText('');self._whole=None;self._part=None
        self.renderer.buffers.forget()
        self.status.setText('The scene was closed: its render is cleared.')

    def _digest_later(self):
        """The digest of a scene sent without one (a drag's release, a move of the camera alone), taken once the view rests:
        without it the next thing Modo tells of, though it change nothing, had the same scene rendered from the start."""
        timer=getattr(self,'_digest_timer',None)
        if timer is None:
            timer=self._digest_timer=QtCore.QTimer(self);timer.setSingleShot(True);timer.setInterval(1200)
            timer.timeout.connect(self._out_of_commands(self._digest_rested))
        self._digest_wanted=self.last_digest
        timer.start()

    def _digest_rested(self):
        wanted=getattr(self,'_digest_wanted',None)
        scene=getattr(self,'_kept_capture',None)
        if self.disposed or not self._following or wanted is None or self.last_digest is not wanted or scene is None:return
        from .interaction import dragging
        if dragging():self._digest_timer.start();return
        try:self.last_digest=self._digest(scene,timeless=self._engine()=='moonlightipr')
        except Exception:pass

    def _digest(self, scene, timeless=False):
        """What a render of the scene depends on, hashed. timeless leaves out the frame the scene was read at, for
        MoonLightIPR's previews: it draws nothing from the time itself, what an animation changes being in the rest of
        the scene, so going to another frame of a scene that does not move gives it nothing new to draw. A VDB sequence
        (static unticked, entities.vdb_sequenced) is the frame's own file, so a scene with one keeps its frame."""
        from .entities import vdb_sequenced
        if timeless and any(entity.get('class')=='VdbGeometry' and vdb_sequenced(entity.get('parameters') or {}) for entity in scene.get('entities') or []):
            timeless=False
        # An ocean's waves move with the time (nodes.expand_ocean): another frame is another sea.
        from .nodes import has_ocean
        if timeless and has_ocean(scene):timeless=False
        dropped=('preview_buffer','display','aovs','moonlightipr_aovs','recovery','_geometry_revision','_extras_told','denoising','compositor','_left_out')+(('time','frame') if timeless else ())
        render_scene={key:value for key,value in scene.items() if key not in dropped}
        stored=self._settings_values();get=self.preferences.get
        # The preview's share as it now is: with Fit to window, the window's size counts (a resize is a new picture). Not of a
        # picture made at the render's own size: a window two pixels lower than it was had a stopped render begun anew where
        # Continue was asked for (the status line grows by as much with the first render).
        values = [render_scene, self._clay(), self.runtime_path(), round(float(self._preview_share(scene)), 4) if self._shared() else 1.0, stored['samples'], stored['environment'], stored['threads'], get('persistent_preview'), self._following, get('ipr/samples'), get('ipr/error'), get('moonlightipr/samples'), self._engine()]
        # Keep Metallic Flakes asks the render for the flakes' light (a buffer of its own): switched with glitter in the
        # scene, the preview is rendered again for it.
        from . import denoising
        if denoising.keeps_flakes(scene):values.append('flakes')
        # Geometry is hashed once per list; a streaming JSON pass over every vertex took seconds per update.
        from .scene_digest import digest
        return digest(*values)

    def _preview_denoiser(self):
        denoising=self._settings_values()['denoising']
        if self._low():return 'off'
        # Realtime is not denoised as it goes. MoonRay's is once at rest, while a denoised picture is what is looked at: a
        # scene XPU2 leaves to it (persistent.refusal) is followed by MoonRay, and a film over the denoised beauty was never
        # made. XPU2's realtime has the beauty alone (_limit_buffers).
        if self._following and (self._engine()!='moonray' or self._xpu2_realtime() or not self._denoised_chosen()):return 'off'
        # The Denoiser set to Off in Render Settings is off everywhere: not the preview, not Smart Render, not the
        # denoised beauty chosen in the list.
        # A denoiser chosen is used in every engine's preview (Denoise Preview removed, 2026-12-09).
        return denoising['engine']

    def _denoising_changed(self,*args):
        if self.disposed:return
        engine=self._preview_denoiser()
        self._buffer_picked=None
        # A display filter looked at stays the one looked at: over the denoised beauty with a denoiser chosen, as the render
        # makes it with none, as the beauty is turned to and from below.
        from .entities import denoised_key,filter_buffer
        film=filter_buffer(self.buffer.currentData())
        # Denoised Beauty is in the list while a denoiser is chosen.
        self._limit_buffers()
        if film:
            row=self.buffer.findData(denoised_key(film)) if self._denoiser_on() else -1
            if row>=0 and not self.buffer.view().isRowHidden(row):self.buffer.setCurrentIndex(row)
            if self._engine()!='moonlightipr':self.renderer.buffers.denoiser.request(self._preview_denoiser())
            return
        if self._engine()=='moonlightipr':
            # MoonLightIPR denoises for itself, when its denoised picture is chosen: the scene's setting is MoonRay's.
            self._limit_buffers()
            return
        self.renderer.buffers.denoiser.request(engine)
        realtime=self.ipr_mode.isChecked() and self._rt_capable() and self._denoiser_on()
        # XPU2's realtime has no denoised beauty (_limit_buffers): the beauty stays.
        denoised=(engine!='off' or realtime) and not self._xpu2_realtime()
        self.buffer.setCurrentIndex(self.buffer.findData('denoised_beauty' if denoised else 'beauty'))

    # ---- Cryptomatte in the preview ----
    def _crypto_buffer(self):
        """The Cryptomatte buffer shown, (key, category, frame), or None for any other."""
        key=self.buffer.currentData()
        try:entries=self._settings_values().get('custom_aovs') or []
        except Exception:return None
        entry=next((v for v in entries if v.get('name')==key and v.get('kind')=='cryptomatte'),None)
        frame=self.renderer.buffers.displayed or self.renderer.buffers.frame
        if entry is None or not frame or key not in (frame.get('files') or {}):return None
        return key,entry.get('category','object'),frame

    def _crypto_ready(self):
        """Read the Cryptomatte buffer shown, in the background, so that the first hover and click do not wait for it; the
        mattes picked in it are laid over the picture once it is read."""
        shown=self._crypto_buffer()
        if shown is None:
            self.preview.set_overlay(None);return
        key,category,frame=shown
        import threading
        from . import cryptomatte_pick
        def read():
            try:cryptomatte_pick.ranks(frame,key);cryptomatte_pick.names(frame,category)
            except Exception:pass
        reading=threading.Thread(target=read,daemon=True);reading.start()
        # The window goes on while it is read; the picked are laid over when it has been.
        def done():
            if self.disposed:return
            if reading.is_alive():QtCore.QTimer.singleShot(150,done);return
            if not self._rendering:self._crypto_overlay()
        done()
        self.status.setText('Cryptomatte: hold the pointer over the picture for a name. Click selects in Modo; Shift-click picks more, Ctrl-click takes one away.')

    def _crypto_hovered(self,x,y):
        if x<0:
            self.crypto_timer.stop();self._crypto_point=None;return
        self._crypto_point=(x,y);self.crypto_timer.start()

    def _crypto_hover(self):
        """The name of the matte under the pointer, said by it. The compositor's probe, where it is on, says more."""
        from . import compositor_editor
        editor=compositor_editor._open.get('editor')
        # (Nor over a picture of the Diagnostics, which has its own note: viewer.tell.)
        if self._crypto_point is None or self.preview.compare.diagnostic is not None or (editor is not None and getattr(editor,'probing',False)):return
        shown=self._crypto_buffer()
        if shown is None:return
        key,category,frame=shown
        from . import cryptomatte_pick
        try:
            value=cryptomatte_pick.at(frame,key,*self._crypto_point)
            label=cryptomatte_pick.names(frame,category)[0].get(value) if value is not None else None
        except Exception as exc:
            label='Cannot read the Cryptomatte: '+str(exc)
        words=(label or ('an ID not in the scene (%08x)'%value)) if value is not None else 'nothing'
        if label and label in self._crypto_picked.get(key,set()):words+='  (picked)'
        QtWidgets.QToolTip.showText(QtGui.QCursor.pos(),words,self.preview)

    def _crypto_clicked(self,x,y,modifiers):
        """Pick the matte clicked: alone, and selected in Modo; with Shift, as well as those picked; with Ctrl, no longer."""
        shown=self._crypto_buffer()
        if shown is None:return
        key,category,frame=shown
        from . import cryptomatte_pick
        try:
            value=cryptomatte_pick.at(frame,key,x,y)
            ids,owners=cryptomatte_pick.names(frame,category)
        except Exception as exc:
            self.status.setText('Cannot read the Cryptomatte: '+str(exc));return
        label=ids.get(value) if value is not None else None
        picked=set(self._crypto_picked.get(key,set()))
        adding,taking=bool(modifiers&int(QtCore.Qt.ShiftModifier)),bool(modifiers&int(QtCore.Qt.ControlModifier))
        if taking:picked.discard(label)
        elif adding:
            if label:picked.add(label)
        else:picked={label} if label else set()
        self._crypto_picked[key]=picked
        self._crypto_overlay()
        self._crypto_select(category,frame,[owner for name in picked for owner in owners.get(name,[])])
        self.status.setText(('Picked: '+', '.join(sorted(picked))) if picked else 'Nothing picked.')

    def _crypto_select(self,category,frame,owners):
        """Select in Modo what the picked mattes are of: the objects, or the materials."""
        found=[]
        for owner in owners:
            if category=='material':
                from .focus import material_item
                owner=material_item((frame.get('snapshot') or {}).get('materials',{}).get(owner))
            if owner and str(owner).split('|')[0] not in found:found.append(str(owner).split('|')[0])
        # Modo's own selection commands, as a click in the Item List selects.
        try:
            lx.eval('select.drop item')
            for identity in found:
                try:lx.eval('select.item {%s} add'%identity)
                except RuntimeError:pass
        except Exception as exc:
            self.status.setText('Cannot select in Modo: '+str(exc))

    def _crypto_overlay(self):
        """The mattes picked in the Cryptomatte buffer shown, laid over the picture in the crest's orange."""
        shown=self._crypto_buffer()
        picked=self._crypto_picked.get(shown[0],set()) if shown else set()
        if not picked:
            self.preview.set_overlay(None);return
        key,category,frame=shown
        from . import cryptomatte_pick
        try:
            ids,_=cryptomatte_pick.names(frame,category)
            wanted=[value for value,label in ids.items() if label in picked]
            read=cryptomatte_pick.coverage(frame,key,wanted)
        except Exception:
            read=None
        if read is None:
            self.preview.set_overlay(None);return
        width,height,covered=read
        # Only the pixels the mattes cover are set, on a picture that is otherwise clear: an image made from Python's own
        # bytes took Modo down.
        image=QtGui.QImage(width,height,QtGui.QImage.Format_ARGB32_Premultiplied);image.fill(0)
        for pixel,amount in covered.items():
            alpha=int(min(1.0,amount)*150)
            # Premultiplied: the crest's orange (#f5a623), as strong as the matte covers the pixel.
            y,x=divmod(pixel,width)
            image.setPixel(x,y,(alpha<<24)|((0xf5*alpha//255)<<16)|((0xa6*alpha//255)<<8)|(0x23*alpha//255))
        self.preview.set_overlay(image)

    def _buffer_changed(self,index):
        if self.disposed:return
        # MoonRay LS is a quick look and is not denoised. MoonLightIPR denoises as it goes. With the Denoiser Off
        # there is no denoised beauty, nor a display filter over it.
        if (self._low() or not self._denoiser_on()) and self._denoised_chosen():
            self.buffer.setCurrentIndex(self._undenoised_row());return
        try:
            from .display import values
            stored=self._settings_values();key=self.buffer.currentData()
            if self._add_cryptomatte(key,stored):return
            if key=='composite':
                from . import compositor
                if compositor.trivial(stored.get('compositor')):
                    self.status.setText(NO_COMPOSITE);return
            denoised=self._denoised_chosen()
            if denoised and self._engine()!='moonlightipr' and not self._rendering:
                # The kept render is denoised now, where it was not as it finished (one that realtime followed), and where
                # it has what the denoiser needs beside the beauty.
                held=(self.renderer.buffers.frame or {}).get('files',{})
                if all(name in held for name in ('beauty','denoise_albedo','denoise_normal')):
                    self.renderer.buffers.denoiser.request(self._preview_denoiser())
            self.renderer.buffers.select(key,values(stored['display']))
            from .entities import filter_buffer
            if self._following and self._engine()=='moonray' and key!='beauty' and self._ipr_refine_scene is not None and not (
                    (denoised or filter_buffer(key) in self._xpu2_films()) and self._realtime_has(key)) and not (
                    key=='composite' and self._composite_has(stored.get('compositor'))):
                # MoonRay's realtime renders the beauty and the buffer looked at (outputs.preview), and what the denoiser
                # needs beside the beauty for a denoised one (denoising.guides_required): another is rendered from the
                # scene as last read, not read again. Not a film XPU2's realtime makes of the picture it has.
                self._submit(dict(self._ipr_refine_scene,preview_buffer=key))
            if denoised and self._engine()=='moonlightipr' and not getattr(self.renderer,'moonlightipr_denoises',False):
                # MoonLightIPR has not been denoising: it denoises the picture as it stands, a finished Render as well,
                # without rendering again (a tester's report: it started over); the buffer chosen asked it for that.
                self.renderer.moonlightipr_denoises=True
            # A Cryptomatte buffer is read for picking, with what was picked in it laid over it; any other has nothing laid over.
            if not self._rendering:self._crypto_ready()
            else:self.preview.set_overlay(None)
        except Exception as exc:
            self.status.setText('Cannot update buffer display: '+str(exc))

    def _composite_has(self,graph):
        """Whether the render kept, or the one under way, has every buffer the compositor's graph takes: each edit of the graph
        had MoonRay's realtime render the scene again, though only a buffer it had not made yet needs that."""
        from . import compositor,cryptomatte_pick,outputs
        renderer=self.renderer
        coming=self._rendering and renderer.active is not None and not renderer.active.get('output')
        held=renderer.active if coming else renderer.buffers.frame or {}
        try:needed=set(compositor.buffers(graph))|{cryptomatte_pick.buffer_of(held.get('snapshot'),category) for category,_ in compositor.mattes(graph)}
        except ValueError:return True   # said by the compositor itself
        return needed<=set(outputs.preview(held['snapshot']) if coming else held.get('files') or {})

    def _realtime_has(self,key):
        """Whether realtime's picture needs no other render for a denoised picture, or a film, now chosen (key): XPU2's, which has
        no denoised one and makes a film of what it has, as long as it is there to (it is let go of once idle for long:
        idle_release), and MoonRay's where the denoiser's guides are rendered with it and, while it still renders, the display
        filter shown until it is denoised."""
        from .entities import filter_buffer
        if self._xpu2_realtime():return filter_buffer(key) not in self._xpu2_films() or self.renderer.session.running()
        return bool(getattr(self.renderer,'denoise_guides',None)) and (
            not self._rendering or key=='denoised_beauty' or filter_buffer(key) in getattr(self.renderer,'preview_files',{}))

    def _add_cryptomatte(self,key,stored):
        """Choosing a Cryptomatte the scene does not output yet adds it and renders; True if it did."""
        category=next((c for c,_ in CRYPTOMATTES if key=='crypto_'+c),None)
        entries=list(stored['custom_aovs'])
        if category is None or any(v['name']==key for v in entries):return False
        if self._engine()!='moonray':
            self.status.setText('Cryptomatte needs the MoonRay engine.');return True
        from . import native,outputs
        if not native.supports_crypto_categories(self.runtime_path()):
            # This runtime writes one Cryptomatte at a time.
            entries=[v for v in entries if v['kind']!='cryptomatte']
            added=[{'name':key,'kind':'cryptomatte','category':category,'depth':6}]
        else:
            # Objects and Materials together where the runtime writes both at once: each is then there to save with
            # the EXR (Export AOVs), where a tester found Materials only after choosing it here and rendering again.
            added=[{'name':'crypto_'+c,'kind':'cryptomatte','category':c,'depth':6} for c,_ in CRYPTOMATTES
                   if not any(v['name']=='crypto_'+c for v in entries)]
        entries=outputs.values(entries+added)
        if not self._store(custom_aovs=entries):return True
        self.renderer.buffers.select(key,scene_display(stored))
        self.status.setText('Cryptomatte added to the scene outputs. Rendering.')
        self.render_once()
        return True

    def _preview_changed(self, index):
        if self.disposed: return
        if not self._following:
            self.status.setText('Realtime is off. Press RT Off to switch it on.' if self._live() else 'Applies to the next render.');return
        if self.preview_lock.isChecked():
            self.status.setText('Preview locked. Applies when unlocked.');return
        if self._output_busy():
            self.status.setText('Applies after the output render finishes.')
            return
        self.render_once()

    def _after_drag(self):
        if self.disposed:return
        from .interaction import dragging
        if dragging():self.release_timer.start();return
        if self._pending_preview:
            self._pending_preview=False;self.render_once()
        elif self._following:self._live_tick()

    def render_once(self):
        from .interaction import dragging
        if dragging():
            self._pending_preview=True;self.release_timer.start();return
        if self._output_busy():
            self.status.setText('Output render is running. Press Stop before starting a preview.');return
        import time
        began=time.perf_counter()
        try:
            scene=self._unchanged_scene()
            if scene is None:
                # Realtime switched on again: what was edited meanwhile read alone where the reading kept still holds
                # (_followed_reading); the scene read whole for it held Modo 3 s on the AC Cobra each time (2026-12-15).
                scene=self._capture_preview(self._followed_reading() or self._reading_as_saved())
                # What Modo has told of up to now is in this reading of the scene.
                self.changes.consume()
                # And the moment and settings it was read at: following, the first tick found none, took the time for
                # changed, and read the whole scene again with nothing edited (a car scene's 41 s on Modo's thread, just
                # after its first picture; MoonRay's realtime the same).
                self._last_time=lx.service.Selection().GetTime();self._settled()
            self._submit(scene)
        except Exception as exc:
            self._reading_failed(exc,began)

    def _settings_read(self):
        """The scene's settings without those of how its pictures are shown."""
        return {k:v for k,v in self._settings_values().items() if k not in ('display','preview_buffer','aovs','moonlightipr_aovs','recovery','compositor')}

    def _capture_key(self,settings=None):
        """What, beside the scene's own contents, a reading of the scene depends on (the engine at KEY_ENGINE). settings: _settings_read, where the
        caller has it."""
        import modo
        return (repr(sorted((self._settings_read() if settings is None else settings).items(),key=lambda entry:entry[0])),lx.service.Selection().GetTime(),self._scene_mark(),self._engine(),
                self._motion_wanted(),self.runtime_path())

    def _material_step(self,items):
        """The scene sent last with the materials of these items read anew (host.material_step), read as _capture reads; None
        where the step is to be read the usual way."""
        with host.by_engine(self._engine()),host.through(self._preview_camera()):
            return host.material_step(self._kept_capture,self._geometry_cache,items)

    def _films_alone(self,items):
        """A film set otherwise (a dwVintageFilter's stock, its grain, its exposure) and nothing else of the scene, in a preview
        that is rendered without its films (Renderer.films_apart): what is kept of the scene takes its settings, and the session
        is told of the film looked at, which it makes of the pictures it has. Read and sent as an edit, another stock held Modo a
        quarter of a second and had the whole view rendered again from its start."""
        kept=getattr(self,'_kept_capture',None)
        if kept is None or not self.renderer.films_apart():return False
        import modo
        from .film_told import set_anew
        found=set_anew(modo.Scene(),kept.get('entities') or (),items)
        if found is None:return False
        # Each scene kept has them, those that share a list still sharing one: the last sent, the one read, those made from them.
        motion=getattr(self,'_motion_kept',None);scenes={};lists={}
        for scene in (kept,self._geometry_cache,self._ipr_refine_scene,getattr(self,'_drag_scene',None),motion and motion[1],self.renderer.active['snapshot']):
            if scene and scene.get('entities'):scenes[id(scene)]=scene
        for scene in scenes.values():
            was=scene['entities']
            if id(was) not in lists:lists[id(was)]=(was,[found.get(entity.get('identity'),entity) for entity in was])
            scene['entities']=lists[id(was)][1]
        self.renderer.films_set()
        # What the next edit is compared with, taken once the view rests.
        self.last_digest=('a film alone',object());self._digest_later()
        return True

    def _materials_as_rendered(self,items,channels):
        """Whether the materials edited (items, their MoonRay settings written: changes.tagged) render as they did when
        last edited: their settings with each graph as a render sees it (nodes.rendered), no node's place nor a node wired
        to nothing. A material told of by a channel of its own is never: its channels are not in its settings. Each
        material's last form is in nodes.FORMS (the graph editor puts one there before it writes); one not seen is rendered."""
        import modo
        from . import nodes
        held=nodes.FORMS
        same=bool(items) and not (set(items)&set(channels))
        for identity in items:
            try:form=nodes.material_form(properties.read(modo.Scene().item(identity)))
            except Exception:
                held.pop(identity,None);same=False;continue
            if held.get(identity)!=form:same=False
            held[identity]=form
        return same

    def _unchanged_scene(self):
        """The scene as it was last read out of Modo, where nothing has changed since: reading it is most of the wait
        for a draft's outlines, and switching Draft on or off or drawing a region changes nothing in the scene.
        None where anything may have changed. Modo's word that nothing has is trusted for a quarter of a minute,
        as it is while a scene is followed, unless the safety re-reading is switched off in the preferences."""
        scene=getattr(self,'_kept_capture',None)
        # Only while the scene is being followed: the reading kept is then the one the picture on screen was made
        # from, brought up to date at every edit. With realtime off nothing keeps it so, and the scene is read anew.
        if not self._following:return None
        if scene is None or not self.changes.registered or self.changes.full or self.changes.items:return None
        # A Render with Motion Blur keeps a reading with the shutter's ends: realtime switched on after it, its preference
        # off, showed that blur until the first edit.
        if bool(scene.get('motion_steps'))!=self._preview_blurred():return None
        try:
            if self._capture_key()!=self._kept_key:return None
            # Seen through the camera the preview now looks through: with RT on and nothing edited since, another one chosen
            # in its list showed the same view again (0.6.4 to 0.6.4.2; in MoonLightIPR its motion vectors had it read anew).
            # The meshes read are kept (_followed_reading): the key above leaves the camera out.
            import modo
            with host.through(self._preview_camera()):camera=host.rendered_camera(modo.Scene())
            if camera.id!=(scene.get('camera') or {}).get('identity'):return None
        except Exception:return None
        return scene

    def _read_alike(self,now,kept):
        """Whether a reading made under kept (_capture_key) is one for now too: all the same but the engine, and Modo's
        evaluated meshes taken by the engine now chosen as they were read, displaced or not (host.displaced_by_modo).
        Realtime switched on in another engine read the whole scene again with nothing edited: a car of ten million polygons
        held Modo a minute and a half (the user, 2026-12-23: "there should only be one scene load")."""
        if now==kept:return True
        if not isinstance(now,tuple) or not isinstance(kept,tuple) or len(now)!=len(kept):return False
        # (The settings of the render alone, its samples for one, go into any reading: realtime takes them so, _live_tick.)
        if now[0]!=kept[0] and not scene_settings.render_alone(self._settings_read(),getattr(self,'_read_settings',None)):return False
        if now[1:KEY_ENGINE]+now[KEY_ENGINE+1:]!=kept[1:KEY_ENGINE]+kept[KEY_ENGINE+1:]:return False
        read=self._geometry_cache.get('_evaluated_data')
        if read is None:return True
        with host.by_engine(self._engine()):return bool(read.get('_modo_displaced',True))==host.displaced_by_modo()

    def _kept_in_step(self):
        """Whether the reading kept (_geometry_cache) is in step with all Modo has told since (changes): each reading took in what had
        been told up to then, nothing told since needs the scene read whole, and it was made for the same scene, settings, time and
        runtime (_read_key), and for the same engine or one that reads the scene alike (_read_alike).

        For realtime, and for the first render after it (_kept_followed: the last picture was realtime's): that goes on from what
        realtime has read, where it read the scene whole once more, ten seconds of Modo's thread with a car of 20 million triangles
        (the user, 2026-12-31: "yes build it that way"). A render after a render reads the scene anew, should realtime ever have
        missed something."""
        if self._geometry_cache is None or getattr(self,'_read_key',None) is None:return False
        if not (self._following or getattr(self,'_kept_followed',False)):return False
        # (What was only added, taken away, hidden or arranged anew is read by itself: incremental.grown.)
        if self.changes.told()[0]:return False
        try:return self._scene_mark()==self._scene_id and self._read_alike(self._reading_key(),self._read_key)
        except Exception:return False

    def _reading_as_saved(self):
        """The scene read with the meshes and the materials of the last reading, where that is the one the Scene cache has for the scene as it
        stands: made of its file, nothing changed in it since (scene_reading.key, stands), by what a reading kept on the disk is taken for. A render
        after realtime took it from there once more, a second of Modo's thread with a car of 20 million triangles; and as other lists than those
        its text had been written of, which took another second to write again. None where the scene must be read."""
        cache=self._geometry_cache;held_key=(cache or {}).get('_held_key')
        changes=self.changes
        if held_key is None or not changes.registered or changes.full or changes.items:return None
        try:
            from . import scene_reading
            if self._scene_mark()!=self._scene_id or scene_reading.key(self._settings_values()['surface']==2)!=held_key or not scene_reading.stands(held_key):return None
        except Exception:return None
        return self._capture(True)

    def _followed_reading(self):
        """The scene read as an edit followed is (_live_tick), where the reading kept still holds (_kept_in_step): its
        meshes kept, only what was told of since read again (incremental.together, grown), and a drag's items looked at again.
        Asked when realtime is switched on again, by the first render after it, and by the tools that look at the scene
        (_scene_now). None where the scene must be read whole. What was told is not taken off the list: realtime takes it up as
        ever."""
        if not self._kept_in_step():return None
        try:
            if not self._following and not self._files_stand():return None
        except Exception:return None
        import modo
        from .incremental import grown,together
        _,items,new,gone,seen,tree=self.changes.told();items|=set(getattr(self,'_drag_moved',None) or ())
        try:
            reuse=(grown(modo.Scene(),items,self._geometry_cache,new,gone,seen=seen,tree=tree) if new or gone or seen or tree else
                   together(modo.Scene(),items,self._geometry_cache) if items else True)
        except Exception:return None
        if not reuse:return None
        return self._capture(reuse,items if reuse in ('transforms','materials') else None)

    def _scene_now(self):
        """The scene as it stands, for a tool that only looks at it (the Texture Manager's images): the reading the
        picture on screen was made from where nothing has changed since (_unchanged_scene), else that reading with only
        what was edited read again (_followed_reading), else the scene read whole. Each opening of the Texture Manager
        read the AC Cobra whole, Modo held 3 s (the user, 2026-12-15: "it should read it once")."""
        scene=self._unchanged_scene()
        if scene is None:scene=self._followed_reading()
        return scene if scene is not None else self._capture()

    def _drag_settle_later(self,tries=8):
        """Where a followed drag left things looked at once its release has been sent (_drag_settled), a moment after the
        mouse is let go."""
        timer=getattr(self,'_drag_settle_timer',None)
        if timer is None:
            timer=self._drag_settle_timer=QtCore.QTimer(self);timer.setSingleShot(True);timer.setInterval(400)
            timer.timeout.connect(self._out_of_commands(self._drag_settled))
        self._drag_settle_tries=tries
        timer.start()

    def _drag_settled(self):
        """The last transforms of a followed MoonLightIPR drag: the camera and every mesh of the scene last sent
        (_kept_capture), against where Modo has them now that the mouse is let go (incremental.out_of_place). Any left
        behind (a last step not sent, a move Modo did not tell of) are sent where they now stand, sampled to the end, and
        the reading kept is brought to the same places, so that the next edit starts from them. A drag sometimes left
        the preview where its last step was."""
        from .interaction import dragging
        if self.disposed or not self._following or self._engine()!='moonlightipr':return
        if dragging() or getattr(self,'_drag_held',False) or self.changes.full or self.changes.items:
            # Another drag, or the release not yet sent: looked at again once it has been.
            tries=getattr(self,'_drag_settle_tries',0)
            if tries>0:self._drag_settle_later(tries-1)
            else:self._drag_settle_said('not looked at: the release was not sent in time')
            return
        kept=getattr(self,'_kept_capture',None)
        cache=self._geometry_cache or {}
        # A scene read with the shutter's ends (its release read whole with them), or read as Modo evaluates it where its
        # meshes were not found to stand with their items, is not one its items' places can be checked against.
        if kept is None or (self._settings_values()['surface']==2 and not cache.get('_item_transforms')):
            self._drag_settle_said('not looked at: '+('no scene sent' if kept is None else 'evaluated meshes not found to stand with their items'))
            return
        import time as clock
        import modo
        from .incremental import out_of_place
        began=clock.perf_counter()
        if kept.get('motion_steps'):
            # Read with the shutter's ends, the scene sent holds where things stand at them, not at the frame: the reading
            # kept at the frame (_geometry_cache) is the one looked at, and what is out of place in it read again as an
            # edit of it is, the shutter's ends with it.
            # The camera first, to where the drag's last step sent it (a step's camera stands there at both of the shutter's
            # ends, move_only): the reading at the frame kept it where the drag began, so every camera drag of a scene with
            # motion blur found it left behind and read it again as an edit, stalling the preview for seconds after the
            # release (the user, 2026-12-05, the mosquito scene: 12 s). A last step not sent still differs, and is read.
            sent=kept.get('camera') or {}
            held=cache.get('camera') or {}
            if sent.get('matrix') and held.get('identity') and held.get('identity')==sent.get('identity'):
                cache['camera']=dict(held,matrix=list(sent['matrix']))
            found=out_of_place(modo.Scene(),cache,loose=cache.get('_loose_items') or ()) if cache.get('meshes') else None
            took=clock.perf_counter()-began
            if found is None:
                self._drag_settle_said('in place at the frame (read at both shutter ends), looked at in %.0f ms'%(1000*took));return
            self._drag_settle_said('%d left behind at the frame (read at both shutter ends), read again'%len(found[1]))
            self.changes.items.update(found[1]);return
        found=out_of_place(modo.Scene(),kept,loose=cache.get('_loose_items') or ())
        took=clock.perf_counter()-began
        self._drag_settle_said('in place, looked at in %.0f ms'%(1000*took) if found is None else
                               '%d left behind, sent where they stand (looked at in %.0f ms)'%(len(found[1]),1000*took))
        if found is None:return
        scene,moved=found
        scene.pop('_drag',None)
        if cache.get('meshes'):
            # The reading kept, at the same places.
            placed={mesh.get('identity'):mesh for mesh in scene['meshes']}
            cache['meshes']=[dict(mesh,**{key:placed[mesh.get('identity')][key] for key in ('matrix','instances') if key in placed.get(mesh.get('identity'),{})})
                             if mesh.get('identity') in placed else mesh for mesh in cache['meshes']]
            if scene.get('camera') and cache.get('camera'):cache['camera']=dict(cache['camera'],matrix=scene['camera']['matrix'])
            self.__dict__.setdefault('_moved_since_read',set()).update(moved)
        self._submit(scene,digest=self._digest(scene,timeless=True))

    def _drag_settle_said(self,text):
        """What the look at a drag's last transforms found, in the drag report (test-results/drag-report.log)."""
        from . import drag_timing
        drag_timing.log('MoonLightIPR drag settled: '+text)

    def _in_this_pull(self,what,ask):
        """What each look at a drag asks anew and no drag changes (whether XPU2 follows it, whether the camera blurs what moves): asked once in every one,
        from its first look to its end (_drag_note). Asked ten times a step, they took Modo's thread 2 ms of each (2027-01-01)."""
        known=self.__dict__.get('_known_in_pull')
        if known is None:return ask()
        if what not in known:known[what]=ask()
        return known[what]

    def _steps_on(self):
        """Whether a drag is under way whose steps go one from another: an object, a joint, a light or the camera pulled. It has the mouse, and no setting is
        changed with it."""
        return bool((getattr(self,'_drag_steps',None) or {}).get('went on from the step before'))

    def _drag_count(self,what):
        report=getattr(self,'_drag_steps',None)
        if report is not None:report[what]=report.get(what,0)+1

    def _drag_told(self,items):
        """The kinds of item Modo told of during a MoonLightIPR drag, for its report."""
        report=getattr(self,'_drag_steps',None)
        if report is None:return
        try:
            import modo
            scene=modo.Scene()
            for identity in list(items)[:6]:
                kind='told: '+scene.item(identity).type
                report[kind]=report.get(kind,0)+1
        except Exception:pass

    def _what_changed(self,settings,time):
        """For the drag report: what made a step of a drag count as a change of settings or time, by name."""
        try:
            import modo
            said=[]
            if time!=self._last_time:said.append('time %s to %s'%(self._last_time,time))
            if self._scene_mark()!=self._scene_id:said.append('scene')
            held=self._live_settings or {}
            said+=[key for key in sorted(set(settings)|set(held)) if settings.get(key)!=held.get(key)][:4]
            return ', '.join(said) or 'nothing found'
        except Exception as exc:return 'not found: %s'%exc

    def _drag_unfollowed_notice(self,items):
        """Said in the preview window, as the status and among the notices, of a drag it could not follow: what was
        dragged, and whether it is keyed. An item dragged on its keyframe (Auto Key on, its key red) kept Modo too busy for
        the preview to look until the mouse was let go: the picture stood where the drag began while OpenGL followed it."""
        names,keyed=[],False
        try:
            import modo
            from .incremental import animated
            scene=modo.Scene()
            for identity in sorted(items):
                item=scene.item(identity)
                owners=list(item.itemGraph('xfrmCore').forward()) if item.type in ('translation','rotation','scale','transform') else [item]
                names+=[owner.name for owner in owners if owner.name not in names]
            keyed=bool(items) and animated(scene,items)
        except Exception:pass
        what=', '.join(names[:3])+(' and more' if len(names)>3 else '') if names else 'what was dragged'
        self._drag_notice=(('Drag not followed: %s is keyed, and Modo moved it on its keyframe without letting the preview '
                            'look until the mouse was let go. The picture shows where it was let go.')%what if keyed else
                           ('Drag not followed: Modo was too busy moving %s for the preview to look until the mouse was let '
                            'go. The picture shows where it was let go.')%what)
        self.status.setText(self._drag_notice)
        self._set_notices(getattr(self,'_notices_given',[]))

    def _drag_poses(self,poses):
        """A step of a drag with meshes in another pose, counted for its line in the Render Log: and whether Modo was asked for none of them (skins)."""
        from . import skins
        self._drag_count('of them, poses')
        lacking=skins.lacking(poses)
        self._drag_count('bent by Modo (%s)'%lacking if lacking else 'by their skins')

    def _drag_note(self,held,kind='MoonLightIPR'):
        """What following a MoonLightIPR drag came to, said in the Render Log once the mouse is let go (and in
        test-results/drag-report.log where the plugin's source folder is on this machine): how often it was looked at,
        what Modo told of, what was sent, and what made a step wait for the release."""
        import time as clock
        report=getattr(self,'_drag_steps',None)
        self._drag_live(held)
        if held:
            if report is None:
                self._drag_steps={'began':clock.monotonic(),'frames':getattr(self.renderer,'frames_shown',0)};self._drag_ticks=[];self._drag_kind=kind
                self._known_in_pull={}
                self.pace.begin()
                from . import drag_timing
                drag_timing.begin()
            else:report['looked']=report.get('looked',0)+1
            return
        if report is None:return
        self._drag_steps=self._known_in_pull=None
        # Where that work went, part by part, and each picture's way to the screen (drag_timing): over with a click as well, and with a
        # press that ends the following itself (RT Off, Stop, Draft, Lock), after which no look finds the mouse let go. Left on, a whole
        # Render was taken for the steps of a drag (_image_shown), and MoonLightIPR's count beside it stayed at the first sample (the
        # user, 2026-12-30: "it stays at 1/256 ... but continues rendering"; their drag log had drags of 658 and 303 s just then).
        from . import drag_timing
        parts=drag_timing.end()
        seconds=clock.monotonic()-report.pop('began');frames=getattr(self.renderer,'frames_shown',0)-report.pop('frames')
        if seconds<0.15:return
        # Looked at fewer than twice a second (16 times a second when Modo lets it): the preview was kept from following
        # the drag, said once Modo has told what was moved (_drag_unfollowed_notice). A drag followed takes the notice away.
        kind=getattr(self,'_drag_kind','MoonLightIPR')
        if kind=='MoonLightIPR':
            if seconds>=0.6 and report.get('looked',0)<2*seconds:self._drag_unfollowed=True
            elif getattr(self,'_drag_notice',None):
                self._drag_notice=None;self._set_notices(getattr(self,'_notices_given',[]))
        text='%s drag of %.1f s: %s; %d frames shown during it.'%(kind,seconds,', '.join('%s %d'%(k,v) for k,v in sorted(report.items())) or 'nothing looked at',frames)
        # The kit's own work each time it looked at the drag (on Modo's thread, which then rests twice as long: LIVE_REST).
        ticks=sorted(getattr(self,'_drag_ticks',None) or [])
        if ticks:text=text[:-1]+'; the kit\'s work a look: median %.0f ms, most %.0f ms.'%(ticks[len(ticks)//2],ticks[-1])
        self._drag_ticks=[]
        if parts:text=text[:-1]+'. Timings: '+parts+'.'
        from . import terminal
        terminal.note('Preview',text)
        drag_timing.log(text)

    def _drag_live(self,held):
        """A followed drag's pictures in a window of their own over the preview's while the mouse is held (live_window); then the preview's again."""
        import time
        live=getattr(self.preview,'live',None)
        if live is None:return
        if not (held or live.on):
            # (Made while nobody pulls anything, for the next drag.)
            try:live.ready()
            except Exception:self.preview.live=None
            return
        # (One that is up beside the preview's own pictures goes with the first of these, _image, or after a while.)
        since=getattr(self,'_beside_since',None)
        if since is not None and not held and time.monotonic()-since<BESIDE_MOST:return
        self._beside_since=None
        try:
            if held and not self._held and not self.draft.isChecked():live.begin()
            else:live.end()
        except Exception as exc:
            # The preview paints them, as where there is no such window.
            self.preview.live=None
            from . import terminal
            terminal.note('Preview','a drag\'s pictures in a window of their own: %s: %s'%(type(exc).__name__,exc))

    def _dragged_now(self):
        """Whether a drag that the preview follows is under way, the mouse still held: its pictures are shown, and no more than that."""
        from . import drag_timing
        from .interaction import dragging
        return drag_timing.logging() and bool(getattr(self,'_following',False)) and dragging()

    @staticmethod
    def _view_matrices():
        """Where each of Modo's 3D viewports looks from, as a world matrix: its turn (Matrix) and, for a viewport
        looking through a camera, the camera's place (Center). None for one that cannot be read."""
        found=[]
        try:
            ports=lx.service.View3Dport()
            for index in range(ports.Count()):
                try:
                    view=lx.object.View3D(ports.View(index))
                    turn=view.Matrix(0);place=view.Center()
                    found.append([float(v) for row in turn for v in tuple(row)+(0.0,)]+[float(v) for v in place]+[1.0])
                except Exception:found.append(None)
        except Exception:pass
        return found

    def _camera_moved(self):
        """The camera rendered through, as a set of its identity, where it has moved since last looked at; else empty.
        Where it stands is kept in _camera_place. A camera navigated in a viewport that looks through it is moved by
        Modo only once the mouse is let go: while the mouse is held, where that viewport looks from is where it stands
        (a viewport found looking from the camera's place at the drag's first step)."""
        try:
            import modo
            from . import camera_choice
            from .host import world_matrix
            scene=modo.Scene()
            # The preview's own camera where it has one (host.through), else the one rendered through.
            identity=self._preview_camera() or camera_choice.current(scene) or scene.renderCamera.id
            matrix=world_matrix(scene.item(identity))
        except Exception:return set()

        def near(a,b):
            return a is not None and b is not None and len(a)==len(b)==16 and all(abs(x-y)<=1e-4*max(1.0,abs(y)) for x,y in zip(a,b))
        before=getattr(self,'_camera_seen',None)
        views=self._view_matrices()
        if before is None or before[0]!=identity:
            # The drag's first step: the viewports that look through the camera now, and where the camera item stands.
            self._camera_views=[index for index,seen in enumerate(views) if near(seen,matrix)]
            self._camera_item=matrix
        else:
            item=matrix
            found=False
            for index in getattr(self,'_camera_views',()):
                seen=views[index] if index<len(views) else None
                if seen is not None and not near(seen,item):
                    matrix=seen;found=True;break
            # No viewport looking from elsewhere this time (one not read, or one showing the camera item's place for a
            # moment): the camera item's place is where the drag began, Modo moving it only at the release, so where the
            # camera was last seen stands; the item's own place only where the item itself has moved (a transform, the
            # release). Taken as is, a step went out from where the drag began and the next came back (the user,
            # 2026-12-05: "a harsh snap from the initial camera position").
            if not found:
                if near(item,getattr(self,'_camera_item',None)):matrix=before[1]
                else:self._camera_item=item
        self._camera_seen=(identity,matrix);self._camera_place=matrix
        return {identity} if before is not None and before[0]==identity and not near(before[1],matrix) else set()

    def _drag_carried(self,held,polled):
        """The camera a held drag has moved so far (polled at a step of it, kept until the mouse is let go), for each of
        its steps to carry where that camera now stands (_camera_place); none once the mouse is up."""
        if not held:
            # The camera the drag moved, kept for its release (_carry_release), with where its last step put it and where
            # Modo's camera item stood as it began: kept apart from _camera_place and _camera_item, which the watch
            # between drags (_camera_watch) takes again from the camera item as the mouse comes up, before Modo has moved
            # it, so the release took the drag's start (the user's flash back, 2026-12-07; drag-report.log: steps to
            # 0.740, the release sent at 3.855, where the drag began).
            if getattr(self,'_drag_camera',None):
                self._release_camera=set(self._drag_camera)
                self._release_place=getattr(self,'_drag_place',None);self._release_began=getattr(self,'_drag_began',None)
            self._drag_camera=set();self._drag_place=self._drag_began=None
            return set()
        if polled:
            if not getattr(self,'_drag_camera',None):
                began=getattr(self,'_camera_item',None);self._drag_began=list(began) if began else None
            self._drag_camera=set(polled)
        carried=set(polled) or set(getattr(self,'_drag_camera',()) or ())
        if carried and getattr(self,'_camera_place',None):self._drag_place=list(self._camera_place)
        return carried

    def _carry_release(self,scene):
        """The scene read at a camera drag's release: its camera where the drag's last step put it (_release_place) while
        Modo's camera item still stands where the drag began (_release_began, taken at its first step); as read once Modo
        has moved the item. Once, at the release that follows the drag."""
        carried=getattr(self,'_release_camera',None) or set()
        place,began=getattr(self,'_release_place',None),getattr(self,'_release_began',None)
        self._release_camera=set();self._release_place=self._release_began=None
        if not carried or not place:return scene
        try:
            import modo
            from .host import world_matrix
            identity=next(iter(carried))
            item=world_matrix(modo.Scene().item(identity))
        except Exception:return scene
        if began is None or len(item)!=16 or len(began)!=16:return scene
        if not all(abs(x-y)<=1e-4*max(1.0,abs(y)) for x,y in zip(item,began)):return scene
        return self._carry_camera(scene,carried,place)

    def _carry_camera(self,scene,carried,place=None):
        """A scene read the usual way in the middle of a drag, its camera (or the MoonRay camera navigated through) put
        where the drag has brought it (place, else _camera_place), as move_only puts it for a move alone; as read where
        that cannot be done. A dicing camera named by the scene stays as read: only the camera rendered through is carried."""
        place=place or getattr(self,'_camera_place',None)
        if not scene or not place or not (scene.get('camera') or {}).get('identity'):return scene
        try:
            import modo
            from .incremental import move_only
            moved=move_only(modo.Scene(),dict(scene,dicing_camera=None),[],camera_moved=True,camera_matrix=place,
                            loose=(self._geometry_cache or {}).get('_loose_items') or (),watched=next(iter(carried),None))
        except Exception:return scene
        if moved is None:return scene
        moved['dicing_camera']=scene.get('dicing_camera')
        if moved['dicing_camera'] is None and 'dicing_camera' not in scene:del moved['dicing_camera']
        return moved

    def _camera_watch(self):
        """While the mouse is up (Follow drags on): the camera rendered through, where it stands and the viewports that
        look through it, taken again twice a second, for a drag's first step to set its moves against. Taken at that
        first step instead, a drag the preview first looked at once Modo had already moved its viewport (a heavy scene,
        Modo busy) found no viewport looking through the camera, and none of its steps moved it: "Drag not followed",
        and drags after it went on unfollowed (a report: Follow drags had to be switched off and on)."""
        import time as clock
        now=clock.monotonic()
        if now<getattr(self,'_camera_watched',0.0):return
        self._camera_watched=now+0.5
        self._camera_seen=None
        self._camera_moved()

    def _touches_booleans(self,items):
        """Whether an edit told of these items changes what a Render Boolean cuts, as the scene was last read: a Render
        Boolean item, its surface (Use Surface), a mesh it cuts, or a transform of one of them or of an item they hang
        from. A drag of such is rendered once the mouse is let go, Follow drags or not (the user, 2026-12-13: "we need to
        disable RT updates for render booleans, even if realtime drag is on for moonlightIPR and for XPU2 Rhea"): each
        step worked the cuts out anew, and MoonRay and XPU2 loaded the scene again for it. MoonLightIPR follows it again
        since its cuts are made in a fraction of a second (the user, 2026-12-14: "moonlight IPR should follow drags live
        again"), and XPU2 RT too (_cuts_followed); MoonRay still waits for the release."""
        cutters=(self._geometry_cache or {}).get('render_booleans') or []
        if not cutters or not items:return False
        involved=set()
        for cutter in cutters:
            involved.add(str(cutter.get('identity')))
            if cutter.get('surface'):involved.add(str(cutter['surface']))
            involved.update(str(identity).split('|')[0] for identity in cutter.get('cuts') or [])
        import modo
        scene=modo.Scene()
        for identity in items:
            try:item=scene.item(identity)
            except Exception:continue
            owners=[item]
            if item.type in ('translation','rotation','scale'):
                try:owners=list(item.itemGraph('xfrmCore').forward()) or owners
                except Exception:pass
            for owner in owners:
                if owner.id in involved or owner.type=='renderBool':return True
                try:
                    if any(child.id in involved or child.type=='renderBool' for child in owner.children(recursive=True)):return True
                except Exception:pass
        return False

    def _cuts_followed(self):
        """Whether a Render Boolean dragged, or a part it cuts, is followed step by step: under XPU2 RT, by an XPU2 that takes their places
        and the cut faces as a change (cut_steps; the user, 2026-12-30: "have the geometry update in realtime if possible"); and by a
        MoonLightIPR that takes them so (moonlightipr_steps._cuts; the user, 2026-12-31: "moonlightIPR has to also be optimized like
        rhea"). One that does not has each step's scene read the usual way, and packed whole."""
        if self._engine()=='moonlightipr':
            from .incremental import COME_AND_GO
            return COME_AND_GO if getattr(getattr(self.renderer,'moonlightipr',None),'takes_cuts',False) else False
        from .persistent import takes
        return self._xpu2_drags() and takes(getattr(self.renderer,'session',None),'cuts')

    def _bends(self,reuse):
        """The mesh items an edit bends, and does no more to them: a joint pulled, a morph, a falloff. None for any other edit."""
        if not isinstance(reuse,dict) or not reuse.get('placements') or set(reuse)-{'dirty_meshes','placements'}:return None
        from .pose_steps import bent
        items=set(reuse.get('dirty_meshes') or ())
        return items if items and items<=set(bent(self._geometry_cache)) else None

    def _poses_followed(self,reuse):
        """The mesh items an edit bends, where XPU2 RT or MoonLightIPR takes their points alone (pose_steps); None for any other edit, and where they are
        to be read as any edited mesh is."""
        items=self._bends(reuse);ipr=self._engine()=='moonlightipr'
        # (The camera rendered through may be another at another time, or blur by a key.)
        if not items or (self._geometry_cache or {}).get('_evaluated_data') is not None or (self._in_this_pull(('blurred',self._last_time),self._preview_blurred)
                and not (ipr and self._shutter_for_vectors_only())):return None
        from .pose_steps import followed,followed_by_moonlightipr
        session=getattr(self.renderer,'moonlightipr' if ipr else 'session',None)
        return items if (followed_by_moonlightipr if ipr else followed)(session,getattr(self,'_kept_capture',None),items) else None

    def _pull_ready(self):
        """Nothing to do for the preview: what the first step of a pull has to find out of the scene last sent is found now (incremental.ready), once each
        time that it was another, and no more than READY_MOST of it at a look."""
        import time
        kept,cache=getattr(self,'_kept_capture',None),self._geometry_cache
        if kept is None or cache is None:self._readying=None;return
        if self.__dict__.get('_ready_for')!=self.__dict__.get('_kept_reading'):
            self._ready_for=self.__dict__.get('_kept_reading')
            import modo
            from .incremental import ready
            self._readying=ready(modo.Scene(),kept,loose=cache.get('_loose_items') or ())
        pieces=self.__dict__.get('_readying');began=time.perf_counter()
        if pieces is None:return
        try:
            while time.perf_counter()-began<READY_MOST:next(pieces)
        except StopIteration:self._readying=None
        except Exception:self._readying=None      # (the pull finds it out then, and says what is wrong)

    def _skins_made(self):
        """Nothing to do for the preview: a skin made for one of the meshes that joints bend, so that it can work out their poses without asking Modo
        for them (skins.py). One at a look, each once a reading: a tenth of a second for a dragon's body, held against the points Modo has; and then Modo
        is left alone for four times as long, so that a rig of hundreds of meshes does not keep it busy."""
        import time
        cache=self._geometry_cache
        if cache is None or cache.get('_evaluated_data') is not None:return
        from . import skins
        if getattr(self,'_skinned',None)==(id(cache),len(skins._MADE)) or time.monotonic()<getattr(self,'_skin_rest',0):return
        from .pose_steps import bent,read
        import modo
        for item in sorted(bent(cache)):
            if not skins.known(item):
                began=time.monotonic()
                if skins.prepared(modo.Scene(),item,read):self._drag_count('a skin made')
                done=time.monotonic();self._skin_rest=done+4*(done-began)
                return
        self._skinned=(id(cache),len(skins._MADE))

    def _step_in_time(self,time,ipr):
        """A step of the time pulled along Modo's timeline: the scene sent last with everything where it stands at that moment, and what its joints bend
        bent so (incremental.at_time). True where it was taken, or the hand rests on the moment already shown; else the scene is read whole once, as it
        was for any such drag up to 2026-12-31, and the rest of it waits for the mouse to be let go."""
        if time==getattr(self,'_scrub_time',None):self._drag_count('nothing told');return True
        if self._geometry_cache is None or getattr(self,'_kept_capture',None) is None:return False
        if (self._geometry_cache or {}).get('_evaluated_data') is not None and not self._geometry_cache.get('_item_transforms'):return False
        import modo
        from . import drag_timing
        from .incremental import at_time,REFUSED
        from .pose_steps import bent
        began=drag_timing.now()
        poses=self._poses_followed({'dirty_meshes':set(bent(self._geometry_cache)),'placements':True}) or ()
        step=at_time(modo.Scene(),self._kept_capture,loose=self._geometry_cache.get('_loose_items') or (),cuts=self._cuts_followed(),poses=poses)
        if step is None:self._drag_count('waited: '+(REFUSED[0] if REFUSED else 'the time'));return False
        self._scrub_time=time;self._drag_count('in time')
        if poses:self._drag_poses(poses);self.__dict__.setdefault('_drag_posed',set()).update(poses)
        self._drag_scene=step;self._detail_kept=True
        if ipr:self._drag_held=self._drag_followed=True
        step=dict(step,**{'_drag' if ipr else '_xpu2_drag':True})
        drag_timing.add('step',drag_timing.now()-began)
        sending=drag_timing.now();self._drag_count('sent')
        if self._step_on(step):self._drag_count('went on from the step before')
        else:self._submit(step,digest=('live-drag',object()));self._step_before=step
        drag_timing.add('send',drag_timing.now()-sending)
        return True

    def _edit_heard(self):
        """Modo tells of an edit (changes.Changes.heard) while the preview follows the scene: XPU2's picture is out of date with
        it, and its workers leave the processor to Modo until the edit is sent (Renderer.hold_work): beside them a car was
        read in 0.50 s in place of 0.28, and written as much slower (2026-12-23)."""
        if self._following and not self.disposed:self.renderer.hold_work(True);self._look_soon()

    def _look_added(self):
        """Something new in the scene (a mesh copied, a light made): looked at as soon as Modo is out of the command that made it, before it draws its
        own views of it. A mesh of 120,000 triangles took those 1.5 s, and the preview was not told of it before (2026-12-31)."""
        from .interaction import dragging
        if self.disposed or not getattr(self,'_following',False) or self._look_waits is not None or dragging():return
        import time
        self._look_waits=time.perf_counter()
        QtCore.QTimer.singleShot(0,self._look_added_now)

    def _look_at_added(self):
        """That look (_look_added)."""
        self._look_waits=None
        if self.disposed or not getattr(self,'_following',False) or not self.timer.isActive():return
        self.timer.start();self._live_tick()

    def _shown_beside(self):
        """Modo draws its own views next, for as long as two seconds where the new mesh is a heavy one, on the thread that the preview's pictures come
        by: until it is back they are seen in the window that a drag's have (live_window)."""
        import time
        live=getattr(self.preview,'live',None)
        if live is None or live.on or self._held or self.draft.isChecked():return
        try:live.begin(beside=True)
        except Exception:self.preview.live=None;return
        if live.on:self._beside_since=time.monotonic()

    def _skin_awaited(self):
        """Whether a pull is let go for which Modo put its redraw off, and it has not drawn the new skin yet: what it says of it is the old one's."""
        from . import deferred_meshops
        return deferred_meshops.settling()

    def _step_awaited(self):
        """Whether the only step of a pull (a pose let go in Modo's own view) is still on its way to the screen: what is sent after it, its release, would have
        XPU2 leave it. Not for longer than ONLY_STEP."""
        import time
        serial,until=self.__dict__.get('_only_step') or (None,0.0)
        if serial is None:return False
        if time.monotonic()<until and (getattr(self.renderer,'shown_serial',None) or 0)<serial:return True
        self._only_step=None
        return False

    def _look_soon(self):
        """A drag that XPU2 RT or MoonLightIPR follows, looked at as soon as Modo has told of a move and is done with it, or the renderer is about to
        be done with its last step (drag_pace), whichever is later; not at the timer's next turn (up to 30 ms on, and 60 at a drag's first move)."""
        import time
        from .interaction import dragging
        if not dragging() or self.left_to_modo or not (self._ipr_drags() if self._engine()=='moonlightipr' else self._xpu2_drags()):return
        due=time.perf_counter()+self.pace.due()
        # (One that waits already is as good, but where this one is due sooner.)
        if self._look_waits is not None and self._look_waits<=due+.002:return
        self._look_waits=due
        self._look_timer.start(max(0,round(1000*(due-time.perf_counter()))))

    def _mouse_moved(self):
        """The mouse moved while it is down (drag_turns): once Modo is done with that, what it moved is looked at. Of a viewport navigated Modo tells
        nothing before the mouse is let go."""
        if getattr(self,'_drag_steps',None) is None or self._move_waits:return
        from .deferred_meshops import settling
        # (A heavy character in Modo's own view, which is long at drawing it between two moves.)
        if not settling() or self.transform_tool.pull is not None:self._look_soon();return
        self._move_waits=True
        self._move_timer.start(0)

    def _look_after_a_move(self):
        """Modo has just moved what is pulled, and draws its own view next, 20 ms and more: where the renderer is about to be done with its step by then, it is
        looked at here. After that view it had waited for its next one."""
        self._move_waits=False
        self._hear()
        if self.pace.due()<=FIRST and not self.left_to_modo:
            self._due_by=FIRST
            try:self._look_now()
            finally:self._due_by=ALMOST
        else:self._look_soon()

    def _hear(self):
        """What the renderer has said by now is read and acted on, before the drag is looked at (drag_pace.hear): only from a timer's slot, as what it says may
        end the following."""
        from .drag_pace import hear
        hear(getattr(self.renderer,'moonlightipr' if self._engine()=='moonlightipr' else 'session',None))

    def _renderer_took(self,generation,at=None):
        """The renderer has taken up the drag's newest step (at: when, by the system's clock, where it says so): the next look is timed by it."""
        if getattr(self,'_drag_steps',None) is None:return
        from .drag_pace import here
        self.pace.taken_up(None if at is None else here(at));self._look_soon()

    def _renderer_over(self,generation,seconds,waited):
        """It is done with one, how long that took it and how long it had waited for it: where nothing waits for it, the drag is looked at at once."""
        if getattr(self,'_drag_steps',None) is not None:self.pace.over(seconds,waited);self._look_soon()

    def _look_at_once(self):
        """That look (_look_soon), the timer's next one a whole turn after it."""
        self._look_waits=None
        from .interaction import dragging
        if self.disposed or not getattr(self,'_following',False) or not dragging():return
        self._hear()
        # (Set before the renderer said that it is at a step: taken when that one is about to be done. Each of these went through all that comes
        # before a look, 160 times a second under MoonLightIPR.)
        if getattr(self,'_drag_steps',None) is not None and self.pace.due()>self._due_by:self._look_soon();return
        if self.timer.isActive():self.timer.start()
        self._live_tick()

    def _look_every(self,dragged=False):
        """How often Modo's scene is looked at (_live_tick). While realtime follows a drag (XPU2's, MoonLightIPR's), twice as often: a step of it
        is made at a look, so that the renderer set out from where the mouse had been up to 60 ms before, and waited where it was done sooner."""
        wanted=DRAG_LOOK_MS if dragged else 60 if self._engine()=='moonlightipr' or self._rt_capable() else 150
        if self.timer.interval()!=wanted:self.timer.setInterval(wanted)

    def _live_tick(self):
        if self.disposed or not self._following:return
        from .interaction import dragging
        held=dragging()
        if self.disposed:return
        if self.preview_lock.isChecked() or self._output_busy():
            self._drag_note(False);return
        # An animation playing in Modo is not followed frame by frame: the frame it stops on is rendered. A time
        # dragged by hand is another matter, and is followed as any drag is.
        if not self._time_settled() and not held:return
        # (What is pulled in Modo and waits to be let go, below: nothing is asked of Modo meanwhile.)
        if held and self.left_to_modo:self.release_timer.start();return
        if not held and (self._step_awaited() or self._skin_awaited()):return
        # MoonLightIPR follows a drag that moves things (the camera, lights, items' places) or pulls a material's value step
        # by step, as the scene's meshes are kept and packed away from Modo's thread; anything else dragged is rendered once
        # the mouse is let go (below). Up to 0.5.3.1 every drag waited for the release: following one held Modo up more than it showed.
        ipr=self._engine()=='moonlightipr'
        # XPU2 RT with Follow drags (_xpu2_drags): the viewport's camera is looked at during a drag as MoonLightIPR's is,
        # and each step sent as a move of the camera alone.
        xdrag=not ipr and self._xpu2_drags()
        # A material's value pulled is followed by MoonLightIPR and by MoonRay's own realtime as well (_value_drags).
        vdrag=xdrag or (held and (ipr or self._value_drags()))
        if held and ipr and not self._ipr_drags():
            # Drags not followed (Follow drags off, the default): what Modo tells of waits for the release.
            self.release_timer.start();return
        if not (held and (ipr or xdrag)):
            # The camera kept watched between drags (_camera_watch), where drags are followed; else forgotten.
            if (ipr and self._ipr_drags()) or xdrag:self._camera_watch()
            else:self._camera_seen=None
        self._drag_note(held and (ipr or xdrag),'MoonLightIPR' if ipr else 'XPU2 RT')
        self._look_every(held and (xdrag or ipr))
        if held and ipr and not getattr(self,'_drag_frozen',False):
            # The mouse pressed: MoonLightIPR stops sampling where it stands, from then to the release no step of the
            # drag goes further than its first samples (render.DRAG_SAMPLES), nor the picture before its first move.
            self._drag_frozen=True;self.renderer.moonlightipr_hold()
        elif not held and getattr(self,'_drag_frozen',False):
            self._drag_frozen=False
            # Let go having moved nothing: sampled on from where it stopped. A drag that moved something has its last
            # step sampled to the end anew (released, below).
            if not getattr(self,'_drag_held',False):self.renderer.moonlightipr_resume()
            # And where it left things is looked at once the release is sent (_drag_settled).
            if getattr(self,'_drag_followed',False):
                self._drag_followed=False;self._drag_settle_later()
        import time as clock
        # The precise clock: monotonic moves in Windows' 15.6 ms steps, so a few milliseconds' tick that crossed one was
        # counted 16 ms and rested 31 (the user's drags, 2026-12-16: the kit's work a look, median 16 ms; 24 of 70 looks
        # rested, a step about every 140 ms).
        began=clock.perf_counter()
        # (Right after a move that Modo has had, one that is nearly over is: the next chance comes with its next move, _look_after_a_move.)
        if began<getattr(self,'_live_rest',0.0)-(self._due_by-ALMOST):
            self._drag_count('rested');return
        # The renderer is in the middle of a step: looked at now, the drag would have gone on by the time it is done (drag_pace).
        if held and (ipr or xdrag) and self.pace.due()>self._due_by:
            self._drag_count('the renderer at a step');self._look_soon();return
        sent_before=(getattr(self,'_drag_steps',None) or {}).get('sent',0);adds=False
        # Keep host reads from competing with the Python writer during a drag. Notices stay queued.
        if held and self.preview_engine.currentData()=='moonray_ls' and getattr(self.renderer,'writer',None) is not None:return
        # (_drag_reshaped: what a drag was found to give another shape, by what it moves. Each of its steps moves the same, and
        # the shapes looked at again at every one would hold it; its release looks at them anew.)
        if not held:self._live_drag_read=self._pull_waits=self.left_to_modo=False;self._drag_reshaped={}
        try:
            import modo
            full,items=self.changes.consume(grown=True);time=lx.service.Selection().GetTime()
            new,gone,seen,tree=self.changes.consumed_new,self.changes.consumed_gone,self.changes.consumed_seen,self.changes.consumed_tree
            # (What a drag reaches is kept for its steps (incremental.reach) while nothing comes, goes or hangs elsewhere: that is told as full.)
            if full or new or gone or seen or tree:self._drag_reshaped={}
            # The camera looked through, moved by navigating a viewport that looks through it: Modo tells of that only
            # once the mouse is let go, so where it stands is looked at while MoonLightIPR follows a drag.
            from . import drag_timing
            looked=drag_timing.now()
            # (Where its steps are of something else, the viewport's camera stands: the mouse is not navigating it. One that hangs from what is pulled goes
            # with it, move_only.)
            polled=self._camera_moved() if held and (ipr or xdrag) and not full and 'of things' not in (self.__dict__.get('_known_in_pull') or ()) else set()
            # The camera this drag has moved (a viewport navigated through it), kept to the release: every step of the drag
            # carries where it now stands, not only those whose poll found it moved further. A step told of something else
            # (the camera item's own notice, a light) was built on the capture kept from the drag's start, its camera where
            # the drag began, or read the camera item, which Modo moves only at the release: the picture snapped back to
            # the drag's start for a step (the user, 2026-12-05).
            carried=self._drag_carried(held,polled)
            if held:drag_timing.add('look',drag_timing.now()-looked)
            # What Modo itself told of, apart from the cameras found moved by looking at the viewport (polled): only those
            # are kept for the release (_drag_moved, below). A camera kept as found by looking was handed to the release
            # as an item of its own, which move_only refuses ("not a move: camera"), and the release read the Christmas
            # Tree's scene whole, holding Modo 8 s after every drag (2026-12-14: "Rhea upon letting go stalls
            # responsiveness"). Modo tells of the camera's own channels when it moves the camera at the release.
            told=set(items)
            items|=polled
            # A drag the preview was kept from following, said now that Modo has told what it moved (_drag_note).
            # A drag the preview could not follow is no longer said in the preview window (the user, 2026-12-03: remove
            # the "Drag not followed" indication); the Render Log's drag line (_drag_note) still tells of it.
            if not held and getattr(self,'_drag_unfollowed',False):
                self._drag_unfollowed=False
            # A drag followed by move_only (below) is read the usual way once the mouse is let go, which checks it.
            moved=self.__dict__.setdefault('_drag_moved',set())
            if not held and moved:
                items|=moved;moved.clear()
            # Periodic reconciliation covers host notifications omitted by some
            # procedural mesh providers. Normal idle ticks do not capture geometry.
            now=clock.monotonic()
            # The periodic checks wait for the button too; they would turn a drag that can be
            # followed into a full capture.
            # What the asset thread found (_assets_signed), of the scene as last read: its files as they were then, or
            # as they are now, changed or not.
            asset_changed=self._assets_found()
            if not held and now-self._asset_check_time>=1 and self._asset_signature is not None and not getattr(self,'_asset_busy',False):
                self._asset_check_time=now;self._assets_signed(self._asset_scene,False)
            full=full or asset_changed
            # A drag whose steps go one from another (an object, a light or the camera pulled) has the mouse: no setting is changed
            # with it, and one that is all the same is seen at the release. Read at every look, they were 3 of its 8 ms.
            chained=held and (xdrag or ipr) and self._live_settings is not None and self._steps_on()
            settings=self._live_settings if chained else self._followed_settings()
            changed=settings!=self._live_settings or time!=self._last_time or self._scene_mark()!=self._scene_id
            # Of the settings only the render's own (its samples, its bounces): nothing of the scene is read by them, and they go into the
            # reading there is (_configure_snapshot). Each had the scene read whole, a car's 11 s of Modo's thread.
            render_alone=changed and time==self._last_time and self._scene_mark()==self._scene_id and scene_settings.render_alone(settings,self._live_settings)
            # The region alone is another (undone in Modo, typed in the Render Settings), and realtime goes on with it: nothing is to be read for it.
            if self.__dict__.pop('_region_told',False) and not (full or changed or new or gone or seen or tree) and items and all(modo.Scene().item(i).type=='polyRender' for i in items):items=set()
            # The time pulled along the timeline: a step of it is where everything then stands (_step_in_time). Once it is let go the scene is read.
            if held and (xdrag or ipr) and changed and time!=self._last_time and settings==self._live_settings and self._scene_mark()==self._scene_id \
                    and not (full or new or gone or seen or tree) and self._step_in_time(time,ipr):return
            if not held:self._scrub_time=None
            settling=not held and getattr(self,'_live_digest_pending',False)
            # A drag held at its first samples, let go with nothing more told: its scene is sampled to the end all the same.
            released=not held and getattr(self,'_drag_held',False)
            if not (full or items or gone or seen or tree or changed or settling or released):
                if not held:
                    self._fit_dragged=False
                    if xdrag or ipr and self._ipr_drags():self._pull_ready();self._skins_made()
                self._drag_count('nothing told');return
            self._drag_told(items)
            from .incremental import moved_or_camera
            self._fit_moved(held,moved_or_camera(modo.Scene(),items))
            cutting=held and self._engine()!='moonlightipr' and self._touches_booleans(items)
            if cutting and not self._cuts_followed():
                # A Render Boolean, or what it cuts, dragged: rendered once the mouse is let go (_touches_booleans), but in
                # MoonLightIPR, which follows it again (the user, 2026-12-14: "moonlight IPR should follow drags live
                # again"): each step's cuts are worked out in a fraction of a second (render_booleans' running sdf_bake),
                # and MoonLightIPR is sent the changed cut faces alone, not the meshes it holds. And XPU2 RT (_cuts_followed):
                # only as a move alone, below.
                self._drag_count('waited: a Render Boolean')
                self.changes.put_back(full,items)
                self.release_timer.start();return
            reuse=not full and (not changed or render_alone) and bool(items or gone or seen or tree or settling or released or render_alone) and self._geometry_cache is not None
            if reuse:
                from .incremental import classify,grown,together
                reuse=(grown(modo.Scene(),items,self._geometry_cache,new,gone,self._drag_reshaped if held else None,seen,tree) if new or gone or seen or tree else
                       (classify if held else together)(modo.Scene(),items,self._geometry_cache,self._drag_reshaped if held else None) if items else True)
                # (What is new, or shown again, Modo is about to draw in its own views, whichever timer brought this look: render.AHEAD_WAIT, _shown_beside.)
                adds=self.renderer.moonlightipr.ahead=bool(reuse and not held and (new or seen))
                self.renderer.added='ahead' if adds else bool(reuse and not held and (gone or tree))
            # A joint pulled in Modo's own view, or anything else there that bends meshes, where Modo draws a heavy skin anew at each step: shown once it is let
            # go (the user, 2027-01-01: "let's have joint deformations in modo's viewport update preview window on release"), and Modo has its thread and the
            # graphics card to itself for that. Where that redraw is put off (deferred_meshops) it is followed as any other pull (the same afternoon: "now can
            # the deferred meshops for joints update the preview window as fast as directly controlling through the preview window").
            # (Told of something new as well, a joint's first turn: by what is selected, as that would have the scene read whole in the middle of it.)
            if held and not polled and self._modo_redraws() and (self._bends(reuse) or reuse not in (True,'transforms','materials') and self._may_bend()):
                self.left_to_modo=True;self.turns.watch(False)
                self._drag_count('left to Modo: it bends meshes')
                self.changes.put_back(full,items);self.release_timer.start();return
            # Pulled in the preview, or let go, or moved by a command (Undo, a value typed): their points alone are read and sent, as an object's place is.
            read_as=reuse;poses=self._poses_followed(reuse) if (xdrag or ipr and self._ipr_drags()) and not (new or gone or seen or tree) else None
            if poses:reuse='transforms'
            # (Read whole once in a drag, as anything else is, below: its first move may give a new Render Boolean a place of its own.)
            if cutting and reuse not in (True,'transforms') and getattr(self,'_live_drag_read',False):
                self._drag_count('waited: a Render Boolean')
                self.changes.put_back(full,items);self.release_timer.start();return
            if reuse is True and items and not settling and not released and self._films_alone(items):
                self._drag_count('a film alone');return
            sky=False
            if held and reuse is True:
                # A physically based sky is painted again for every place its sun is put, which a drag cannot keep
                # up with: the sun of such a sky is shown where it was let go.
                from .incremental import moves_sky
                if moves_sky(modo.Scene(),items,self._geometry_cache):reuse=False;sky=True
            if held and ipr and reuse not in (True,'transforms') and (
                    getattr(self,'_pull_waits',False) if reuse=='materials' else sky or getattr(self,'_live_drag_read',False)):
                # MoonLightIPR follows moves, and materials that can be read by themselves (below): a mesh's points or the
                # scene read whole wait for the release.
                # The scene is read whole once in a drag all the same (below), as what is told first (an item's first
                # move, or an edit made before the drag) would otherwise have every step of it wait.
                self._drag_count('waited: '+('the scene read whole' if full else 'settings or time changed' if changed
                                             else 'sky' if sky else 'no reading kept' if self._geometry_cache is None
                                             else 'edit is %s'%(type(reuse).__name__ if isinstance(reuse,dict) else reuse)))
                self.changes.put_back(full,items)
                self.release_timer.start();return
            # A material's value pulled (a colour, a slider), the last step's scene still being written: a newer one would have
            # it given up (render._begin_pending), and of a scene slow to write none reached the renderer before the release.
            # Held back before it is judged (below), for the same reason.
            if held and vdrag and reuse=='materials' and getattr(self.renderer,'writer',None) is not None:
                self._drag_count('waited: the last step is being written')
                self.changes.put_back(full,items);return
            # A material's settings written again with nothing to render anew (a node moved or added unwired in the graph
            # editor): the picture stands. Judged once the edit is taken up, not while it waits for the release (above):
            # judging notes the material's form as rendered (nodes.FORMS), so an edit judged and then held back was, at
            # the release, the form already noted, and dropped. A graph image node's Invert pressed on a presence with the
            # mouse button still down was never rendered (the user, 2026-12-21: "sometimes it never updates").
            # (The release of a value pulled is sent whatever it finds: the last step's form is the one noted.)
            if reuse=='materials' and not settling and not released and self._materials_as_rendered(items,self.changes.consumed_channels):return
            if held and reuse not in (True,'transforms','materials') and not sky and not getattr(self,'_live_drag_read',False):
                # The first step of a drag often makes something new in the scene (an item's first move gives it a
                # place of its own), which needs the scene read whole. That is done once in a drag, so that the rest
                # of it can be followed; a drag that goes on needing it waits for the release, as below.
                self._live_drag_read=True
                self._drag_count('read whole once: '+('told whole' if full else 'settings or time changed (%s)'%self._what_changed(settings,time) if changed
                                                      else 'no reading kept' if self._geometry_cache is None
                                                      else 'edit is %s'%(type(reuse).__name__ if isinstance(reuse,dict) else reuse)))
            elif held and reuse not in (True,'transforms','materials'):
                # Modo reports some drags as they happen (the transform tool) and others only on
                # release (viewport navigation). Of those it reports, only light, transform and
                # material edits are followed live; reading meshes or the whole scene in the
                # middle of a tool waits for the release.
                self.changes.put_back(full,items)
                self.release_timer.start();return
            # MoonLightIPR with motion blur, or XPU2's realtime: once an edit is let go, the scene is read at both ends of the shutter as well
            # (three readings in all). A material edit, or a move of items (the camera among them) none of whose channels is animated, to a scene
            # last found to hold nothing that moves skips that: any other edit may have keyed something to move. While
            # dragging, it is followed sharp, as fast as it can be.
            # MoonLightIPR's release of a followed drag, as XPU2 RT's (Rhea's) release goes (release_move, below): the
            # drag's last step sampled to the end, not the scene read again. Told of the camera item (or another move),
            # where Modo now has it is made new in the scene sent last (move_only); told of nothing yet, the last step
            # stands as sent. Read again, the camera came from Modo's camera item before Modo had moved it to where the
            # drag left it, and the release snapped back to where the drag began (the user, 2026-12-07: "can't you just
            # use the same camera drag code as the Rhea? it's pretty solid"). Not with motion blur on screen, an Ocean
            # Plane, or any other edit: read the usual way, as before.
            if (ipr and (released and getattr(self,'_drag_scene',None) is not None or poses and not held) and not full and not changed and reuse in (True,'transforms')
                    and getattr(self,'_kept_capture',None) is not None
                    and (not self._preview_blurred() or self._shutter_for_vectors_only())
                    and not any(mesh.get('_ocean_plane') for mesh in (self._kept_capture.get('meshes') or []))):
                # (A pose that no step has shown, as under XPU2 RT below.)
                only=bool(poses) and not (released and getattr(self,'_drag_scene',None) is not None)
                if items:
                    from .incremental import move_only
                    step=move_only(modo.Scene(),self._kept_capture,list(items),loose=(self._geometry_cache or {}).get('_loose_items') or (),
                                   cuts=self._cuts_followed(),poses=poses or (),quick=only)
                else:step=self._drag_scene
                if step is not None and only:
                    # The only step of its pull, its points alone, seen after some hundredths of a second: for the release, which comes with the next look, the
                    # scene is packed whole, and the new pose of a dragon took 1.5 s.
                    self._drag_count('sent')
                    self._live_settings=settings;self._last_time=time;self._detail_kept=True
                    self._drag_scene=step;self._drag_held=True;moved.update(items)
                    self._submit(dict(step,_drag=True),digest=('live-drag',object()))
                    self._shown_beside();self.timer.start();return
                if step is not None:
                    self._drag_count('released as a move alone')
                    if items:self.__dict__.setdefault('_moved_since_read',set()).update(items)
                    # (What it bent is in its new pose in the reading kept as well, before an edit is read from that: _reading_in_place.)
                    bends=(self.__dict__.pop('_drag_posed',None) or set())|set(poses or ())
                    if bends:self.__dict__.setdefault('_posed_since_read',set()).update(bends)
                    # The settings and moment seen, as below for a scene read (nothing changed: the same).
                    self._live_settings=settings;self._last_time=time;self._detail_kept=True
                    self._drag_scene=None;self._drag_held=False;self._live_digest_pending=False
                    self._submit(step,digest=self._digest(step,timeless=True))
                    return
                from .incremental import REFUSED
                self._drag_count('released, read the usual way: '+(REFUSED[0] if REFUSED else '?'))
            blurred=False;moving=False;first=None
            # The last scene read at the shutter's ends where something moves during it: a move of the camera alone, none
            # of its channels animated, takes it again with the camera where it now stands (a replicator's scene, which
            # cannot be told rigid, was read three times whole at each camera move, 0.45 s, and its meshes then again).
            kept_motion=getattr(self,'_motion_kept',None);self._motion_kept=None
            if not held and self._preview_blurred():
                still=(time,self._scene_mark(),repr(sorted(settings.items(),key=lambda entry:entry[0])))
                # A move cannot make anything move during the shutter without a key (a fur scene's three readings held
                # Modo 0.8 s for each move).
                from .incremental import animated,camera_moves_only
                # (reuse True: only the camera or lights were moved, the meshes kept.)
                unkeyed=(reuse is True or reuse in ('materials','transforms')) and (reuse=='materials' or not animated(modo.Scene(),items))
                camera_place=None
                if kept_motion is not None and kept_motion[0]==still and not full and not changed and items:
                    camera_place=camera_moves_only(modo.Scene(),kept_motion[1],items)
                    if camera_place is not None and animated(modo.Scene(),items):camera_place=None
                if camera_place is not None:
                    camera=dict(kept_motion[1]['camera'],matrix=camera_place,matrix_close=list(camera_place))
                    scene=dict(kept_motion[1],camera=camera);blurred=True;moving=None
                    self._motion_kept=(still,scene);self._drag_count('camera moved in the motion kept')
                elif full or changed or not unkeyed or getattr(self,'_live_still',None)!=still:
                    # Read once, and the shutter's ends asked of where the items stand: where nothing moves, that
                    # reading is the picture (its meshes not read a second time); else the scene is read with its motion.
                    from .animation import shutter_moves
                    scene=first=self._capture(reuse,items if reuse in ('transforms','materials') else None);blurred=True
                    try:
                        with host.by_engine(self._engine()):
                            moving=shutter_moves(self._geometry_cache,self._settings_values()['surface']==2) if self._geometry_cache is not None else None
                    except Exception:moving=None
                    self.changes.consume()
                    if moving is False:self._live_still=still
                # MoonLightIPR with motion blur off reads the shutter's ends for its motion vectors alone: on an edit, not
                # where they are not shown. Read whole twice more, a user's mosquito scene held Modo 12 to 15 s at each
                # camera drag's release (the user, 2026-12-05: "it still stalls at 12 second intervals"); the frame's
                # reading just made is the picture, everything held at the frame's moment as it is shown with blur off.
                if blurred and moving is not False and camera_place is None and not self._shutter_for_vectors_only():
                    from .motion import moves
                    # The scene with its motion, from the reading of this edit just made (first): the shutter's ends asked
                    # of it, the scene not read whole a second time (a tester's driving car, 8-9 s each in Modo).
                    scene=self._capture_preview(frame=first)
                    if moves(scene):
                        # The meshes read at the frame (first, _geometry_cache) are kept for the next edit; the reading at
                        # the shutter's ends leaves none of its own to reuse. Up to 0.5.4 the scene was read with its motion
                        # without first, the meshes held then stale, and every edit after read the whole scene again.
                        self._live_still=None;self._motion_kept=(still,scene)
                    else:
                        # Nothing moves: the scene as read once, the same picture, its meshes kept for the next move.
                        self._live_still=still
                        scene=first if first is not None else self._capture()
            fast=None;camera_alone=False
            stepping=drag_timing.now()
            if held and (ipr or xdrag) and reuse in (True,'transforms') and not (new or gone or seen) and getattr(self,'_kept_capture',None) is not None:
                # Only where things stand made new in the scene sent last: the camera and meshes a drag moves.
                from .incremental import all_told,move_only
                others=[identity for identity in items if identity not in carried]
                fast=move_only(modo.Scene(),self._kept_capture,others,
                               camera_moved=bool(carried),camera_matrix=getattr(self,'_camera_place',None) if carried else None,loose=(self._geometry_cache or {}).get('_loose_items') or (),
                               watched=next(iter(carried),None),skies=xdrag,cuts=self._cuts_followed(),poses=poses or (),quick=True,known=self._drag_reshaped)
                # The viewport's camera alone moved, nothing else Modo told of: XPU2 RT's step is the camera's place alone
                # (rdla.camera_delta), the scene not written again.
                camera_alone=fast is not None and not others and bool(carried)
                # The camera item itself moved (the Move tool on it, a rig that carries it) and nothing else of the scene
                # with it: the same step, its place alone. Written whole, a step of the Christmas Tree (1.1 million
                # polygons) took longer than the next came, each abandoned the one before, and none reached XPU2 during
                # the drag (2026-12-14).
                if fast is not None and not camera_alone and xdrag:camera_alone=_camera_alone(fast,self._kept_capture)
                if fast is not None:
                    if others and not carried and all_told(self._drag_reshaped,others) and self.__dict__.get('_known_in_pull') is not None:self._known_in_pull['of things']=True
                    moved.update(told);self._moves_only=getattr(self,'_moves_only',0)+1;self._drag_count('moves only')
                    if poses:self._drag_poses(poses);self.__dict__.setdefault('_drag_posed',set()).update(poses)
                else:
                    from .incremental import REFUSED
                    if poses:
                        # (Read the usual way, each of its steps would hold Modo a third of a second: it waits for the release.)
                        self._drag_count('waited: '+(REFUSED[0] if REFUSED else 'a pose'))
                        self.changes.put_back(full,items);self.release_timer.start();return
                    if cutting:
                        # Read the usual way, a cut that reaches a part it had not would have the scene loaded anew at this step.
                        self._drag_count('waited: '+(REFUSED[0] if REFUSED else 'a Render Boolean'))
                        self.changes.put_back(full,items);self.release_timer.start();return
                    self._drag_count('read the usual way: '+(REFUSED[0] if REFUSED else '?'))
            # The release of an XPU2 RT drag whose steps went as moves alone (_drag_scene): itself a move alone, the scene
            # not read again (the user, 2026-11-22: "scene complexity should not be recomputed after first load, since
            # it's a reprojection"): where things now stand made new in the scene its last step sent, the camera where Modo
            # put it at the release. Anything else edited meanwhile, a blurred preview, or move_only refusing: read the
            # usual way, as before.
            release_move=only=False
            # Not where an Ocean Plane is in the scene: its rings are made around the camera at each reading of the scene
            # (ocean_plane.apply) and a move alone keeps them where the drag began; read the usual way, they are made again
            # where the camera now stands (the user's dragon over an Ocean Plane, 2026-11-22: past a turn round it, the
            # sea in front of the view was the far rings, its waves "a batch of spikes around the dragon").
            ocean_plane=any(mesh.get('_ocean_plane') for mesh in ((getattr(self,'_kept_capture',None) or {}).get('meshes') or []))
            if (fast is None and not held and xdrag and not blurred and not full and not changed and reuse in (True,'transforms') and items and not (new or gone or seen)
                    and not ocean_plane and (getattr(self,'_drag_scene',None) is not None or poses) and getattr(self,'_kept_capture',None) is not None):
                from .incremental import move_only
                # (A pose that no step has shown, a joint let go in Modo's own view or turned by a command: shown as one first, below.)
                only=bool(poses) and getattr(self,'_drag_scene',None) is None
                fast=move_only(modo.Scene(),self._kept_capture,list(items),loose=(self._geometry_cache or {}).get('_loose_items') or (),skies=True,
                               cuts=self._cuts_followed(),poses=poses or (),quick=only)
                # Checked by a reading the usual way at the next tick (moved), but where only cameras and lights moved
                # (reuse True): what move_only cannot tell of it refuses, and that reading found nothing new, holding Modo
                # about a second after every camera drag of the Christmas Tree (2026-12-14).
                if fast is not None:
                    release_move=True;self._drag_count('released as a move alone')
                    # A pose is not looked at again where nothing in the scene carries a move further than it shows: that reading, a third of a
                    # second of Modo's thread right after the mouse was let go, found nothing new. What is kept of the scene follows it when it
                    # is next read from (_reading_in_place).
                    if poses and not ((self._geometry_cache or {}).get('_shapes') or {}).get('driven',True):self.__dict__.setdefault('_moved_since_read',set()).update(items)
                    elif reuse is not True:moved.update(items)
                    # The camera alone: sent as that (camera_text), not the whole scene written for it (0.4 s on a car), after
                    # which XPU2 began its frame anew 0.7 s into the view at rest.
                    from .camera_text import alone
                    if self._engine()=='moonray' and self._xpu2_previews() and alone(self._kept_capture,fast):fast=dict(fast,_moved_alone=True)
                else:
                    from .incremental import REFUSED
                    self._drag_count('released, read the usual way: '+(REFUSED[0] if REFUSED else '?'))
            if poses and fast is None:reuse=read_as      # (the release of a pose that cannot be told so: read as any edit is)
            if not held:
                bends=self.__dict__.pop('_drag_posed',None) or set()
                if (bends or poses) and fast is not None:self.__dict__.setdefault('_posed_since_read',set()).update(bends|set(poses or ()))
            # At rest under XPU2's realtime, the camera alone moved (a viewport navigated through it and let go, its place typed):
            # its place made new in the scene sent last, nothing else read, and sent as that alone (camera_text). Read and
            # written the usual way, a car's took 0.07 s of Modo's thread and 0.8 s more before XPU2 was told.
            if (fast is None and not held and not blurred and not full and not changed and reuse is True and items and not (new or gone or seen) and not ocean_plane
                    and self._engine()=='moonray' and getattr(self,'_kept_followed',False) and getattr(self,'_kept_capture',None) is not None
                    and self._xpu2_previews()):
                from .incremental import move_only
                from .camera_text import alone
                step=move_only(modo.Scene(),self._kept_capture,list(items),loose=(self._geometry_cache or {}).get('_loose_items') or ())
                if step is not None and alone(self._kept_capture,step):
                    fast=dict(step,_moved_alone=True);release_move=True
            # A material's value pulled: the materials edited since the pull began are read anew in the scene sent last, and
            # nothing else of it. Read as any edit is, a step held Modo 0.2 s, and the mouse with it: two or three a second.
            pulled=None
            if held and vdrag and reuse=='materials':
                moved.update(told)
                if not carried and getattr(self,'_kept_capture',None) is not None:
                    pulled=self._material_step(moved)
                    from .material_edit import WHY
                    self._drag_count('a material read alone' if pulled is not None else 'a material, the scene read: '+WHY[0])
                if ipr and pulled is None and (self._geometry_cache or {}).get('_evaluated_data') is None:
                    # Not to be read by itself: it waits for the release, as do the pull's next steps, not looked at again.
                    # (In a scene read as Modo evaluates it, an edited layer's stacks alone are made anew: read below.)
                    # Judged already (above), its form noted: the release is sent whatever it finds, as after a step sent.
                    self._pull_waits=self._drag_held=True
                    self.changes.put_back(full,items);self.release_timer.start();return
            if fast is not None:scene=fast
            elif pulled is not None:scene=pulled
            elif not blurred:
                reading=clock.perf_counter()
                scene = self._capture(reuse,items if reuse in ('transforms','materials') else None)
                # (A value pulled in MoonLightIPR, read the usual way: followed while that is quick.)
                if held and ipr and reuse=='materials' and clock.perf_counter()-reading>PULL_READ:self._pull_waits=True
                # A step of a held drag read the usual way (move_only refused it: a dicing camera, something else moved):
                # its camera read from the camera item, which Modo moves only at the release, so the step went back to
                # where the drag began and the next came out again (the user, 2026-12-07: "they still snap back in
                # moonlightIPR"). It carries where the drag has brought the camera, as a move alone does.
                if held and (ipr or xdrag) and carried:scene=self._carry_camera(scene,carried)
            # The release of a camera drag, read before Modo has moved the camera item to where the drag left it: the
            # item still stood where the drag began, and the release, sampled to the end, snapped back there (the user,
            # 2026-12-07: "it happens on release after camera dragging"). Where the drag left it is carried until Modo
            # moves the item itself; then the item is read, as before. Whichever way it was read: MoonLightIPR's release
            # is read at the shutter's ends too (blurred, for its motion vectors), and was missed there.
            if not held and released and ipr:scene=self._carry_release(scene)
            # The meshes as they were: their cut is kept (_submit).
            self._detail_kept=not full and not changed and (reuse is True or reuse in ('materials','transforms'))
            # The settings and the moment the scene was just read at are those seen, whether it is sent now or held for the
            # release below. Kept only once it was sent, a step held back left them unseen, and the next drag read the
            # whole scene again as though they had changed: the first two drags after RT came on, on a test dragon.
            self._last_time=time;self._live_settings=settings
            if held and fast is None and pulled is None:
                # Whatever was dragged, if it changed what lights the scene from all around (an environment, one of
                # its layers or where that sits, a sky's sun, a MoonRay environment light), it is shown on release.
                from .incremental import surroundings
                if self._surroundings is not None and surroundings(scene)!=self._surroundings:
                    self._drag_count('waited: what lights the scene from around it changed')
                    self.changes.put_back(False,items);self.release_timer.start();return
            if held and self.preview_engine.currentData()=='moonray_ls':
                # Host notices already establish a drag edit. Hash once after release, not on every move.
                self._live_digest_pending=True
                self.release_timer.start()
                self._submit(scene,digest=('live-drag',object()))
            elif release_move and only:
                # The only step of its pull, sent as any is: the points alone, which XPU2 shows in a tenth of a second. The release itself, for which the
                # scene's whole text is written and XPU2 gets ready to refine what changed, took 0.6 s to the first picture of the pose; it comes with the look after
                # that one is on the screen (_step_awaited).
                self._drag_count('sent')
                self._drag_scene=fast;moved.update(items);before=getattr(self.renderer,'session_serial',None)
                self._submit(dict(scene,_xpu2_drag=True),digest=('live-drag',object()))
                serial=getattr(self.renderer,'session_serial',None)
                self._only_step=(serial,clock.monotonic()+ONLY_STEP) if serial!=before else None
                # (Modo draws the skin anew in its own views first, half a second for a dragon: this picture does not wait for that.)
                self._shown_beside()
                self.timer.start()
            elif release_move:
                # The release, unmarked: XPU2's frame follows Rhea's phase one (the session's rheaDragStep is off for it).
                self._drag_count('sent at the release')
                self._drag_scene=None
                self._submit(scene,digest=('live-drag',object()))
                self._digest_later()
                self._released=getattr(self,'_kept_capture',None)      # (what the check of it, below, is to find)
            elif fast is not None and xdrag:
                # XPU2 RT: a step of the drag rendered as it comes (Rhea's frames), not held at a first sample; the drag's
                # end is read the usual way once the mouse is let go (its moved items, below).
                self._drag_count('sent')
                self._drag_scene=fast
                # Marked a drag's step (_xpu2_drag): Rhea shows its first phase alone for it, XPU2 waiting for the
                # release (the user, 2026-11-22: no XPU2 during drags). A step that moves a light or a MoonRay item too
                # (incremental.placed_records), though the session forgets the light Rhea had learned with it: its first
                # phase sends rays of its own to the lights (rhea/DESIGN.md 59). Sent as an edit, for XPU2 to render, as
                # long as that phase showed such a step unlit, each was stopped by the next before any of it was seen:
                # a light pulled under XPU2 RT showed nothing until the release.
                step=dict(scene,_xpu2_drag=True)
                if camera_alone:
                    from . import rdla
                    delta=rdla.camera_delta(scene)
                    if delta:step['_camera_delta']=delta;self._drag_count('camera alone')
                drag_timing.add('step',drag_timing.now()-stepping)
                sending=drag_timing.now()
                if self._step_on(step):self._drag_count('went on from the step before')
                else:
                    self._submit(step,digest=('live-drag',object()))
                    self._step_before=step
                drag_timing.add('send',drag_timing.now()-sending)
            elif fast is not None:
                self._drag_count('sent')
                # Something moved, or Modo would not have told of it: sent without hashing the whole scene again (a
                # car's materials and settings, ~16 ms a step). The last of the drag is hashed once it is let go. A step
                # is rendered to its first sample alone and held there (render.DRAG_SAMPLES).
                self._drag_scene=fast;self._drag_held=True;self._drag_followed=True
                step=dict(scene,_drag=True)
                if self._step_on(step):self._drag_count('went on from the step before')
                else:
                    self._submit(step,digest=('live-drag',object()))
                    self._step_before=step
            elif held and vdrag and reuse=='materials':
                # A step as a camera's drag has them (above): Rhea's first phase alone, XPU2 and the light cache's letting go
                # left to the release. That is read the usual way (moved) and sent though it finds the last step's scene.
                # (MoonRay is told of no drag: the mark has a step's picture shown though a newer step was sent.)
                self._drag_count('sent')
                self._drag_scene=None;self._drag_held=True;self._live_digest_pending=False
                self._submit(dict(scene,**{'_drag' if ipr else '_xpu2_drag':True}),digest=('live-drag',object()))
            else:
                self._drag_scene=None
                digest=self._digest(scene,timeless=self._engine()=='moonlightipr')
                self._live_digest_pending=False
                # The check of a release sent as a move alone, read the usual way, that finds the scene sent: it is not sent again.
                # It was, and XPU2 began the picture at rest anew a third of a second after the mouse was let go (2026-12-30).
                sent=self.__dict__.pop('_released',None)
                if (not held and not released and digest!=self.last_digest and sent is not None and sent is getattr(self,'_kept_capture',None)
                        and digest==self._digest(sent)):self.last_digest=digest
                if held and ipr:
                    # A step of a drag read the usual way (its first, which reads the scene whole): held at its first
                    # sample as the others are.
                    if digest != self.last_digest:
                        self._drag_held=True;self._drag_followed=True
                        self._submit(dict(scene,_drag=True),digest=digest)
                elif getattr(self,'_drag_held',False):
                    # A drag followed, let go: its scene sampled to the end, even where it is the drag's last step, which
                    # was held at its first sample.
                    self._drag_held=False
                    self._submit(scene,digest=digest)
                elif digest != self.last_digest:
                    # (Something moved as MoonRay's own realtime follows it: its picture is shown though a newer step was sent.)
                    self._submit(dict(scene,_xpu2_drag=True) if vdrag and not xdrag else scene,digest=digest)
                    if adds:self._shown_beside()
        except Exception as exc:
            self.changes.invalidate();self._reading_failed(exc,began)
        finally:
            # A fitted preview's size, taken anew with this edit or not (_fit_moved): a drag's first step sent has it for the drag.
            if held and getattr(self,'_fit_again',False) is None:self._fit_dragged=True
            self._fit_again=self.renderer.moonlightipr.ahead=False
            # Looked at: nothing of the edit is on its way, or its sending ends the hold (_edit_heard).
            hold=getattr(self.renderer,'hold_work',None)
            if hold is not None:hold(False)
            # Following is done on Modo's own thread, which cannot move the view while it is at it. After each
            # update the thread is left to Modo for twice as long as the update took, so that a drag stays Modo's.
            done=clock.perf_counter()
            if done-began>0.004:self._live_rest=done+min(LIVE_REST*(done-began),0.2)
            steps=getattr(self,'_drag_steps',None)
            if steps is not None:self.pace.looked(done-began,steps.get('sent',0)>sent_before)
            # During a drag, the kit's own work for the drag report (_drag_note).
            if getattr(self,'_drag_steps',None) is not None:self.__dict__.setdefault('_drag_ticks',[]).append(1000.0*(done-began))

    def stop(self):
        self._draft_quiet=False
        self.refine_timer.stop()
        self.detail_timer.stop();self._detail_fine=False;self._detail_now=None
        self._pending_preview=False;self.release_timer.stop()
        self.preview_timer.stop()
        if self.sequence is not None:
            self.sequence.stop()
        self._following=False;self.timer.stop();self._drag_note(False)
        # The live render cache let go: Modo no longer keeps it up to date for a preview that does not follow the scene.
        try:
            from . import evaluated
            evaluated.stop_live()
        except Exception:pass
        # A draft's region is not gone on to once its lines have been stopped.
        self._draft_then=None;self._draft_pass=False
        self.preview.set_show_buckets(self.show_buckets.isChecked())
        # A preview stopped by hand is taken as finished where it stands: the picture so far is kept, and what
        # follows a finished render, the denoiser among it, follows this.
        rendering=self._rendering and not self._output_busy()
        if rendering and self.renderer.settle():
            self.status.setText('Stopping: finishing with what is rendered.');self._await_settle(5000);return
        # MoonRay under Safe Denoising: the picture it last saved is finished with, a preview or an output alike.
        # XPU2 under Safe Denoising is paused: it saves where it stands, for Continue to take it up (_set_rendering).
        keeping='Pausing: saving the render where it stands.' if rendering and getattr(self,'_pausing',False) else 'Stopping: keeping what is rendered.'
        if self._rendering and not (self.sequence is not None and self.sequence.running) and self.renderer.settle_moonray():
            self.status.setText(keeping);self._await_settle(30000);return
        # MoonRay kept loaded hands over the picture as it stands, with what the denoiser needs, and is then stopped.
        # XPU2 paused is waited for as long as its save may take (Renderer.keep_wait).
        if rendering and not self.draft.isChecked() and self.renderer.keep_progress():
            self.status.setText(keeping);self._await_settle(self.renderer.keep_wait());return
        # MoonRay or XPU2 kept loaded and idle, its scene and GPU structures held, for the next preview to start at once
        # (Renderer.stop keep); let go when the scene closes (_scene_closed).
        self.renderer.stop(keep=True)
        self._set_rendering(False)
        self.status.setText('Stopped.')
        if rendering:self._settle_stopped()

    def _render_afresh(self):
        """Let go of the stopped render and render the scene from the start, once the user has said so."""
        if not editor_style.ask('Restart Render','Are you sure you want to restart render? Current progress will be lost.','Restart','Cancel',parent=self,careful=True):return
        self._continuable=None
        self._set_rendering(self._rendering)
        self.start_render()

    def _stopped_plain(self):
        """A render stopped before MoonRay had saved anything of it."""
        self._settle_token=None
        self._continuable=self.last_digest if getattr(self.renderer,'resumable',None) else None
        self._set_rendering(False)
        self.status.setText('Stopped before anything of the render was saved.')

    def _await_settle(self,wait):
        """A render asked to finish with what it has is given so long to say that it has; past that it is stopped
        outright, so that the window is never left waiting."""
        self._settle_token=token=object()
        # The button is greyed while the render stops, and says so; _set_rendering gives it back.
        self._stopping=True
        self._sync_rt()
        self._stopping_words(getattr(self,'_pausing',False))
        def late():
            if self.disposed or getattr(self,'_settle_token',None) is not token or not self._rendering:return
            self._settle_token=None
            self.renderer.stop();self._set_rendering(False)
            self.status.setText('Stopped.')
        QtCore.QTimer.singleShot(wait,late)

    def _smart_settled(self,noise):
        """Smart Render: the picture is clean enough for the denoiser. The render is stopped as Stop stops it."""
        if self.disposed or not self._rendering or self._following or self._output_busy() or self.preview_engine.currentData()!='moonray':return
        self._smart_note='Smart Render stopped the render at %.1f%% noise.'%(100*noise)
        self.stop()
        if not self._rendering:
            # Stopped outright, with nothing handed over: say why it stopped all the same.
            self.status.setText(self._smart_note);self._smart_note=''

    def _kept(self,done):
        """MoonRay has been stopped, having handed over the picture as it stood (or not, if it could not)."""
        if self.disposed:return
        self._settle_token=None
        self._set_rendering(False)
        note=getattr(self,'_smart_note','');self._smart_note=''
        # Smart Render's own stop is the render's end, and it is kept as a take; one by hand is not.
        self.takes.finished(stopped=not (note and done))
        self.status.setText((note+' The picture is kept and denoised.' if note else 'Stopped. The picture is kept as it stood.') if done else 'Stopped.')
        self._settle_stopped(done)

    def _settle_stopped(self,standing=False):
        """After MoonRay is stopped: the last pass it finished is the picture, and is denoised if that is asked for.
        A pass cut short leaves nothing of its own; MoonRay hands over a picture only when a pass ends."""
        engine=self._preview_denoiser()
        frame=self.renderer.buffers.frame
        # MoonLightIPR denoises for itself, and which of its pictures is shown is chosen in the list.
        if engine=='off' or not frame or frame.get('snapshot',{}).get('_ipr') or self._engine()=='moonlightipr':return
        if not all(key in frame.get('files',{}) for key in ('beauty','denoise_albedo','denoise_normal')):return
        self.renderer.buffers.denoiser.request(engine)
        # The beauty is what is shown, whatever the engine. Smart Render alone turns to the denoised picture, which
        # is what it stopped the render for.
        if self._smart_on() and self.buffer.currentData()=='beauty' and self._buffer_picked!='beauty':
            self.buffer.setCurrentIndex(self.buffer.findData('denoised_beauty'))
        self.status.setText('Stopped. The picture as it stood is kept and denoised.' if standing else 'Stopped. The last finished pass is kept and denoised.')

    def _reading_failed(self,exc,began):
        """The scene could not be read, or not be sent: said as any failure is. RT, where it is on, stays on, and goes on once the
        scene was edited (_read_again): what stood in the way may be mended with that. It stayed lit before with nothing followed
        any more, the Render button greyed for it, until it was switched off and on."""
        import time
        self._failed(str(exc))
        if not self.ipr_mode.isChecked():return
        self.changes.consume();self.changes.invalidate()
        # (rest: how long the scene is to have been left alone first. A heavy one that still cannot be read holds Modo each time.)
        self._unread={'told':(self.changes.edits,0),'at':None,'rest':min(10.0,2*(time.perf_counter()-began))}

    def _read_again(self):
        """RT on over a scene that could not be read (_reading_failed), edited since: followed again, and read whole."""
        unread=getattr(self,'_unread',None)
        if unread is None or self._following or not self.ipr_mode.isChecked() or self.preview_lock.isChecked() or self._output_busy():return
        import time
        told=(self.changes.edits,len(self.changes.items))
        if told!=unread['told']:unread.update(told=told,at=time.perf_counter())
        if unread['at'] is None or time.perf_counter()-unread['at']<unread['rest']:return
        from .interaction import dragging
        if dragging():return
        self._failure=None;self.last_digest=None
        self._follow(True)

    def _failed(self, message):
        # Where a drive it writes to is nearly full, the room left is said first: a full drive fails a render with words
        # of its own ("basic_ios::clear: iostream error"), which say nothing of room.
        try:
            from . import disk_room
            message=disk_room.failed(message,disk_room.short(),self._renderer_name())
        except Exception:pass
        self._draft_quiet=False
        self.refine_timer.stop()
        self._following=False;self.timer.stop();self._drag_note(False)
        self.renderer.stop()
        self._set_rendering(False)
        self.status.setText('Render unavailable: ' + message)
        self.status.setToolTip(message)
        # Said among the notices too, with the button gone red, so that it is not missed once the status moves on.
        self._failure=str(message)
        # And kept for a report (engine_report) after the next render has begun.
        self._last_failure=self._failure
        snapshot=(self.renderer.active or {}).get('snapshot',{})
        self._set_notices(['Render unavailable: '+str(message)]+list(snapshot.get('warnings',[])))

    def _image(self, path):
        # Something new shown: the render is not held up (_watch_room).
        import time
        self._shown_at=time.monotonic()
        from . import drag_timing
        drawing=drag_timing.now()
        try:
            self._image_shown(path)
            # (A drag's picture that did not come by way of a window of its own is newer than what that one shows.)
            live=getattr(self.preview,'live',None)
            if live is not None and live.shows():
                # (Beside them that one may have the newer: the preview's waited for Modo's thread.)
                beside,self._beside_since=getattr(self,'_beside_since',None) is not None,None
                live.end(newer=not beside)
            # A followed drag's picture is painted now, not once Modo's timers and the mouse's moves have had their turn: they
            # kept it waiting for 15 ms and more (in Modo's window, 2026-12-30).
            if self._dragged_now():self.preview.repaint()
        finally:
            drag_timing.add('draw',drag_timing.now()-drawing)

    def _image_shown(self, path):
        try:
            if self._held:return
            if self.draft.isChecked():
                from . import draft
                frame=path if isinstance(path,QtGui.QImage) else QtGui.QImage(str(path))
                if frame.isNull():raise ValueError('MoonRay output could not be decoded as an image.')
                # The lines and the region's render come one after the other, and the last picture of the one may
                # arrive after the other has begun: they are told apart by size, the lines being drawn finer.
                if (frame.width(),frame.height()) in (self._draft_fine,getattr(self,'_draft_quick',None)):
                    self._draft_image=draft.inked(frame,None)
                else:
                    region=self._draft_region()
                    if region is None:return
                    self._draft_render=(region,frame.copy());self._part=self._draft_render
                if self._draft_image is not None:self._draft_show()
                return
            if self._draft_fine!=(0,0):
                # Draft is off, and its lines may still arrive or be shown again by a change of buffer or engine: they
                # are known by their size, and are not a render to show or to keep.
                late=path if isinstance(path,QtGui.QImage) else QtGui.QImage(str(path))
                if (late.width(),late.height()) in (self._draft_fine,getattr(self,'_draft_quick',None)):return
            if isinstance(path,QtGui.QImage):
                # A followed drag's next picture is shown and no more: what is written beside it and what is kept of it are the last
                # one's, until the first after the drag. They took longer than the picture (6 ms, the scene's settings read for it).
                same=self._dragged_now() and path.size()==self.preview.image.size() and self._whole is not None
                self.preview.set_image(path)
                if same:return
            else:self.preview.load(path)
            # Kept, to be put back when Region or Draft is switched off, without rendering.
            if not self.draft.isChecked():
                region=self._draft_region()
                # Copies of their own: the picture shown may rest on memory the renderer takes back.
                if region:self._part=(region,self.preview.image.copy())
                else:
                    # With which scene it is of, so that it is not put back once the scene is another.
                    self._whole=self.preview.image.copy();self._part=None;self._whole_digest=self.last_digest
            active=self.renderer.active or {};frame=self.renderer.buffers.displayed or {}
            snapshot=frame.get('snapshot',active.get('snapshot',{}))
            text='%d x %d'%(self.preview.image.width(),self.preview.image.height())
            if snapshot.get('_draft'):pass
            elif frame.get('moonlightipr') or active.get('moonlightipr'):
                # With the samples a pixel this picture holds, as the session said it was sending it.
                said=getattr(getattr(self.renderer,'moonlightipr',None),'samples_now',None)
                done=said[1] if said and said[0]==getattr(self.renderer,'moonlightipr_serial',None) else None
                text+=' | '+self._sampling_words('moonlightipr',gathering=getattr(self.renderer,'moonlightipr_gathering',None),done=done)
            elif snapshot.get('_pixel_samples'):
                text+=' | '+self._sampling_words('ls' if snapshot.get('_ipr') else 'moonray',snapshot.get('render_settings',{}),pixel_samples=snapshot['_pixel_samples'])
            # And how it is shown: the view transform, and a LUT where there is one.
            shown=self._view_words()
            if shown:text+=' | '+shown
            self.image_info.setText(text)
            self._image_note()
            self.image_info.setToolTip(str(frame.get('backend',self.renderer.backend_status)))
        except ValueError as exc:
            self.status.setText('Cannot display cached preview: '+str(exc))

    def _renderer_status(self,text):
        # Left as it is while a draft redraws by itself.
        if getattr(self,'_draft_quiet',False):return
        # Said as each renderer says it: Caching scene... only while the Scene cache keeps what it makes
        # (moonlightipr_session), not for every scene made ready.
        self.status.setText(text)

    def _render_progress(self,value,label):
        if getattr(self,'_draft_quiet',False):return
        if self.sequence is not None and self.sequence.running:
            # The frame's own progress in Render Animation's window too (animation_progress).
            try:
                from . import animation_progress
                animation_progress.progress(self.sequence,value,label)
            except Exception:pass
            label='Frame %d (%d/%d) | %s'%(self.sequence.frame,len(self.sequence.completed)+1,self.sequence.total,label)
        # Its range set only when it changes: set at every tick, it repainted the bar, 66 ms each in a heavy scene.
        top=0 if value<0 else 100
        if self.render_progress.maximum()!=top or self.render_progress.minimum()!=0:
            # Changed after what asked has returned: the bar's busy look took 0.2 s to draw, in the middle of handing
            # a realtime camera move's scene to its writer (2026-12-08). The value follows the range.
            def ranged(top=top,value=value):
                self.render_progress.setRange(0,top)
                if value>=0: self.render_progress.setValue(value)
            QtCore.QTimer.singleShot(0,ranged)
        elif value>=0 and self.render_progress.value()!=value: self.render_progress.setValue(value)
        # Under Safe Denoising: how long ago MoonRay last saved, which is what a stop now would keep.
        saved=getattr(self.renderer,'saved_at',None)
        if (self._rendering and saved is not None and getattr(self.renderer,'safe_files',None) and not getattr(self.renderer,'settling',False)
                and not label.startswith(('Complete','Stopped','Paused')) and 'Denoising' not in label):
            import time
            from .progress import duration
            label+=' · Saved %s ago'%duration(time.monotonic()-saved)
        self.render_timing.setText(label.replace(' · ',' | '))

    def _kept_status(self):
        """What to say of a render stopped under Safe Denoising: it is kept as MoonRay last saved it, which may be
        some way behind what was on screen at the stop. The picture's own line says so for as long as it is shown."""
        from .progress import duration
        behind=getattr(self.renderer,'kept_behind',None)
        # XPU2's render paused (_set_rendering) is said to be paused.
        paused=getattr(self,'_pausing',False)
        if behind is None or behind<1.5:
            self._kept_note='';return 'Paused. Continue takes the render up from where it stands.' if paused else 'Stopped and kept. Continue takes the render up again.'
        stop='pause' if paused else 'stop'
        self._kept_note='as saved %s before the %s'%(duration(behind),stop)
        self._image_note()
        return '%s: the picture is the last save, %s before the %s. Continue takes it up from there.'%('Paused' if paused else 'Stopped',duration(behind),stop)

    def _image_note(self):
        """Mark the picture's line where the picture is not what was last on screen."""
        note=getattr(self,'_kept_note','')
        text=self.image_info.text().split(' | as saved ')[0]
        if text:self.image_info.setText(text+(' | '+note if note else ''))
        self.image_info.setStyleSheet('QLabel,QLabel:disabled{color:#ffd166;}' if note else '')

    def _finished(self, output):
        step = (getattr(self, '_stereo_after', None) or {}).pop(output, None) if output else None
        if step and step[0] == 'render':
            # The left eye is saved: now the right (panel_tools.render_final).
            try:self._submit(step[1], step[2])
            except Exception as exc:self._failed(str(exc))
            return
        if step and step[0] == 'composite':
            # Both eyes are saved: their composite in the file chosen.
            from . import stereo
            try:
                from .native import find_runtime
                stereo.composite(find_runtime(self.runtime_path()), step[1], step[2][0], step[2][1], step[3])
                output = step[3]
            except Exception as exc:
                self._failed(str(exc));return
        if not output and getattr(self,'_draft_then',None) is not None and self.draft.isChecked():
            # The draft's lines are drawn: now the region, by the engine chosen.
            scene,self._draft_then=self._draft_then,None
            self._draft_pass=True
            try:self._submit(scene)
            except Exception as exc:self._failed(str(exc))
            return
        self._settle_token=None
        # Whether it was stopped by hand, its picture kept as it stood: no take, then (takes_view.Board.finished).
        stopped=bool(getattr(self,'_stopping',False)) and not getattr(self,'_smart_note','')
        # A preview stopped under Safe Denoising can be taken up again while the scene stays as it was.
        self._continuable=self.last_digest if not output and getattr(self.renderer,'resumable',None) else None
        self._set_rendering(False)
        self._draft_quiet=False
        self.status.setToolTip('')
        self.status.setText(('Saved ' + output) if output else ('Following the scene' if self._following else self._kept_status() if self._continuable
                             else 'Draft: press Region and drag in the picture to mark a part of it.' if self.draft.isChecked() and self._draft_region() is None
                             else 'Draft: region marked. Press %s to render it.'%'Render' if self.draft.isChecked() else 'Done'))
        if not output and getattr(self.renderer,'draining',False):
            # Stopped by hand, or by Smart Render: MoonRay finished the tiles it had in hand and ended the render
            # there, so the picture is whole and has all its buffers.
            self.renderer.draining=False
            note=getattr(self,'_smart_note','');self._smart_note=''
            # XPU2 paused under Safe Denoising, saved where it stood: said as paused, with Continue (_kept_status).
            if not (self._continuable and getattr(self,'_pausing',False)):
                self.status.setText(note+' The picture is kept with all its buffers.' if note else 'Stopped. The picture is kept with all its buffers.')
        if not output:self.takes.finished(stopped)
        if not output and self._engine()!='moonlightipr' and self._playblasting() is None and not self.draft.isChecked():
            engine=self._preview_denoiser()
            self.renderer.buffers.denoiser.request(engine)
            # The finished picture shown is the beauty: the denoised one is made and is there in the list to choose.
            # Smart Render alone turns to it, unless Beauty was chosen by hand.
            if (engine!='off' and self._smart_on() and self.buffer.currentData()=='beauty' and self._buffer_picked!='beauty' and
                    not self._xpu2_realtime()):
                self.buffer.setCurrentIndex(self.buffer.findData('denoised_beauty'))
            snapshot=(self.renderer.active or {}).get('snapshot',{})
            if self._following and self.preferences.get('ipr/refine') and snapshot.get('_ipr') and not snapshot.get('_ipr_refined') and snapshot.get('render_settings',{}).get('max_adaptive_samples',1)<16:
                self.refine_timer.start()

    def _refine_detail(self):
        """The scene left alone: its meshes cut finer, where the coarse cut left any coarser."""
        if self.disposed or not self._following or self.preview_lock.isChecked() or self._output_busy():return
        from .interaction import dragging
        if dragging() or self.release_timer.isActive():self.detail_timer.start();return
        from . import moonlightipr_scene
        from .moonlightipr_detail import rested
        scene=self._ipr_refine_scene
        if scene is None:return
        # A scene still being made ready is waited for: what its cut left coarser is known once it is (LAST_REFINABLE),
        # and before, the refinement was missed until the next edit, then made in the middle of it.
        if getattr(getattr(self.renderer,'moonlightipr',None),'packer',None) is not None:self.detail_timer.start();return
        # At rest: the meshes cut anew, once, where the view came far enough from the camera held through its moves
        # (moonlightipr_detail.rested); MoonLightIPR's coarse cut made fine besides.
        moved=not scene.get('dicing_camera') and rested(scene.get('camera') or {},scene.get('meshes',[]),60.0 if self._engine()=='moonray' else None)
        if moved and self._engine()=='moonray':
            # MoonRay's realtime cuts anew only where its last scene diced a mesh by the screen (rdla.LAST_CUT_BY_VIEW). A
            # sea is diced evenly from the held camera, the same from every view: a reload for it alone had XPU2 prepare the
            # whole scene and its ocean again after a drag, and Rhea's picture start over (the user, 2026-11-22: "make sure
            # that Rhea computes the ocean shader once, not several times, similar to moonlightIPR realtime").
            from . import rdla
            moved=rdla.LAST_CUT_BY_VIEW
            # XPU2 RT with Rhea: the cut held for as long as the preview follows the scene. Cut anew at rest, XPU2 prepared
            # every adaptive mesh again (the mosquito scene's 114 subdivision meshes, 8-11 s with nothing rendering, its
            # frame at rest stopped at about 45%), after any orbit past rested's limits (the user, 2026-12-07: "holding the
            # cut under Rhea seems to be the efficient route"). Render, or the preview started again, cuts from the view.
            if moved and self._rhea_rt():moved=False
        refinable=self._engine()=='moonlightipr' and moonlightipr_scene.LAST_REFINABLE
        if not (moved or refinable):return
        # Once for a scene: sent again a second later, and again, while what was known of the cut was still the coarse
        # one's, each time starting MoonLightIPR's picture over (the AC Cobra, 2026-12-15: five times after RT came on;
        # the user, "it should read it once"). An edit since brings a scene of its own (_ipr_refine_scene).
        if scene is getattr(self,'_detail_sent',None):return
        self._detail_sent=scene
        self._detail_fine=True;self._detail_recut=moved
        try:self._submit(scene)
        except Exception as exc:self._failed(str(exc))

    def _refine_ipr(self):
        if self.disposed or not self._following or not self.preferences.get('ipr/refine') or self.preview_lock.isChecked() or self._output_busy():return
        from .interaction import dragging
        if dragging() or self.preview_timer.isActive():self.refine_timer.start();return
        generation=self.renderer.generation
        self._live_tick()  # A pending edit takes priority over quality refinement.
        if self.renderer.generation!=generation or not self._following:return
        if self._ipr_refine_scene is not None:
            try:self._submit(self._ipr_refine_scene,refining=True)
            except Exception as exc:self._failed(str(exc))

    def dispose(self):
        if not self.disposed:
            self.disposed = True
            if self in PANELS:PANELS.remove(self)
            try:
                from . import solo
                solo.LISTENERS.remove(self._solo_changed)
            except (ValueError,ImportError):pass
            try:
                from . import property_notifications
                property_notifications.watchers.remove(self._preferences_followed)
            except (ValueError,AttributeError,ImportError):pass
            self.refine_timer.stop()
            self.detail_timer.stop()
            # Whatever the listener says, the rest is put away: the renderer above all.
            try:self.changes.close()
            except Exception:pass
            self.release_timer.stop()
            self.display_timer.stop()
            self.preview_timer.stop()
            self.timer.stop()
            self.poll_timer.stop()
            if self.sequence is not None:
                self.sequence.stop()
            self.takes.close()
            self.renderer.close()

    def closeEvent(self, event):
        self.dispose()
        super().closeEvent(event)


def realtime_off(why=''):
    """Realtime (RT) switched off in every open preview, as its RT button does: for a command that changes much of the
    scene in one step (Shader Tree -> MoonShine and back), which a preview following the scene would render edit by edit.
    The number of previews it was on in; why, where given, in their status line."""
    count = 0
    for panel in live_panels():
        try:
            if not (panel.ipr_mode.isChecked() or getattr(panel, '_following', False)):
                continue
            if panel.rt.isChecked():
                panel.rt.setChecked(False)      # _rt_toggled(False), as a click
            else:
                panel._rt_toggled(False)
            if why:
                panel.status.setText(why)
            count += 1
        except Exception:
            pass
    return count
