// The project JSON (grace/model.py: Project.to_dict), as saved to and opened from .json files.

export type Kind = "source" | "regulator" | "switch" | "load";
export type Params = Record<string, unknown>;
export type Port = Record<string, unknown> & { name?: string };

export interface Block {
  id: string;
  kind: Kind;
  name: string;
  x: number;
  y: number;
  scale: number;
  state_overrides: Record<string, string>;
  params: Params;
  ports: Port[];
}

export interface Connection {
  src: string;
  src_port: number;
  dst: string;
  dst_port: number;
  priority: number;
  share: number;
}

/** Redundant parallel paths: the group works while ``k`` of its branches work (see reliability.BranchGroup). */
export interface BusPlace {
  dx: number;
  dy: number;
  h?: number;
}

export interface RedundancyGroup {
  id: string;
  name: string;
  mode: "active" | "standby";
  k: number;
  branches: string[][]; // block ids per branch
  /** standby: probability that switching in the next branch works (default: the project's switch_p) */
  switch_p?: number;
  /** where the user moved a bus bar (Bus.key -> offset from its automatic place) and the length they gave
   * it, if any; see groupBuses */
  bus_offsets?: Record<string, BusPlace>;
}

/** A non-power dependency: ``dependent`` loses its function when ``provider`` fails (a clock, reference,
 * enable or control/data link). No current flows (see Project.add_signal_link). */
export interface SignalLink {
  id: string;
  provider: string;
  dependent: string;
  label: string;
  /** a data link: data flows provider -> dependent over this interface (see datarate.py) */
  data?: boolean;
  standard?: string;
  lane_rate?: number; // bit/s per lane
  lanes?: number;
  efficiency?: number;
  // stage:N = the data after pipeline stage N; none = a control line, only its own traffic
  payload?: "auto" | "processed" | "raw" | "none" | `stage:${number}`;
  /** traffic of its own (bit/s), not from the data path: telemetry / status → and commands / replies ← */
  own_fwd?: number;
  own_back?: number;
  own_join?: boolean; // the own traffic → joins the data at the dependent (stored, downlinked)
  duplex?: "as the standard" | "full" | "half";
  bus?: string; // links with the same bus name share one capacity
  standby?: boolean; // a redundant link (main / redundant SpaceWire, Ethernet)
  fill?: boolean; // the links out of a block with this set split its data by what each can take
  /** into a memory: what is written is read back over the same link (one bus, both ways) */
  read_back?: boolean;
  back_share?: number;
  /** the function inside a processor the link starts from / ends on (a stage id; see project.stagesOf) */
  src_fn?: string;
  dst_fn?: string;
  share?: number; // 0..1
}

export interface Project {
  version: number;
  id: string;
  settings: Record<string, unknown>;
  system_states: string[];
  blocks: Block[];
  connections: Connection[];
  redundancy_groups?: RedundancyGroup[];
  signal_links?: SignalLink[];
  /** Signal links a KiCad import found, until the user accepts or dismisses them. */
  link_suggestions?: LinkSuggestion[];
  /** The whole spacecraft: product tree and development models (see system.ts). */
  system?: SystemData;
}

/** One item of the product tree (system > subsystem > assembly > part); its fields are schema.system.item_fields. */
export interface SystemItem {
  id: string;
  parent: string | null;
  name: string;
  /** where it sits on its parent's diagram */
  x?: number;
  y?: number;
  /** its own board (absent while the project shows it, see SystemData.board_item) */
  board?: Board;
  /** its thermal network (see ThermalNet) */
  thermal?: ThermalNet;
  [key: string]: unknown;
}

/** A lumped thermal network: nodes (fields: schema.system.thermal_node_fields) and the links between them. */
export interface ThermalNet {
  nodes: ThermalNode[];
  links: ThermalLink[];
}

export interface ThermalNode {
  id: string;
  name: string;
  /** the product-tree item it stands for (its dissipation, and the temperature it gets) */
  item?: string | null;
  kind?: "node" | "boundary";
  x?: number;
  y?: number;
  [key: string]: unknown;
}

export interface ThermalLink {
  id: string;
  a: string;
  b: string;
  kind: "conductive" | "radiative";
  label?: string;
  [key: string]: unknown;
}

/** The mission: orbit and thermal cases (fields: schema.system.mission_fields) and the operating modes. */
export interface Mission {
  modes?: MissionMode[];
  [key: string]: unknown;
}

export interface MissionMode {
  id: string;
  name: string;
  share: number;
  notes?: string;
  /** the items on in this mode */
  on: string[];
}

/** What the Board editor works on: one power tree with its links and states. */
export interface Board {
  system_states: string[];
  blocks: Block[];
  connections: Connection[];
  redundancy_groups: RedundancyGroup[];
  signal_links: SignalLink[];
}

export type InterfaceType = "power" | "data" | "mechanical" | "thermal";

/** A line between two items of the product tree. */
export interface SystemInterface {
  id: string;
  a: string;
  b: string;
  type: InterfaceType;
  label?: string;
  [key: string]: unknown;
}

/** What a development model keeps of the project while another one is shown. */
export interface ModelSnapshot extends Board {
  items: SystemItem[];
  board_item?: string | null;
  root_board?: Board | null;
  interfaces?: SystemInterface[] | null;
}

/** A development model (BBM, EM, QM, FM ...) at one revision. */
export interface SystemModel {
  id: string;
  level: string;
  rev: string;
  status: string;
  date: string;
  notes: string;
  /** frozen content; absent on the active model (the project shows it) */
  snapshot?: ModelSnapshot;
}

export interface SystemData {
  items: SystemItem[];
  models?: SystemModel[];
  active_model?: string | null;
  /** the item whose board the project shows at its top level (null: the project's own board) */
  board_item?: string | null;
  /** the project's own board while an item's is shown */
  root_board?: Board | null;
  interfaces?: SystemInterface[];
  mission?: Mission;
}

export interface SystemItemResult {
  id: string;
  name: string;
  level: string;
  discipline: string;
  depth: number;
  qty: number;
  mass: number;
  mass_margin: number;
  power: number;
  r_mission: number;
  unrel: number;
  has_rel: boolean;
  rel_missing: boolean;
  t_env: [number, number] | null;
  t_margin: number | null;
  n_parts: number;
  n_blocks: number;
  power_in: number;
  power_out: number;
  /** operating share of the mission: from the modes it is on in, or its own */
  share: number;
  /** where t_env comes from */
  t_source: "thermal" | "entered" | "parent" | null;
  /** °C its board's failure rates are taken at (null: the project's ambient) */
  t_board: number | null;
}

export type ThermalCase = "hot" | "cold";

export interface ThermalNodeResult {
  id: string;
  name: string;
  item: string | null;
  t: Record<ThermalCase, number | null>;
  heater: Record<ThermalCase, number>;
  dissipation: Record<ThermalCase, number>;
  absorbed: Record<ThermalCase, number>;
  radiated: Record<ThermalCase, number>;
}

export interface ThermalResult {
  owner: string;
  nodes: ThermalNodeResult[];
  links: { id: string; flow: Record<ThermalCase, number> }[];
  heater: Record<ThermalCase, number>;
  converged: boolean;
  floating: string[];
  issues: string[];
}

export interface MissionResult {
  altitude_km: number;
  period_min: number;
  earth_view: number;
  beta_star: number;
  shares_sum: number;
  cases: Record<
    ThermalCase,
    { beta: number; eclipse: number; eclipse_min: number; mode: string | null }
  >;
}

export interface InterfaceResult {
  id: string;
  a: string;
  b: string;
  type: InterfaceType;
  label: string;
  power: number;
  rate: number;
}

export interface SystemResult {
  items: SystemItemResult[];
  mission_h: number;
  mass: number;
  mass_margin: number;
  system_margin: number;
  mass_total: number;
  power: number;
  r_mission: number;
  curve: [number, number][];
  issues: { item_id: string | null; severity: "error" | "warn" | "info"; message: string }[];
  by_discipline: Record<
    string,
    { mass: number; mass_margin: number; power: number; n_parts: number }
  >;
  interfaces: InterfaceResult[];
  mission: MissionResult;
  modes: { id: string; name: string; share: number; power: number }[];
  thermal: ThermalResult[];
  heater_power: Record<ThermalCase, number>;
}

export interface ModelSummary {
  id: string;
  label: string;
  mass: number;
  mass_total: number;
  power: number;
  r_mission: number | null;
  n_items: number;
  n_parts: number;
  n_blocks: number;
  issues: number;
}

export interface ModelComparison {
  a: ModelSummary;
  b: ModelSummary;
  items: {
    id: string;
    name: string;
    change: "added" | "removed" | "changed";
    fields: { key: string; label: string; a: unknown; b: unknown }[];
  }[];
  blocks: { added: string[]; removed: string[]; changed: string[] };
  interfaces: { added: string[]; removed: string[]; changed: string[] };
  /** items whose thermal network changed */
  thermal: string[];
  /** items whose status alone changed */
  status_only: number;
}

export interface LinkSuggestion {
  provider: string;
  dependent: string;
  label: string;
  why: string; // e.g. "U29 OUTPUT_Q -> U1 MCLK_P on MCLK_P"
}

export interface FieldSpec {
  key: string;
  label: string;
  type: "float" | "int" | "str" | "bool" | "choice";
  default: unknown;
  unit: string;
  scale: number;
  lo: number;
  hi: number;
  decimals: number;
  choices: string[];
  tip: string;
  /** other display units: [label, scale] (display = stored / scale); the choice is kept as "<key>__unit" */
  units?: [string, number][];
  /** choice fields: text to show for each choice (default: the choice itself) */
  labels?: string[];
}

export interface Schema {
  kinds: Kind[];
  component_fields: FieldSpec[];
  state_fields: FieldSpec[];
  block_fields: Record<Kind, FieldSpec[]>;
  port_fields: Record<Kind, FieldSpec[]>;
  reliability_fields: FieldSpec[];
  failure_effects: string[];
  severity_choices: string[];
  redundancy_choices: string[];
  defaults: Record<Kind, { params: Params; ports: Port[] }>;
  data: DataSchema;
  system: {
    item_fields: Record<string, FieldSpec[]>;
    model_fields: FieldSpec[];
    model_names: Record<string, string>;
    interface_fields: FieldSpec[];
    interface_type_fields: Record<InterfaceType, string[]>;
    mission_fields: Record<string, FieldSpec[]>;
    mode_fields: FieldSpec[];
    thermal_node_fields: FieldSpec[];
    thermal_link_fields: FieldSpec[];
  };
}

export type DataRole =
  | "none"
  | "producer"
  | "processor"
  | "memory"
  | "storage"
  | "downlink"
  | "config";

export interface DataSchema {
  roles: DataRole[];
  block_fields: FieldSpec[];
  producer_fields: FieldSpec[];
  channel_fields: FieldSpec[];
  processor_fields: FieldSpec[];
  buffer_fields: FieldSpec[];
  memory_fields: FieldSpec[];
  storage_fields: FieldSpec[];
  link_fields: FieldSpec[];
  downlink_fields: FieldSpec[];
  stage_fields: FieldSpec[];
  config_fields: FieldSpec[];
  modulations: Record<string, number>;
  link_standards: Record<string, Params & { note: string }>;
  memory_standards: Record<string, Params>;
  nand_interfaces: Record<string, number>;
  /** catalogue FPGA -> the processor fields it fills (RAM, block size, transceivers, I/O) */
  fpga_parts: Record<string, Params>;
}

/** One line of the calculation sheet (datacalc.py): a row, a heading or a table. */
export type SheetItem =
  | {
      label: string;
      value: number | string;
      unit: string;
      how: string;
      note: string;
      status: "ok" | "warn" | "error" | null;
    }
  | { head: string }
  | {
      columns: string[];
      rows: (number | string)[][];
      status: ("ok" | "warn" | "error" | null)[];
      info: boolean;
      wrap?: boolean; // long cells wrap (the lifecycle's paths)
    };

export interface SheetSection {
  id: string;
  title: string;
  kind: "summary" | "orbit" | "producer" | "processor" | "memory" | "storage" | "downlink" | "link";
  block_id: string | null;
  link_id: string | null;
  status: "ok" | "warn" | "error";
  items: SheetItem[];
}

export interface PartTemplate {
  key: string;
  category: string;
  label: string;
  kind: Kind;
  name: string;
  params: Params;
  ports: Port[];
  scope: "builtin" | "global" | "project";
}

export interface PortResult {
  name: string;
  v: number | null;
  i: number;
  p: number;
}

export interface BlockResult {
  block_id: string;
  name: string;
  kind: Kind;
  powered: boolean;
  vin: number | null;
  iin: number;
  pin: number;
  pout: number;
  pdiss: number;
  p_iq: number;
  eff: number | null;
  tj: number | null;
  inputs: PortResult[];
  outputs: PortResult[];
  severity: "ok" | "warn" | "error";
  state: "on" | "idle" | "off";
}

export interface Issue {
  severity: "error" | "warn" | "info";
  block_id: string | null;
  message: string;
}

export interface EdgeResult {
  src: string;
  src_port: number;
  dst: string;
  dst_port: number;
  v: number | null;
  i: number;
  p: number;
}

export interface Analysis {
  blocks: Record<string, BlockResult>;
  edges: EdgeResult[];
  issues: Issue[];
  summary: {
    p_source: number;
    p_load: number;
    p_conv_loss: number;
    p_iq: number;
    eff: number | null;
  };
  order: string[];
  converged: boolean;
}

export interface SuccessLevel {
  fit: number;
  mtbf: number | null;
  r_mission: number | null;
  curve?: [number, number][];
}

export interface BlockReliability {
  block_id: string;
  name: string;
  kind: Kind;
  included: boolean;
  note: string;
  tj: number | null;
  af: number;
  fit: number;
  mtbf: number | null;
  share: number;
  severity: number;
  severity_label: string;
  worst_level: number;
  critical_item: boolean;
  redundant: boolean;
  in_group: boolean;
  in_branch: string;
  /** names of the blocks lost with it, step by step (powered or signalled by it, then by those, ...) */
  takes_out: string[][];
  /** share of the mission it operates (on or idle) under the mission profile; 1 without one */
  duty: number;
}

export interface GroupResult {
  name: string;
  mode: "active" | "standby";
  k: number;
  n: number;
  branches: string[][]; // block names per branch
  r_mission: number;
  fit: number;
  r_branches: number[];
}

export interface FmecaRow {
  block_id: string;
  block_name: string;
  mode: string;
  share: number;
  effect: string;
  fit: number;
  end_effect: string;
  severity_label: string;
  level: number;
  probability: number;
  pn: number;
  pn_name: string;
  sn: number;
  cn: number;
  critical_item: boolean;
  propagates: boolean;
  detection: string;
  hits: string[];
  // FMECA worksheet text (ECSS-Q-ST-30-02), from the block's failure modes
  function: string;
  cause: string;
  local_effect: string;
  provisions: string;
  remarks: string;
}

export interface Reliability {
  mission_h: number;
  mission_label: string;
  notes: string[];
  loss_of_mission: SuccessLevel;
  no_major: SuccessLevel | null;
  full: SuccessLevel | null;
  blocks: BlockReliability[];
  fmeca: FmecaRow[];
  redundancy_groups: GroupResult[];
}

export interface DataBuffer {
  name: string;
  place: "internal" | "external";
  bits: number;
  blocks: number;
}

/** One block's data budget (datarate.DataBlock): rates in bit/s, sizes in bits / bytes as named. */
export interface DataBlockResult {
  block_id: string;
  name: string;
  role: DataRole;
  state: string;
  rate_in: number;
  rate_out: number;
  raw_out: number;
  mission_avg_in: number;
  mission_avg_out: number;
  produced: { name: string; rate: number; line_rate: number | null }[];
  line_rate: number | null;
  buffers: DataBuffer[];
  ram_int_need: number;
  ram_int: number;
  ram_blocks_need: number;
  ram_blocks: number;
  ram_ext_need: number;
  comp_cores: number;
  stages: {
    id: string;
    needed: number;
    fitted: number;
    util: number | null;
    x?: number | null;
    y?: number | null;
    name: string;
    kind: "pass" | "discard" | "reduce" | "add";
    factor: number;
    pct: number;
    ratio: number;
    rate_in: number; // includes rate_read
    rate_out: number;
    rate_read?: number; // bit/s played back from a storage through it (a two-way link)
    area: string; // the part of the design it belongs to
    lut: number; // x instances
    ff: number;
    dsp: number;
    core_rate: number;
    cores: number;
    core_ram: number;
  }[];
  controllers: { what: string; to: string; count: number; detail: string }[];
  // processor: its logic against the part's, and its functions by area of the design
  resources: { what: string; need: number; avail: number; util: number | null }[];
  areas: {
    name: string;
    functions: string[];
    lut: number;
    ff: number;
    dsp: number;
    ram: number;
    rate_in: number;
    rate_out: number;
    links: number;
  }[];
  // configuration memory
  cfg_bits: number;
  cfg_need: number;
  cfg_size: number;
  cfg_time: number | null;
  cfg_for: { name: string; standard: string; bits: number; rate: number; time: number | null }[];
  routes: { from: string; to: string; share: number; rate: number }[];
  mem_read: number; // bit/s read back along a memory's outgoing links
  // a memory as a buffer (datarate.DataBlock): read back no faster than what follows takes
  drain: number | null; // bit/s, null = as fast as written
  drain_eol: number | null;
  fill_rate: number; // bit/s it fills at
  fill_rate_eol: number;
  mem_free: number; // bytes
  run_fill: number; // bytes held at the end of the longest run
  run_fill_eol: number;
  overflow_s: number | null;
  overflow_eol_s: number | null;
  empty_s: number | null;
  proc_capacity: number; // bit/s, 0 = not set
  proc_util: number | null;
  xcvr_need: number;
  xcvr_avail: number;
  io_need: number;
  io_avail: number;
  io_detail: { what: string; standard: string; pins: number; xcvr: number; note: string }[];
  pixel_bits: number;
  mem_peak: number; // B/s
  mem_usable: number;
  mem_demand: number;
  mem_packing: number;
  mem_need: number; // bits
  mem_size: number;
  sto_write_typ: number; // B/s per device
  sto_write_eol: number;
  devices: number;
  devices_typ: number;
  devices_eol: number;
  capacity: number; // bytes
  fill_s: number | null;
  run_need: number; // bytes
  mission_bytes: number;
  mission_writes: number;
  endurance: number;
  sto_read: number; // B/s per device, 0 = reads not counted
  read_util: number | null;
  day_in: number; // bytes per day, mission average
  day_out: number;
  // played back through processors / relays during contacts, per downlink
  playback_via: { downlink: string; name: string; rate: number; contact_s: number }[];
  days_to_full: number | null;
  dl_capacity: number; // bit/s
  dl_live: number;
  dl_playback: number;
  dl_info_rate: number;
  contact_s: number; // ground contact seconds per day
  day_capacity: number; // bytes a day
  util: number | null;
  util_eol: number | null;
  severity: "ok" | "warn" | "error";
}

export interface DataLinkResult {
  link_id: string;
  provider: string;
  dependent: string;
  src_name: string;
  dst_name: string;
  label: string;
  standard: string;
  rate: number; // bit/s
  capacity: number; // bit/s usable, 0 = checked on the memory / storage block
  util: number | null;
  payload: string; // processed | raw | none | stage:N
  mission_avg: number;
  back_rate: number; // two-way: bit/s read back over it
  own_fwd: number; // bit/s of its own traffic →, included in rate
  own_back: number; // bit/s of its own traffic ←
  half_duplex: boolean;
  bus: string; // shared bus: util is the whole bus's
  bus_rate: number; // bit/s over every link on the bus, both ways
  bus_links: number;
  standby: boolean; // redundant: carries nothing until the main fails
  failover_load: number; // bit/s it would carry alone
  failover_util: number | null;
  severity: "ok" | "warn" | "error";
}

export interface DataResult {
  blocks: DataBlockResult[];
  links: DataLinkResult[];
  issues: Issue[];
  state: string | null;
  max_util: number;
  run_s: number;
  mission_h: number;
  total_produced: number;
  total_stored: number;
  mission_stored: number;
  day_produced: number; // bytes per day
  day_downlinked: number;
  /** each way data goes, producer first: what arrives at each step (bit/s) and what happens there */
  paths: {
    block_id: string;
    name: string;
    role: DataRole;
    rate: number;
    note: string;
    via: string;
    label: string;
  }[][];
}

export interface AnalyzeResponse {
  analysis: Analysis;
  reliability: Reliability;
  data?: DataResult;
  system?: SystemResult | null;
}

export interface ImportReport {
  source: string;
  summary: string;
  warnings: string[];
  regulators: string[];
  switches: string[];
  loads: string[];
  sources: string[];
  merged: string[];
  from_library: string[];
  lookup_candidates: string[];
  link_suggestions: string[];
}

export interface LookupResult {
  query: string;
  ok: boolean;
  error: string;
  data: Record<string, unknown> | null;
  warnings: string[];
  cost_usd: number;
  template?: PartTemplate;
}

export interface Crossing {
  from: string;
  to: string;
  rail: string;
  v: number | null;
  i: number;
  p: number;
}

export interface SelectionRow {
  block_id: string;
  name: string;
  kind: Kind;
  state: string;
  pin: number;
  pdiss: number;
  p_iq: number;
  eff: number | null;
  tj: number | null;
  headroom: number | null;
  included: boolean;
  fit: number | null;
  share: number;
  severity_label: string;
  critical_item: boolean;
  severity: "ok" | "warn" | "error";
}

export interface SelectionMetrics {
  power: {
    n_blocks: number;
    p_in_external: number;
    p_in_internal: number;
    p_out_external: number;
    p_heat: number;
    p_load: number;
    eff: number | null;
    p_iq: number;
    p_in_total: number;
    share_of_source: number | null;
    share_of_heat: number | null;
  };
  kinds: Record<Kind, number>;
  inputs: Crossing[];
  outputs: Crossing[];
  thermal: {
    hottest: { name: string; tj: number } | null;
    min_headroom: { name: string; headroom: number; tj_max: number } | null;
  };
  issues: Issue[];
  reliability: Reliability;
  share_of_system_fit: number | null;
  blocks: SelectionRow[];
}
