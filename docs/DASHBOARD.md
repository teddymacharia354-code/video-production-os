# Dashboard

Static single-page dashboard served at `/` from `src/video_os/dashboard/` (`index.html`,
`styles.css`, `app.js`), consuming the JSON API. No build step, no external CDN.

Sections (tabs):

1. **Catalogue** — filter by search text, lifecycle, mock/catalogue scope. Table shows distinct
   badges for documented / verified / licence verified / installed / tested / integrated /
   production approved, plus evidence level, lifecycle, licence, commercial use, adapter status.
   Clicking an engine opens the detail panel (manifest, capabilities, repository, licensing,
   hardware, evidence sources, lifecycle history).
2. **Capabilities** — capability explorer with categories and engine counts; filter by category
   or search; selecting a capability lists engines claiming it.
3. **Compatibility** — directional lookup between two engines (with commercial/alpha options) plus
   the ordered compatibility matrix for catalogue or mock scope, showing level distribution.
4. **Recipes** — hybrid recipe explorer with stages, compatibility edges, validation errors and
   warnings, resource requirements, and audio plans for default / supplied narration / captions.
5. **Verification & licences** — evidence and licence table across engines, source notes,
   commercial-use flags, unresolved items; honest state display.
6. **Benchmarks** — stored benchmark records (nulls shown as "not measured") and environment-safe
   comparison note.

State colouring: green is reserved for installed, tested, integrated and production-approved
states; catalogue engines (documented/verified but not installed or tested) use neutral/blue
badges. Untested engines never show a green success state. Lifecycle update controls exist in the
detail panel and call the API (admin token field is used only if the backend has an admin token
configured).

The dashboard was served locally and its API responses were exercised by the test suite; visual
layout was not reviewed in a browser during this stage.
