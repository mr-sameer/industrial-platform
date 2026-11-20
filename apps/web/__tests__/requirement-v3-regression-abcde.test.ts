import { describe, expect, it } from "vitest";

import {
  detectAmbiguousTechnicalMentions,
  detectUnsupportedCommercialMentions,
  detectUnsupportedTechnicalMentions,
  extractFromText,
  extractTechnicalCriteria,
  hasExplicitPumpDutyContext,
  newRequirementObject,
  resolveCategoryId,
} from "@/lib/requirement";

/**
 * Requirement Intelligence V3 — Part 10, the five exact regression
 * scenarios specified for this work, mirroring the real customer
 * validation messages that previously failed. Each test asserts the
 * specific expectation the buyer-validation report called out for that
 * message, not a full re-implementation of the message's every field.
 */

const CENTRIFUGAL_PUMPS = [
  { id: "cat-centrifugal-pumps", name: "Centrifugal Pumps", slug: "centrifugal-pumps", parent_id: null },
];
const PUMP_TYPE_ID = "spec-pump-type";
const MOTOR_POWER_ID = "spec-motor-power";
const FLOW_RATE_ID = "spec-flow-rate";
const HEAD_ID = "spec-head";
const SPECS = [
  { id: PUMP_TYPE_ID, category_id: "cat-centrifugal-pumps", name: "Pump Type", unit: null, datatype: "text" as const, enum_options: null, required: false },
  { id: MOTOR_POWER_ID, category_id: "cat-centrifugal-pumps", name: "Motor Power", unit: "kW", datatype: "number" as const, enum_options: null, required: false },
  { id: FLOW_RATE_ID, category_id: "cat-centrifugal-pumps", name: "Flow Rate", unit: "m3/hr", datatype: "number" as const, enum_options: null, required: false },
  { id: HEAD_ID, category_id: "cat-centrifugal-pumps", name: "Head", unit: "m", datatype: "number" as const, enum_options: null, required: false },
];

describe("Regression A — 'Need submersible pumps for a borewell at our Nashik plant.'", () => {
  const text = "Need submersible pumps for a borewell at our Nashik plant.";

  it("category resolves", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, text)).toBe("cat-centrifugal-pumps");
  });

  it("Pump Type resolves to Submersible Motor Pumpset", () => {
    expect(extractTechnicalCriteria(text, SPECS)).toContainEqual({
      specification_id: PUMP_TYPE_ID,
      operator: "eq",
      value: "Submersible Motor Pumpset",
    });
  });

  it("city resolves to Nashik with no country inference", () => {
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.city.value).toBe("Nashik");
    expect(req.country.value).toBeNull();
  });
});

describe("Regression B — 'We need a replacement tube well pump for our plant.'", () => {
  const text = "We need a replacement tube well pump for our plant.";

  it("category resolves conservatively — no dead end", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, text)).toBe("cat-centrifugal-pumps");
  });

  it("Pump Type resolves deterministically via the tube-well concept mapping", () => {
    expect(extractTechnicalCriteria(text, SPECS)).toContainEqual({
      specification_id: PUMP_TYPE_ID,
      operator: "eq",
      value: "Submersible Motor Pumpset",
    });
  });

  it("no city is invented from the generic 'our plant' phrase (stopword-guarded)", () => {
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.city.value).toBeNull();
  });
});

describe("Regression C — RO feed skid pump with spelled-out units and an approximate duty point", () => {
  const text =
    "For an RO feed skid application, we need a pump capable of delivering around 20 cubic meters per hour " +
    "at a head of roughly 120 meters. Motor should not go beyond 22 kW.";

  it("category resolves via the pump + duty-context fallback even with no family word", () => {
    expect(hasExplicitPumpDutyContext(text)).toBe(true);
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, text)).toBe("cat-centrifugal-pumps");
  });

  it("no Pump Type is invented — family genuinely remains unresolved, a clarification case not a guess", () => {
    const criteria = extractTechnicalCriteria(text, SPECS);
    expect(criteria.some((c) => c.specification_id === PUMP_TYPE_ID)).toBe(false);
  });

  it("the explicit motor ceiling (<=22 kW) IS recognized as a hard bound", () => {
    expect(extractTechnicalCriteria(text, SPECS)).toContainEqual({
      specification_id: MOTOR_POWER_ID,
      operator: "lte",
      value: 22,
    });
  });

  it("the approximate Flow Rate and Head are preserved as ambiguous (with their real values), never as hard bounds and never silently dropped", () => {
    const criteria = extractTechnicalCriteria(text, SPECS);
    expect(criteria.some((c) => c.specification_id === FLOW_RATE_ID)).toBe(false);
    expect(criteria.some((c) => c.specification_id === HEAD_ID)).toBe(false);

    const mentions = detectAmbiguousTechnicalMentions(text, SPECS);
    expect(mentions).toContainEqual({ specificationName: "Flow Rate", approximateValue: 20, approximateUnit: "m3/hr" });
    expect(mentions).toContainEqual({ specificationName: "Head", approximateValue: 120, approximateUnit: "m" });
  });
});

describe("Regression D — 6 units, ₹9 lakh budget cap, phased delivery", () => {
  const text =
    "We need 6 units of a vertical multistage pump for our plant. Budget is capped around ₹9 lakh. " +
    "We'd like the first batch of 3 within 5 weeks.";

  it("quantity is preserved", () => {
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.quantity.value).not.toBeNull();
  });

  it("the unmatchable budget figure is surfaced as unsupported rather than silently disappearing", () => {
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.budget.value).toBeNull();
    expect(detectUnsupportedCommercialMentions(text, req)).toContain("Budget (commercial)");
  });

  it("the phased delivery schedule is surfaced as unsupported rather than silently disappearing", () => {
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(detectUnsupportedCommercialMentions(text, req)).toContain("Phased/staged delivery schedule");
  });

  it("category and Pump Type still resolve normally alongside the surfaced commercial gaps", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, text)).toBe("cat-centrifugal-pumps");
    expect(extractTechnicalCriteria(text, SPECS)).toContainEqual({
      specification_id: PUMP_TYPE_ID,
      operator: "eq",
      value: "Vertical Multistage Centrifugal Pump",
    });
  });
});

describe("Regression E — continuous-duty vertical multistage pump, 5.5 kW or higher preferred", () => {
  const text =
    "We need a vertical multistage centrifugal pump rated for continuous duty operation, motor power around 5.5 kW or higher preferred.";

  it("category and Pump Type both resolve", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, text)).toBe("cat-centrifugal-pumps");
    expect(extractTechnicalCriteria(text, SPECS)).toContainEqual({
      specification_id: PUMP_TYPE_ID,
      operator: "eq",
      value: "Vertical Multistage Centrifugal Pump",
    });
  });

  it("the approximate motor power stays a preference, never promoted to a hard >= bound", () => {
    const criteria = extractTechnicalCriteria(text, SPECS);
    expect(criteria.some((c) => c.specification_id === MOTOR_POWER_ID)).toBe(false);
    expect(detectAmbiguousTechnicalMentions(text, SPECS)).toContainEqual({
      specificationName: "Motor Power",
      approximateValue: 5.5,
      approximateUnit: "kW",
    });
  });

  it("continuous-duty operation is explicitly surfaced as unsupported, not silently dropped", () => {
    expect(detectUnsupportedTechnicalMentions(text)).toContain("Duty rating (continuous/intermittent)");
  });
});
