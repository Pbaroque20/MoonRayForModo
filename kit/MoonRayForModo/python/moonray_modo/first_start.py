# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the first preview of a Modo asks of the machine, asked as the preview window opens, on a thread of its own.

As the first realtime preview came on, Modo's own thread waited for all of it, one after another, between the scene's
writing and the renderer's start (2026-12-23): the devices XPU2 finds (its program started to list them, 0.17 s, twice
that the first time after the machine starts), the graphics card's name (nvidia-smi, 0.09 s), whether the runtime's
instancer is the one built for it (two DLLs hashed, 0.05 s); and through the scene's writing the modules it uses, each
import passing PySide's import hook (0.2 s). Each answer is kept where it was kept before (devices.listed, hardware.gpu,
native's own), so whoever asks next finds it, or waits for the one asking. Nothing of Modo's is touched here: these
modules are imported and these questions answered outside Modo too."""
import threading

# What writing a scene imports that opening the window has not (rdla.scene_text, outside Modo).
MODULES = ('rdla', 'rdlb', 'geometry', 'ahead', 'scene_digest', 'face_tags', 'ocean', 'instance_scale', 'moonlightipr_detail', 'mask_types',
           'graph', 'scene_references', 'working_space', 'assets', 'conversions', 'presence_shadows', 'stereo', 'lighting', 'cryptomatte',
           'simplify', 'channel_values', 'environments', 'environment_layers', 'daylight', 'compositing', 'procedurals', 'gradients',
           'environment_projections', 'light_filters', 'native_light_links', 'shader_library', 'absorption', 'clay', 'material_groups',
           'moonshine', 'shading_models', 'material_settings', 'texture_controls', 'reference_points', 'dielectrics',
           'displacement_budget', 'polygons', 'camera_motion', 'extra_geometry', 'round_edges', 'denoising', 'xpu2_sampling',
           'camera_text', 'scene_delta', 'session_channel')
_begun = threading.Lock()


def ahead(runtime=None):
    """Ask it all now, once a Modo (runtime: the folder set for the preview's)."""
    if _begun.acquire(False):
        threading.Thread(target=ask, args=(runtime,), name='MoonRay first start', daemon=True).start()


def ask(runtime=None):
    from importlib import import_module

    def paired():
        # (The folder as it is set, where that is the runtime's own: finding it otherwise, native.find_runtime may choose
        # among its builds, which is for Modo's thread to do.)
        from pathlib import Path
        from .native import supports_paired_instance_motion
        if runtime and (Path(runtime) / 'modo-instance-motion.json').is_file():
            supports_paired_instance_motion(runtime)

    def card():
        from .hardware import gpu
        gpu()

    def devices():
        from .devices import listed
        listed()

    for step in (devices, card, paired) + tuple(lambda name=name: import_module('.' + name, __package__) for name in MODULES):
        try:
            step()
        except Exception:
            pass    # asked again, and said, by whoever needs it
