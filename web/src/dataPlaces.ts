// Where each block is drawn on the Data view right now (its own place, or the automatic layout), kept by the
// canvas so a paste there can put the copies next to what was copied rather than in the automatic columns.
export type Place = { x: number; y: number };

let places = new Map<string, Place>();

export const setDataPlaces = (m: Map<string, Place>) => {
  places = m;
};

export const dataPlaceOf = (id: string): Place | undefined => places.get(id);
