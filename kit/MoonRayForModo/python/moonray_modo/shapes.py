# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What shapes a mesh beside itself, and which meshes a move gives another shape.

Modo ties what shapes a mesh to it by one graph, 'deformers', whatever its type: a joint, a Bend Effector or a falloff leads
to the General Influence it drives; that, a Morph, a Push or a Soft Lag to the mesh; a mesh operation to the mesh it makes,
and what it takes from (another mesh, a curve) to the operation by a graph of its own. Asked by type, hardly any is found:
Modo's type 'deform' is a Morph Mix's and an MDD cache's alone, so every rig was taken for meshes that only stand somewhere.
A tester's dragon of 509 influences, 2026-12-26: its joints turned, the preview kept the pose it was first read in, realtime
started again or not, until the mesh's Render was switched, which has the scene read whole."""
from collections import namedtuple

GRAPH = 'deformers'
# Graphs in which an item is listed, grouped or placed: none gives another item its shape.
BESIDE = frozenset((GRAPH, 'parent', 'xfrmCore', 'xfrmLocal', 'deformTree', 'schmItem', 'itemGroups', 'groups', 'currentGroups',
                    'select', 'annotation', 'pickWalkLR', 'pickWalkUD', 'itemSym', 'shadeLoc'))
# What takes nothing from others but by GRAPH, and by where it hangs: not asked for in any other graph.
PLAIN = ('mesh', 'locator', 'groupLocator', 'meshInst', 'camera', 'genInfluence')
# What may move an item, or set a channel of a deformer's, from something that hangs from neither: channel modifiers (Modo
# has two types of them; asked for the first alone, a third were not found), IK, constraints, item influences.
DRIVERS = ('chanModify', 'itemModify', 'chanEffect', 'ikSolver', 'itemInfluence', 'cons', 'solver')

# by: the items that shape the mesh, all that lead to it; placed: those of them that stand somewhere; bent: by a deformer, not
# by mesh operations alone; mark: its shape as it was read (mark), where one is asked for.
Shaped = namedtuple('Shaped', 'by placed bent mark')


def driven(scene):
    """Whether the scene has anything that may carry a move further than to what hangs from the item moved (DRIVERS)."""
    for kind in DRIVERS:
        try:
            if scene.items(kind, superType=True):
                return True
        except LookupError:  # no such type in this Modo
            continue
    return False


class _Items:
    """The scene's items and their links as asked for here, through Modo's own interfaces: asked item by item through its
    Python objects, a scene of thousands of meshes takes a hundred times as long."""

    def __init__(self, scene):
        import lx
        self.service, self.scene = lx.service.Scene(), lx.object.Scene(scene)
        self.graph = lx.object.ItemGraph(self.scene.GraphLookup(GRAPH))
        self._place, self._made = self._kind('xfrmcore'), self._kind('meshoperation')
        self._plain = {self._kind(name) for name in PLAIN} - {None}
        self._others = None

    def _kind(self, name):
        try:
            return self.service.ItemTypeLookup(name)
        except LookupError:
            return None

    def meshes(self):
        kind = self._kind('mesh')
        return [self.scene.ItemByIndex(kind, index) for index in range(self.scene.ItemCount(kind))]

    def others(self):
        """The graphs beside GRAPH by which one item may take from another, of those that hold any link: of Modo's 200 a
        scene uses a few. (An item nothing leads to is a root of a graph: in one without links, every item of the scene is.)"""
        if self._others is None:
            import lx
            self._others = []
            graphs = [self.scene.GraphByIndex(index) for index in range(self.scene.GraphCount())]
            roots = [graph.RootCount() for graph in graphs]
            for name, count in zip([graph.Name() for graph in graphs], roots):
                if name in BESIDE or count == max(roots):
                    continue
                try:
                    self._others.append(lx.object.ItemGraph(self.scene.GraphLookup(name)))
                except (LookupError, RuntimeError, TypeError):  # a graph of channels
                    continue
        return self._others

    def shaped(self, item):
        """Whether anything leads to an item by GRAPH."""
        return self.graph.RevCount(item) > 0

    def leading(self, item):
        """The items that shape an item, one step back."""
        found = [self.graph.RevByIndex(item, k) for k in range(self.graph.RevCount(item))]
        if item.Type() not in self._plain:
            for graph in self.others():
                found += [graph.RevByIndex(item, k) for k in range(graph.RevCount(item))]
                found += [graph.FwdByIndex(item, k) for k in range(graph.FwdCount(item))]
        return found

    def identity(self, item):
        return item.Ident()

    def placed(self, item):
        return self._place is not None and bool(item.TestType(self._place))

    def operation(self, item):
        return self._made is not None and bool(item.TestType(self._made))


def shaped(scene, everyone=False, items=None):
    """The meshes something beside themselves shapes, by identity (Shaped, not marked). One made by mesh operations that take
    from nothing else in the scene is its own, and left out unless everyone is asked for."""
    items = items or _Items(scene)
    found = {}
    for mesh in items.meshes():
        if not items.shaped(mesh):
            continue
        own, first = items.identity(mesh), True
        by, placed, operations, bent = set(), set(), set(), False
        waiting = [mesh]
        while waiting:
            for item in items.leading(waiting.pop()):
                identity = items.identity(item)
                if identity == own:
                    continue
                operation = items.operation(item)
                if first and not operation:
                    bent = True
                if identity in by:
                    continue
                by.add(identity)
                waiting.append(item)
                if operation:
                    operations.add(identity)
                elif items.placed(item):
                    placed.add(identity)
            first = False
        if bent or by - operations or everyone:
            found[own] = Shaped(frozenset(by), frozenset(placed), bent, None)
    return found


def mark(item):
    """A mesh item's shape as Modo now evaluates it, as something to compare: the marks the geometry adapter gives its points,
    its polygons, their tags, UVs and normals as it reads them (mesh_reader). None where it cannot."""
    import lx
    import modo
    from . import mesh_reader, rows
    try:
        mesh = modo.meshgeometry.MeshProvider.meshFromMeshChannel(lx.object.Item(item), 'deformed')
        if not mesh.PolygonCount():
            return 'no polygons', mesh.PointCount()
        held = mesh_reader.read(mesh)
        if held is None or not held.face_mark:
            return None
        values = [held.vertices] + held.uv_values + ([held.normal_values] if held.normal_values is not None else [])
        return tuple(each.digest for each in values) + (held.face_mark, rows.mark(held.tag_indices), tuple(held.tags))
    except (LookupError, RuntimeError, TypeError, ValueError, AttributeError):
        return None


def note(scene, before=None, marked=True):
    """What a reading of the scene keeps of the shapes of its meshes, for the moves after it (reshaped): {'meshes': Shaped by
    identity, 'driven': driven}. Where moves may reach further than they show (driven) each shape is marked: 27 ms for a
    dragon of 80,000 points. before: the note of the reading before, whose links still hold: only marked again. Not marked
    where the moves were made already: what may have changed then counts as changed. None where Modo cannot say."""
    try:
        if before is None:
            wide = driven(scene)
            before = {'meshes': shaped(scene, everyone=wide), 'driven': wide}
        if not before['driven'] or not marked:
            return before
        return dict(before, meshes={identity: held._replace(mark=mark(scene.item(identity))) for identity, held in before['meshes'].items()})
    except (LookupError, RuntimeError, TypeError, AttributeError):
        return None


def below(item):
    """The identities of all that hangs from an item. By Modo's own interface: its Python objects take 170 ms to walk a rig
    of 600 joints, at each step of a drag."""
    try:
        import lx
        waiting = [lx.object.Item(item)]
    except (ImportError, AttributeError, TypeError):
        return {child.id for child in item.children(recursive=True)}
    found = set()
    while waiting:
        held = waiting.pop()
        for index in range(held.SubCount()):
            child = held.SubByIndex(index)
            found.add(child.Ident())
            waiting.append(child)
    return found


def carried(scene, moved):
    """The items these transforms move by their hierarchy: their own, and all that hangs from them."""
    found = set()
    for identity in moved:
        for owner in scene.item(identity).itemGraph('xfrmCore').forward():
            if owner.id not in found:
                found.add(owner.id)
                found |= below(owner)
    return found


def reshaped(scene, noted, moved):
    """The meshes, of those noted (note), that these moves (transform items) give another shape. One carried along with
    everything that shapes it keeps its own: a character dragged by its root is moved like any object. One of whose shapers
    alone was moved has another, and so has one moved among them. Where more may have moved than hangs from what was
    (driven), the others' shapes are looked at (mark)."""
    if not noted or not noted['meshes']:
        return set()
    along = carried(scene, moved)
    # (An influence works in the scene's own measure: scaled as a whole, a character is asked again.)
    whole = not any(scene.item(identity).type == 'scale' for identity in moved)
    found = set()
    for identity, held in noted['meshes'].items():
        if whole and identity in along and held.placed <= along:
            continue
        if identity in along or held.by & along:
            found.add(identity)
        elif noted['driven'] and (held.mark is None or mark(scene.item(identity)) != held.mark):
            found.add(identity)
    return found


def shaping(scene, noted, items):
    """Whether one of the meshes noted (note) has another shape once these items stand elsewhere: one of them is a joint of it, or a joint hangs from one.
    Not where the mesh goes along with all that shapes it (reshaped)."""
    along = set(items)
    for identity in items:
        along |= below(scene.item(identity))
    return any((identity in along or held.by & along) and not (identity in along and held.placed <= along)
               for identity, held in ((noted or {}).get('meshes') or {}).items())


def taking(noted, edited):
    """The meshes, of those noted, that take their shape from any of the meshes edited: a Wrap's from its cage, a mesh
    operation's from the mesh it cuts by."""
    return {identity for identity, held in ((noted or {}).get('meshes') or {}).items() if held.by & set(edited)}


def bent(scene, items=None, by=None):
    """The meshes a deformer bends, by identity; by: only those an item of this type of Modo's has a part in. None where Modo
    cannot be asked (then every mesh may be)."""
    try:
        those = None if by is None else {item.id for item in scene.items(by, superType=True)}
        if those is not None and not those:
            return set()
        return {identity for identity, held in shaped(scene, items=items).items() if held.bent and (those is None or held.by & those)}
    except (LookupError, RuntimeError, TypeError, AttributeError):
        return None
