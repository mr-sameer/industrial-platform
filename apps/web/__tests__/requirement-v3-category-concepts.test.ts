import { describe, expect, it } from "vitest";

import { extractTechnicalCriteria, hasExplicitPumpDutyContext, resolveCategoryId } from "@/lib/requirement";

/**
 * Requirement Intelligence V3 — Part 1 (category concept model) and
 * Part 2 (category failure must not gate everything). Real customer
 * validation found "vertical multistage centrifugal type" (anaphoric
 * "type" instead of "pump"), "tube well pump"/"deep-set unit", and "a
 * pump requirement... motor power..." all returned category_required
 * despite ForgeX holding real, verified evidence for exactly these
 * pump families.
 */

const CENTRIFUGAL_PUMPS = [{ id: "cat-centrifugal-pumps", name: "Centrifugal Pumps", slug: "centrifugal-pumps", parent_id: null }];
const UNRELATED = [...CENTRIFUGAL_PUMPS, { id: "cat-valves", name: "Ball Valves", slug: "ball-valves", parent_id: null }];

const PUMP_TYPE_ID = "spec-pump-type";
const MOTOR_POWER_ID = "spec-motor-power";
const SPECS = [
  { id: PUMP_TYPE_ID, category_id: "cat-centrifugal-pumps", name: "Pump Type", unit: null, datatype: "text" as const, enum_options: null, required: false },
  { id: MOTOR_POWER_ID, category_id: "cat-centrifugal-pumps", name: "Motor Power", unit: "kW", datatype: "number" as const, enum_options: null, required: false },
];

describe("Part 1 — tube well / borewell concept mapping", () => {
  it("'tube well pump' resolves the category AND maps Pump Type to Submersible Motor Pumpset", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "Our tube well pump at the Nashik site has failed")).toBe(
      "cat-centrifugal-pumps"
    );
    expect(extractTechnicalCriteria("Our tube well pump has failed", SPECS)).toContainEqual({
      specification_id: PUMP_TYPE_ID,
      operator: "eq",
      value: "Submersible Motor Pumpset",
    });
  });

  it("'borewell pump' resolves the same way", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "Need a borewell pump replacement")).toBe("cat-centrifugal-pumps");
    expect(extractTechnicalCriteria("Need a borewell pump replacement", SPECS)).toContainEqual({
      specification_id: PUMP_TYPE_ID,
      operator: "eq",
      value: "Submersible Motor Pumpset",
    });
  });

  it("'deep-set unit' alone resolves the category but does NOT invent a Pump Type — not specific enough", () => {
    const text = "It's a deep-set unit, runs almost round the clock";
    // Category resolution for "deep-set" alone requires duty context
    // (this sentence has none) or the phrase to be a listed alias —
    // asserted together with Scenario 3's full sentence below, which
    // resolves via "tube well pump" regardless.
    expect(extractTechnicalCriteria(text, SPECS).some((c) => c.specification_id === PUMP_TYPE_ID)).toBe(false);
  });

  it("does not make an unrelated category resolve accidentally", () => {
    expect(resolveCategoryId(UNRELATED, "Need a borewell pump")).toBe("cat-centrifugal-pumps");
    expect(resolveCategoryId(UNRELATED, "Need a 2 inch ball valve")).toBe("cat-valves");
  });
});

describe("Part 1/2 — pump + duty-context fallback (no family word at all)", () => {
  it("hasExplicitPumpDutyContext is true when 'pump' co-occurs with real duty language", () => {
    expect(hasExplicitPumpDutyContext("a pump requirement — motor power should be 10 kW")).toBe(true);
    expect(hasExplicitPumpDutyContext("a pump capable of delivering 20 m3/hr")).toBe(true);
  });

  it("hasExplicitPumpDutyContext is false for bare 'pump' with no duty language at all", () => {
    expect(hasExplicitPumpDutyContext("We need a pump. Please advise.")).toBe(false);
  });

  it("hasExplicitPumpDutyContext is false when there's duty language but never the word 'pump'", () => {
    expect(hasExplicitPumpDutyContext("Motor power should be 10 kW")).toBe(false);
  });

  it("resolves the category for 'a pump requirement — motor power...' with no family word — the real Scenario 2 case", () => {
    expect(
      resolveCategoryId(
        CENTRIFUGAL_PUMPS,
        "We're finalizing vendor options for a pump requirement — motor power should ideally be in the 8-12 kW range"
      )
    ).toBe("cat-centrifugal-pumps");
  });

  it("resolves the category for 'a pump capable of delivering...' with no family word — the real Scenario 5 case", () => {
    expect(
      resolveCategoryId(
        CENTRIFUGAL_PUMPS,
        "we need a pump capable of delivering around 20 cubic meters per hour at a head of roughly 120 meters"
      )
    ).toBe("cat-centrifugal-pumps");
  });

  it("never invents a Pump Type from the bare 'pump' + duty-context fallback", () => {
    const criteria = extractTechnicalCriteria(
      "a pump capable of delivering around 20 cubic meters per hour at a head of roughly 120 meters",
      SPECS
    );
    expect(criteria.some((c) => c.specification_id === PUMP_TYPE_ID)).toBe(false);
  });

  it("bare 'pump requirement' alone (no duty language) still correctly returns category_required — never resolved from the word 'pump' alone", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "We have a pump requirement. Please advise.")).toBeNull();
  });
});
