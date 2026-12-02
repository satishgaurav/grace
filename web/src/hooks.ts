import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "./api";
import { useStore } from "./store";

export const useSchema = () =>
  useQuery({ queryKey: ["schema"], queryFn: api.schema, staleTime: Infinity });

export function useLibrary() {
  const projectId = useStore((s) => s.project.id);
  return useQuery({ queryKey: ["library", projectId], queryFn: () => api.library(projectId) });
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Analysis + reliability + FMECA of the open project, re-run (debounced) after every edit. */
export function useAnalysis() {
  const project = useDebounced(
    useStore((s) => s.project),
    150,
  );
  return useQuery({
    queryKey: ["analyze", project],
    queryFn: ({ signal }) => api.analyze(project, signal),
    placeholderData: keepPreviousData, // keep showing the last result while the next one runs
    retry: false,
  });
}

/** Section metrics for the current multi-block selection (power, heat, thermal margin, reliability). */
export function useSelectionMetrics(ids: string[]) {
  const project = useDebounced(
    useStore((s) => s.project),
    150,
  );
  const sorted = [...ids].sort();
  return useQuery({
    queryKey: ["selection", project, sorted],
    queryFn: ({ signal }) => api.selection(project, sorted, signal),
    enabled: sorted.length > 1,
    placeholderData: keepPreviousData,
    retry: false,
  });
}
