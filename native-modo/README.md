# Native Modo adapters

`geometry_bridge.cpp`, `render_cache.cpp`, `scene_meshes.cpp`, `mesh_reader.cpp`, `mesh_digest.cpp`, `rows_math.cpp`, `simplify.cpp`,
`shader_stacks.cpp` and the other files here build `MoonRayGeometry.lx`, the adapter the kit ships. `rows_math.cpp` (added 2026-10-26) works on the rows of numbers the adapter hands over, which
the plugin keeps as they came (`rows.py`): a texture layer's UV transform, the binary scene's four-byte numbers and what the scene writer
asks of a mesh's lists (`MR_worn`, `MR_sound_normals`, `MR_join`; `tests/test_writer_rows.py`), in
the same order of operations as the plugin's own Python (built with `-ffp-contract=off`), so the scene is the same
byte for byte. `render_cache.cpp` reads evaluated geometry from Modo's render cache.
`mesh_reader.cpp`, added in 0.3.50.1, hands a whole mesh to the plugin in one call
(`MR_mesh_file`), which is how meshes of 5,000 polygons or more are read; the plugin falls back
to reading a polygon at a time where the adapter is missing or older. A mesh of 3,000 points or more is read by several
threads (`MR_mesh_read`, `MR_mesh_threads`), each with accessors of its own and made known to Modo by the SDK's thread
service (`InitThread`, `CleanupThread`), kept through a reading of the whole scene. Those threads are `crew.h`'s;
`mesh_digest.cpp` reads a scene's meshes with them several at a time (`MR_mesh_digests`), each mesh by one, and so does
`scene_meshes.cpp` (`MR_scene_meshes`; a mesh that is most of the scene by all), which cuts them into triangles as Modo's
render cache does on one thread
([How it works](../docs/HOW_IT_WORKS.md), "Plain meshes: read from themselves"). `smoothing.h` works out the normals of a mesh
smoothed as Modo does by default, on those threads too; `tools/probe_cl_own_normals.py` holds them against Modo's in Modo, for scenes
on disk and for meshes and Shader Trees it makes itself. `tools/probe_cl_straight.py` checks its
surfaces against the render cache's in Modo, triangle by triangle, those of edited meshes too, and
`tools/probe_cl_edit_places.py` where everything stands after an edit or a move. Build it with
`tools/build_modo_bridge.py`; the script uses the project's GCC toolchain and writes
`MoonRayGeometry.lx` with source-version and binary hashes into `build/modo-bridge`, or the
folder given with `--output-dir` (the 0.3.50.1 release used `build/modo-geometry-fast`).
`tools/probe_mesh_reader.py` checks in Modo that the two ways of reading give the same mesh.
`smooth_split.cpp` (`MR_smooth_split`, added for 0.5.6.3) splits a displaced polygon cage onto Modo's Smooth Positions
surface for every engine, as `moonray_modo/smooth_positions.py` does in Python where the adapter is older.

`surface_list.cpp` (`MR_surface_list`) lists the surfaces Modo's render cache would, from a scene's items, the tags of its
meshes' polygons and its Shader Tree, where all of its meshes were read straight; it says why where it cannot.
`tools/probe_cl_surface_list.py` holds its list against the cache's in Modo, field by field, for scenes on disk and for ones it
makes itself (`PROBE_MADE=1`) of what is awkward. `hidden.h` tells the polygons Modo leaves out of a render.

`places.cpp` (`MR_item_places`) says where many items stand at one moment, by one reading of the scene, for the steps of a drag
(`moonray_modo/places.py`). `tools/probe_cl_places.py` holds it against Modo's own Python, to the last bit.

`skin.cpp` (`MR_skin`, `MR_skin_points`) works out the points of a mesh that joints bend, for the steps of a joint pulled while a preview follows
(`moonray_modo/skins.py`). Asked for the bent mesh, Modo evaluates it on its own thread there and then, 50 to 60 ms for a dragon of 80,000 points, which
its own view never asks of it; where the joints stand is 1 ms. Each point goes with the weighted mean of its joints' moves from the setup to now. Taken
so are meshes whose every deformer is a General Influence by a weight map, all in one normalizing folder, none of their settings keyed, as imported
characters are; of any other mesh, and while the setup is being edited, Modo is asked as before. A skin is used only once it has given back Modo's own
points, and is held against them again at each release. `MOONRAY_MODO_SKINS=0`: Modo is always asked. `MR_skins_points` gives those of several meshes in one
call, each joint asked for once whichever of them it bends, and in the steps of one pull after its first the joints that it moves alone
([rhea/DESIGN.md](../rhea/DESIGN.md), 77).

Modo's own view draws the bent mesh anew at each step of a hand in it, half a second for that dragon with no preview open (2027-01-01): bending it is
a twentieth of that, the rest are the view's buffers ([rhea/DESIGN.md](../rhea/DESIGN.md), 76), which leaves a preview no room to follow. Its preference *Defer Meshop
Evaluation* (`defeval.deferDeformers`) puts that off until the release, and the kit switches it on for such a pull (`moonray_modo/deferred_meshops.py`): the
view moves the joints alone meanwhile, and the preview shows the skin. *Defer Smoothing During Interaction* beside it changes nothing of it.

`doorman.cpp` (`MR_doorman`) lets a listener of the kit's in to Modo through a door that hands on what it asked for and nothing else (`moonray_modo/quit_release.py`,
`listen` and `doors`). Modo tells each of its listeners of every channel of every item that changes and of every command that is run. The kit's are Python, a
dozen of them, and most wait for one kind of item or two commands: they cost Modo 25 to 40 ms at each step of 400 items moved, in any scene, with no preview open.
`tools/probe_cl_doors.py` holds what a door hands on against what Modo tells a listener itself, event by event. `MOONRAY_MODO_DOORS=0`: Modo tells them all, as before.

`MR_mesh_lines` (`mesh_reader.cpp`) says whether a mesh has anything but surface polygons, without its being read. `subdivision_creases.cpp` stays on Modo's
own thread: points and polygons may be read by several at once, each with accessors of its own, but edges asked for by their points end Modo so. It asks
first whether the map of weights holds anything, which most do not.

`constant_maps.cpp` (`MR_folded`) works out the maps of a material that come to one colour everywhere, as a scene is written, and `MR_pack_mesh`
(`triangulate.cpp`) cuts a polygon mesh into triangles and lays it out as MoonLightIPR is handed it, on several threads. `moonray_modo/constant_maps.py` and
`moonlightipr_scene.mesh_payload` do the same in Python where the adapter is older or leaves something to them; `tests/test_written_natively.py` holds both
ways against each other, to the letter and to the byte.

`pick.cpp` answers a click in the preview: the nearest surface under the pointer (`MR_pick`) and the outline of its mesh
(`MR_outline`), every triangle tried on all of the machine's threads, nothing worked out beforehand and nothing kept. A hull of
2.5 million polygons: 0.03 s and 0.1 s beside a render, where Python took 15 s for its first click and drew no outline.

`dots.cpp` works out the pictures in the preview's Diagnostics, a dot at a time: the noise and samples of a render, the part of
its light that came some way, and their colours. The Python that did it stands in where there is no adapter, for coarser pictures.
`readings.cpp` (`MR_render_dots`) makes the numbers behind the noise and samples out of the two OpenEXR files MoonRay writes of a
render, on several threads; the kit's image tool does it for files of another kind. XPU2 makes the same numbers itself as a render
ends (`xpu2/interactive/readings_core.h`, which both are built with).

`read_ahead.cpp` (`MR_read_ahead`) reads what a renderer's start on a scene waits for into Windows' memory before it asks: of each
texture the sizes realtime uses, of the graphics driver's program cache the programs used lately, any other file whole
([How it works](../docs/HOW_IT_WORKS.md), "While Modo opens a scene"). Here and not in Python, whose lock Modo's thread holds up to a
tenth of a second at a time while it opens a scene. `tests/test_read_ahead.py` builds it by itself.

`guard.cpp` makes the calls that evaluate a scene within a quiet command of the adapter's own, `moonray.adapter.call`: Modo leaves
such a call by a long jump where something in the scene cannot be evaluated, and takes it up around a command. Without it the
jump went over Python as well, and Modo ended ([How it works](../docs/HOW_IT_WORKS.md), "What Modo gives up on"). What stands
between `modo::within` and the call left has no destructor run: keep what must be put right outside of it.

`render_cache.cpp` hands evaluated geometry over in two files (`MR_geometry_snapshot_binary`): a small
JSON text that names the surfaces and their segments, and the segments' long rows of numbers as they
are, 32-bit floats and whole numbers, which the text points into. Written out as text the rows were
nine tenths of what a reading took. The older `MR_geometry_snapshot_file`, all text, is kept; the
plugin uses it where the adapter has no other. `tools/probe_geometry_cache.py` times both in Modo and
checks that they give the same. A render cache kept between readings was tried and given up: it ran a
moment behind each edit and failed just after a mesh changed shape, and making one anew costs Modo
only a few thousandths of a second.

The user supplied `lxsdk_661446.zip` (SHA-256
`bacdd6db4300766e8c76b714332d7fa0ae32e51eb8b825d2f460085577a687d2`). Extract it to
`upstream/modo-sdk-661446/LXSDK_661446`, with `include` and `common` immediately underneath.
Its version header identifies build 661446, dated 2022-04-25. The SDK archive and extracted
headers are not committed to this repository. The linked SDK common code is covered by
`SDK-NOTICE.txt`.

## The PView adapter is gone

An earlier adapter, `MoonRayPreview.lx`, registered MoonRay as an external renderer for Modo's
native PView. Registration and lifecycle checks passed, but PView stayed black although valid
pixels reached its display texture. Modo cannot host an external renderer in its native PView,
so that adapter, its Python controller and its probes were removed in 0.3.50. The preview is the
Qt view described in [CUSTOM_VIEW.md](../docs/CUSTOM_VIEW.md).
