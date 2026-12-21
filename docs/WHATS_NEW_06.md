# What's new in 0.6, the Pre-Production Checks update

0.6 is about **every setting working in every engine**, checked by Parameter Soak Testing in three parts. An **End-to-End Property Wiring Audit** changed each property the plugin exposes, each procedural texture channel, each MoonShine graph connection and each compositor node's settings and inputs, and traced it into MoonRay, XPU2 and MoonLightIPR. **Exhaustive Matrix / Combinatorial Testing** changed each procedural setting alone and with each setting it may wait on, against Modo's own pictures across its range. A **Differential Rendering Regression Suite** rendered scenes (materials, lights, cameras, render settings, geometry, animation, outputs, Source Overrides, Processing textures) in all three engines and judged them against each other, and against Modo's own render where Modo draws the same thing. What the checks found is fixed below. The full record, with what is still open, is in [Parameter Soak Test results](PARAMETER_SOAK_RESULTS.md).

**License change:** from 0.6, MoonRay for Modo, with MoonLightIPR, XPU2, XPU2 Rhea and Rhizome, is under the **Apache License 2.0** (it was MIT), the license MoonRay itself uses. Releases up to 0.5.7.1 stay under MIT. See LICENSE and NOTICE.

## New in 0.6.4

Install the new kit and runtime together, then choose **Compile XPU2 Shaders** once (MoonRay > XPU2): XPU2's graphics card programs changed.

- **A smaller runtime download:** the faster AVX2 build of MoonRay used the same libraries and helper programs as the AVX build, and the runtime ZIP held them twice. It now holds them once, about 160 MB less to download; the kit copies them beside the AVX2 build the first time it renders with it, a second or two, once. Installed, the runtime takes the same room as before.
- **XPU2 renders scenes that name no camera:** a scene that does not say which camera and layer it renders through (as MoonRay's example scenes do not) now renders in XPU2 through its first camera and first layer, as MoonRay chooses them. XPU2 handed such a scene to MoonRay, its log saying "Perspective camera required" though the camera was one. Scenes saved from Modo always name them.
- **OpenImageIO without FFmpeg:** OpenImageIO, which MoonRay, XPU2 and the kit's image tools read and write pictures and textures with, is now built for the plugin from the same version's source, with FFmpeg and OpenCV left out. It loaded them only to read movie files, which the plugin never reads, and FFmpeg as it was built is under the GNU GPL. The runtime holds 89 fewer libraries (FFmpeg, GStreamer, OpenCV's and their own: audio codecs, network streaming, even a speech recogniser), about 300 MB less installed and some 80 MB less to download, and MoonRay and XPU2 no longer load them each time they start. Every image format reads and writes as before, and textures convert the same; a movie file (.mp4, .mov) can no longer be read as a picture.
- **The runtime's libraries are credited one by one:** the third-party notices (THIRD_PARTY.txt) now list every open-source library the runtime ships (123 of them, from OpenImageIO, Embree and Open Image Denoise to zlib) with its version, license, home page and files, which of them are under the GNU GPL, and where their sources are published.
- **Render Animation has a progress window you can cancel from:** while an animation renders (MoonRay, XPU2 or MoonLightIPR), a window beside Modo shows the frame being rendered and how many are done, the frame's own progress, the time taken and about how long is left, and the output folder (Open Folder). Cancel stops it at once, after asking: the frames finished are kept, and Render missing frames takes it up from there. Stop After This Frame lets the frame being rendered finish first. The window closes when the animation is done, and says why where it fails.
- **Save Image saves JPEG, and asks about a PNG's alpha:** the preview window's Save Image (right-click the picture) now saves a JPEG as well as a PNG. Saving the beauty as a PNG asks whether to embed its alpha: Straight (the colour kept whole and the background transparent, with clean edges, as Photoshop and web pages show a PNG), Premultiplied (the colour multiplied by the alpha, black where nothing was rendered, for compositing applications that expect it) or No alpha (the picture as the preview shows it, the environment in it). It remembers your answer for the next save. This works in MoonLightIPR too, which before saved only the picture as shown.
- **Invert on a presence image works in MoonLightIPR:** an image wired to a material's presence in MoonShine with its Invert ticked looked the same in MoonLightIPR as with it off, so pressing Invert seemed to do nothing, where MoonRay and XPU2 turned the cut-out over. MoonLightIPR now follows it. And with Follow drags on, an edit to a material's graph made while the mouse button was still down (Invert clicked on an image node, for example) was never rendered at all: MoonLightIPR now renders it once the button is let go.
- **Invert in a material's Properties:** each input that takes an image now has an Invert checkbox under it, both in a MoonRay material's own Properties and in the MoonRay parameters of a Modo Material. It is the image node's own Invert in MoonShine: ticking it in either place shows in the other. It is greyed where no image is on the input.
- **No light rim round soft edges in pictures saved with alpha:** where depth of field softened an edge in front of a light the camera sees, such as an area light behind the subject, a picture saved with straight or premultiplied alpha had a light rim round it over a new background, in every engine. The alpha left such lights out, but only the environment was taken out with it. Lights the camera sees past every surface are now part of the Environment background, so they come out cleanly with the sky.
- **Render Animation's window can be closed when it is over:** once every frame is rendered it says so, and its Cancel becomes OK; canceled, it says how many frames were kept, and its button becomes Close.
- **Render Animation asks before overwriting:** with frames of the same name already in the folder (and Render missing frames off), it asks to Overwrite them or Cancel, where before it refused. Overwritten frames go to the Recycle Bin.
- **A MoonRay XPU render stopped part way keeps its alpha:** stopped by hand or by Smart Render, a MoonRay XPU preview kept only its beauty and the denoiser's guides, so Save Image and Export AOVs had no alpha to save with it (XPU2, which finishes its picture on Stop, had). It now keeps its Alpha and Environment background too, where the render makes them, and Save Image asks about the PNG's alpha as it does for a finished render.
- **Smart Render and Safe Denoising stay out of quick previews:** neither applies to MoonRay LS or to RT with MoonRay on the standard XPU any more: RT could be stopped by Smart Render or save its picture for Safe Denoising as it went. In the picture's right-click menu both are greyed there, saying why, and the foot of the picture no longer names them.
- **Safe Denoising is On or Off in the picture's menu:** the right-click menu no longer picks a denoiser for it: Safe Denoising denoises with the Denoiser chosen in Render Settings. With that set to Off, On is greyed and says to choose one first.
- **The preview keeps its engine when you switch workspaces:** switching to another workspace and back made the preview window anew on MoonRay, even with MoonLightIPR chosen. It now opens on the engine you last chose in that Modo session (a new session still opens on the engine named in Preferences). Realtime is not switched on by it: that is still the RT button's.
- **The preview follows Hide and Unhide:** hiding items (Hide Selected, Hide Unselected, Invert Hidden) or showing them again (Unhide) changes no setting Modo tells of, so the preview did not notice: shown again, meshes could stay out of it, even with RT restarted, until a mesh's Render was switched. Each of those commands now makes the preview read the scene again. With Surfaces set to Modo evaluated geometry, hidden items are left out as in Modo's own renders.
- **XPU2 keeps heavier scenes:** the room XPU2 keeps free for Windows, Modo and the graphics card when it prepares a scene's geometry is 6 GB on a 64 GB machine, where it was 14.4 GB beyond everything already in use: a scene that fit easily in the RAM free could go to MoonRay XPU on pressing Render ("Prepared geometry budget ... of 256 MB").
- **XPU2 writes its files with room to spare:** a render that ended at XPU2's memory ceiling could have its OpenEXR files refused memory as they were written, leaving the beauty corrupt and denoising failing on it. While files are written the ceiling now rises by the RAM the machine has free, less a reserve for Windows and Modo, and goes back after; a file that still cannot be written is reported, not passed on corrupt.
- **Presets for the atmospherics:** dwFogVolume, dwIceCloud, dwIridescentCloud and dwRainVolume have a Preset popup at the head of their settings, as dwOcean has: Thick Fog, Morning Fog, Glory and Fogbow, Mist, Desert Dust, Wildfire Smoke, Sea Haze and Smog; 22 Degree Halo, Sundogs, Sun Pillar, Tangent Arcs, Halo Display and Thick Cirrus; Iridescent Edges, Iridescent Patches, Lenticular, Thin Veil and Pileus Cap; Light Shower, Moderate Rain, Heavy Downpour, Distant Shower, Supernumerary Bows, Drizzle and Fogbow. Each sets what the phenomenon is made of (droplet or crystal sizes and shapes, how they fall, visibility, rain rate) in one undo; where the item stands, its size, sun, Infinite Depth and Feather are left as they are. The popup shows Custom once a setting is changed.
- **The denoiser keeps metallic flakes and more fur detail by default:** in new scenes, and scenes that never set them, Keep Metallic Flakes is on (it only acts where a material has Glitter) and Keep Fine Detail is More, half of the strands' rendered detail put back over the denoised fur. Scenes that set either keep their choice.
- **Important Parts First greys out under Linux XPU scheduling:** with XPU scheduling set to Linux in the Preferences, MoonRay XPU renders in MoonRay's own tile order and does not use Important Parts First, so the setting is greyed in XPU or Auto mode. Under Windows scheduling, or in Vector or Scalar mode, it can be turned on.
- **Infinite Depth stays behind the sea:** a dwFogVolume, dwIceCloud or dwRainVolume with Infinite Depth is part of the sky, so whatever stands in front of it hides it, an infinite dwOcean included. Its glory, fogbow, halo or rainbow was drawn over the water, at full strength, wherever the sea lay inside or beyond the curtain's box. In MoonRay, XPU2 and MoonLightIPR alike.
- **The kit's own MoonRay items start with \* in the menu:** in Add MoonRay Item, dwBackplate, dwTiltShiftCamera, dwOcean, dwRainVolume, dwFogVolume, dwIceCloud and dwIridescentCloud read \*dwOcean and so on: they are proposals written for this kit, not DreamWorks' own MoonRay classes. Their tooltips say so.
- **dwIridescentCloud shows a VDB file you choose:** picking its file sets Shape to VDB File and sizes the cloud to about a kilometre across, unless you have sized it yourself. A cloud made as built-in patches stayed at the size of the file's own units, a few metres of cloud kilometres away, and seemed not to render.
- **dwFogVolume has no Hide Droplets:** a fog's glory, corona, fogbow and haze are its droplets' own light, so hiding the droplets hid them too. A fog now always renders with them; dwRainVolume keeps the setting.
- **XPU scheduling, Windows or Linux:** System > Preferences > MoonRay > XPU > XPU scheduling chooses how MoonRay XPU lays out its work. Windows, the default, groups the small tiles by Bucket Size and follows Important Parts First; Linux uses MoonRay's own tile order. The choice is kept on each computer. Render Settings > System > Bucket Order has a new Auto, the order that suits the scheduling chosen, and Source Overrides > Linux XPU preview updates sets how often the preview updates with Linux scheduling.
- **XPU2 renders 16 samples a pixel by default again:** Render Settings' Generation Samples starts at 16, as it did before XPU2 used OpenQMC sampling. With OpenQMC, 8 were as clean as 16 in about half the time; without it, 8 were noisier. A scene that set its own Generation Samples keeps them.
- **Render Animation with MoonLightIPR and a Denoiser finishes again:** with the preview window on MoonLightIPR and a Denoiser chosen in Render Settings, Render Animation stopped at the first frame ("MoonLightIPR sent no denoised picture"). Each frame and its denoised picture are written again, whichever engine the preview is on.
- **MoonRay and XPU2 for AVX2 processors:** both now come in two builds, one for processors with AVX2 and one for older ones with AVX alone. AVX, which runs on every processor, is the default: choose AVX2 in System > Preferences > MoonRay > Processor > CPU instruction set to use it on a processor that has it, and it is kept for you. Where the processor lacks AVX2 or the AVX2 build does not start, the kit goes back to the AVX build by itself, XPU2 staying the engine; choose AVX2 again to retry. The graphics card and device settings stay as they are. Package for Render packs both: its render.bat uses the AVX2 build on a computer that has it, and goes back to the AVX build by itself where the AVX2 one does not start. It now also stops where MoonRay crashes, which it used to pass over.
- **MoonRay XPU previews fill in cleanly on Windows:** with MoonRay XPU (the processor and the graphics card together), the preview fills in in MoonRay's own tile order and passes, and no small tile shows part of its light before the rest has come: each keeps its last whole picture until its work is done. This holds in realtime too. Show Buckets and Show Worker Tiles draw the tiles being worked on as thin blue outlines that fade in and out. The finished frame and the EXRs saved are as before.
- **XPU2's OpenQMC sampling removed:** the preference (Preferences > MoonRay Source Overrides > OpenQMC sampling) and its code are gone. Measured against converged references it made no difference to XPU2's noise, and it has been off by default since 0.6.3.4.1. MoonLightIPR keeps its own OpenQMC sampling. Choose **Compile XPU2 Shaders** once after updating.
- **MoonLightIPR follows drags about twice as smoothly:** with Follow drags on (Preview Preferences), a drag shows about 9 to 10 pictures a second where it showed about 5: each step is shaded as a material preview while the camera moves, its picture drawn by the session itself, and the next step packed while the one before renders.
- **XPU2 RT (Rhea) shows reflections for the view you are looking from:** glossy surfaces reflect the environment as seen from the camera's new place, not as the cache saw them from another angle, on by default. The frame at rest finishes with XPU2's own picture, and Rhea's status counts only what its cache knows.
- **Replicators stay light with Modo's light links:** a scene with light links no longer writes every replicator copy as a mesh of its own, so a replicator of thousands of copies stays in XPU2 (one scene went from 1.56 GB of geometry to 10.7 MB). Copies whose textures are projected in the object's own space stay instances too.
- **XPU2 takes as much geometry as the graphics card holds:** its vertex and triangle limit follows the card's memory (about 70 million each on a 24 GB card) instead of a fixed 16 million, and where a scene still goes over, the message says by how much.
- **Fur grows 17 to 29 times faster, and only as much as the computer can render:** Modo's Fur material is grown on every processor core, so four million curly, clumped fibres take about 2 seconds where they took 38, with less memory. Where a Fur material asks for more fibres than the computer's free memory can render, the plugin grows as many as fit and says so in the notices ("Modo would grow N fibres; M are grown, the most this computer's memory renders"), instead of running the computer out of memory. Fur now falls in a different random arrangement than in earlier versions: the same amount, length and look, with each fibre in a new place.
- **Camera navigation in the preview window:** with RT on and Options > Camera Navigation in RT ticked, Alt-drag in the picture to tumble the camera around the selection, Alt+Shift to pan, Alt+Ctrl to dolly, as in a Modo viewport. Each move can be undone. A click in the picture selects the mesh under it, Shift-click adds it to the selection and Ctrl-click takes it out, as in a Modo viewport; the mesh clicked shows a thin orange outline that fades in and out. The pointer shows a pointing hand while you click, and the grabbing hand once you drag the picture. **Shift+A** fits the view to what is selected, as in a Modo viewport (the picture takes the keyboard when the pointer is over it). Navigating with XPU2 RT (Rhea) through a MoonRay camera chosen in the preview's camera list now follows the mouse as it does through the render camera, about as smoothly as MoonLightIPR: before, XPU2 rendered every step whole and the picture did not move until the mouse was let go. Each step of an XPU2 RT drag also holds Modo up less.
- **The preview window has its own camera:** its camera list picks the camera this preview looks through, the render camera or any other, without changing the scene's render camera, Render to a File or Render Animation. Camera navigation moves that camera.
- **Render Animation chooses its camera:** Render through renders every frame through the camera you pick, or through the render camera (and a Camera Sequence's cameras) as before; its camera line shows what that camera has on.
- **Transparent backgrounds without a black halo in Photoshop:** an OpenEXR render with alpha (Render, Render Animation with Keep environment background off, and MoonLightIPR's saved frames) now keeps the beauty's and the denoised beauty's colour as rendered, with their alpha making the background transparent, as Octane saves them. Opened in Photoshop, the background is transparent and soft edges are clean; before, the sky was taken out of the colour, the background was black, and edges laid over another picture showed a dark halo. Render Animation and Export AOVs now ask how to save it, with a new **OpenEXR alpha** choice: **Straight** for Photoshop (as Octane saves it), or **Premultiplied** for After Effects and Nuke, which read OpenEXR that way. Each window remembers the last choice, and opens on Straight the first time. Render, which has no such choice, saves Straight. The MoonRay Source Override **Premultiplied OpenEXR alpha**, which decided it before (it was on by default), is gone: the choice is made where you save.
- **Spinning wheels blur along their arc:** a part that turns while the shutter is open (a wheel, a propeller) now blurs around the circle it turns on, about the axis it really turns around, so a tyre's lettering smears into a ring at slow shutters and stays a short curved streak at fast ones. Before, MoonRay moved each point in a straight line across the shutter, so a fast wheel shrank toward its middle and its edge smeared, and with MoonRay's own rotation blur a rim modelled away from the axle flew off to one side. Motion blur with Evaluated geometry also no longer lands half a shutter early. Each camera's MoonRay tab has Rotation Motion Blur (on) and Rotation Motion Keys (16), the steps XPU2 sets a turning part at; two MoonRay Source Overrides, Rotation blur about the turn's axis and Rotation motion keys (MoonRay XPU, which otherwise uses its own 64), are on by default.
- **Focus shows the distance as you hover:** with the preview window's Focus tool armed, the distance to the surface under the pointer shows beside it as it moves, before you click. Picking a point (Focus, Focus Here, Select Mesh Here, Select Material Here) is also far quicker on heavy scenes: a million-triangle mesh answers in a few milliseconds where it took a second and a half, a scene of many CAD parts in about 6 milliseconds where it took up to half a second, and a pick right after the camera moves no longer reads the whole scene again first (it took 3 seconds on a 400,000-face scene). A pick also looks through the camera the picture shows: after Camera Navigation moved it, or with another camera chosen in the preview's camera list, it picked through the camera as it was when the scene was last read.
- **Package for Render:** MoonRay > Package for Render... writes the scene, or a range of its frames, into one folder to hand to someone else to render: as RDLA, RDLB or both, every file it reads (textures and UDIM tiles, fur, render boolean grids, volumes, light profiles) copied beside it and named by paths relative to the folder, a render.bat that renders it there with the Source Overrides as Modo sets them, and the MoonRay runtime too if you like. Check shows the flight check first: what goes in, how big it is, and anything missing. It replaces Package Render Scene and Package Animation: Current frame packs the frame you are on, and Frames packs a range with a step; render.bat skips frames already rendered, so a stopped render picks up where it left off.
- **Render Animation starts on the preview's engine:** its Engine opens set to what the preview window renders with (MoonRay as XPU2 or XPU, or MoonLightIPR), whatever the last animation used; pick another there if you want.
- **Double Sided as in Modo, if you want it:** Render Settings > Global Switches > Double Sided Always is on by default, so every face is seen from both sides as before. Turn it off and each material's Double Sided decides, in MoonRay, XPU2 and MoonLightIPR, as in Modo's own render: a face turned away from the camera is drawn only where its material is Double Sided, and casts its shadow either way.
- **XPU2 takes scenes up to 100 km across:** a large ocean or ground plane no longer sends the preview to MoonRay XPU ("Transformed vertex bound"); the limit was 10 km.
- **Fog and ice clouds around the camera show in MoonLightIPR:** a camera standing inside a fog's box saw none of it.
- **A missing picture looks the same in MoonLightIPR as in MoonRay:** where a node graph's image file is not on this computer, MoonLightIPR now shows the image node's Default (black unless you set it), as MoonRay and XPU2 do, instead of the material's own colour. A scene opened away from its textures no longer looks different from one engine to the next.
- **The preview no longer stops with "Access is denied"** during an XPU2 RT drag: a settings file the session was reading at that moment is now waited for.
- **Switching scenes no longer stops the preview:** opening another scene with RT on could end MoonLightIPR a few seconds later ("MoonLightIPR exited (0x0000F291)"), and MoonRay's and XPU2's session could stop the same way.
- **MoonRay > Reset Preview Window:** puts the preview window's settings back to their defaults, after saving them to a backup file, for a window stuck in a state it cannot show.
- **Clear Caches (Keep Shaders) and Clear All Caches,** in System > Preferences > MoonRay > Caches: the first empties every cache the kit keeps, the compiled GPU programs kept; the second clears those too (XPU2 then needs Compile XPU2 Shaders again).
- **Bake Selected Mesh to Texture: Include rounded edges,** to bake the rounding of the mesh's edges into the picture as the render shows it, or leave it out.
- **Render Animation blurs as Render does:** its Include motion blur switch is gone. Each frame has motion blur where Motion Blur is on on the camera rendered through at that frame, so a Camera Sequence can cut between blurred and sharp cameras. Render Settings no longer has a Motion Blur switch of its own, which blurred every camera: the camera decides, and for realtime the preview's Motion Blur in RT. A MoonRay scene brought in that blurs turns its camera's Motion Blur on. The window shows the camera the frames are rendered through, with its motion blur and depth of field, each camera of a Camera Sequence with its frames.
- **Motion Blur in RT** (preview Options menu): realtime's own motion blur switch, on by default. On, RT blurs where the scene asks for it; off, RT shows no motion blur while you work, and renders and animations still blur as the scene and its camera ask.
- **Atmospherics**, a new group under MoonRay > Add MoonRay Item, for the sky's own effects: dwRainVolume moves there, beside three new items.
- **dwFogVolume:** fog or cloud of water droplets, by their size in micrometres and how far you see through it. Seen with the sun behind you, it shows a **glory**, coloured rings around your shadow on the fog; looking toward the sun, a **corona**, coloured rings about the sun; and a white fogbow. It picks or makes its sun when you create it, as dwRainVolume does.

  ![A glory (left): coloured rings about the point opposite the sun in a fog of 10 micrometre droplets; a corona (right): coloured rings about the sun seen through the same fog](images/rain-volume-glory-corona.png)

- **dwIceCloud:** a thin cloud of ice crystals that makes **halos** about the sun: the 22 degree halo, red on its inside with the sky darker within it, and, with compact crystals, the fainter 46 degree halo. Its crystals can be flat plates, compact prisms or long columns. Created, it stands between the camera and the sun, where its halos show.

  ![An ice cloud before the sun: the bright 22 degree halo, red on its inner edge, and the faint 46 degree halo around it](images/ice-cloud-halos.png)

- **dwIridescentCloud:** a cloud whose water droplets grow from small at its edges to larger in its core, so that near the sun its edges show **iridescence**: pastel pinks and greens in bands that follow the cloud's edges, as in a cap cloud over a storm cloud. Its shape is **built-in patches**, thin, broken patches of cloud as altocumulus and lenticular clouds are; a **built-in pileus**, a thin cap draped over a dome, as over a rising storm tower, smooth or, with Softness lowered, heaped in billows the size of Patch Size, its droplets growing in from its edge so that its colours fill the cap in long bands about the sun; or an OpenVDB file of your own (EmberGen, Houdini, Blender). The built-in ones are made for you from their width, thickness, patch size, coverage, softness, stretch and seed. Its droplet sizes at the edge and the core, how deep the core is in metres, and how far you see through it are its own too; made, it starts with built-in patches a kilometre across, asks for its sun and stands toward it. Colours show best in a thin cloud a few degrees beside a sun hidden behind another cloud, or just out of the picture; droplets of 1 to 2 micrometres spread them furthest from the sun.
- **Sundogs and arcs:** dwIceCloud's new Crystal Orientation lets its crystals settle as they fall, as real ones do: flat plates make **sundogs** either side of the sun, the **circumzenithal arc** (a vivid rainbow-coloured smile high above the sun) and the parhelic circle; long columns make the **upper tangent arc** (a gull wing on top of the 22 degree halo) and the supralateral arc. Plates and Columns gives both. Oriented Share sets how many settle, so the 22 degree halo can stay with them, and Wobble how far they tilt: little gives sharp sundogs. The arcs move with the sun's height, as in the sky.

  ![An ice cloud of plates and columns under a sun 15 degrees up: the 22 degree halo with a sundog either side on the white parhelic circle, the upper tangent arc's gull wing on top of the halo, the supralateral arc above, and the rainbow-coloured circumzenithal arc high over the sun](images/ice-cloud-sundogs-arcs.png)

- **Haze:** dwFogVolume's new Particles choice makes it a haze of dust, smoke, sea salt or sulfate instead of water, with particles from 0.02 to 5 micrometres. Its colour comes from the particles themselves: fine smoke reddens the sun and leaves the sky above it blue, for smoky and wildfire sunsets; dust gives a tan, pastel horizon and a wide glow about the sun; smoke and dust also absorb some light, so their haze is darker and browner than sea salt's.
- **Moonbows and lunar coronas:** the sun picker of every atmospheric item now reads Sun or Moon. Pick a dim directional light as the moon, and rain, fog, ice and iridescent clouds show their bows, coronas and halos by moonlight, as faint as that light.
- dwRainVolume's drops can also be as small as cloud droplets (Rain Rate 0), with the same glory and corona.
- Fit to Camera sizes dwFogVolume's and dwIceCloud's curtains too.

Rendered in MoonRay and XPU2, and dwIridescentCloud in MoonLightIPR too.

## New in 0.6.3.4.1

- **Rhea always ends on XPU2's picture:** a tester saw Rhea's first look (Radiance projection, just after switching from XPU2 RT) stay on screen while XPU2's frame finished underneath, until the camera moved. The frame now always ends on XPU2's finished picture, and if Rhea had to step in, the Render Log says why (Report a Problem sends it with the report).
- **Rhea's status tells what it really knows:** "of the view known" counts only what Rhea has learned. Starting cold it said "100% of the view known" from the first second; it now starts at 0% and rises as XPU2 teaches it.
- **The environment never silently lost:** a tester's MoonRay and MoonLightIPR renders went on without their environment light, with no error, after a larger scene had been opened, until Modo was restarted. The renderers kept loaded between previews now start fresh when another scene is rendered, and an environment's picture that cannot be read is made again (or the scene is lit by its average colour); each time, the Render Log says so (Report a Problem sends it).
- **Why an environment is missing, said:** where a scene has an environment and none reaches the renderers, the Render Log says why for each (not render-visible, replaced by a MoonRay environment light, no layer drawn). A MoonRay environment light set to replace Modo's environment no longer leaves the scene with none when its picture is missing: Modo's environment is kept, and the Render Log says so.
- **Modo Dome Lights render:** a Modo Dome Light lights the scene in every engine, beside the environment as in Modo, by its colour and strength, and by its picture where it has one (an Image Map of Light Color on it, laid Spherical). It was skipped ("Skipped unsupported light").
- **An HDRI's bright sun no longer speckles the picture:** an environment or Dome Light picture laid by any projection but plain Spherical along Y is shrunk into the environment's composed map, and around a very bright sun the shrinking rang below zero. MoonRay drew it as black and white speckles, XPU2 rendered the scene darker and MoonLightIPR brighter. It is now clamped at zero, and the three engines agree.
- **MoonLightIPR's background gradient smooth beside a picture:** with an environment picture or a textured Dome Light, a gradient environment beside it showed bands in MoonLightIPR. It is smooth again.

## New in 0.6.3.4

- **The rainbow in the right place in every engine:** with the camera turned away from the scene's axes, XPU2 and MoonRay's final renders drew a Rain Volume's curtain, and its rainbow, off to one side (as far as the camera was turned), and a feathered curtain faded in the wrong place. All three engines now draw it where MoonLightIPR does.
- **Fit to Camera**, under dwRainVolume's curtain size: one click sizes the curtain to fill the render camera's frame and centres it in the view, keeping its distance, depth and facing. The bows stay where they are in the sky; the curtain now shows them across the whole frame, with Feather fading out at its edges.
- **Mesh Lights of any size:** a Modo Mesh Light whose Prototype had more than 200,000 polygons gave no light at all. It now lights however many polygons it has, and its shape goes to MoonRay and XPU2 as compactly as any mesh. Past 500,000 polygons, the preview's status bar names the mesh light, since a shape that heavy slows the preview down.
- **MoonRay Mesh Lights shine from their Prototype:** a Modo Mesh Light made a MoonRay MeshLight with no mesh named as its Geometry gave no light at all, in any engine. It now shines from its Modo Prototype, by its MoonRay Intensity and Color.
- **Shown again, rendered again:** meshes hidden with their group (H) and then shown again stayed out of the preview, in every engine, until a mesh's Render setting was switched. They now come back as soon as they are shown.
- **Camera drags keep up in XPU2 RT on heavy scenes:** dragging the render camera in a scene of a million polygons no longer stalls Modo as the drag begins, and the preview now follows the drag with five to ten pictures a second, where it had shown nothing until the mouse was let go. Moving the camera item itself (with the Move tool, or a rig that carries it) is now as quick as navigating a viewport that looks through it. Letting go no longer holds Modo for seconds before the next drag can begin (8 seconds on a scene with a heavy Mesh Light), so you can go straight from orbiting to panning.
- **MoonLightIPR refines after a drag again:** with Follow drags on, letting go sometimes left the picture at its first samples (or refined it only after starting over); it now refines to the end every time.
- **Hold at first samples** (Preview Preferences, MoonLightIPR, off by default): realtime shows each change at its first samples and holds the picture there; Alt-click the picture, in the preview or in Modo's 3D view, to refine it.
- **MoonLightIPR reads the scene once:** it no longer reads the whole scene from Modo again when the camera comes close to a texture set to On demand (normal and bump maps start so), when RT is switched on again, or when the Texture Manager is opened; on a detailed car each held Modo about 3 seconds, and seemed to come at random during large orbits. Nor does it start its picture over several times as a change settles.
- **MoonLightIPR shows Mesh Lights of any size:** a Mesh Light past 50,000 triangles gave no light in MoonLightIPR; it now lights however many it has, as in the other engines. A heavy Mesh Light's shape is also read and measured many times faster, in every engine.
- **Report a Problem**, in the MoonRay menu, the preview's menu and its Render Log window, and as a Report... button beside Notices when a render fails: it gathers why the render failed, your setup and the end of the Render Log and the Terminal into a report you can read and change, then opens a new issue on the project's GitHub page in your browser, filled in, for you to send from your own account. Your user name, computer name and home folder are taken out of it.
- **Invert is a checkbox** on the Image and Environment Image nodes in the node editor, in place of an Off/On list.
- **DwaBaseMaterial starts at Roughness 0.5** again, MoonRay's own default; Refractive and the other materials still start smooth, at 0.
- **XPU2 takes a Volume Quality of 0** as MoonRay does (its coarsest steps), where the scene was handed to MoonRay XPU ("Invalid volume quality").
- **XPU2's shaders kept apart:** XPU2 keeps its compiled shaders in a cache of its own, so other programs that use the graphics card no longer push them out ("OptiX's shader cache no longer holds XPU2's GPU programs", and an hour's compile again). Compile XPU2 Shaders once after updating.

Install the new kit and runtime together, then choose **Compile XPU2 Shaders** once (MoonRay > XPU2): XPU2's programs changed for the rainbow, and its shaders now live in a cache of their own.

## New in 0.6.3.3

- **Sharp Render Boolean cuts:** where a Sphere, Cube, Cylinder or Cone Render Boolean cuts a mesh open, the cut face now follows the mesh exactly: thin walls, ribs, steps and corners stay sharp instead of looking rounded, like a subdivided surface. Where cut parts overlap (a cable modelled through its seal), the smaller part's cut face fills the overlap, with no flicker between the two; **Reverse Mesh Priority** on the Render Boolean gives it to the larger.

  ![The same section cut before (left: ribs and steps rounded off) and now (right: sharp)](images/render-booleans-exact-cut.png)
  <p align="right"><i>The same section cut in 0.6.3.2 (left: ribs and steps rounded off) and now (right)</i></p>

- **Render Booleans and rounded edges update fast:** hiding, showing or editing parts no longer works out every cut and every rounded edge again; only what changed is. Moving a Render Boolean, or a part it cuts, recuts only what moved, in a fraction of a second on complex CAD parts where it took seconds, and XPU2 takes the move as a change to the scene instead of loading it all again. MoonLightIPR follows a drag of one live; MoonRay and XPU2's realtime update when you let go.
- **XPU2 shows heavy scenes sooner:** a scene with heavy subdivision or displacement shows its first picture within seconds, in realtime and in renders and animations too, and goes on to full detail without starting again.
- **dwOcean presets:** a Preset popup at the top of the Ocean settings starts a sea from Calm, Light Breeze, Open Sea, Rough Sea, Storm, Long Swell, Lake or Tropical Lagoon: the wind, waves, swell, foam, colours and roughness set at once, ready to change. Ctrl+Z undoes it.

  ![The eight dwOcean presets, from Calm to Storm, a long swell, a lake and a tropical lagoon](images/dwocean-presets.png)
  <p align="right"><i>dwOcean's eight presets, each as it starts</i></p>

- **Rounded Edge Width in your units:** the width shows in millimetres, centimetres, metres, inches, microns or feet, chosen per object with Width Unit. Type a number in Modo's Default Unit, or a number with its own unit (5 mm, 0.2 in): Width Unit turns to the unit you typed in.
- **Preview fits its window:** Preview Preferences > Realtime preview resolution > Fit to window (the default where none was chosen) renders the realtime preview as large as the preview window shows it, never larger than the render, and again when the window is made larger or smaller: a 5K scene no longer needs its preview size tuned by hand.
- **Convert the selection to MoonShine:** right-click a material or a material group in the Shader Tree > Convert to MoonShine Network, or MoonRay > Shader Tree -> MoonShine (Selected): only the materials selected, or every material in a selected group, are converted; the rest of the Shader Tree stays as it is, and the material's properties show the result at once.
- **Fixes:** Select Mesh Here picks the right part through an orthographic camera (it took the ground) and through Render Booleans' cuts; a Render Boolean dragged with realtime on no longer stops the preview ("Render unavailable"); in XPU2 a part moved under a Render Boolean is cut where it now stands, and a Render Boolean that only grazes a part no longer leaves the scene to MoonRay; material names with accented letters (Glänzend) no longer stop Evaluated geometry from being read.

Install the new kit and runtime together. Coming from 0.6.3.2, XPU2's shaders need no compiling again; from an earlier release, choose **Compile XPU2 Shaders** once more (MoonRay > XPU2).

## New in 0.6.3.2

- **Rounded Edge Overhaul:** an object's rounded edges are now drawn in its shading, in every engine, for CAD models above all: each edge catches the light as a fillet does and a corner as a ball, lights past the edge reach it and its reflections wrap around it, while the mesh, its textures and its outline stay as modelled. Gone are the dark bands along rounded edges (in MoonRay's graphics card mode, XPU, along every one), and the notches and streaks at the tight corners of n-gons, where the rounding is wider than their little edges. MoonRay renders rounded edges in XPU mode as on the processor.

  ![A cube rounded by its MoonRay tab beside a cube modelled with rounded edges, under a low sun](images/rounded-edges-shading-vs-real.jpg)
  <p align="right"><i>Rounded Edge Width on the MoonRay tab (left) and a mesh modelled with fillets (right)</i></p>

  ![A block whose caps are n-gons with tiny rounded corners: rounded, and sharp](images/rounded-edges-ngons.jpg)
  <p align="right"><i>n-gon caps with corners tighter than the rounding: rounded (left), sharp (right)</i></p>

- **Transfer Modo Rounded Edges Values to MoonRay Meshes** (MoonRay menu): Modo's Rounded Edge Width, Angle and Same Surface Only, set on materials, written to the MoonRay tab of every mesh they are on, or taken off the MoonRay tab again; for the selected meshes or all of them. A mesh whose materials round differently takes the widest. Modo's materials are left as they are, and Ctrl+Z undoes it.
- **Highlights Only** (Rounded Edges on an object's MoonRay tab): the rounded edges show in the highlights only. Each edge catches the light in its reflections as a fillet does, while its diffuse shading keeps the face's own normal, so the edges never darken toward a face in shadow; for CAD models in studio light. Off, an edge shades as a fillet in light and shade alike.

  ![The same rounded cube with Highlights Only off and on](images/rounded-edges-highlights-only.jpg)
  <p align="right"><i>Highlights Only off (left) and on (right): on, the edges catch the light without darkening toward the shadowed side</i></p>

- **XPU2's final renders always start with the full scene:** the switch Coarse first picture in renders (Preferences > MoonRay > XPU2) is gone. Realtime keeps its quick first picture.
- **Rounded edges come from the MoonRay tab alone:** an object's edges round only where its MoonRay tab's Rounded Edge Width is set. Modo's own Rounded Edge Width on materials is no longer read, so scenes whose materials carry it (often imported ones) no longer round edges that nobody asked for.
- **Car windows and other glass modelled as two surfaces render as glass again**, where they showed as mirrors. The switch **Open sheets refract alike from both sides** (Preferences > MoonRay), new in 0.6.3, is now off by default, for everyone, whatever 0.6.3 had stored: turn it on only for glass made of a single sheet, such as a pane, a leaf or an insect's wing. For one object alone, tick Thin Geometry on its material (MoonShine - Modo Controls) and leave the switch off.
- **Rounded edges need nothing prepared:** nothing is baked or kept in the cache for them, so a scene with many rounding meshes starts at once. The crease where two separate meshes meet is no longer rounded (0.6.3 baked a fillet there); model one where it is wanted.
- **XPU2 holds larger scenes:** big meshes go to the graphics card in pieces, and textures are made smaller only when they are what ran out of room, where XPU2 shrank them four times over and could leave the scene to MoonRay XPU.

Install the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2): XPU2's graphics card programs changed with the rounded edges.

## New in 0.6.3.1

- **XPU2 renders about twice as fast by default:** Generation Samples (Render Settings > XPU2 Sampling) now starts at 8 instead of 16, which looks nearly the same in about half the time (pictured under 0.6.3 below). Scenes saved with their own Generation Samples keep them. OpenQMC sampling (Preferences) was also switched on in this release.

  *Correction (December 2026): earlier notes credited OpenQMC with less noise, and with 8 samples looking like 16. Measured against converged references, it made no difference to XPU2's noise. XPU2's own sampler already spreads the samples that matter most evenly (the pixel, the lens, the shutter and the first bounce); OpenQMC only changed the later bounces, where it did not help. MoonRay XPU never used OpenQMC, and already spreads its first three bounces evenly.*

  ![XPU2's sunlit room at 16 samples a pixel: OpenQMC off, OpenQMC on and both bounces drawn jointly leave the same noise (100%, 100% and 99% of the error off), beside a 2304-sample reference](images/xpu2-openqmc-room-comparison.png)
  <p align="right"><i>XPU2, a sunlit room at 16 samples a pixel: OpenQMC off, on, both bounces drawn jointly (a test), and the 2304-sample reference</i></p>

  ![XPU2's HDR-lit stage at 16 samples a pixel: OpenQMC off and on leave the same noise (100% and 102% of the error off), beside a 2304-sample reference](images/xpu2-openqmc-stage-comparison.png)
  <p align="right"><i>XPU2, an HDR-lit stage at 16 samples a pixel: OpenQMC off, on, and the 2304-sample reference</i></p>

- **XPU2's final renders no longer restart:** Render, renders to a file and animation frames start with the full scene, where XPU2 rendered a coarse picture almost to the end and then started again. Realtime keeps its quick first picture. This is the switch **Coarse first picture in renders** (Preferences > MoonRay > XPU2), off by default: leave it off and renders do not restart. Turn it on only if you want a quicker first picture and don't mind the render starting over once.
- **XPU2 renders scenes with more than 256 textures**, where it left them to MoonRay XPU.
- **Texture-driven replicators:** a copy whose placement comes out undefined is left out, where XPU2 left the whole scene to MoonRay XPU ("Singular instance transform").

Install the new kit and runtime together. XPU2's graphics card programs did not change: there is no need to compile XPU2 shaders again after 0.6.3.

## New in 0.6.3

- **Rain Volume:** rain that makes **rainbows**, the primary bow and the fainter secondary with its colours reversed, from the drops' own optics. It comes as a thin rain curtain facing the sun it picks, or makes, when you create it. Rendered in MoonRay and XPU2.

  ![A double rainbow in a rain curtain against a dark sky: the bright primary bow inside, the fainter secondary outside with its colours reversed](images/rainbow-double.png)

  ![A rainbow arcing across a daylight sky over the sea](images/rainbow-daylight.png)

- **Rounded edges:** Modo's Rounded Edge Width renders as truly rounded edges, in light, shadow and reflections, with no bevelling of the mesh, so n-gons round too. Width, angle and Same Surface Only can be set per object on its MoonRay tab.

  ![A rounded cube under a low sun: the plugin's rounded edges (left) beside a cube modelled with rounded edges (right)](images/rounded-edges-virtual-vs-real.jpg)

  Where two rounding meshes meet or cross, the crease between them is rounded too, as Modo rounds it: each mesh's shape near the meeting is baked once into the cache folder, and the renderers fill the crease with a fillet of the rounding width that follows each mesh's own rounded edges.

- **Dielectric Priority** (the object's MoonRay tab): overlapping glass and water, such as a drink in a glass, render as one, the higher priority taking the overlap. On with Render Settings > Overlapping Dielectrics.
- **Render booleans:** a Render Boolean item cuts meshes at render time, in every engine.

  ![Render booleans: a sphere with a wedge cut out, a block of cheese with round holes, and a sphere cut by a cylinder, their cut faces shaded and casting the cut shadows](images/render-booleans.webp)

- **A chosen denoiser applies in every engine**: there is no separate Denoise Preview switch.
- The Ocean and Backplate items are **dwOcean** and **dwBackplate** on the MoonRay tab.
- **The graph editor's Save Preset** asks where to save the preset.
- **Rain Volume's Rainbow Bands:** show both bows, only the lower (the primary), or only the higher (the secondary). A Rain Volume with no sun to make its rainbow says so when you render.
- **Rain Volume's curtain, three new controls:**
  - **Infinite Depth:** the curtain behaves as if it went on forever, like part of the sky. The rainbow shows at the strength an endless curtain gives, whatever the curtain's depth, and what is behind the rain stays clear.
  - **Hide Drops:** the raindrops are not seen, only the bows' colours: no grey haze, no white glow inside the bow, nothing behind the rain dimmed.
  - **Feather:** the rain and its rainbow fade out softly toward the curtain's sides, top and bottom, instead of stopping at a hard edge.

  ![The Rain Volume's curtain six ways: rain with its rainbow; feathered at its edges; with Infinite Depth; with Hide Drops, the bows alone; Hide Drops feathered; and Infinite Depth with Hide Drops](images/rain-curtain-modes.png)
- **Render booleans' cut faces** take the material the boolean is given, Local Shader and Use Surface included.
- **XPU2 Rhea's hybrid look**, the new default. Rhea is what the preview shows while XPU2 is still working, during a camera move and before XPU2's render comes in. It had two styles: its radiance projection, the scene's lighting as XPU2 has already rendered it, close to the final picture but only where XPU2 has seen the view; and the vector gradient, each object a smooth shaded gradient in its own colour, ready anywhere at once. The hybrid look uses both: the lit picture where Rhea has seen the view, the gradient where it has not (a part of the scene just turned into view), the two fading into each other, the lit picture spreading as XPU2 renders more.
- **Realtime in scenes of heavy replicators:** after a camera orbit, XPU2 gets the update in about 2 seconds, where it took up to 15.
- **XPU2 renders very small instances**, such as thousands of tiny replicated jellyfish, that it refused as broken before.
- **MaterialX files built from BSDF closures** import as one MoonRay material each, such as a glazed ceramic with gold and dust.
- **UDIM texture sets render on Windows**, and MoonLightIPR draws node textures over them tile by tile.
- **Export AOVs** keeps the environment in the beauty when the render kept it, in the denoised beauty of a multilayer EXR too.
- **XPU2 animations render to the end:** a long animation no longer stops partway with XPU2 handing the rest to MoonRay XPU ("ended unexpectedly"), nor goes over to MoonRay XPU at HD sizes or on ocean scenes ("GPU launch backpressure"). Each frame starts from that frame's own scene.
- **Open meshes refract alike from both sides** (a MoonRay Source Override, on by default): a glass plane, a leaf or an insect's wing made of a single sheet bends and reflects light the same seen from either side, as Thin Geometry glass does. Before, its back bent light as if it were leaving solid glass, and at a glancing angle showed only a dark reflection. Closed glass, such as a bottle or a drink, and nearly closed glass, such as a ball open at its poles, is as before, and a Two Sided texture still tells the back from the front. In MoonRay, XPU2 and MoonLightIPR.
- **Rounded edges:** the rounding follows the surface's smoothing, so where a rounded edge meets smooth-shaded faces there is no visible seam. The width, angle and Same Surface Only set on an object's MoonRay tab take effect, and changing a material's Rounded Edge Width updates the preview at once.
- **Render booleans** leave alone a mesh whose material has Enable Surface Clipping off, as Modo's clipping does.
- **Compile XPU2 Shaders** takes about half as long.
- **OpenQMC sampling (XPU2)**, in Preferences, off by default: XPU2 draws its light and bounce samples after the first bounce from OpenQMC's sequence, where it drew them at random. Up to the first bounce (the pixel, the lens, the shutter, the first hit's light and bounce samples) XPU2 already spreads its samples evenly with its own Sobol sampler, with OpenQMC on or off. Generation Samples 8 looks nearly the same as 16 in about half the time. *Correction (December 2026): earlier notes said OpenQMC leaves less noise at the same samples, and credited it with Generation Samples 8 looking like 16; measured against a converged reference, OpenQMC makes no measurable difference to XPU2's noise, with light straight from an environment or bounced about a sunlit room. XPU2 already draws the samples that make most of the noise (the pixel position, the lens, the shutter time and the first hit's light and bounce directions) from its own evenly spread, Owen-scrambled Sobol sequence. OpenQMC, an Owen-scrambled Sobol sequence too, replaces only the plain random numbers XPU2 draws for the light and bounce directions after the first bounce, one pair a bounce, unlinked to the bounces before it, so whole paths come out no more evenly spread than random ones. Drawing the first two bounces together from one OpenQMC point (a test) changed nothing either. MoonRay XPU never used OpenQMC, and has no such gap: MoonRay spreads the pixel position (PMJ02), the lens and the light and bounce directions of the first three bounces (progressive Poisson-disk tables) evenly, and draws at random only past them, so OpenQMC would not be expected to lower its noise either.*

  ![Four P-51 Mustangs over the sea in XPU2 with OpenQMC: Generation Samples 16 in 39 seconds, 12 in 32 seconds and 8 in 21 seconds, all but the same](images/xpu2-openqmc-generations-16-12-8.jpg)


**Install** the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2): XPU2's graphics card programs changed.

## New in 0.6.2

- **MoonLightIPR's rough glass** counts each pass through the glass, in and out, as a glossy bounce, as MoonRay does: folded rough glass, such as a glass dragon, is no longer filled with a milky light where MoonRay and XPU2 show it dark.

  ![Rough glass balls in MoonLightIPR: before 0.6.2 (top), milky where light passed through the glass again and again; now (bottom), dark as MoonRay draws them](images/rough-glass-before-after.jpg)

- **MoonLightIPR's coats** as MoonRay's: a MoonRay glass or paint with its clearcoat on is dimmed and bent by the coat, so coated glass is no longer a third brighter than in MoonRay, and a coated paint matches too, with Clearcoat Bending on or off.

- **MoonLightIPR draws more of MoonRay's scene:** an independent clearcoat normal and its dial; a metal's edge colour; RGB to Normal Map; each light's shadow near and far distances, ray termination lights, two-sided and reversed rect and disk lights, and a spot's falloff curve, aspect ratio and focal plane; a spherical camera seen from inside with an offset radius, and a DomeMaster3D interocular distance map. Also drawn now: a light picture's gain, contrast, gamma, offset, saturation and temperature; an EnvLight's picture placement; MoonShine displacement switches and scales; cylindrical and spherical projections; maps on Diffuse Transmission and on a Colour Correct's gain; Layer and Mix material masks; primvar and attribute readers; Curvature Map; USD textures; Switch Normal Map; a MoonRay Box's and Sphere's switches. A camera with depth of field and no aperture renders sharp, where MoonLightIPR refused the scene.
- **Assign Selected to MoonRay Material Group** (the MoonRay menu, and M where it is given the key; it was Assign MoonShine Material to Mesh): **Assign Material to Selected** puts a material the scene already has on the selected polygons or meshes, as Modo's Polygon Set Material does, without making a new one. It is greyed out unless the name is an existing material group, and naming one shows that material's colour.
- **Every MoonRay camera's and light's own tab** (dwTiltShiftCamera, dwPerspectiveCamera, the MoonRay lights...) **shows its controls again**, such as the tilt-shift camera's lens tilt and tilt direction. They had gone missing since the cameras and lights became Modo items.
- **XPU2:** a scene with no meshes no longer goes over to MoonRay XPU; Light and Material Samples go up to 16.
- **The graph editor** marks the inputs MoonLightIPR does not draw orange, with a restricted sign.

  ![A MoonShine material's inputs in the graph editor, those MoonLightIPR does not draw in orange with a restricted sign](images/graph-editor-not-drawn.png)

- **New materials start at roughness 0.**

**Install** the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2): XPU2's graphics card programs changed.

## New in 0.6.1

The first 0.6.1 release introduced regressions: its new XPU2/XPU2 Rhea features (the neural cache, half-resolution realtime, the release hold) made the renderer unstable on some graphics cards. It was withdrawn. This 0.6.1 is built on 0.6 again, without those features, with the fixes and additions below.

- **MoonRay's lights are Modo's own lights.** Rect and disk area lights, sphere, spot, distant (with Modo's Physical Sun), cylinder, mesh, environment dome and portal lights are Modo light items with MoonRay's settings, driven by the Modo light's own controls: Radiance, Light Colour and Visible to Camera. An area light's Shape makes it a rect or a disk light. Convert to MoonRay Light and Change to Modo Light are on every Modo light's right-click menu. MoonRay lights in scenes saved with earlier versions become Modo lights as the scene opens, with their colour and brightness, and Light Colour then changes them as it changes any Modo light.
- **XPU2 renders light filters on the graphics card.** A scene with IES lights or light filters no longer renders on the processor alone. A cookie read through a map shader and the VDB filter stay on the processor.
- **XPU2 Rhea after a drag:** XPU2's picture comes in cell by cell from the centre of the view outwards, each cell fading in once done, so you can see XPU2 working. Rhea leaves one processor thread free for Modo, and no longer learns during drags, which made them heavier. After a big orbit around a scene of many subdivision surfaces, Rhea no longer spends 8-11 seconds preparing the scene again before XPU2 starts.
- **Render Animation: Keep environment background in the beauty.** Saved frames look as they render, the environment in the beauty, where it came out black behind an alpha.
- **Quicker previews:** the preview's pictures are made ready on every processor core, about 2.7x quicker during drags. MoonLightIPR no longer stalls for seconds after you let go of a drag, nor for up to 12 seconds during drags with motion blur off.
- **MoonLightIPR camera drags** no longer flash back to where they began when you let go.
- **MoonLightIPR** previews scenes whose textures are tiled, such as the **bedroom** from the asset library, where it said it could not preview the scene.
- **Motion blur** renders a mesh with subdivision, where it refused the render, with a notice.
- **MoonLightIPR** follows the scene's bounce settings as MoonRay does, past 8: light caught between surfaces, such as **water drops on a can**, no longer runs out and comes out black.
- **MoonShine:** an image node's header names its image. Shader Tree to MoonShine no longer hangs on a material of many stacked layers. The Bump node is no longer marked as not drawn by MoonLightIPR.
- **Render Settings:** Light Sampling and Light Quality say that with many lights, Adaptive at quality 0 is much faster.
- **Light Links, Emitters and Volumes** opens on the item selected in Modo.
- Switching **XPU2 RT engine** between Rhea and XPU2 starts XPU2 again with the new choice.
- **Radiance projection** draws no outlines; outlines come with the Vector gradient style.

**Install** the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2): XPU2's graphics card programs changed.

## Modo's textures as Modo draws them

- **Enhance: Modo Tiles** are laid by their own **X Repeats and Y Repeats** (24 by 12 to the unit by default), through the object too, and each tile is whole unless **Regions** is on. Before, every tile was five to ten times too large and a random grey. Against Modo's own pictures, 12 of the 31 Tiles now match closely, where 2 did.

  ![Tiles Checks and Bricks: Modo (left of each pair) and the plugin (right), before (left column) and now (right column)](images/parameter-soak/tiles-against-modo.jpg)

- **Enhance: Modo Waveforms** bend the value beneath them, as Modo's do: Ramp gives back what is under it, Gamma darkens it, Sine turns it into waves. They were drawn as stripes of their own. Their curves follow Modo's to within 3% on average for 15 of the 16 Waveforms, with **Invert, Reverse, Repeat and Triangle**.
- **Enhance: Modo Geometric** Box, Linear, Corners, Circular, Polygon, Ring, Dimples, Grid, Radial and Spiral repeat as Modo's do, with Modo's soft bands. They were drawn one shape to a square metre.
- **A notice for settings that need a switch:** some Enhance: Modo settings do nothing until another is set, and Modo's form does not say so (Cellular's Octaves, Frequency and Increment need Fractalize on; a texture's noise Seed, Octaves, Scale and Detail need its Magnitude). A render that changes one while its switch is off now names it in its notices. All of them are listed in [Procedural settings that need a switch](PROCEDURAL_SWITCHES.md).
- **Enhance: Modo Rounded Tile** renders: it was black in every engine. Its **Distrib**, and Diamond Deck's, fade the tiles to the Back colour as in Modo.
- **More Enhance: Modo textures match or come close to Modo's own pictures**: Caustic, Crackle, Wires, ArtDeco, Electric, Pebbles, Marble Vein, Dented, Peened, DinoSkin, Disease, Monster, Planet, Terra, Windows (black before), Rings, Nurnies, Geometric Cubic and Iris, the Panels (eight times too large before) and Tiles Spots (white before), TarTan, Diamond Deck, Bricks, Paving, Basket, Cubes, TriHexes, Lattice, Fish Scales, Shingles and Parquet. Frequency, Increment, Max Freq, Latitude and Peel Width now change them as in Modo, where they did nothing. **Leather** is Modo's overlapping soft lines, and follows its Magnitude and Octaves; **Peened**'s dents stay round and Magnitude draws them out, as in Modo; **UVLEDs** is Modo's level meter, not a board of dots.

  ![Fifteen Enhance: Modo textures: Modo (left of each pair) beside the plugin (right)](images/parameter-soak/procedurals-against-modo.jpg)

- **EasyGrad** reads what is beneath it as Modo does, so a colour beneath lands on the same part of its gradient, and its cusps are read in their own order as Modo's are (a cusp moved past another no longer reorders the colours). **RegionalHSV** gives a region the same colour in every engine.
- **The Weight Map Texture with Color on** shows the map's colours, as Modo does.
- **The Process texture's Bias and Gain** are followed in every engine, as Modo works them out: a grey made lighter or darker as a whole, a colour's weaker channels more than its strongest.
- **Wireframe** lines are as wide as Modo's in every engine, soften inward over their **Transition Width** as Modo's do, follow their **Bias** and **Gain**, and XPU2 no longer draws a line across each quad.
- **13 Enhance: Modo textures** that rendered black or wrong (Leather, Frog Skin, Scratches, Scruffed, Diamond Deck, Counter, Water Surf, Space...) now look as Modo draws them.
- **Solid procedural textures on a floor at height 0** are no longer grainy in MoonRay. A surface lying exactly on one of a pattern's whole planes flickered from side to side of it in MoonRay alone; XPU2 and MoonLightIPR drew it clean.

  ![A Plaid procedural on a floor: before (top), MoonRay grainy beside XPU2 and MoonLightIPR; now (bottom), all three alike](images/parameter-soak/procedural-grain.jpg)

## MoonShine graph editor

- **View > Show Support For** marks the nodes and inputs an engine does not draw (MoonLightIPR at first, or MoonRay or XPU2), with what it does instead under the pointer. The graph is the same for every engine.
- **Modo's procedurals as nodes**: each is created from the node list, shows a picture of what it makes, and lists Modo's own settings under Modo's names: switches as switches, seeds, octaves and counts as whole numbers, choices as menus.
- **Double-click an image node's picture** to choose its image file.

## MoonRay

- **8-bit textures are read by the sRGB curve**, as Modo reads them, in MoonRay and XPU2. MoonRay used a 2.2 power, which made the darkest tones of a JPEG or 8-bit PNG a little darker (9% at 60 of 255) and moved the colours of a gradient laid over one. A Source Override, on by default.
- **The Camera Background shows in MoonRay** (Render Settings > Camera Background, a colour or an image). MoonRay rendered it black where XPU2 and MoonLightIPR showed it. A Source Override, on by default.
- **Cookie filters and IES lights** no longer turn the lit area black in MoonRay's vector and XPU modes. A Source Override, on by default.
- **Thin glass shadows** work on Shader Tree materials too.
- **Texture Locator projections** (Planar, Cubic, Cylindrical, Spherical and Front) are worked out at each point in MoonRay and XPU2: no seam on a spherical or cylindrical one, and a curved projection is true on a coarse mesh. A Source Override, on by default.
- **Motion blur renders with fur**, and each frame of an animation has its own noise.

## XPU2 Rhea

- **Rhea's learning is off XPU2's render path.** While you drag, Rhea keeps its smooth vector view; when you let go, XPU2's picture fades in over it. Rhea used to learn from XPU2 between XPU2's passes, holding XPU2 up; it now learns once, when the frame ends or is stopped. It also stops reshaping its picture once XPU2's covers the view, and draws its own picture only while it is on screen. Drags are unchanged.

## XPU2

- **Pictures larger than 8 megapixels** (a 3000 × 3000 render) are rendered by XPU2 itself, up to Modo's 16384 a side. They went to MoonRay XPU.
- **Fur on a moving skin with motion blur** is rendered by XPU2; it went to MoonRay XPU.
- A **Region** render settles along the region's border in XPU2, where the tiles there kept sampling.

## MoonLightIPR

- A **Modo Mesh Light** lights at its full strength; it lit at a few percent.
- A **MoonRay Rect Light's Spread** narrows its light as in MoonRay.
- Follows a **MoonRay camera's** Inside Out, Zenith Mode, pixel aspect, clipping planes and a DomeMaster3D camera's stereo eye.
- Follows **each lobe switch of a MoonRay light** (Visible Diffuse, Glossy, Mirror Reflection and Transmission), and a mirror's reflection of a light follows its Visible Mirror Reflection.
- **Glass at Total bounces 0** is dark, as in MoonRay and XPU2.
- A converted **Shader Tree material inside a masked group** keeps its specular, where a can's label turned into a mirror.
- **Texture Manager**: each texture's realtime size (Default, Fit to preview, 2048, 4096, Full) past the scene's 1024 cap, and **On demand** sizes.
- **Specular Amount layers** are followed.
- A **USD Preview Surface in the specular workflow** reflects its Specular Color, as in MoonRay: white is a full mirror-like reflection, 4% the usual glossy look, colours in between tint the reflection.

## Materials, lights and the rest

- **A checker edge on to its planar projection** (a floor under a Z projection) is the two colours' average, as Modo draws it, in every engine.
- **Triplanar projection** now works on surfaces in MoonRay, XPU2 and MoonLightIPR: an image laid on from three sides, blended by the way the surface faces, with Blending Hardness, as Modo draws it.
- **Shader Tree to MoonShine** and **MoonShine to Shader Tree** no longer darken a material, and no longer stop on Modo's "Item Channel Value" dialog.
- **Assign MoonRay Material (M)** lists the scene's materials. A new one's group is named after its kind (DwaBaseMaterial, then DwaBaseMaterial (2)), its material dwa_material. A name already in use asks: Replace that material, on its polygons and meshes too, or Create the next number, or Cancel.
- The **Normal Map** node has a **Linear** switch, on by default: it reads its image as linear data whatever the image node says (normal maps left sRGB darkened surfaces).
- **Displacement Tessellation: Follow Modo** takes Modo's own displaced meshes; Uniform and Fixed dicing give MoonRay the plain mesh and its displacement.
- A light that is disabled or deleted from a **Light Link** renders without it, as in Modo, and is named in the render's notices, in all three engines.
- An object **linked to the environment** is lit by a MoonRay EnvLight that replaces Modo's environment, in MoonRay and XPU2 as in MoonLightIPR; it was left unlit.
- **Object ID** output keeps each pixel's closest sample, so its IDs match the Cryptomatte manifest.
- **Curves and hair from line meshes** render with Surface: Modo evaluated geometry.
- A material's **Smoothing Angle** change is picked up by the geometry cache.
- The **lens link** between a MoonRay camera and Modo's keeps the later of two edits.
- In the docked MoonShine graph, **Node Inputs** is now **Properties**, as in the full graph editor.

## Left for a later 0.6 point release

The checks found a few things still to do. They are listed here so nothing is hidden; each will come in a 0.6.x release.

- **Some Enhance: Modo texture settings are not followed yet**, in every engine: **Full 3D** (61 textures), **Regions** (30), **Mix** (Crumpled, DinoSkin, FrogSkin, Scratches, Rain), the Geometric textures' **Triangle** and **Repeat**, **X and Y Repeats** on the Panels textures and Windows, **Swap UV**, **Center**, the Rivets textures' **All In**, **Corners**, **Diagonals** and **Uprights**, the Counter textures' clock settings and **Draw Unlit**, the UV LEDs' animation settings, Tiler's and Wall's **Normalize**, and the colour variation of Modo's Checker, Dots and Grid. Each draws as with the setting at its default.
- **Two accepted differences** between the engines: very rough, strong highlights (MoonLightIPR is nearer Modo than MoonRay there), and an Ocean Plane's sun glint, which MoonLightIPR shows and MoonRay softens.
- **The wiring audit cannot yet follow a few routes by itself** (27 render settings that act only on a final render or a displaced mesh, and 67 MoonRay item attributes in its small test scene); these are checked by rendering instead.

Install the new kit and runtime together, and **Compile XPU2 Shaders once more**.
