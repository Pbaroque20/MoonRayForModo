# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""An edit of a material: its own is read from the Shader Tree again, every other as the last reading had it.

Modo's Shader Tree is slow to ask: the two dozen materials of a car took half a second of Modo's own thread at each step of
one colour. What a reading finds of each material is kept here as it was read, before anything is made of it (materials are
mended, given a sea, a shadow, an object's priority), with the notices said of it. An edit then reads the materials of the
tags it is under, and what is made of them is made again of all. Where it cannot be told what an edit touches, all are read."""
import copy
import hashlib
import marshal

# {a reading's mark (its _materials_read): what it read}, the newest last. More than one: a render's reading may come
# between two of the preview's.
KEPT = {}
MOST = 4
# Why the last edit had every material read ('' where it had not).
WHY = ['']
# What the materials last asked of the meshes that these had been read without, for which the whole scene was read again.
WHOLE = ['']
# The same where only the meshes that wear them were read again: [why, their identities]; empty where none were (host.asked_of). The panel
# asks it after an edit's reading: the meshes are then not the ones it had.
AGAIN = []


class Notices(list):
    """A reading's notices, each noted with what it is said of (about): a material tag, or an item (by_item) where it is of a
    MoonRay material as other materials hold it; None for what is of no one material."""

    def __init__(self):
        super().__init__()
        self.about = None
        self.said = []

    def append(self, text):
        self.said.append((self.about, text))
        super().append(text)

    def extend(self, texts):
        for text in texts:
            self.append(text)

    def __iadd__(self, texts):
        self.extend(texts)
        return self

    def __contains__(self, text):
        # Said of another material, it is still to be said of this one: that one's may be taken back alone.
        return (self.about, text) in self.said


def say_of(warnings, about):
    """What is said from here on is of this material tag or item (by_item); None: of no one material."""
    if isinstance(warnings, Notices):
        warnings.about = about


def by_item(identity):
    return ('item', identity)


class Read:
    """What one reading found: each tag's material and each MoonRay material (by its item) as it was read, the notices said of
    a material, and the scene's time then."""

    def __init__(self, time, materials, library, notices):
        self.time, self.materials, self.library, self.notices = time, materials, library, notices

    def begin(self, result, warnings, tags, worn=None):
        """The materials of every tag but these put in result as they were read, with what was said of them; a place kept for
        these. worn: the tags something wears, no others wanted (None: all). Returns the MoonRay materials."""
        for tag, held in self.materials.items():
            if worn is None or tag in worn:
                result['materials'][tag] = None if tag in tags else marshal.loads(held)
        for tag in self.materials:
            if tag not in tags and (worn is None or tag in worn):
                self.say_again(warnings, tag)
        return {identity: marshal.loads(held) for identity, held in self.library.items()}

    def say_again(self, warnings, about):
        """What was said of a material tag or an item."""
        say_of(warnings, about)
        for of, text in self.notices:
            if of == about:
                warnings.append(text)
        say_of(warnings, None)


def keep(result, library, warnings, time, before=None, read=()):
    """What was read just now, kept. before: the reading an edit's went on from, all but these (tags and items read) as it
    had them."""
    if not isinstance(warnings, Notices):
        return
    old = (before.materials, before.library) if before is not None else ({}, {})
    try:
        materials, natives = ({name: old_[name] if name in old_ and name not in read else marshal.dumps(material, 2)
                               for name, material in found.items()} for old_, found in zip(old, (result['materials'], library)))
    except (ValueError, TypeError):
        return  # Something in one that cannot be kept so: the next edit reads all of them.
    # (In an order of their own, as the names below: an edit has the others first.)
    notices = sorted({said for said in warnings.said if said[0] is not None}, key=repr)
    mark = hashlib.blake2b(digest_size=16)
    for held in (materials, natives):
        for name in sorted(held):
            mark.update(name.encode('utf-8', 'surrogatepass'))
            mark.update(held[name])
    mark.update(marshal.dumps((time, notices), 2))
    mark = mark.hexdigest()
    KEPT.pop(mark, None)
    KEPT[mark] = Read(time, materials, natives, notices)
    while len(KEPT) > MOST:
        KEPT.pop(next(iter(KEPT)))
    # A mark of what is in it: a reading that finds the same is the same scene (scene_digest).
    result['_materials_read'] = mark


def touched(scene, edited, cached, time, worn, new=False):
    """(the material tags an edit of these items touches, the reading (Read) the others are taken from), or None where all are
    to be read (WHY says why): the reading kept is not known here or is of another moment, or the edit may reach further than
    its tag. worn: the tags something rendered wears. new: materials that were not read before are read with them, one made since or
    one that nothing wore (else they have all of them read)."""
    WHY[0] = ''
    mark = (cached or {}).get('_materials_read')
    read = KEPT.get(mark)
    if read is None or read.time != time:
        WHY[0] = 'the last reading is not known' if read is None else 'another moment'
        return None
    # (The newest again: the steps of a value pulled all go on from the reading before it, and each keeps one of its own.)
    KEPT[mark] = KEPT.pop(mark)
    from .layers import material_tag
    tags = {tag for tag in worn if tag not in read.materials} if new else set()
    try:
        for identity in edited:
            item = scene.item(identity)
            if read_anyway(item):
                continue
            WHY[0] = beyond(item)
            if not WHY[0]:
                # (None: in a group switched off, or in one tag within another. No surface wears it, but a MoonRay material may
                # be an input of others there.)
                if item.type == 'mask':
                    from .layers import tag_within
                    tag = tag_within(item)
                else:
                    tag = material_tag(item, texture=True)
                if tag == '':
                    WHY[0] = 'under no material tag: it lies under every other'
                elif tag in worn and tag not in read.materials and not new:
                    WHY[0] = 'a material not read before'
            if WHY[0]:
                return None
            tags.add(tag)
    except (LookupError, RuntimeError, AttributeError, TypeError, ValueError) as exc:
        WHY[0] = str(exc) or type(exc).__name__
        return None
    return tags, read


def newly_worn(cached, time, worn):
    """As touched, for an edit of meshes alone, the Shader Tree as it was: the materials that something wears now (worn) and nothing did
    when the kept reading was made. Every material of a car was read again for one mesh added."""
    read = KEPT.get((cached or {}).get('_materials_read'))
    if read is None or read.time != time:
        WHY[0] = 'the last reading is not known' if read is None else 'another moment'
        return None
    return {tag for tag in worn if tag not in read.materials}, read


def layers_edited(scene, edited, read_at, time):
    """The items of an edit that are in stacks of the Shader Tree, for a scene read as Modo evaluates it, whose materials are made
    for each stack its surfaces wear (evaluated.assign_materials); None where all are to be made anew (WHY says why). read_at:
    the moment of the reading it goes on from."""
    WHY[0] = '' if read_at == time else 'another moment'
    found = set()
    try:
        for identity in edited if not WHY[0] else ():
            item = scene.item(identity)
            if read_anyway(item):
                continue
            WHY[0] = beyond(item)
            if WHY[0]:
                break
            found.add(identity)
    except (LookupError, RuntimeError, AttributeError, TypeError, ValueError) as exc:
        WHY[0] = str(exc) or type(exc).__name__
    return None if WHY[0] else found


def concerned(read, tags, library):
    """The tags whose materials an edit of these may have changed: these, and any that holds one of the MoonRay materials read
    again (library, by item) as an input. None for all."""
    found = set(tags)
    names = [identity.encode('utf-8') for identity in library]
    for held in (read.materials, read.library) if names else ():
        for tag, data in held.items():
            if held is read.library and tag not in library and any(name in data for name in names):
                return None  # (a material that holds one that holds it: found again through every reference)
            if held is read.materials and tag not in found and any(name in data for name in names):
                found.add(tag)
    return found


def copied(value):
    """A copy of plain data down to its last list, as copy.deepcopy makes it (what is held at two places stays one), in an
    eighth of the time: a car's 24 materials 2 ms, not 17. By deepcopy where something in it is not plain data."""
    try:return marshal.loads(marshal.dumps(value,4))
    except ValueError:return copy.deepcopy(value)


def words(materials):
    """The materials as bytes, in which a word they hold anywhere (a key, a name, a graph's own JSON) is found at once (holds):
    the searches through them for what a layer asks of the meshes took some milliseconds each, mostly to find nothing."""
    try:
        return marshal.dumps(materials, 2)
    except ValueError:
        return None


def holds(found, word):
    """Whether words() has this one; True where it could not be told."""
    return found is None or word in found


def of_environment(item):
    """Whether an item is a layer of an environment."""
    parent = item.parent
    while parent is not None:
        if parent.type == 'environment':
            return True
        parent = parent.parent
    return False


def read_anyway(item):
    """Whether an item is of what every reading reads: lights, cameras and environments."""
    from .incremental import LIGHTS
    return item.type in LIGHTS or of_environment(item)


def beyond(item):
    """Why an edit of a layer or material may show on surfaces that do not wear it; '' where it does not."""
    return ('an image clip, which any layer may show' if item.type in ('videoStill', 'imageFolder')
            else 'linked to other channels, or with instances' if reaches_others(item) else '')


def reaches_others(item):
    """Whether what is set on an item may show on another: a channel of it drives one (a link, a modifier), or it or a group it
    is in has instances."""
    import lx
    raw = item._item
    scene = lx.object.Scene(raw.Context())
    links = lx.object.ChannelGraph(scene.GraphLookup(lx.symbol.sGRAPH_CHANLINKS))
    if any(links.FwdCount(raw, index) for index in range(raw.ChannelCount())):
        return True
    while item is not None and item.type != 'polyRender':
        if item.itemGraph('source').reverse():
            return True
        item = item.parent
    return False
