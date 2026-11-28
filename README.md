# python  creation banner
60 FPS ascii art animation in python featuring *The Creation of Adam* hands reaching toward a 3D spinning Python logo, rendered with custom glyph rasterization and synced background audio.

## Features

- **60 FPS Custom ASCII Renderer:** Vectorized NumPy glyph blitting inside a double-buffered Tkinter window (`#, /, =, @, %, 0-9`).
- **3D Extruded Python Logo:** Smooth cubic-Bezier silhouette with 3D side-wall extrusion and inner S-curve glow.
- **Sculpted ASCII Hands:** Sub-cell supersampled shading with anatomical contours, tendons, and chiaroscuro lighting.
- **Resizable Window:** Dynamically recalculates the character grid when resized or maximized.
- **Zero-Dependency Audio Sync:** Automatically detects any `.mp3` placed in the same folder, plays it via native Windows audio (`winmm.dll`), and resets the animation once the track ends.

#controlls

R                                            Restart animation and audio from 0:00
Esc                                         Close the application
Window Drag / Maximize   Dynamically scales the ASCII grid to fit the new window size

## Requirements

   OS: Windows (uses winmm.dll for native .mp3 playback and high-precision frame timing)

   Python: 3.9+

  Libraries: numpy, pillow (tkinter is included with standard Windows Python installations)
