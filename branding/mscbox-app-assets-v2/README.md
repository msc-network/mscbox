# mscbox brand assets

A path-based vector recreation of the approved teal mscbox concept. All wordmarks have transparent backgrounds and require no fonts.

## Wordmarks
- light: charcoal and teal, for light surfaces.
- dark: white and brighter teal, for dark surfaces.
- black and white: single-colour treatments.
- SVG masters and PNG exports at 320, 640 and 1280 px wide.

## App icon
The white waveform cube on a teal tile is the approved app symbol. The eight vertical bars follow perspective-aligned baselines and the central two bars share a bottom position. The original wordmarks are unchanged from the first asset pack.
- SVG master (rounded or full square)
- PNGs: 16, 32, 48, 64, 128, 256, 512, 1024 px
- Windows: mscbox.ico (multi-resolution)
- macOS: mscbox.icns (multi-resolution PNG-backed container)

## Web
Copy web/ to your public assets directory, then reference:
```html
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<link rel="alternate icon" href="/favicon.ico">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
```
Adjust the paths to your project. The manifest is a starter: add your actual start_url, scope, and other PWA settings as appropriate. The icons are general-purpose, not maskable.

## Colours
Charcoal #242122
Teal #0094AA
Dark UI accent #19B6CC
White #FFFFFF
