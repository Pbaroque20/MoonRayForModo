# What's next

## After 0.6.4

- **Problem reports that say where XPU2 failed:** when XPU2 leaves a scene to MoonRay XPU because of a graphics card error, it now says which error in words and which of its programs ran last (for example "CUDA error 719 (an unspecified launch failure, after XPU2's path tracing)"). Report a Problem keeps XPU2's own last lines in a section of their own, and leaves out MoonRay's tile lists and repeated blocks that filled the logs before.
- **Turning an environment picture by dragging lands:** dragging an environment picture's rotation (its Texture Locator's Rotation, with the Properties slider or the Transform tool) in XPU2 RT or MoonLightIPR redrew the preview but kept the old rotation, even after letting go; only a typed value turned it. The new rotation now shows once you let go, as a typed one does.
