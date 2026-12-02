// The project JSON is the same file the desktop app saves (powertree/model.py: Project.to_dict).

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

export interface Project {
  version: number;
  id: string;
  settings: Record<string, unknown>;
  system_states: string[];
  blocks: Block[];
  connections: Connection[];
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
}

export interface AnalyzeResponse {
  analysis: Analysis;
  reliability: Reliability;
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
