import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "./api";
import { useStore, useView } from "./store";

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

/** Whether this server offers the paid online part lookup (off on the public site, POWERTREE_LOOKUP=0). Until
 * the server says so it counts as off, so the lookup is never offered by mistake. */
export const useLookupEnabled = () =>
  useQuery({ queryKey: ["health"], queryFn: api.health, staleTime: Infinity, retry: false }).data
    ?.lookup === true;

/** Whether a CSS media query matches, kept up to date. */
export function useMedia(query: string): boolean {
  const [match, setMatch] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setMatch(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [query]);
  return match;
}

/** Phones and small tablets: panels become drawers over the canvas (see usePanels). */
export const COMPACT = "(max-width: 899px)";
export const useCompact = () => useMedia(COMPACT);
/** Laptops and tablets in landscape: narrower side panels, smaller minimap. */
export const useMedium = () => useMedia("(max-width: 1279px)");

/** The theme in effect: the chosen one, or the device's for "system". */
export function useResolvedTheme(): "light" | "dark" {
  const theme = useView((s) => s.theme);
  const deviceDark = useMedia("(prefers-color-scheme: dark)");
  return theme === "system" ? (deviceDark ? "dark" : "light") : theme;
}
