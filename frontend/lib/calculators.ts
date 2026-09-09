// Calculator form schemas. Field names/types/defaults mirror
// backend/app/calc_models.py exactly (which itself mirrors the underlying
// calculators/*.py function signatures). Option lists for selects are
// fetched at runtime from GET /calculators/meta rather than duplicated here.

export type FieldType = "number" | "text" | "select" | "checkbox" | "fixture_counts";

export interface FieldSchema {
  name: string;
  label: string;
  type: FieldType;
  defaultValue?: number | string | boolean;
  step?: number;
  optionsKey?: string; // looked up in CalculatorMeta at render time
  optional?: boolean; // omit from payload when blank
  help?: string;
}

export interface CalculatorSchema {
  key: string;
  title: string;
  clauseRef: string;
  endpoint: string; // appended to /calculators/
  fields: FieldSchema[];
  isMultiZone?: boolean; // special-cased repeating-row form
}

export interface CalculatorMeta {
  pipe_fixture_types: Record<string, string>;
  ventilation_space_types: string[];
  carpark_usage_categories: string[];
  hot_water_occupancy_types: string[];
  tmv_outlet_types: string[];
  stormwater_surface_types: string[];
  refrigerants: string[];
  refrigerant_toxicity_classes: string[];
  refrigerant_flammability_classes: string[];
  refrigerant_location_classes: string[];
  refrigerant_occupancy_variants_a1: Record<string, string>;
  refrigerant_occupancy_variants_a2: Record<string, string>;
  refrigerant_h0_locations: string[];
  heat_load_activity_types: string[];
  heat_load_orientations: string[];
}

export const CALCULATORS: CalculatorSchema[] = [
  {
    key: "pipe-sizing",
    title: "AS 3500.1 Pipe Sizing",
    clauseRef: "AS 3500.1-2021 Pressure Drop Table method",
    endpoint: "pipe-sizing",
    fields: [
      { name: "fixture_counts", label: "Fixture schedule", type: "fixture_counts", optionsKey: "pipe_fixture_types" },
      { name: "hm", label: "Main pressure available, Hm (m head)", type: "number", defaultValue: 20 },
      { name: "hs", label: "Static lift, Hs (m head)", type: "number", defaultValue: 3 },
      { name: "hx", label: "Other losses, Hx (m head)", type: "number", defaultValue: 2 },
      { name: "index_length_m", label: "Index run length (m)", type: "number", defaultValue: 25 },
    ],
  },
  {
    key: "ventilation-multi-zone",
    title: "AS 1668.2 Ventilation — Multi-zone",
    clauseRef: "AS 1668.2-2012 Table 2, Cl. 4.3",
    endpoint: "ventilation/multi-zone",
    isMultiZone: true,
    fields: [],
  },
  {
    key: "ventilation-carpark",
    title: "AS 1668.2 Ventilation — Carpark",
    clauseRef: "AS 1668.2-2012 Cl. 4.4.3 (simple method)",
    endpoint: "ventilation/carpark",
    fields: [
      { name: "n1", label: "Number of parking spaces (n1)", type: "number", defaultValue: 30 },
      { name: "floor_area_m2", label: "Floor area (m²)", type: "number", defaultValue: 900 },
      { name: "usage_category", label: "Usage category", type: "select", optionsKey: "carpark_usage_categories" },
      { name: "special_vehicle_population", label: "Special vehicle population", type: "checkbox", defaultValue: false },
      { name: "attendant_parking", label: "Attendant parking", type: "checkbox", defaultValue: false },
    ],
  },
  {
    key: "hot-water-storage",
    title: "AS 3500.4 Hot Water — Storage Volume",
    clauseRef: "AS/NZS 3500.4-2021 Cl. 4.2",
    endpoint: "hot-water/storage",
    fields: [
      { name: "occupancy_type", label: "Occupancy type", type: "select", optionsKey: "hot_water_occupancy_types" },
      { name: "num_persons", label: "Number of persons", type: "number", defaultValue: 4 },
    ],
  },
  {
    key: "hot-water-tmv",
    title: "AS 3500.4 Hot Water — TMV Requirement",
    clauseRef: "PCA B2D5 (NCC 2022 Volume Three)",
    endpoint: "hot-water/tmv",
    fields: [
      { name: "supply_temp_c", label: "Supply / storage temperature (°C)", type: "number", defaultValue: 65, step: 0.5 },
      { name: "outlet_type", label: "Outlet type", type: "select", optionsKey: "tmv_outlet_types" },
    ],
  },
  {
    key: "stormwater-flow",
    title: "AS 3500.3 Stormwater — Rational Method",
    clauseRef: "AS 3500.3 — Q = CIA/360",
    endpoint: "stormwater/flow",
    fields: [
      { name: "catchment_area_m2", label: "Catchment area (m²)", type: "number", defaultValue: 500 },
      { name: "surface_type", label: "Surface type", type: "select", optionsKey: "stormwater_surface_types" },
      { name: "aep_percent", label: "AEP (%)", type: "number", defaultValue: 5, step: 0.5 },
      { name: "time_of_concentration_min", label: "Time of concentration (min)", type: "number", defaultValue: 10 },
    ],
  },
  {
    key: "stormwater-pipe-sizing",
    title: "AS 3500.3 Stormwater — Pipe Sizing",
    clauseRef: "AS 3500.3 — standard pipe sizes",
    endpoint: "stormwater/pipe-sizing",
    fields: [
      { name: "design_flow_ls", label: "Design flow (L/s)", type: "number", defaultValue: 25 },
      { name: "grade_percent", label: "Grade (%)", type: "number", defaultValue: 1, step: 0.1 },
      { name: "material", label: "Material", type: "text", defaultValue: "upvc" },
    ],
  },
  {
    key: "refrigerant-charge",
    title: "AS 5149 Refrigerant Charge Limit",
    clauseRef: "AS 5149 Tables A.1 / A.2",
    endpoint: "refrigerant-charge",
    fields: [
      { name: "actual_charge_kg", label: "Actual charge (kg)", type: "number", defaultValue: 5, step: 0.1 },
      { name: "refrigerant", label: "Refrigerant", type: "select", optionsKey: "refrigerants" },
      { name: "toxicity_class", label: "Toxicity class", type: "select", optionsKey: "refrigerant_toxicity_classes" },
      { name: "flammability_class", label: "Flammability class", type: "select", optionsKey: "refrigerant_flammability_classes" },
      { name: "location_class", label: "Location class", type: "select", optionsKey: "refrigerant_location_classes" },
      { name: "occupancy_variant_a1", label: "Occupancy variant (Table A.1)", type: "select", optionsKey: "refrigerant_occupancy_variants_a1" },
      { name: "occupancy_variant_a2", label: "Occupancy variant (Table A.2)", type: "select", optionsKey: "refrigerant_occupancy_variants_a2" },
      { name: "room_volume_m3", label: "Room volume (m³)", type: "number", defaultValue: 50 },
      { name: "floor_area_m2", label: "Floor area (m²)", type: "number", optional: true },
      { name: "h0_location", label: "h0 release location", type: "select", optionsKey: "refrigerant_h0_locations", optional: true },
      { name: "is_sealed_absorption", label: "Sealed absorption system", type: "checkbox", defaultValue: false },
      { name: "emergency_exits_available", label: "Emergency exits available", type: "checkbox", defaultValue: true },
    ],
  },
  {
    key: "heat-load",
    title: "AIRAH DA09 Heat Load Estimation",
    clauseRef: "AIRAH DA09 Section 9",
    endpoint: "heat-load",
    fields: [
      { name: "area", label: "Room area (m²)", type: "number", defaultValue: 50 },
      { name: "height", label: "Room height (m)", type: "number", defaultValue: 3, step: 0.1 },
      { name: "n_people", label: "Number of people", type: "number", defaultValue: 5 },
      { name: "activity_type", label: "Activity type", type: "select", optionsKey: "heat_load_activity_types" },
      { name: "orientation", label: "Glazing orientation", type: "select", optionsKey: "heat_load_orientations" },
      { name: "glazing_area", label: "Glazing area (m²)", type: "number", defaultValue: 0 },
      { name: "net_wall_area", label: "Net external wall area (m²)", type: "number", defaultValue: 0 },
      { name: "roof_area", label: "Roof area (m²)", type: "number", defaultValue: 0 },
      { name: "ach", label: "Infiltration (ACH)", type: "number", defaultValue: 0.5, step: 0.1 },
    ],
  },
];
