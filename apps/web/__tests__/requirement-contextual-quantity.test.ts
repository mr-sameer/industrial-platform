import { describe, expect, it } from "vitest";

import { detectAmbiguousTechnicalMentions, extractTechnicalCriteria } from "@/lib/requirement";

/**
 * Requirement Intelligence V2 — Parts 3 & 4 (technical quantity
 * coverage + contextual/unanchored quantity detection). Real buyer
 * validation found "capable of at least 15 m³/hr at 150 m head"
 * produced NO Flow Rate signal of any kind — not extracted, not even
 * flagged ambiguous — because the buyer never wrote "flow"/"discharge"
 * anywhere; only the unit (m³/hr) named it. This is the single most
 * severe real finding of that validation: the buyer's own headline
 * number disappeared with zero trace.
 *
 * The fix is a bare "motor"/"flow" alias (ordinary industrial
 * shorthand) PLUS a genuinely alias-free contextual fallback for units
 * distinctive enough to stand alone (kW, m3/hr/m³/hr — never Head's
 * bare "m", see isAliasOptionalUnit's own docstring for why).
 */

const MOTOR_POWER_ID = "spec-motor-power";
const FLOW_RATE_ID = "spec-flow-rate";
const HEAD_ID = "spec-head";
const PUMP_TYPE_ID = "spec-pump-type";
const SPECS = [
  { id: MOTOR_POWER_ID, category_id: "cat-pumps", name: "Motor Power", unit: "kW", datatype: "number" as const, enum_options: null, required: false },
  { id: FLOW_RATE_ID, category_id: "cat-pumps", name: "Flow Rate", unit: "m3/hr", datatype: "number" as const, enum_options: null, required: false },
  { id: HEAD_ID, category_id: "cat-pumps", name: "Head", unit: "m", datatype: "number" as const, enum_options: null, required: false },
  { id: PUMP_TYPE_ID, category_id: "cat-pumps", name: "Pump Type", unit: null, datatype: "text" as const, enum_options: null, required: false },
];

describe("Part 3 — natural industrial phrasing for Flow Rate", () => {
  it("'flow 15 m3/hr' (bare alias, no operator) is not a hard criterion — but is a visible ambiguous mention", () => {
    expect(extractTechnicalCriteria("flow 15 m3/hr", SPECS)).toEqual([]);
    expect(detectAmbiguousTechnicalMentions("flow 15 m3/hr", SPECS)).toEqual([{ specificationName: "Flow Rate" }]);
  });

  it("'flow rate 15 m3/hr' (existing alias, no operator) — ambiguous, not a criterion", () => {
    expect(extractTechnicalCriteria("flow rate 15 m3/hr", SPECS)).toEqual([]);
    expect(detectAmbiguousTechnicalMentions("flow rate 15 m3/hr", SPECS)).toEqual([{ specificationName: "Flow Rate" }]);
  });

  it("'minimum flow 15 m3/hr' — real operator + bare alias produces a real criterion", () => {
    expect(extractTechnicalCriteria("minimum flow 15 m3/hr", SPECS)).toEqual([
      { specification_id: FLOW_RATE_ID, operator: "gte", value: 15 },
    ]);
  });

  it("'at least 15 m3/hr flow' — operator, number, unit, bare alias (postfix)", () => {
    expect(extractTechnicalCriteria("at least 15 m3/hr flow", SPECS)).toEqual([
      { specification_id: FLOW_RATE_ID, operator: "gte", value: 15 },
    ]);
  });

  it("'discharge 15 m3/hr' (existing alias, no operator) — ambiguous, not a criterion", () => {
    expect(extractTechnicalCriteria("discharge 15 m3/hr", SPECS)).toEqual([]);
    expect(detectAmbiguousTechnicalMentions("discharge 15 m3/hr", SPECS)).toEqual([{ specificationName: "Flow Rate" }]);
  });
});

describe("Part 3 — natural industrial phrasing for Head", () => {
  it("'150 m head' (bare, no operator) — ambiguous, never a fabricated criterion", () => {
    expect(extractTechnicalCriteria("150 m head", SPECS)).toEqual([]);
    expect(detectAmbiguousTechnicalMentions("150 m head", SPECS)).toEqual([{ specificationName: "Head" }]);
  });

  it("'150m head' (no space before the unit)", () => {
    expect(detectAmbiguousTechnicalMentions("150m head", SPECS)).toEqual([{ specificationName: "Head" }]);
  });

  it("'head of 150 m' (no operator — just 'of') — ambiguous, never a fabricated criterion", () => {
    expect(extractTechnicalCriteria("head of 150 m", SPECS)).toEqual([]);
    expect(detectAmbiguousTechnicalMentions("head of 150 m", SPECS)).toEqual([{ specificationName: "Head" }]);
  });

  it("'minimum head 150 m' — real operator produces a real criterion", () => {
    expect(extractTechnicalCriteria("minimum head 150 m", SPECS)).toEqual([
      { specification_id: HEAD_ID, operator: "gte", value: 150 },
    ]);
  });

  it("'at least 150 m head' — real operator produces a real criterion", () => {
    expect(extractTechnicalCriteria("at least 150 m head", SPECS)).toEqual([
      { specification_id: HEAD_ID, operator: "gte", value: 150 },
    ]);
  });
});

describe("Part 3 — natural industrial phrasing for Motor Power", () => {
  it("'15 kW motor' (bare alias, no operator) — ambiguous, not a criterion", () => {
    expect(extractTechnicalCriteria("15 kW motor", SPECS)).toEqual([]);
    expect(detectAmbiguousTechnicalMentions("15 kW motor", SPECS)).toEqual([{ specificationName: "Motor Power" }]);
  });

  it("'motor power 15 kW' (no operator) — ambiguous, not a criterion", () => {
    expect(extractTechnicalCriteria("motor power 15 kW", SPECS)).toEqual([]);
    expect(detectAmbiguousTechnicalMentions("motor power 15 kW", SPECS)).toEqual([{ specificationName: "Motor Power" }]);
  });

  it("'motor not exceeding 15 kW' — the exact real buyer phrase, bare alias + new LTE phrase", () => {
    expect(extractTechnicalCriteria("motor not exceeding 15 kW", SPECS)).toEqual([
      { specification_id: MOTOR_POWER_ID, operator: "lte", value: 15 },
    ]);
  });

  it("'motor power not more than 15 kW'", () => {
    expect(extractTechnicalCriteria("motor power not more than 15 kW", SPECS)).toEqual([
      { specification_id: MOTOR_POWER_ID, operator: "lte", value: 15 },
    ]);
  });

  it("'motor up to 15 kW'", () => {
    expect(extractTechnicalCriteria("motor up to 15 kW", SPECS)).toEqual([
      { specification_id: MOTOR_POWER_ID, operator: "lte", value: 15 },
    ]);
  });

  it("'maximum motor power 15 kW'", () => {
    expect(extractTechnicalCriteria("maximum motor power 15 kW", SPECS)).toEqual([
      { specification_id: MOTOR_POWER_ID, operator: "lte", value: 15 },
    ]);
  });
});

describe("Part 4 — contextual/unanchored quantity detection (no spec-name word at all)", () => {
  it("'at least 15 m³/hr' with zero mention of flow/discharge resolves via the unit alone", () => {
    expect(extractTechnicalCriteria("capable of at least 15 m³/hr", SPECS)).toEqual([
      { specification_id: FLOW_RATE_ID, operator: "gte", value: 15 },
    ]);
  });

  it("'15 m³/hr minimum' (postfix, no alias) also resolves via the unit alone", () => {
    expect(extractTechnicalCriteria("15 m³/hr minimum", SPECS)).toEqual([
      { specification_id: FLOW_RATE_ID, operator: "gte", value: 15 },
    ]);
  });

  it("'not exceeding 15 kW' with zero mention of motor also resolves via the unit alone", () => {
    expect(extractTechnicalCriteria("rated not exceeding 15 kW", SPECS)).toEqual([
      { specification_id: MOTOR_POWER_ID, operator: "lte", value: 15 },
    ]);
  });

  it("a bare number+unit with NO operator and NO alias still never becomes a criterion — 'ask, don't guess' holds even for the contextual fallback", () => {
    expect(extractTechnicalCriteria("operating around 15 m³/hr", SPECS)).toEqual([]);
  });

  it("Head's bare 'm' unit is deliberately NEVER alias-optional — 'at least 150 m' with no 'head' word anywhere produces nothing, not a guess", () => {
    expect(extractTechnicalCriteria("capable of at least 150 m", SPECS)).toEqual([]);
    expect(detectAmbiguousTechnicalMentions("capable of at least 150 m", SPECS)).toEqual([]);
  });

  it("the exact real buyer sentence: Flow Rate resolves via context, Head remains honestly ambiguous (no operator was ever stated for it)", () => {
    const text = "We need a vertical multistage centrifugal pump capable of at least 15 m³/hr at 150 m head, with motor power not exceeding 15 kW.";
    const criteria = extractTechnicalCriteria(text, SPECS);
    expect(criteria).toContainEqual({ specification_id: FLOW_RATE_ID, operator: "gte", value: 15 });
    expect(criteria).toContainEqual({ specification_id: MOTOR_POWER_ID, operator: "lte", value: 15 });
    expect(criteria).toContainEqual({ specification_id: PUMP_TYPE_ID, operator: "eq", value: "Vertical Multistage Centrifugal Pump" });
    expect(criteria.some((c) => c.specification_id === HEAD_ID)).toBe(false);

    const ambiguous = detectAmbiguousTechnicalMentions(text, SPECS);
    expect(ambiguous).toEqual([{ specificationName: "Head" }]);
  });
});
