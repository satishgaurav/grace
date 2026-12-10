// Cmd/Ctrl+C, X, V and D on the canvas. The clipboard is the app's own: blocks don't
// go onto the system clipboard, so copying a block never replaces text you copied elsewhere.
import {
  copyFunctions,
  copySelection,
  parseFnNode,
  pasteClip,
  pasteFunctions,
  removeBlocks,
  removeStage,
  type Clip,
  type FnClip,
} from "./project";
import { dataPlaceOf } from "./dataPlaces";
import { drawnBoxes, freeSpot, type Box } from "./placement";
import { useNotice, useStore, useView } from "./store";

let clip: Clip | null = null;
// functions inside a processor (IP blocks: a RAM controller, a compressor ...), copied on the Data view
let fnClip: { block: string; clip: FnClip } | null = null;
let pastes = 0; // each paste of the same clip lands a step further away

const blocksWord = (n: number) => `${n} block${n === 1 ? "" : "s"}`;

const fnWord = (n: number) => `${n} function${n === 1 ? "" : "s"}`;

/** The selected functions, if the selection is functions of one processor. */
function selectedFns(): { block: string; fns: string[] } | null {
  const { selected } = useStore.getState();
  const f = selected.map(parseFnNode);
  if (!f.length || f.some((x) => !x) || new Set(f.map((x) => x!.block)).size > 1) return null;
  return { block: f[0]!.block, fns: f.map((x) => x!.fn) };
}

function copyFns(): boolean {
  const s = selectedFns();
  const c = s && copyFunctions(useStore.getState().project, s.block, s.fns);
  if (!s || !c) return false;
  fnClip = { block: s.block, clip: c };
  clip = null;
  pastes = 0;
  useNotice.getState().show(`Copied ${fnWord(c.stages.length)}`);
  return true;
}

/** Paste copied functions: into the processor selected (or whose function is selected), else their own. */
function pasteFns(): boolean {
  if (!fnClip) return false;
  const { project, selected, edit, select } = useStore.getState();
  const sel = selected.length ? (parseFnNode(selected[0])?.block ?? selected[0]) : null;
  const target = project.blocks.find((b) => b.id === sel && b.params.data_role === "processor")
    ? sel!
    : fnClip.block;
  pastes += 1;
  let ids: string[] = [];
  const c = fnClip.clip;
  edit((p) => {
    const r = pasteFunctions(p, target, c, 24 * pastes);
    ids = r.ids;
    return r.project;
  });
  select(ids.map((id) => `${target}::${id}`));
  useNotice.getState().show(`Pasted ${fnWord(ids.length)} - wire each copy up on the Data view`);
  return true;
}

export function copy(): boolean {
  if (selectedFns()) return copyFns();
  const { project, selected } = useStore.getState();
  const c = copySelection(project, selected);
  if (!c) return false;
  clip = c;
  fnClip = null;
  pastes = 0;
  useNotice
    .getState()
    .show(
      `Copied ${blocksWord(c.blocks.length)}${c.connections.length ? ` and ${c.connections.length} wire${c.connections.length === 1 ? "" : "s"}` : ""}`,
    );
  return true;
}

export function cut(): boolean {
  const fns = selectedFns();
  if (fns) {
    if (!copyFns()) return false;
    useStore.getState().edit((p) => fns.fns.reduce((q, fn) => removeStage(q, fns.block, fn), p));
    useStore.getState().select([fns.block]);
    useNotice.getState().show(`Cut ${fnWord(fns.fns.length)}`);
    return true;
  }
  if (!copy()) return false;
  const { selected, edit, select } = useStore.getState();
  edit((p) => removeBlocks(p, new Set(selected)));
  select([]);
  useNotice.getState().show(`Cut ${blocksWord(clip!.blocks.length)}`);
  return true;
}

export function paste(): boolean {
  if (!clip) return pasteFns();
  pastes += 1;
  const c = clip;
  let ids: string[] = [];
  const onData = useView.getState().wires === "data";
  useStore.getState().edit((p) => {
    const step = 40 * pastes;
    const r = pasteClip(p, c, step);
    ids = r.ids;
    // where the copies go: a step from where the originals are drawn (on the Data view, its own places, not
    // the automatic columns) - and never on top of a block, the originals included
    const drawn = drawnBoxes();
    const taken: Box[] = [...drawn.values()];
    const at = new Map(
      c.blocks.map((b, i) => {
        const o = onData ? dataPlaceOf(b.id) : { x: b.x, y: b.y };
        const size = drawn.get(b.id) ?? { width: 224, height: 100 };
        if (!o) return [ids[i], null] as const;
        const spot = freeSpot({ x: o.x + step, y: o.y + step, ...size }, taken);
        taken.push({ ...spot, width: size.width, height: size.height });
        return [ids[i], spot] as const;
      }),
    );
    return {
      ...r.project,
      blocks: r.project.blocks.map((b) => {
        const spot = at.get(b.id);
        if (!spot) return b;
        return onData
          ? {
              ...b,
              params: { ...b.params, data_pos: { x: Math.round(spot.x), y: Math.round(spot.y) } },
            }
          : { ...b, x: spot.x, y: spot.y };
      }),
    };
  });
  useStore.getState().select(ids);
  useNotice.getState().show(`Pasted ${blocksWord(ids.length)}`);
  return true;
}

export function duplicate(): boolean {
  return copy() && paste();
}

export const hasClip = () => clip !== null || fnClip !== null;
