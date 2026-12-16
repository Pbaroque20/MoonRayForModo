# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Why a scene's environment did not reach the renderers, said in the Render Log (environments.EVENTS, which the
renderer writes there: render.Renderer._held_notes).

A tester (2026-12-15): once a larger scene had been opened, every scene in that Modo rendered without its environment,
in MoonRay, XPU, XPU2 and MoonLightIPR alike, with no error, its intensity raised a millionfold to no effect, the scene
cache cleared to no effect, until Modo was restarted. Not reproduced here. Two checks, each costing nothing where all is
well:

- explain(scene, result): after a reading, where Modo's scene has an environment and none reaches the renderers (none
  read, or all replaced by a MoonRay environment light), each environment item's reason, and the MoonRay environment
  lights that replace them.
- stale_caches(): before the outermost reading, the caches one reading holds (host.held_channels: channel values by item
  identity; layers.held_tree: the Shader Tree's order) found still held from an earlier one. Modo gives the items of
  every scene the same identities (each new scene's environment is environment016 again), so a cache left held would
  read every later scene with an earlier scene's values for the rest of the session. Said, and let go of."""
import time

# The readings under way (host.snapshot), and the Shader Tree moves (shader_tree_scene.run) that hold the same caches.
READINGS = [0]
MOVES = [0]
# The last time each was said, so that a scene read at every edit says it once a minute at most.
_SAID = {}


def _say(key, text):
    from .environments import _event
    now = time.monotonic()
    if now - _SAID.get(key, -1e9) < 60:
        return
    _SAID[key] = now
    _event(text)


def stale_caches():
    """Before the outermost reading: the per-reading caches still held from an earlier one, said and let go of. Returns
    what was found (empty where all was well)."""
    if READINGS[0] or MOVES[0]:
        return []
    from . import host, layers
    found = []
    if host.held_channels._depth or host._CHANNELS is not None:
        found.append('channel values held (%d deep, %d values)' % (host.held_channels._depth, len(host._CHANNELS or {})))
        host.held_channels._depth = 0
        host._CHANNELS = None
    if layers._DEPTH or layers._HELD is not None:
        found.append('the Shader Tree order held (%d deep, %d entries)' % (layers._DEPTH, len(layers._HELD or {})))
        layers._DEPTH = 0
        layers._HELD = None
    if found:
        _say('stale', 'Safeguard: a reading of the scene found what an earlier one holds only while it lasts still held: %s. '
                      'Let go of: scenes are read afresh from now on (an earlier scene\'s values were read into this one).'
             % '; '.join(found))
    return found


def explain(scene, result):
    """After a reading: where Modo's scene has an environment and none reaches the renderers, why, said once a minute at
    most. Returns the reasons (empty where an environment is rendered or none is wanted)."""
    try:
        items = list(scene.items('environment', superType=False))
    except Exception:
        return []
    if not items:
        return []
    from . import entities
    environments = result.get('environments') or []
    replacing = []
    try:
        if entities.replaces_environment(result):
            replacing = [e.get('name') or e.get('identity') for e in entities.checked(result)
                         if e['class'] == 'EnvLight' and e.get('parameters', {}).get('modo_replace_environment') and entities.value(e, 'on')]
    except Exception as exc:
        replacing = ['(could not be told: %s)' % exc]
    kept = entities.kept_environments(environments) if replacing else environments
    if [e for e in kept if not e.get('backdrop')]:
        return []
    from .host import channel, render_visible
    reasons = []
    read = {e.get('identity') for e in environments}
    for item in items:
        name = '%s (%s)' % (item.name, item.id)
        try:
            if not render_visible(item):
                reasons.append(name + ': not render-visible')
                continue
            try:
                from .backplate_viewport import viewport_only
                if viewport_only(item):
                    reasons.append(name + ': a Backplate\'s viewport-only environment')
                    continue
            except Exception:
                pass
            if float(channel(item, 'radiance', 1)) <= 0:
                reasons.append(name + ': intensity %s' % channel(item, 'radiance', 1))
            elif item.id not in read:
                reasons.append(name + ': no layer drawn (none enabled, or every one refused: see Notices)')
            else:
                reasons.append(name + ': read')
        except Exception as exc:
            reasons.append(name + ': could not be read (%s)' % exc)
    if replacing:
        reasons.append('replaced by the MoonRay environment light %s (its Replace Modo Environment)' % ', '.join(map(str, replacing)))
    key = ('explain', tuple(reasons))
    _say(key, 'Safeguard: the scene has %d environment%s and none reaches the renderers: %s.'
         % (len(items), '' if len(items) == 1 else 's', '; '.join(reasons)))
    return reasons
