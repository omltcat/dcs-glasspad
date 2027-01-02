# F-4E Phantom II — v2 (standard skin on shared primitives)

Alternate frontend for the F-4E WSO / NAV boards.  It keeps the exact look of
the standard skin (`../skins/standard.css`, `../skins/weapons.css`,
`../skins/nav-grid.css` and the shared `../assets/` SVG artwork) while every
interactive control is mounted on the shared GlassPad primitives
(`frontend/shared/primitives.js`: selector, switch, dial, encoder, button,
lamp, screen, sync).

| File | Role |
| --- | --- |
| `index.html` | WSO page: top bar + `<template id="wso">` (and `<template id="nav">` for Panel Studio) |
| `nav.html` | NAV page: top bar + `<template id="nav">` |
| `f4e.css` | Imports the standard skin stylesheets, adds the `.gp-layered` adapters |
| `boot.js` | Stamps the page template into `.gp-stage` before the modules run |
| `panel.js` | DOM helpers, top-bar connection badge and the single page WebSocket |
| `wso.js` | Radar set, DSCG/RWR, WRCS, weapon delivery and HCU controls |
| `nav.js` | AN/ASN-46A navigation computer |
| `tacan.js` | AN/ARN-118 TACAN control head (shares the NAV page socket) |

Assets are not duplicated: the templates reference `../assets/...`, the same
files the standard skin uses.  The Panel Studio pack is
`aircraft/_f4e_std/studio/pack.json` (pack id `_f4e_std`).
