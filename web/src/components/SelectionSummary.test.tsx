import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vite-plus/test";
import { api } from "../api";
import type { SelectionMetrics } from "../types";
import { SelectionSummary } from "./SelectionSummary";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const level = { fit: 2808.4, mtbf: 356_074, r_mission: 0.97571 };
const metrics: SelectionMetrics = {
  power: {
    n_blocks: 2,
    p_in_external: 3.45,
    p_in_internal: 0,
    p_out_external: 0.165,
    p_heat: 3.23,
    p_load: 2.9,
    eff: 0.0478,
    p_iq: 0.00054,
    p_in_total: 3.45,
    share_of_source: 0.898,
    share_of_heat: 0.93,
  },
  kinds: { source: 0, regulator: 1, switch: 0, load: 1 },
  inputs: [{ from: "BUCK", to: "PMIC", rail: "VOUT", v: 3.6, i: 0.958, p: 3.45 }],
  outputs: [{ from: "PMIC", to: "LOAD_SW", rail: "VIN", v: 3.3, i: 0.05, p: 0.165 }],
  thermal: {
    hottest: { name: "FPGA", tj: 59.8 },
    min_headroom: { name: "FPGA", headroom: 6.2, tj_max: 66 },
  },
  issues: [
    { severity: "warn", block_id: "f", message: "FPGA: Tj 59.8 C within 10 C of limit 66 C" },
  ],
  reliability: {
    mission_h: 8760,
    mission_label: "8760 h",
    notes: [],
    loss_of_mission: level,
    no_major: null,
    full: null,
    blocks: [],
    fmeca: [],
    redundancy_groups: [],
  },
  share_of_system_fit: 0.922,
  blocks: [
    {
      block_id: "p",
      name: "PMIC",
      kind: "regulator",
      state: "on",
      pin: 3.45,
      pdiss: 0.33,
      p_iq: 0.00054,
      eff: 0.904,
      tj: 36.6,
      headroom: 88.4,
      included: true,
      fit: 221.3,
      share: 0.079,
      severity_label: "2SP",
      critical_item: true,
      severity: "ok",
    },
    {
      block_id: "f",
      name: "FPGA",
      kind: "load",
      state: "on",
      pin: 2.9,
      pdiss: 2.9,
      p_iq: 0,
      eff: null,
      tj: 59.8,
      headroom: 6.2,
      included: true,
      fit: 2587.1,
      share: 0.921,
      severity_label: "2SP",
      critical_item: true,
      severity: "warn",
    },
  ],
};

describe("SelectionSummary", () => {
  it("shows the section's power, rails, thermal margin and reliability", async () => {
    const spy = vi.spyOn(api, "selection").mockResolvedValue(metrics);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <SelectionSummary ids={["f", "p"]} />
        <SelectionSummary ids={["f", "p"]} part="details" />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Section: 2 blocks")).toBeTruthy();
    expect(spy.mock.calls[0][1]).toEqual(["f", "p"]);
    expect(spy).toHaveBeenCalledTimes(1); // summary and details share one request
    expect(screen.getByText("1 regulator, 1 load")).toBeTruthy();
    expect(screen.getByText("3.23 W")).toBeTruthy(); // heat inside
    expect(screen.getByText("93.0 % of system heat")).toBeTruthy();
    expect(await screen.findByText(/BUCK → PMIC/)).toBeTruthy(); // what feeds the section (details part)
    expect(screen.getByText("6.2 °C")).toBeTruthy(); // smallest Tj margin
    expect(screen.getByText("92.2 %")).toBeTruthy(); // share of the system's failure rate
    expect(screen.getByText(/FPGA: Tj 59.8 C within 10 C/)).toBeTruthy();
    const rows = screen.getAllByTitle("Select only this block").map((r) => r.textContent ?? "");
    expect(rows[0]).toMatch(/^FPGA/); // sorted by share of failures
  });
});
