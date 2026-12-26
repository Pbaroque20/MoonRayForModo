# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the preview window does besides previewing: output renders, exports, packaging and the
dialogs for the scene data that has no place in a properties form. The MoonRay menu, the Render
item's form and the window's own menus all come here through Panel.run().
"""
import contextlib
from pathlib import Path
from PySide2 import QtCore, QtGui, QtWidgets
import lx
from . import properties, rdla
from .preferences import moonlightipr_render_samples


# What Panel.run() does in the window; any other page is a group of render settings.
WINDOW_PAGES = ('preferences', 'final', 'bake', 'export', 'animation', 'stop', 'log', 'objects', 'outputs', 'colors',
                'report', 'package', 'package_sequence', 'render_package', 'preview', 'playblast', 'cameras', 'moonlightipr_textures')


class Tools:
    def run(self, page):
        """Do what a menu entry or a form button names."""
        actions = {'preferences': self.edit_preferences, 'final': self.render_final, 'bake': self.bake_texture, 'export': self.export_moonray_scene,
                   'animation': self.render_animation, 'playblast': self.render_playblast, 'stop': self.stop, 'log': self.show_log,
                   'objects': self._edit_production, 'outputs': self._edit_outputs, 'colors': self._edit_assets,
                   'report': self._report_assets, 'render_package': self._render_package,
                   # Package Render Scene and Package Animation, merged into Package for Render (2026-12-18): their
                   # commands, in a keymap or a form of the user's, open it at Current frame or at Frames.
                   'package': lambda: self._render_package(False),
                   'package_sequence': lambda: self._render_package(True),
                   'preview': lambda: None, 'cameras': self.camera_sequence,
                   'moonlightipr_textures': self._texture_manager}
        # Anything else names a group of render settings, which are on the Render item.
        actions.get(page, self.open_settings)()

    def open_settings(self):
        try:
            import modo
            lx.eval('select.item {%s} set' % modo.Scene().renderItem.id)
            self.status.setText('Render item selected: its MoonRay properties hold the render settings.')
        except Exception as exc:
            self.status.setText('Cannot select the Render item: ' + str(exc))

    def edit_preferences(self):
        from .preferences import Dialog
        if Dialog(self.preferences, self).exec_():
            self._preferences_changed()

    def _store(self, **changes):
        """Write settings to the scene, through the undoable command."""
        stored = properties.scene_settings()
        stored.update(changes)
        from .changes import nothing_to_render
        try:
            # (How the pictures are shown, and the compositor's graph, are no part of what is rendered: each render takes them
            # as they now are, panel._submit.)
            with nothing_to_render() if set(changes) <= {'display', 'compositor'} else contextlib.nullcontext():
                lx.eval('moonray.sceneSettings ' + properties.encode(stored))
            return True
        except Exception as exc:
            self.status.setText('Cannot store settings: ' + str(exc))
            return False

    def _edit_outputs(self):
        from .outputs_dialog import OutputsDialog
        dialog = OutputsDialog(self._settings_values()['custom_aovs'], self)
        if dialog.exec_() and self._store(custom_aovs=dialog.entries):
            self._sync_output_menu(dialog.entries, self._display_filter_buffers())
            self.status.setText('Named outputs updated. Render to fill the new buffers.')

    def _edit_assets(self):
        from .assets_dialog import AssetsDialog
        dialog = AssetsDialog(self._settings_values()['asset_settings'], self)
        if dialog.exec_() == QtWidgets.QDialog.Accepted and self._store(asset_settings=dialog.entries):
            self.changes.invalidate()

    def _texture_manager(self):
        """MoonLightIPR's Texture Manager: the scene's images and how large realtime is given each (texture_manager_dialog)."""
        from .assets import paths
        from .textures import source_tiles
        from .texture_manager_dialog import TextureManager
        try:
            # The reading realtime keeps, where it still holds: not the scene read whole again (_scene_now).
            scene = self._scene_now()
            # Normal and bump maps in a section of their own, with their own default (moonlightipr_textures.relief_keys).
            from .moonlightipr_textures import relief_keys, texture_key
            relief = relief_keys(scene)
            entries = [{'path': name, 'files': list(source_tiles(name).values()), 'relief': texture_key(name) in relief}
                       for name in paths(scene)]
        except Exception as exc:
            self.status.setText("Cannot read the scene's textures: " + str(exc))
            return
        own = self._settings_values().get('moonlightipr') or {}
        width = self.preview.width() * self.preview.devicePixelRatioF() if hasattr(self, 'preview') else 0
        dialog = TextureManager(entries, own, width, self, runtime=getattr(self, 'runtime_path', lambda: None)())
        if dialog.exec_() == QtWidgets.QDialog.Accepted:
            held = dict(own, texture_sizes=dialog.sizes, texture_default=dialog.default, texture_default_relief=dialog.default_relief)
            if self._store(moonlightipr=held):
                self.changes.invalidate()
                self.status.setText('MoonLightIPR texture sizes saved. Realtime reloads the textures it changed.')

    def _edit_production(self):
        from .production_dialog import Controls
        dialog = Controls(self._settings_values()['production'], self)
        if dialog.exec_() == QtWidgets.QDialog.Accepted and self._store(production=dialog.values):
            self.changes.invalidate()
            self.status.setText('Scene controls saved. Render to apply.')

    def _report_assets(self):
        try:
            from .assets import inventory
            scene = self._capture()
            entries = inventory(scene)
            text = '\n'.join(('%s | %d file(s) | %.1f MB | %s' % ('MISSING' if v['missing'] else 'Found', v['tiles'], v['bytes'] / 1048576, v['path'])) for v in entries)
            text += '\n\nScene notices:\n' + '\n'.join(scene.get('warnings', []))
            dialog = QtWidgets.QDialog(self)
            dialog.setWindowTitle('Scene asset report')
            dialog.resize(900, 480)
            layout = QtWidgets.QVBoxLayout(dialog)
            view = QtWidgets.QPlainTextEdit(text)
            view.setReadOnly(True)
            layout.addWidget(view)
            dialog.exec_()
        except Exception as exc:
            self._failed(str(exc))

    def _render_package(self, frames_chosen=None):
        """The Package for Render window (render_package_dialog): the scene, or a range of its frames, as MoonRay renders
        it, every file it reads beside it by relative paths, render.bat and, where asked, the MoonRay runtime, to hand to
        someone to render. The user, 2026-12-18: a "consolidate" or "flightcheck" option. frames_chosen: True opens it at
        Frames, False at Current frame (the old Package Animation and Package Render Scene commands); None as last left."""
        if self._output_busy():
            self.status.setText('Wait for the active output to finish before packaging.')
            return
        try:
            import modo
            from . import native, __version__
            from .host import channel
            from .preferences import Preferences
            from .render_package_dialog import RenderPackageDialog
            runtime = native.find_runtime(Preferences().get('runtime') or native.default_runtime())
            render = modo.Scene().renderItem
            frames = (int(round(float(channel(render, 'first', 1)))), int(round(float(channel(render, 'last', 1)))))
            if frames_chosen is not None:
                # The window opens at what it was last left at (its 'range' setting).
                QtCore.QSettings('MoonRayForModo', 'RenderPackage').setValue('range', 'true' if frames_chosen else 'false')
            RenderPackageDialog(self, runtime, frames, __version__).exec_()
        except Exception as exc:
            self._failed(str(exc))

    def _render_package_stage(self, frames, kind, progress=None):
        """Each frame's scene written as MoonRay renders it, into a staging folder (render_package.Staged): frames None, the
        current frame as Render reads it; else each frame as Render Animation reads it (the scene's motion blur at that
        frame). The picture each writes is named relative to the package (output/...). progress(done, total): False stops."""
        import lx
        import modo
        from . import animation, host, native, rdla, render_package
        values = self._settings_values()
        chosen = [None] if frames is None else list(frames)
        staged = render_package.Staged(kind)
        try:
            fps = float(modo.Scene().fps)
            for index, frame in enumerate(chosen):
                if progress is not None and progress(index, len(chosen)) is False:
                    raise ValueError('stopped')
                # Read as MoonRay takes the scene (displaced by Modo), whichever engine the preview has.
                with host.by_engine('moonray'):
                    if frame is None:
                        snapshot = self._capture_output_read()
                    else:
                        if animation.single_request is not None:
                            raise ValueError('Another scene capture is active')
                        animation.single_request = lambda: animation.capture_frame(frame / fps, values['surface'] == 2, None, fps)
                        animation.single_result = None
                        try:
                            lx.eval('moonray.captureMotion')
                            read = animation.single_result
                        finally:
                            animation.single_request = None
                            animation.single_result = None
                        if read is None:
                            raise ValueError('Frame %d could not be read' % frame)
                        snapshot = self._configure_snapshot(read)
                # (On a copy: the reading may be the preview's own.)
                snapshot = native.told(dict(snapshot, warnings=list(snapshot.get('warnings', []))), native.find_runtime(self.runtime_path() or native.default_runtime()))
                width, height = self._dimensions(snapshot, True)
                name = 'scene' if frame is None else 'frame.%04d' % frame
                output = 'output/beauty.exr' if frame is None else 'output/beauty.%04d.exr' % frame
                arguments = (snapshot, width, height, values['samples'], values['environment'], output)
                payload = None
                if kind != 'rdla' and native.binary_geometry():
                    # The geometry's heavy lists as binary, as Convert LXO to RDL writes them (scene_export).
                    from . import rdlb
                    with rdlb.collecting(fingerprints=False) as sink:
                        text = rdla.scene_text(*arguments)
                    payload = sink.payload() if sink.objects else None
                else:
                    text = rdla.scene_text(*arguments)
                staged.add(name, text, payload, frame, native.rotation_keys_value(snapshot), snapshot.get('warnings', []))
            return staged
        except Exception:
            staged.discard()
            raise

    def _save_path(self, title, key, suffix, name_filter):
        dialog = QtWidgets.QFileDialog(self, title, str(self.settings.value('output/' + key, '')))
        dialog.setAcceptMode(QtWidgets.QFileDialog.AcceptSave)
        dialog.setNameFilter(name_filter)
        dialog.setDefaultSuffix(suffix)
        if not dialog.exec_():
            return ''
        path = dialog.selectedFiles()[0]
        self.settings.setValue('output/' + key, str(Path(path).parent))
        return path

    def render_final(self):
        if self._output_busy():
            self.status.setText('An output render is running. Press Stop before starting another.')
            return
        from . import image_formats
        filters, types = image_formats.picture_filters()
        dialog = QtWidgets.QFileDialog(self, 'Render to a file', str(self.settings.value('output/exr', '')))
        dialog.setAcceptMode(QtWidgets.QFileDialog.AcceptSave)
        dialog.setNameFilter(filters)
        held = str(self.settings.value('output/final_filter', ''))
        if held in types:
            dialog.selectNameFilter(held)
        if not dialog.exec_():
            return
        chosen_filter = dialog.selectedNameFilter()
        kind = types.get(chosen_filter, 'exr32')
        path = dialog.selectedFiles()[0]
        extension = image_formats.find(kind)[2]
        if Path(path).suffix.lower().lstrip('.') not in [e for e, k in image_formats.EXTENSIONS.items() if image_formats.find(k)[2] == extension]:
            path = str(Path(path).with_suffix('.' + extension)) if Path(path).suffix else path + '.' + extension
        self.settings.setValue('output/exr', str(Path(path).parent))
        self.settings.setValue('output/final_filter', chosen_filter)
        # MoonRay writes OpenEXR: in another type, the EXR is rendered beside the file asked for, and converted.
        asked = None if extension == 'exr' else {'type': kind, 'path': path, 'quality': int(self.settings.value('output/jpeg_quality', 92))}
        if asked:
            path = str(Path(path).with_suffix('.exr'))
        if self.ipr_mode.isChecked():
            self.ipr_mode.setChecked(False)
        self.stop()
        self._output_view()
        self._stereo_after = {}
        try:
            scene = self._capture_output()
            if asked:
                scene['_export_as'] = asked
            from . import stereo
            if stereo.both(scene['camera']) and asked:
                # Each eye is converted beside its own EXR, named for the eye.
                scene['_export_as'] = dict(asked, path=None)
            if stereo.both(scene['camera']):
                # Both eyes: the left, then the right, each a render of its own beside the file chosen, named for the
                # eye; then, where the camera asks for one, their composite in the file chosen. Each step follows the
                # one before it finishing (panel._finished).
                left, right = str(stereo.eye_path(path, 'left')), str(stereo.eye_path(path, 'right'))
                kind = scene['camera']['stereo'].get('composite')
                self._stereo_after = {left: ('render', dict(scene, _stereo_eye='right'), right)}
                if kind in stereo.COMPOSITES:
                    self._stereo_after[right] = ('composite', kind, (left, right), path)
                self._submit(dict(scene, _stereo_eye='left'), left)
            else:
                # Rendered by XPU2 where it renders the preview (render.xpu2_output).
                self._submit(dict(scene, _xpu2_output=True), path)
        except Exception as exc:
            self._failed(str(exc))

    def bake_texture(self):
        """Render what MoonRay sees on the selected mesh into a picture laid out by its UVs."""
        import modo
        from . import bake
        if self._output_busy():
            self.status.setText('An output render is running. Press Stop before starting another.')
            return
        chosen = [item for item in modo.Scene().selected if item.type == 'mesh']
        if len(chosen) != 1:
            self.status.setText('Select the one mesh to bake, then choose Bake Selected Mesh to Texture again.')
            return
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle('Bake %s to a texture' % chosen[0].name)
        form = QtWidgets.QFormLayout(dialog)
        note = QtWidgets.QLabel('MoonRay renders the lighting and materials on this mesh into a picture laid out by its UVs.\n'
                                'The outputs ticked in the render settings are baked with it.')
        note.setWordWrap(True)
        form.addRow(note)
        size = QtWidgets.QComboBox()
        for value in bake.SIZES:
            size.addItem('%d x %d' % (value, value), value)
        size.setCurrentIndex(max(0, size.findData(int(self.settings.value('bake/size', 2048)))))
        form.addRow('Size', size)
        udim = QtWidgets.QSpinBox()
        udim.setRange(1001, 1999)
        udim.setToolTip('Which tile of the UVs is baked. 1001 is the first: U and V from 0 to 1.')
        form.addRow('UDIM tile', udim)
        mode = QtWidgets.QComboBox()
        for label, value in bake.MODES:
            mode.addItem(label, value)
        mode.setCurrentIndex(mode.findData(3))
        mode.setToolTip('Where each point of the surface is looked at from. Down the normal bakes what does not depend on the view;\n'
                        'from the camera keeps the highlights and reflections the render camera would see.')
        form.addRow('Looked at', mode)
        # The rounded edges (round_edges.py): baked into the picture as MoonRay renders them, or left out (the mesh's
        # edges as modelled). Only where the Source Override is on: off, nothing rounds them.
        from . import round_edges
        rounding = QtWidgets.QCheckBox('Include rounded edges')
        if round_edges.on():
            rounding.setChecked(self.settings.value('bake/round_edges', 'true') in (True, 'true', '1', 1))
            rounding.setToolTip('On: the edges are baked rounded as the object\'s MoonRay tab sets them (Rounded Edge Width, Angle,\n'
                                'Same Surface Only), as the render shows them. Modo\'s material Rounded Edge Width is not used.\n'
                                'Off: the mesh\'s edges are baked as modelled.')
        else:
            rounding.setChecked(False)
            rounding.setEnabled(False)
            rounding.setToolTip('Rounded edges are off: turn on Rounded edges in Preferences > MoonRay > Source Overrides to bake them.')
        form.addRow(rounding)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec_() != QtWidgets.QDialog.Accepted:
            return
        path = self._save_path('Bake to OpenEXR', 'bake', 'exr', 'OpenEXR (*.exr)')
        if not path:
            return
        self.settings.setValue('bake/size', size.currentData())
        if rounding.isEnabled():
            self.settings.setValue('bake/round_edges', 'true' if rounding.isChecked() else 'false')
        self.stop()
        try:
            self._submit(bake.scene(self._capture_output(), chosen[0].id, size.currentData(), udim.value(), mode.currentData(),
                                    round_edges=rounding.isChecked()), path)
        except Exception as exc:
            self._failed(str(exc))

    def export_moonray_scene(self):
        """Convert LXO to RDL, which took the place of Export as MoonRay Scene: its window, where the scene open now is
        added with Add Open Scene and converted in the background as any other. Export as MoonRay Scene wrote the scene
        on Modo's own thread, which held Modo up for minutes on a very heavy scene. ('export', the page an older MoonRay
        menu names, comes here too.)"""
        try:
            from .lxo_convert_window import show
            show()
        except Exception as exc:
            self._failed(str(exc))

    def camera_sequence(self):
        """The Camera Sequence window: cameras keyed to ranges of frames, kept with the scene."""
        import modo
        from .camera_sequence_dialog import CameraSequence
        from .host import channel
        scene = modo.Scene()
        render = scene.renderItem
        fps = float(scene.fps)
        # The scene's frame range: the Render item's, in frames.
        frames = (int(round(float(channel(render, 'first', 0)))), int(round(float(channel(render, 'last', 120)))))
        current = int(round(lx.service.Selection().GetTime() * fps))
        dialog = CameraSequence(self, self._settings_values().get('camera_sequence'), scene, frames, current)
        if dialog.exec_() != QtWidgets.QDialog.Accepted:
            return
        sequence = dialog.sequence()
        if self._store(camera_sequence=sequence):
            count = len(sequence['keys'])
            self.status.setText('Camera Sequence: %d key%s%s.' % (count, '' if count == 1 else 's', '' if sequence['enabled'] else ', off'))

    def _animation_scene(self):
        """What the scene itself says of an animation: the Render item's frames and step, the scene's rate, and Motion
        Blur in its render settings."""
        import modo
        from .host import channel
        scene = modo.Scene()
        render = scene.renderItem
        return {'first': int(round(float(channel(render, 'first', 1)))), 'last': int(round(float(channel(render, 'last', 1)))),
                'step': max(1, int(round(float(channel(render, 'step', 1))))), 'fps': float(scene.fps),
                'motion': self._motion_wanted()}

    def _output_view(self):
        """The window made ready to show a render to files, with realtime already ended (left on with its render stopped,
        RT stayed On and greyed and Render greyed once the files were done, until another engine was chosen): Draft off,
        whose lines would be drawn over the picture, and the beauty shown, which is what is rendered."""
        if self.draft.isChecked():
            self.draft.setChecked(False)
        if self.buffer.currentData() != 'beauty':
            self.buffer.setCurrentIndex(self.buffer.findData('beauty'))

    def render_animation(self):
        if self._output_busy():
            self.status.setText('An output render is running. Press Stop before starting an animation.')
            return
        from .output_dialog import AnimationDialog
        from .animation import Sequence
        from .sequence_plan import window_values
        scene = self._animation_scene()
        stored = self._settings_values().get('animation_output')
        from .animation import camera_status
        from .camera_choice import preview_choices
        try:
            # The render camera (Camera Sequence keys kept), then every camera of the scene.
            cameras = [('Render camera (Camera Sequence kept)', '')] + preview_choices()[1:]
        except Exception:
            cameras = None
        # It opens on the preview window's engine (MoonRay: XPU2 or XPU as the preferences render the preview with).
        try:
            preview = self._engine()
        except Exception:
            preview = None
        dialog = AnimationDialog(self.settings, self, window_values(stored, scene, preview), camera_status=camera_status, cameras=cameras)
        if not dialog.exec_():
            return
        directory = dialog.folder.text().strip()
        # Kept with the scene, as soon as it is asked for: a folder that refuses the render costs nothing to come back to.
        kept = dict(dialog.kept(), scene=scene)
        if kept != stored:
            self._store(animation_output=kept)
        # A sequence of this prefix already in the folder, Render missing frames off: overwrite it or cancel, asked.
        if not dialog.missing.isChecked() and not self._overwrite_asked(directory, dialog.prefix.text(), dialog.first.value(),
                                                                        dialog.last.value(), dialog.step.value()):
            return
        try:
            if dialog.engine.currentData() == 'moonlightipr':
                # MoonLightIPR as the engine: frames rendered as a playblast's are, at the render's resolution and Render
                # samples, written as EXRs of its own picture (playblast.MoonLightIPRAnimation).
                from .playblast import MoonLightIPRAnimation
                import modo
                widest = int(modo.Scene().renderItem.channel('resX').get())
                denoise = self._denoiser_on() and self._settings_values().get('denoising', {}).get('final', True)
                candidate = MoonLightIPRAnimation(self, directory, dialog.first.value(), dialog.last.value(), dialog.fps.value(),
                                                  step=dialog.step.value(), prefix=dialog.prefix.text(), width=widest,
                                                  samples=moonlightipr_render_samples(), motion=None,
                                                  digits=dialog.digits.value(), export_as=dialog.export_as(), missing=dialog.missing.isChecked(),
                                                  denoise=denoise, keep_environment=dialog.environment.isChecked(),
                                                  through=dialog.through.currentData() or None,
                                                  premultiplied=dialog.premultiplied())
            else:
                # MoonRay (XPU) or MoonRay (XPU2), chosen in the window.
                candidate = Sequence(self, directory, dialog.first.value(), dialog.last.value(),
                                     dialog.fps.value(), None,
                                     step=dialog.step.value(), prefix=dialog.prefix.text(), missing=dialog.missing.isChecked(),
                                     export_as=dialog.export_as(), digits=dialog.digits.value(), engine=dialog.engine.currentData(),
                                     keep_environment=dialog.environment.isChecked(), through=dialog.through.currentData() or None,
                                     premultiplied=dialog.premultiplied())
            self.settings.setValue('output/animation', directory)
            if self.ipr_mode.isChecked():
                self.ipr_mode.setChecked(False)
            self.stop()
            self._output_view()
            self.sequence = candidate
            self.sequence.start()
        except Exception as exc:
            self._failed(str(exc))

    def _overwrite_asked(self, directory, prefix, first, last, step):
        """Where a sequence of this prefix already has frames of the range (or its record) in the folder: asks Overwrite
        or Cancel (the user, 2026-12-21: "we also need render animation to provide a dialogue if the same name is
        provided, asking the user to overwrite or cancel"). Overwrite puts them away (sequence_plan.put_away: to the
        Recycle Bin where it can) and returns True; Cancel returns False. True where there is nothing to overwrite."""
        from .sequence_plan import existing_outputs, overwrite_question, put_away
        try:
            found = existing_outputs(directory, prefix, first, last, step)
        except OSError:
            found = []
        if not found:
            return True
        question, detail = overwrite_question(directory, prefix, found)
        asked = QtWidgets.QMessageBox(self)
        asked.setWindowTitle('Render Animation')
        asked.setIcon(QtWidgets.QMessageBox.Warning)
        asked.setText(question)
        asked.setInformativeText(detail)
        overwrite = asked.addButton('Overwrite', QtWidgets.QMessageBox.DestructiveRole)
        cancel = asked.addButton(QtWidgets.QMessageBox.Cancel)
        asked.setDefaultButton(cancel)
        asked.exec_()
        if asked.clickedButton() is not overwrite:
            self.status.setText('Render Animation canceled: %s is already in %s.' % (prefix, directory))
            return False
        try:
            trashed, deleted = put_away(found)
        except OSError as exc:
            self.status.setText('Could not overwrite %s: %s' % (prefix, exc))
            return False
        self.status.setText('Overwriting %s: %d file%s moved to the Recycle Bin%s.' % (
            prefix, trashed, '' if trashed == 1 else 's', ', %d deleted' % deleted if deleted else ''))
        return True

    def render_playblast(self):
        """MoonLightIPR Playblast: the animation rendered on the graphics card into a folder of PNGs, and played."""
        if self._output_busy():
            self.status.setText('An output render is running. Press Stop before starting a playblast.')
            return
        from .playblast import Playblast, PlayblastDialog, Player
        try:
            import modo
            # Never wider than the picture itself; a camera with a size of its own may narrow it further.
            widest = int(modo.Scene().renderItem.channel('resX').get())
            tallest = int(modo.Scene().renderItem.channel('resY').get())
        except Exception:
            widest, tallest = 8192, 4608
        # The realtime preview's share of the picture's width to start from (Realtime preview resolution; with Fit to
        # window, the preview window's width).
        size = max(16, round(widest / self._preview_share({'width': widest, 'height': tallest})))
        # Motion blur where the scene asks for it (the camera rendered through, or the render settings), as a render has it.
        motion = self._motion_wanted()
        dialog = PlayblastDialog(self.settings, size, widest, self._denoised_chosen(), self, motion=motion)
        if not dialog.exec_():
            return
        directory = dialog.folder.text().strip()
        try:
            candidate = Playblast(self, directory, dialog.first.value(), dialog.last.value(), dialog.fps.value(),
                                  step=dialog.step.value(), prefix=dialog.prefix.text(), width=dialog.width.value(),
                                  samples=dialog.samples.value(), motion=motion)
            self.settings.setValue('output/playblast', directory)
            self.settings.setValue('output/playblast_samples', dialog.samples.value())
            # Realtime ended first, as for an animation: left on, the stop below ended its following but RT stayed On
            # after the playblast with nothing updating, until another engine was chosen.
            if self.ipr_mode.isChecked():
                self.ipr_mode.setChecked(False)
            self.stop()
            # The picture itself is wanted, and MoonLightIPR has its beauty and its denoised beauty to show.
            if self.draft.isChecked():
                self.draft.setChecked(False)
            if self.buffer.currentData() not in ('beauty', 'denoised_beauty'):
                self.buffer.setCurrentIndex(self.buffer.findData('denoised_beauty' if self._denoised_chosen() else 'beauty'))
            if dialog.play.isChecked():
                def play(files, fps=dialog.fps.value()/dialog.step.value()):
                    self._playblast_player = Player(files, fps, self)
                    self._playblast_player.show()
                candidate.done.connect(play)
            self.sequence = candidate
            self.sequence.start()
        except Exception as exc:
            self._failed(str(exc))

    def copy_image(self):
        if self.preview.image.isNull():
            self.status.setText('Render a preview first.')
            return
        QtWidgets.QApplication.clipboard().setImage(self.preview.image)
        self.status.setText('Displayed image copied. Use Render EXR for linear output.')

    # Save Image's types: (the file dialog's entry, the type, its extensions).
    SAVE_TYPES = (('PNG image (*.png)', 'png8', ('png',)), ('JPEG image (*.jpg *.jpeg)', 'jpg', ('jpg', 'jpeg')))
    # Save Image's PNG alpha, as asked (_ask_png_alpha) and kept for the next save.
    PNG_ALPHA = ('straight', 'premultiplied', 'none')

    def save_preview(self):
        """The preview window's Save Image (its right-click menu): the picture as a PNG or a JPEG. A PNG of the beauty or
        the denoised beauty asks whether its alpha goes in, straight or premultiplied (the user, 2026-12-21: "when saving
        in png having it ask if the user wants an alpha embedded, if so straight/premult"); without it, and as a JPEG,
        the picture is saved as the preview shows it."""
        if self.preview.image.isNull():
            self.status.setText('Render a preview first.')
            return
        path, kind = self._save_preview_path()
        if not path:
            return
        if kind == 'jpg':
            # JPEG holds no alpha: the picture as shown, at the JPEG quality Export AOVs and Render Animation use.
            quality = max(1, min(100, int(self.settings.value('output/jpeg_quality', 92))))
            self.status.setText('Saved ' + path if self._save_shown(path, 'JPG', quality) else 'Could not save the preview image.')
            return
        key = self.buffer.currentData()
        if key in self.WITH_ALPHA and self._preview_has_alpha(key):
            chosen = self._ask_png_alpha()
            if chosen is None:
                self.status.setText('Not saved.')
                return
            if chosen != 'none':
                try:
                    self._save_with_alpha(key, Path(path), chosen == 'premultiplied')
                    self.status.setText('Saved %s with %s alpha' % (path, chosen))
                    return
                except (OSError, ValueError, RuntimeError) as exc:
                    saved = self._save_shown(path, 'PNG')
                    self.status.setText(('Saved %s without alpha: %s' % (path, exc)) if saved else 'Could not save the preview image.')
                    return
        self.status.setText('Saved ' + path if self._save_shown(path, 'PNG') else 'Could not save the preview image.')

    def _save_shown(self, path, kind, quality=-1):
        """The picture as the preview shows it, without an alpha channel: MoonLightIPR's come as RGBA, opaque, and a PNG
        of one had an alpha channel that said nothing."""
        return self.preview.image.convertToFormat(QtGui.QImage.Format_RGB888).save(path, kind, quality)

    def _save_preview_path(self):
        """Save Image's file and type, (path, 'png8' or 'jpg'), the type by the extension typed, else by the entry chosen in
        the dialog, whose extension it is then given. ('', None) where it was cancelled."""
        entries = {entry: (kind, extensions) for entry, kind, extensions in self.SAVE_TYPES}
        dialog = QtWidgets.QFileDialog(self, 'Save Image', str(self.settings.value('output/png', '')))
        dialog.setAcceptMode(QtWidgets.QFileDialog.AcceptSave)
        dialog.setNameFilters([entry for entry, _, _ in self.SAVE_TYPES])
        held = str(self.settings.value('output/save_image_type', ''))
        if held in entries:
            dialog.selectNameFilter(held)
        dialog.setDefaultSuffix(entries.get(held, entries[self.SAVE_TYPES[0][0]])[1][0])
        dialog.filterSelected.connect(lambda entry: dialog.setDefaultSuffix(entries.get(entry, ('', ('png',)))[1][0]))
        if not dialog.exec_():
            return '', None
        path = Path(dialog.selectedFiles()[0])
        entry = dialog.selectedNameFilter()
        typed = path.suffix.lower().lstrip('.')
        kind = next((k for k, extensions in entries.values() if typed in extensions), None)
        if kind is None:
            kind, extensions = entries.get(entry, entries[self.SAVE_TYPES[0][0]])
            path = Path(str(path) + '.' + extensions[0])
        self.settings.setValue('output/png', str(path.parent))
        self.settings.setValue('output/save_image_type', next(e for e, k, _ in self.SAVE_TYPES if k == kind))
        return str(path), kind

    def _preview_has_alpha(self, key):
        """Whether the picture shown can be saved with its alpha: MoonLightIPR's, once it has rendered (its alpha and
        Environment background are gathered beside its beauty, moonlightipr_session.aov), or a MoonRay or XPU2 preview's
        whose render made an alpha, unless it kept the environment in its beauty (_keeps_environment)."""
        if self.preview_engine.currentData() == 'moonlightipr':
            return self._moonlightipr_linear(key) is not None and self.renderer.buffers.progressive_scene is not None
        frame = self.renderer.buffers.frame
        return bool(frame and key in (frame.get('files') or {}) and not self._keeps_environment(frame) and self._alpha_of(frame, key))

    def _ask_png_alpha(self):
        """Asks whether Save Image's PNG holds the alpha: 'straight', 'premultiplied' or 'none'; None where cancelled.
        The answer given last is the one offered first next time."""
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle('Save Image')
        box.setIcon(QtWidgets.QMessageBox.Question)
        box.setText('Embed the alpha in the PNG?')
        box.setInformativeText('Straight: the colour kept whole and the background transparent, with clean edges, as Photoshop '
                               'and web pages show a PNG.\n\nPremultiplied: the colour multiplied by the alpha, black where '
                               'nothing was rendered, for compositing applications that expect premultiplied pictures.\n\n'
                               'No alpha: the picture as the preview shows it, the environment in it.')
        buttons = {}
        for name, label in (('straight', 'Straight alpha'), ('premultiplied', 'Premultiplied alpha'), ('none', 'No alpha')):
            buttons[box.addButton(label, QtWidgets.QMessageBox.AcceptRole)] = name
        box.addButton(QtWidgets.QMessageBox.Cancel)
        held = str(self.settings.value('output/png_alpha', 'straight'))
        box.setDefaultButton(next((b for b, name in buttons.items() if name == held), next(iter(buttons))))
        box.exec_()
        chosen = buttons.get(box.clickedButton())
        if chosen is not None:
            self.settings.setValue('output/png_alpha', chosen)
        return chosen

    def _save_with_alpha(self, key, target, premultiplied):
        """The picture shown saved as a PNG with its alpha (write_buffer): a MoonRay or XPU2 preview's from its render's
        files; MoonLightIPR's from its own numbers, with its alpha and Environment background, asked of its session
        (_moonlightipr_fetch) into a folder removed after. Raises where it could not."""
        import shutil
        if self.preview_engine.currentData() != 'moonlightipr':
            return self.write_buffer(self.renderer.buffers.frame, key, target, 'png8', premultiplied=premultiplied)
        frame, folder = self._moonlightipr_fetch([key, 'alpha', 'environment_background'])
        try:
            if key not in frame['files'] or 'alpha' not in frame['files']:
                raise ValueError('MoonLightIPR did not send its %s' % ('alpha' if key in frame['files'] else 'picture'))
            return self.write_buffer(frame, key, target, 'png8', premultiplied=premultiplied)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def buffer_names(self, frame):
        """The outputs a finished preview holds, as (key, what it is called), in the buffer list's order."""
        from . import options
        held = frame.get('files', {})
        named = {'beauty': 'Beauty', 'denoised_beauty': 'Denoised Beauty', 'denoise_albedo': 'Denoiser albedo', 'denoise_normal': 'Denoiser normal', 'denoise_fine': 'Denoiser fur matte', 'denoise_flakes': 'Denoiser flake light'}
        named.update({key: label for key, (label, _, _) in options.AOVS.items()})
        # A display filter by its item's name.
        try:
            named.update({key: label for label, key in self._display_filter_buffers()})
        except Exception:
            pass
        order = ['beauty', 'denoised_beauty'] + list(options.AOVS)
        # A display filter over the denoised beauty comes after that filter as rendered.
        from .entities import filter_buffer, over_denoised
        keys = [key for key in order if key in held] + sorted((key for key in held if key not in order), key=lambda key: (filter_buffer(key) or key, over_denoised(key)))
        return [(key, named.get(key, key)) for key in keys]

    def _moonlightipr_linear(self, key):
        """The numbers MoonLightIPR sent last for a buffer, (width, height, pixels), or None. Its beauty and its denoised
        beauty both come under the beauty's name: the one looked at."""
        sent = 'beauty' if key in ('beauty', 'denoised_beauty') else key
        frame = self.renderer.buffers.progressive_frames.get(sent) or {}
        return frame.get('linear', {}).get(sent)

    def _moonlightipr_scene(self):
        """The scene of the pictures MoonLightIPR sent last, or None; and whether what is shown is a film its session makes
        itself, which came drawn (render._moonlightipr_film): the numbers held then are of a picture before it, or there are
        none, but its session has them all."""
        renderer = self.renderer
        drawn = bool(getattr(renderer, 'film_key', '') and renderer.buffers.ready_shown and renderer.active)
        return (renderer.active['snapshot'] if drawn else renderer.buffers.progressive_scene), drawn

    def _moonlightipr_listing(self):
        """What Export AOVs offers of a MoonLightIPR render: its beauty, its denoised beauty where the Denoiser is on, and
        its own AOVs, motion vectors where the scene was read with the shutter's ends (which it is where something moves,
        panel._capture_preview). (the scene, the buffers as (key, name)); ValueError where nothing is rendered yet."""
        from . import moonlightipr_aovs
        from .entities import filter_buffer, over_denoised
        snapshot, drawn = self._moonlightipr_scene()
        if snapshot is None or not (drawn or self._moonlightipr_linear('beauty') is not None):
            raise ValueError('Render with MoonLightIPR first; its picture and AOVs are what is exported.')
        listed = [(self.buffer.itemData(i), self.buffer.itemText(i)) for i in range(self.buffer.count())]
        moved = len(snapshot.get('motion_steps') or []) == 2
        return snapshot, [(key, name) for key, name in listed if key == 'beauty'
                          or ((key == 'denoised_beauty' or over_denoised(key)) and self._denoiser_on()) or (filter_buffer(key) and not over_denoised(key))
                          or (key in moonlightipr_aovs.AOVS and (key != 'motion_vectors' or moved))]

    def _moonlightipr_fetch(self, keys):
        """The outputs chosen in Export AOVs, asked of the MoonLightIPR session one by one and written as EXRs of its own
        numbers into a folder of its own; the buffer list is left as it is. Every AOV is gathered beside the beauty, so
        each comes at once, rendering nothing again; after, the session is told again what is looked at. Returns
        (frame, folder to remove when done); the outputs it could not give are kept in _moonlightipr_skipped."""
        import shutil
        import subprocess
        import tempfile
        import time
        from . import moonlightipr_aovs, native
        renderer = self.renderer
        buffers, session = renderer.buffers, renderer.moonlightipr
        snapshot, drawn = self._moonlightipr_scene()
        kept_aov, kept_view = session.aov_now, getattr(session, 'denoised_view', True)
        pictures, self._moonlightipr_skipped = {}, []
        from .entities import filter_buffer, over_denoised

        def came(key, before):
            """A buffer's numbers once they have come (another picture than the one before); None: not in half a minute."""
            ends = time.monotonic() + 30
            while time.monotonic() < ends:
                QtWidgets.QApplication.processEvents()
                now = self._moonlightipr_linear(key)
                if now is not None and now is not before and not buffers.busy():
                    return now
                time.sleep(0.02)
            return None

        def sent(key):
            """A picture of the session's own, asked for where it is not the one it sent last."""
            aov = (0, 'none') if key in ('beauty', 'denoised_beauty') else (moonlightipr_aovs.kind(key), key)
            view = key == 'denoised_beauty' if key in ('beauty', 'denoised_beauty') else getattr(session, 'denoised_view', True)
            before = self._moonlightipr_linear(key)
            if aov == session.aov_now and view == getattr(session, 'denoised_view', True) and before is not None:
                return before
            # (The view first: told between the two, the beauty came once as the view was before, and was taken for this one.)
            if view != getattr(session, 'denoised_view', True):
                session.view(view)
            session.aov(*aov)
            return came(key, before)

        def plain():
            """The film the session puts its beauty through is put away: it sends that as it is again."""
            if getattr(renderer, 'film_key', ''):
                before = self._moonlightipr_linear('beauty')
                renderer._moonlightipr_look('beauty')
                if session.running():
                    came('beauty', before)

        # A display filter looked at has no picture meanwhile: what the session sends is for here (live_filters), and that its
        # own picture is not among it is not said (buffer_cache.making).
        film = getattr(renderer, 'film_key', '')
        making, buffers.making = buffers.making, lambda key: True
        renderer.live_filters.hold(True)
        try:
            plain()
            for key in keys:
                if filter_buffer(key):
                    # The one shown as it is, any other made now from the session's pictures.
                    now = before = self._moonlightipr_linear(key)
                    if key != buffers.key or before is None or drawn:
                        if renderer._moonlightipr_film(key):
                            # By the session, once the beauty it goes over is the one there.
                            sent('denoised_beauty' if over_denoised(key) else 'beauty')
                            renderer._moonlightipr_look(key, drawn=False)
                            now = came(key, before)
                            plain()
                        else:
                            renderer.live_filters.hold(False)
                            renderer._moonlightipr_look(key, again=True)
                            now = came(key, before)
                            renderer.live_filters.hold(True)
                else:
                    now = sent(key)
                if now is None:
                    self._moonlightipr_skipped.append(key + (' (not made)' if filter_buffer(key) else ' (not sent)'))
                else:
                    pictures[key] = now
        finally:
            buffers.making = making
            renderer.live_filters.hold(False)
            # What is looked at, as it was: the session sends it again.
            if film or any(filter_buffer(key) for key in keys):
                renderer._moonlightipr_look(buffers.key)
            session.aov(*kept_aov)
            if getattr(session, 'denoised_view', True) != kept_view:
                session.view(kept_view)
        runtime = Path(renderer.active['runtime']) if getattr(renderer, 'active', None) else native.default_runtime()
        folder = Path(tempfile.mkdtemp(prefix='MoonLightIPRExport-'))
        files = {}
        try:
            for key, (width, height, pixels) in pictures.items():
                # Three floats a pixel, whole: oiiotool waits for ever on a picture shorter than its size says.
                held = bytes(pixels)
                if len(held) != width * height * 12:
                    self._moonlightipr_skipped.append('%s (%d of %d bytes)' % (key, len(held), width * height * 12))
                    continue
                pfm, exr = folder / (key + '.pfm'), folder / (key + '.exr')
                with pfm.open('wb') as stream:
                    stream.write(('PF\n%d %d\n-1.0\n' % (width, height)).encode('ascii'))
                    stream.write(held)
                try:
                    done = subprocess.run([str(runtime / 'oiiotool.exe'), str(pfm), '-o', str(exr)], env=native.environment(runtime),
                                          stdin=subprocess.DEVNULL, capture_output=True,
                                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=120)
                except subprocess.TimeoutExpired:
                    self._moonlightipr_skipped.append(key + ' (not converted)')
                    continue
                finally:
                    pfm.unlink()
                if not done.returncode and exr.is_file():
                    files[key] = exr
                else:
                    self._moonlightipr_skipped.append(key)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return {'files': files, 'snapshot': snapshot, 'runtime': runtime}, folder

    def export_buffers(self):
        """Save chosen outputs of the last finished preview, each as an image file of its own: MoonRay's, or
        MoonLightIPR's picture and AOVs, fetched from its session once they are chosen (_moonlightipr_fetch)."""
        if self.preview_engine.currentData() == 'moonlightipr':
            try:
                snapshot, names = self._moonlightipr_listing()
            except (ValueError, OSError, RuntimeError) as exc:
                self.status.setText(str(exc))
                return
            self._export_buffers({'snapshot': snapshot}, names, fetch=self._moonlightipr_fetch)
            return
        frame = self.renderer.buffers.frame
        if not frame or not frame.get('files'):
            self.status.setText('Let a MoonRay preview finish first; its outputs are what is exported.')
            return
        self.renderer.buffers.compositor.on_disk()
        # The Cryptomatte categories exported are those the render made: each is ticked in Render Settings (XPU and XPU2
        # Outputs (AOVs): Cryptomatte: Objects, Cryptomatte: Materials), or chosen in the buffer list, which adds it and
        # renders. Export no longer adds the missing one and renders again by itself: it went against a tick taken off.
        self._export_buffers(frame, self.buffer_names(frame))

    def _export_buffers(self, frame, names, fetch=None):
        """The Export AOVs window for these outputs, and the files written of those chosen in it. fetch, where given,
        makes the frame of the outputs chosen (MoonLightIPR's, asked of its session only then): (frame, its folder)."""
        import shutil
        from . import outputs
        from .export_dialog import ExportAOVs, group_of
        snapshot = frame.get('snapshot') or {}
        customs = {entry.get('name'): entry.get('kind') for entry in snapshot.get('custom_aovs') or []}
        entries = []
        for key, label in names:
            kind = outputs.display_kind(snapshot, key)
            entries.append((key, label, group_of(key, kind, customs.get(key)), kind))
        # The size the render was made at, and the camera it was seen through.
        width, height = snapshot.get('width') or self.preview.image.width(), snapshot.get('height') or self.preview.image.height()
        identity = (snapshot.get('camera') or {}).get('identity')
        camera = identity or 'the render camera'
        try:
            import modo
            camera = modo.Scene().item(identity).name if identity else camera
        except Exception:
            pass
        about = 'Output Resolution: %d x %d based on %s' % (width, height, camera)
        dialog = ExportAOVs(self, entries, self.settings, about)
        if dialog.exec_() != QtWidgets.QDialog.Accepted:
            return
        chosen, folder = dialog.chosen(), Path(dialog.folder.text().strip())
        # The OpenEXR alpha chosen in the window, for the beauty's alpha in the files written now (_premultiplied).
        self._export_premultiplied = dialog.premultiplied()
        self.settings.setValue('output/aov_premultiplied', 'true' if self._export_premultiplied else 'false')
        temporary, skipped = None, []
        if fetch is not None:
            try:
                frame, temporary = fetch(chosen)
            except (ValueError, OSError, RuntimeError) as exc:
                self.status.setText('Could not export: %s' % exc)
                return
            skipped = list(getattr(self, '_moonlightipr_skipped', []))
            chosen = [key for key in chosen if key in frame['files']]
        try:
            if dialog.layered():
                saved, failed = self.write_layered(frame, chosen, dialog.layered_target(), dialog.type())
                done = len(chosen) - len(failed) if saved else 0
                told = 'Exported %d AOV%s into %s' % (done, '' if done == 1 else 's', saved[0]) if saved else 'Exported nothing'
            else:
                saved, failed = self.write_buffers(frame, chosen, folder, dialog.prefix.text().strip(), dialog.type(), dialog.quality.value())
                told = 'Exported %d AOV%s to %s' % (len(saved), '' if len(saved) == 1 else 's', folder)
        finally:
            self._export_premultiplied = None
            if temporary is not None:
                shutil.rmtree(temporary, ignore_errors=True)
        self.status.setText(told + ('; could not write %s' % ', '.join(failed) if failed else '')
                            + ('; MoonLightIPR could not give %s' % ', '.join(skipped) if skipped else ''))
        if saved and dialog.open_after.isChecked():
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder)))

    def write_buffers(self, frame, keys, folder, prefix, kind, quality=92):
        """Write a render's outputs into a folder in a picture type (image_formats): as shown in the preview for the types
        of a picture to look at, with their own values for the linear ones. Returns (the files written, the outputs
        that could not be)."""
        from . import image_formats
        extension = image_formats.find(kind)[2]
        saved, failed = [], []
        for key in keys:
            target = Path(folder) / ('%s%s.%s' % (prefix + '_' if prefix else '', key, extension))
            try:
                saved.append(str(self.write_buffer(frame, key, target, kind, quality)))
            except (OSError, ValueError, RuntimeError):
                failed.append(key)
        return saved, failed

    # The pictures that are saved with the render's alpha beside their colour.
    WITH_ALPHA = ('beauty', 'denoised_beauty')

    def _alpha_of(self, frame, key):
        """Where a picture's alpha is, as (file, channel): its own A, or else the render's Alpha output. None where the
        render has none (Alpha is not among its outputs) or the output is not a picture."""
        from .composite_output import channel_names
        if key not in self.WITH_ALPHA:
            return None
        runtime = frame['runtime']
        source = frame['files'].get(key)
        try:
            if source and 'A' in channel_names(runtime, source):
                return (source, 'A')
            held = frame['files'].get('alpha')
            if held and Path(held).is_file():
                names = channel_names(runtime, held)
                return (held, 'A' if 'A' in names else names[0]) if names else None
        except (OSError, RuntimeError, ValueError, IndexError):
            return None
        return None

    def _background_of(self, frame, source):
        """The Environment background a picture saved with straight alpha takes out first (image_formats.with_alpha), as
        (file, its three channels): in the picture's own file, or the render's Environment background output. None where
        the render has none. Without it, a picture saved here over a visible environment flared at its soft edges (a
        grey sky: red 7.5 where the surface is 2.2, at alpha 0.1), as renders' pictures did before they took it out."""
        from .composite_output import channel_names
        from .image_formats import BACKGROUND
        runtime = frame['runtime']
        try:
            if source and BACKGROUND[0] in channel_names(runtime, source):
                return (source, ','.join(BACKGROUND))
            held = frame['files'].get('environment_background')
            if held and Path(held).is_file():
                names = channel_names(runtime, held)
                return (held, ','.join(names[:3])) if len(names) >= 3 else None
        except (OSError, RuntimeError, ValueError, IndexError):
            return None
        return None

    def _run_image_tool(self, frame, args, target):
        import subprocess
        from . import native
        try:
            done = subprocess.run([str(Path(frame['runtime']) / 'oiiotool.exe')] + args, env=native.environment(frame['runtime']), capture_output=True,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=300)
        except subprocess.SubprocessError as exc:
            raise RuntimeError(str(exc))
        if done.returncode or not Path(target).is_file():
            raise RuntimeError((done.stdout + done.stderr).decode(errors='replace')[-200:])
        return Path(target)

    def write_buffer(self, frame, key, target, kind, quality=92, premultiplied=False):
        """Write one output of a render as a file in a picture type. The beauty and the denoised beauty take the render's
        alpha with them, in each type that holds one (all but JPEG): straight, or premultiplied where asked (Save Image's
        PNG, image_formats.with_alpha). Returns the file; raises where it could not."""
        from . import image_formats, outputs
        from .display import values as display_values
        source = frame['files'].get(key)
        if source is None or not Path(source).is_file():
            raise OSError('not held')
        if outputs.display_kind(frame['snapshot'], key) == 'cryptomatte':
            # Its mattes under its own name, with the header every Cryptomatte reader needs (the preview's file has none).
            channels, header = self._cryptomatte_layer(frame, key)
            return self._run_image_tool(frame, image_formats.cryptomatte(source, channels, header, target), target)
        values = self._settings_values()
        display = display_values(dict(values['display'], working_space=frame['snapshot'].get('asset_settings', {}).get('working_space', 'rec709')))
        # A film's picture in plain sRGB, as the preview shows it.
        from .film_view import shown
        display = shown(display, frame['snapshot'], key)
        from .entities import ink_lines
        ink = ink_lines(frame['snapshot'], key)
        if ink is not None and (image_formats.holds_alpha(kind) or image_formats.find(kind)[2] == 'exr'):
            # A Toon filter's lines alone: the lines in their ink colour, with what they cover as alpha (issue 134).
            return self._run_image_tool(frame, image_formats.lines_with_alpha(kind, source, ink, target, display), target)
        alpha = None if self._keeps_environment(frame) else self._alpha_of(frame, key)
        if alpha and image_formats.holds_alpha(kind):
            # Straight alpha: the colour divided by it, with the visible environment taken out first, as a render's are.
            args = image_formats.with_alpha(kind, source, target, display, background=self._background_of(frame, source),
                                            alpha=None if alpha[0] == source and alpha[1] == 'A' else alpha, premultiplied=premultiplied)
        elif alpha and image_formats.find(kind)[2] == 'exr' and alpha[0] != source:
            args = image_formats.exr_with_alpha(kind, source, alpha, target)
        else:
            args = image_formats.arguments(kind, outputs.display_kind(frame['snapshot'], key), source, target, display, quality)
        written = self._run_image_tool(frame, args, target)
        if alpha and image_formats.find(kind)[2] == 'exr':
            self._premultiplied(frame, source, written)
        return written

    @staticmethod
    def _keeps_environment(frame):
        """Whether the render was made with Render Animation's Keep environment background in the beauty: its beauty and
        denoised beauty are then exported as it rendered them, the environment in their colour, opaque, as its own
        OpenEXR is (render.py), not premultiplied with the environment taken out. The user, 2026-12-09: "the RGB does not
        output the environment when keep environment is checked on"."""
        return bool((frame.get('snapshot') or {}).get('_keep_environment'))

    def _premultiplied(self, frame, source, target):
        """An OpenEXR saved here with a beauty and its alpha made premultiplied (image_formats.take_out_environment): the
        visible environment taken out of its colour, from its own Environment background channels or else the render's
        output. Where that cannot be done the file stays as written. Premultiplied as chosen in Export AOVs where it is
        exporting, or else as the render was (Render Animation's OpenEXR alpha), or else straight."""
        from . import image_formats
        sky = self._background_of(frame, source)
        chosen = getattr(self, '_export_premultiplied', None)
        if chosen is None:
            chosen = (frame.get('snapshot') or {}).get('_premultiplied')
        try:
            image_formats.take_out_environment(frame['runtime'], target, (sky[0], 0, sky[1]) if sky else None, premultiplied=chosen)
        except (OSError, RuntimeError, ValueError):
            pass

    def _cryptomatte_layer(self, frame, key):
        """A Cryptomatte buffer as it is saved: its channels under the layer's name (cryptomatte.export_channels) and
        its header, with the manifest of the scene it was rendered from."""
        from . import cryptomatte
        from .composite_output import channel_names
        snapshot = frame.get('snapshot') or {}
        category = next((entry.get('category', 'object') for entry in snapshot.get('custom_aovs') or []
                         if entry.get('name') == key and entry.get('kind') == 'cryptomatte'), 'object')
        name = cryptomatte.export_name(category)
        channels = cryptomatte.export_channels(channel_names(frame['runtime'], frame['files'][key]), name)
        return channels, cryptomatte.header(name, cryptomatte.snapshot_manifest(snapshot, category))

    def write_layered(self, frame, keys, target, kind):
        """Write chosen outputs of a render into one multilayer OpenEXR: the beauty as R, G, B and A, the others each a
        layer under its own name (image_formats.multilayer). Returns ([the file], the outputs left out)."""
        from . import image_formats, outputs
        from .composite_output import channel_names
        layers, failed, header = [], [], []
        # The beauty first: it is what a viewer opens a multilayer file on.
        ordered = sorted(keys, key=lambda key: key != 'beauty')
        for key in ordered:
            source = frame['files'].get(key)
            try:
                if source is None or not Path(source).is_file():
                    raise OSError('not held')
                names = channel_names(frame['runtime'], source)
                crypto = outputs.display_kind(frame['snapshot'], key) == 'cryptomatte'
                if crypto:
                    channels, held = self._cryptomatte_layer(frame, key)
                    if not channels:
                        raise ValueError('no Cryptomatte channels')
                    layers.append((source, [old for _, old in channels], [new for new, _ in channels], True))
                    header += held
                    continue
                beauty = key == 'beauty'
                colour = names[:3] if key in self.WITH_ALPHA else names
                layers.append((source, colour, image_formats.layer_names(key, colour, beauty), False))
                alpha = None if self._keeps_environment(frame) else self._alpha_of(frame, key)
                if alpha:
                    layers.append((alpha[0], [alpha[1]], ['A' if beauty else key + '.A'], False))
            except (OSError, RuntimeError, ValueError, IndexError):
                failed.append(key)
        if not layers:
            return [], failed
        try:
            written = self._run_image_tool(frame, image_formats.multilayer(kind, layers, target, header), target)
        except RuntimeError:
            return [], [key for key in ordered]
        if 'beauty' in ordered and 'beauty' not in failed and not self._keeps_environment(frame) and self._alpha_of(frame, 'beauty'):
            # Its beauty and alpha premultiplied, as a render's OpenEXR is.
            self._premultiplied(frame, frame['files']['beauty'], written)
        return [str(written)], failed

    def report_problem(self):
        """The Report a Problem window (engine_report): the last failure's reason, the Render Log and the Terminal, read
        and changed by the artist, then filed as an issue on GitHub through their browser."""
        try:
            from . import engine_report
            engine_report.show(self)
        except Exception as exc:
            self.status.setText('Cannot make the report: %s' % exc)

    def show_log(self):
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle('MoonRay render log')
        dialog.resize(820, 500)
        layout = QtWidgets.QVBoxLayout(dialog)
        row = QtWidgets.QHBoxLayout()
        layout.addLayout(row)
        search = QtWidgets.QLineEdit()
        search.setPlaceholderText('Find in render log')
        row.addWidget(search, 1)
        find = QtWidgets.QPushButton('Find next')
        row.addWidget(find)
        text = QtWidgets.QPlainTextEdit(self.renderer.log or 'No renderer output yet.')
        text.setReadOnly(True)
        layout.addWidget(text)

        def find_next():
            if not search.text():
                return
            follow.setChecked(False)
            if not text.find(search.text()):
                cursor = text.textCursor()
                cursor.movePosition(QtGui.QTextCursor.Start)
                text.setTextCursor(cursor)
                text.find(search.text())
        find.clicked.connect(find_next)
        search.returnPressed.connect(find_next)
        footer = QtWidgets.QHBoxLayout()
        layout.addLayout(footer)
        copy = QtWidgets.QPushButton('Copy log')
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(text.toPlainText()))
        footer.addWidget(copy)
        save = QtWidgets.QPushButton('Save log...')
        footer.addWidget(save)

        def save_log():
            path = self._save_path('Save render log', 'log', 'txt', 'Text (*.txt)')
            if path:
                try:
                    Path(path).write_text(text.toPlainText(), encoding='utf-8')
                except OSError as exc:
                    QtWidgets.QMessageBox.warning(dialog, 'Cannot save log', str(exc))
        save.clicked.connect(save_log)
        # The log, the Terminal and the last failure's reason as an issue on GitHub (engine_report).
        report = QtWidgets.QPushButton('Report a Problem...')
        report.setToolTip('Report a problem on GitHub with this log, the Terminal and the reason a render failed')
        report.clicked.connect(self.report_problem)
        footer.addWidget(report)
        follow = QtWidgets.QCheckBox('Follow live output')
        follow.setChecked(True)
        footer.addWidget(follow)
        footer.addStretch()
        timer = QtCore.QTimer(dialog)
        timer.setInterval(750)

        def refresh():
            current = self.renderer.log or 'No renderer output yet.'
            if follow.isChecked() and current != text.toPlainText():
                text.setPlainText(current)
                bar = text.verticalScrollBar()
                bar.setValue(bar.maximum())
        timer.timeout.connect(refresh)
        timer.start()
        dialog.exec_()
        timer.stop()
