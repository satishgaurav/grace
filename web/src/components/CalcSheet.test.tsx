import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vite-plus/test";
import { newProject } from "../project";
import { useCalcSheet, useStore } from "../store";
import type { SheetSection } from "../types";
import { CalcSheet } from "./CalcSheet";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  useCalcSheet.getState().close();
});

const sheet: SheetSection[] = [
  {
    id: "block-N",
    title: "Storage - NAND",
    kind: "storage",
    block_id: "N",
    link_id: null,
    status: "warn",
    items: [
      { head: "Speed" },
      {
        label: "Command & data time",
        value: 28.036,
        unit: "µs",
        how: "total per page / (MT/s x width / 8)",
        note: "",
        status: null,
      },
      { label: "Busy, typical", value: 83.43, unit: "%", how: "", note: "", status: "warn" },
      {
        columns: ["", "Per device [MB/s]"],
        rows: [
          ["Typical", 515.96],
          ["End of life (max)", 168.47],
        ],
        status: [null, null],
        info: false,
      },
    ],
  },
];

describe("the calculation sheet", () => {
  it("shows each step with its value, unit and how it was worked out", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify(sheet)));
    useStore.getState().load(newProject());
    useCalcSheet.getState().show("block-N");
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    await act(async () => {
      render(
        <QueryClientProvider client={qc}>
          <CalcSheet />
        </QueryClientProvider>,
      );
    });
    expect(await screen.findByText("Command & data time")).toBeTruthy();
    expect(screen.getByText("28.04")).toBeTruthy();
    expect(screen.getByText("total per page / (MT/s x width / 8)")).toBeTruthy();
    expect(screen.getByText("516")).toBeTruthy();
    expect(screen.getAllByText("Storage - NAND").length).toBe(2); // in the contents and as the heading
  });
});
