import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vite-plus/test";
import type { AnalyzeResponse } from "../types";
import { KpiBar } from "./KpiBar";

afterEach(cleanup);

const data = {
  analysis: {
    blocks: {},
    edges: [],
    issues: [{ severity: "error", block_id: "x", message: "Tj too high" }],
    summary: { p_source: 44.27, p_load: 32.9, p_conv_loss: 11.4, p_iq: 0.0117, eff: 0.742 },
    order: [],
    converged: true,
  },
  reliability: {
    mission_h: 43800,
    mission_label: "5 y",
    notes: [],
    loss_of_mission: { fit: 3044.5, mtbf: 328458, r_mission: 0.8752 },
    no_major: null,
    full: { fit: 3100, mtbf: 322580, r_mission: 0.873 },
    blocks: [],
    fmeca: [],
    redundancy_groups: [],
  },
} as AnalyzeResponse;

describe("KpiBar", () => {
  it("shows total power and loss-of-mission reliability, with the other levels on hover", () => {
    render(<KpiBar data={data} loading={false} />);
    expect(screen.getByText("44.3 W")).toBeTruthy();
    expect(screen.getByText(/load 32.9 W · loss 11.4 W · η 74.2 %/)).toBeTruthy();
    expect(screen.getByText("MTBF 37.5 y")).toBeTruthy();
    expect(screen.getByText(/3,044.5 FIT · R\(5 y\) 87.520 %/)).toBeTruthy();
    expect(screen.getByText("1 error")).toBeTruthy();
    expect(screen.getByTitle(/Full capability: MTBF 36.8 y/)).toBeTruthy();
  });

  it("says so before the first result arrives", () => {
    render(<KpiBar loading />);
    expect(screen.getByText(/no results yet/)).toBeTruthy();
  });
});
