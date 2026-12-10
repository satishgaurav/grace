# Grace web UI

React 19 + TypeScript front end for Grace, built with [Vite+](https://viteplus.dev) (`vp`).
The engine runs in the Python server (`uv run grace-web`, see [docs/REFERENCE.md](../docs/REFERENCE.md)); this app
edits the project JSON and renders the server's analysis, reliability and FMECA results.

```
vp install      # dependencies (pnpm, pinned in package.json)
vp dev          # dev server; /api is proxied to http://127.0.0.1:8765
vp check        # format (Oxfmt), lint (Oxlint, type-aware) and type-check
vp test         # unit tests (Vitest, jsdom)
vp build        # production build into dist/ - the Python server serves it
```

Layout: `src/project.ts` (project edits, mirroring the engine's connection rules), `src/store.ts`
(project state, undo/redo, local autosave), `src/hooks.ts` (server queries), `src/components/`
(canvas, block node, palette, properties, results, KiCad import and part-lookup dialogs).
