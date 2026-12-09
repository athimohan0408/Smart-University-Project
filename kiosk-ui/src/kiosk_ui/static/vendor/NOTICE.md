# Third-party files served by the kiosk

Kept here so the kiosk screen needs no internet. Each is unmodified.

| file | what | version | licence | from |
|---|---|---|---|---|
| `three/three.module.min.js`, `three/addons/controls/OrbitControls.js` | Three.js, the 3D floor | 0.160.0 | MIT (`three/LICENSE`) | npm `three` |
| `qrcode.js` | qrcode-generator, the QR codes | 1.4.4 | MIT | npm `qrcode-generator` |
| `pannellum.js`, `pannellum.css` | Pannellum, the 360° photo viewer | 2.5.6 | MIT | npm `pannellum` |
| `fonts/atkinson-hyperlegible-next-*.woff2` | Atkinson Hyperlegible Next (variable, 200-800) | Google Fonts v7 | SIL Open Font License 1.1 | Braille Institute |
| `fonts/bricolage-grotesque-*.woff2` | Bricolage Grotesque (variable, 200-800) | Google Fonts v10 | SIL Open Font License 1.1 | Mathieu Triay |

The icons in `kiosk.html` are from Lucide 0.460 (ISC licence), copied inline.

To update one: replace the file with the same file from the new version and change the row above. The import map in
`kiosk.html` names the Three.js files; the phone page (`go.html`) still loads Three.js from jsDelivr.
