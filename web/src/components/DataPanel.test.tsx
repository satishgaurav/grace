import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vite-plus/test";
import { newProject } from "../project";
import { useStore } from "../store";
import type { DataBlockResult, DataResult } from "../types";
import { DataPanel } from "./DataPanel";

afterEach(cleanup);

const block = (over: Partial<DataBlockResult>): DataBlockResult => ({
  block_id: "N",
  name: "NAND",
  role: "storage",
  state: "on",
  rate_in: 10.3e9,
  rate_out: 0,
  raw_out: 0,
  mission_avg_in: 0.2e9,
  mission_avg_out: 0,
  produced: [],
  line_rate: null,
  buffers: [],
  ram_int_need: 0,
  ram_int: 0,
  ram_blocks_need: 0,
  ram_blocks: 0,
  ram_ext_need: 0,
  comp_cores: 0,
  stages: [],
  controllers: [],
  routes: [],
  mem_read: 0,
  drain: null,
  drain_eol: null,
  fill_rate: 0,
  fill_rate_eol: 0,
  mem_free: 0,
  run_fill: 0,
  run_fill_eol: 0,
  overflow_s: null,
  overflow_eol_s: null,
  empty_s: null,
  proc_capacity: 0,
  proc_util: null,
  xcvr_need: 0,
  xcvr_avail: 0,
  io_need: 0,
  io_avail: 0,
  io_detail: [],
  pixel_bits: 0,
  mem_peak: 0,
  mem_usable: 0,
  mem_demand: 0,
  mem_packing: 1,
  mem_need: 0,
  mem_size: 0,
  sto_write_typ: 516e6,
  sto_write_eol: 168e6,
  devices: 3,
  devices_typ: 2.5,
  devices_eol: 7.66,
  capacity: 567 * 1024 ** 3,
  fill_s: 471,
  run_need: 0,
  mission_bytes: 4e15,
  mission_writes: 6690,
  endurance: 40000,
  sto_read: 0,
  read_util: null,
  day_in: 0,
  day_out: 0,
  playback_via: [],
  resources: [],
  areas: [],
  cfg_bits: 0,
  cfg_need: 0,
  cfg_size: 0,
  cfg_time: null,
  cfg_for: [],
  days_to_full: null,
  dl_capacity: 0,
  dl_live: 0,
  dl_playback: 0,
  dl_info_rate: 0,
  contact_s: 0,
  day_capacity: 0,
  util: 0.83,
  util_eol: 2.55,
  severity: "warn",
  ...over,
});

const result = (over: Partial<DataResult> = {}): DataResult => ({
  blocks: [block({})],
  links: [
    {
      link_id: "L1",
      provider: "S",
      dependent: "F",
      src_name: "CIS125",
      dst_name: "FPGA",
      label: "pixels",
      standard: "SERDES 8b/10b",
      rate: 15.5e9,
      capacity: 32e9,
      util: 0.484,
      payload: "processed",
      mission_avg: 0.31e9,
      back_rate: 0,
      own_fwd: 0,
      own_back: 0,
      half_duplex: false,
      bus: "",
      bus_rate: 0,
      bus_links: 0,
      standby: false,
      failover_load: 0,
      failover_util: null,
      severity: "ok",
    },
  ],
  issues: [],
  state: "IMAGING",
  max_util: 0.8,
  run_s: 0,
  mission_h: 43800,
  total_produced: 15.5e9,
  total_stored: 10.3e9,
  mission_stored: 4e15,
  day_produced: 0,
  day_downlinked: 0,
  paths: [],
  ...over,
});

describe("the Data tab", () => {
  it("lists the links and blocks with how busy they are, end of life included", () => {
    useStore.getState().load(newProject());
    render(<DataPanel data={result()} />);
    expect(screen.getByText("SERDES 8b/10b")).toBeTruthy();
    expect(screen.getByText("15.5 Gbit/s")).toBeTruthy();
    expect(screen.getByText(/83 %.*EOL 255 %/)).toBeTruthy();
    expect(screen.getByText(/3 × 516 MB\/s \(EOL 168 MB\/s\)/)).toBeTruthy();
  });

  it("selects the link when its row is clicked", () => {
    useStore.getState().load(newProject());
    render(<DataPanel data={result()} />);
    fireEvent.click(screen.getByText("pixels"));
    expect(useStore.getState().selectedEdge).toBe("link:L1");
  });

  it("explains how to start when there are no data links, and edits the margin", () => {
    useStore.getState().load(newProject());
    render(<DataPanel data={result({ links: [], blocks: [] })} />);
    expect(screen.getByText(/No data links yet/)).toBeTruthy();
    fireEvent.change(screen.getByRole("spinbutton", { name: /Margin/ }), {
      target: { value: "90" },
    });
    expect(useStore.getState().project.settings.data_max_util).toBe(0.9);
  });
});
