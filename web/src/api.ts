import type {
  AnalyzeResponse,
  SelectionMetrics,
  ImportReport,
  LookupResult,
  ModelComparison,
  PartTemplate,
  Project,
  Schema,
  SheetSection,
} from "./types";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** ``/api/x`` under the path the app is served from (``/`` locally, a sub-path when deployed behind one) */
const at = (path: string) => import.meta.env.BASE_URL + path.slice(1);

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(at(path), init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (body.detail)
        detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      // not JSON - keep the status text
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  schema: () => request<Schema>("/api/schema"),
  about: () =>
    request<{
      version: string;
      license: string;
      python: string;
      packages: {
        name: string;
        version: string;
        license: string;
        url: string;
        summary: string;
        used_for: string;
      }[];
    }>("/api/about"),
  dataSheet: (project: Project, signal?: AbortSignal) =>
    request<SheetSection[]>("/api/data/sheet", { ...json(project), signal }),
  example: (name: "power" | "data" | "smallsat" | "satellite" | "large-eo" = "power") =>
    request<Project>(name === "power" ? "/api/example" : `/api/example?name=${name}`),
  health: () => request<{ ok: boolean; version: string; lookup: boolean }>("/api/health"),
  exportResults: async (project: Project, format: "csv" | "xlsx") => {
    const res = await fetch(at(`/api/export?format=${format}`), json(project));
    if (!res.ok) throw new ApiError(res.status, res.statusText);
    return res.blob();
  },
  takeHandoff: (token: string) =>
    request<{ project: Project; name: string; note: string }>(
      `/api/handoff/${encodeURIComponent(token)}`,
    ),
  analyze: (project: Project, signal?: AbortSignal) =>
    request<AnalyzeResponse>("/api/analyze", { ...json(project), signal }),
  selection: (project: Project, blockIds: string[], signal?: AbortSignal) =>
    request<SelectionMetrics>("/api/selection", {
      ...json({ project, block_ids: blockIds }),
      signal,
    }),
  library: (projectId?: string) =>
    request<PartTemplate[]>(`/api/library${projectId ? `?project_id=${projectId}` : ""}`),
  savePart: (part: Omit<PartTemplate, "key">, projectId?: string) =>
    request<{ key: string; replaced: boolean }>(
      `/api/library${part.scope === "project" && projectId ? `?project_id=${projectId}` : ""}`,
      json(part),
    ),
  deletePart: (key: string, projectId?: string) =>
    request<{ deleted: string }>(
      `/api/library/${encodeURIComponent(key)}${projectId ? `?project_id=${projectId}` : ""}`,
      {
        method: "DELETE",
      },
    ),
  importKicad: (files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    return request<{ project: Project; report: ImportReport }>("/api/kicad/import", {
      method: "POST",
      body: form,
    });
  },
  compareModels: (project: Project, a: string, b: string, signal?: AbortSignal) =>
    request<ModelComparison>("/api/system/compare", { ...json({ project, a, b }), signal }),
  lookupPart: (query: string) => request<LookupResult>("/api/parts/lookup", json({ query })),
};
