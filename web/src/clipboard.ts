// Cmd/Ctrl+C, X, V and D on the canvas. The clipboard is the app's own (like the desktop app's): blocks don't
// go onto the system clipboard, so copying a block never replaces text you copied elsewhere.
import { copySelection, pasteClip, removeBlocks, type Clip } from "./project";
import { useNotice, useStore } from "./store";

let clip: Clip | null = null;
let pastes = 0; // each paste of the same clip lands a step further away

const blocksWord = (n: number) => `${n} block${n === 1 ? "" : "s"}`;

export function copy(): boolean {
  const { project, selected } = useStore.getState();
  const c = copySelection(project, selected);
  if (!c) return false;
  clip = c;
  pastes = 0;
  useNotice
    .getState()
    .show(
      `Copied ${blocksWord(c.blocks.length)}${c.connections.length ? ` and ${c.connections.length} wire${c.connections.length === 1 ? "" : "s"}` : ""}`,
    );
  return true;
}

export function cut(): boolean {
  if (!copy()) return false;
  const { selected, edit, select } = useStore.getState();
  edit((p) => removeBlocks(p, new Set(selected)));
  select([]);
  useNotice.getState().show(`Cut ${blocksWord(clip!.blocks.length)}`);
  return true;
}

export function paste(): boolean {
  if (!clip) return false;
  pastes += 1;
  const c = clip;
  let ids: string[] = [];
  useStore.getState().edit((p) => {
    const r = pasteClip(p, c, 40 * pastes);
    ids = r.ids;
    return r.project;
  });
  useStore.getState().select(ids);
  useNotice.getState().show(`Pasted ${blocksWord(ids.length)}`);
  return true;
}

export function duplicate(): boolean {
  return copy() && paste();
}

export const hasClip = () => clip !== null;
