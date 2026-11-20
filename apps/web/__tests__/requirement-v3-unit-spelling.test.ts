import { describe, expect, it } from "vitest";

import { detectAmbiguousTechnicalMentions, extractTechnicalCriteria } from "@/lib/requirement";

/**
 * Requirement Intelligence V3 — Part 4 (spelling/unit language) and
 * Part 5 (motor operator language). Real customer validation found
 * "20 cubic meters per hour" and "120 metres"/"120 meters" produced
 * ZERO signal at all (not even ambiguous), and "should not go beyond
 * 22 kW" was not recognized by any operator phrase.
 */

const MOTOR_POWER_ID = "spec-motor-power";
const FLOW_RATE_ID = "spec-flow-rate";
const HEAD_ID = "spec-head";
const SPECS = [
  { id: MOTOR_POWER_ID, category_id: "cat-pumps", name: "Motor Power", unit: "kW", datatype: "number" as const, enum_options: null, required: false },
  { id: FLOW_RATE_ID, category_id: "cat-pumps", name: "Flow Rate", unit: "m3/hr", datatype: "number" as const, enum_options: null, required: false },
  { id: HEAD_ID, category_id: "cat-pumps", name: "Head", unit: "m", datatype: "number" as const, enum_options: null, required: false },
];

describe("Part 4 — Flow Rate spelled-out unit variants", () => {
  it("'cubic meters per hour' is recognized as the same unit as m3/hr", () => {
    expect(extractTechnicalCriteria("flow rate at least 20 cubic meters per hour", SPECS)).toEqual([
      { specification_id: FLOW_RATE_ID, operator: "gte", value: 20 },
    ]);
  });

  it("'cubic metres per hour' (British spelling)", () => {
    expect(extractTechnicalCriteria("flow rate at least 20 cubic metres per hour", SPECS)).toEqual([
      { specification_id: FLOW_RATE_ID, operator: "gte", value: 20 },
    ]);
  });

  it("resolves via the alias-optional contextual path with no 'flow' word at all — the real Scenario 5 case", () => {
    expect(extractTechnicalCriteria("a pump capable of delivering around 20 cubic meters per hour", SPECS)).toEqual(
      []
    ); // "around" is a hedge — correctly no hard criterion; see ambiguous-detection test below
    expect(
      detectAmbiguousTechnicalMentions("a pump capable of delivering around 20 cubic meters per hour", SPECS)
    ).toContainEqual(expect.objectContaining({ specificationName: "Flow Rate" }));
  });

  it("does not silently disappear when the operator IS explicit", () => {
    expect(extractTechnicalCriteria("delivering at least 20 cubic meters per hour", SPECS)).toEqual([
      { specification_id: FLOW_RATE_ID, operator: "gte", value: 20 },
    ]);
  });
});

describe("Part 4 — Head spelled-out unit variants", () => {
  it("'120 meters' (American spelling) with the alias 'head' present", () => {
    expect(extractTechnicalCriteria("head of at least 120 meters", SPECS)).toEqual([
      { specification_id: HEAD_ID, operator: "gte", value: 120 },
    ]);
  });

  it("'120 metres' (British spelling)", () => {
    expect(extractTechnicalCriteria("head of at least 120 metres", SPECS)).toEqual([
      { specification_id: HEAD_ID, operator: "gte", value: 120 },
    ]);
  });

  it("the real Scenario 5 phrase 'a head of roughly 120 meters' now surfaces as ambiguous instead of silently disappearing", () => {
    const text = "at a head of roughly 120 meters";
    expect(extractTechnicalCriteria(text, SPECS)).toEqual([]); // "roughly" is a hedge, correctly not a hard bound
    const mentions = detectAmbiguousTechnicalMentions(text, SPECS);
    expect(mentions).toContainEqual(
      expect.objectContaining({ specificationName: "Head", approximateValue: 120 })
    );
  });

  it("Head's bare 'm' unit still never becomes alias-optional — 'at least 120 meters' with NO 'head' word anywhere produces nothing", () => {
    expect(extractTechnicalCriteria("capable of at least 120 meters", SPECS)).toEqual([]);
    expect(detectAmbiguousTechnicalMentions("capable of at least 120 meters", SPECS)).toEqual([]);
  });
});

describe("Part 4 — Motor Power spelled-out unit variants", () => {
  it("'kilowatt'/'kilowatts' recognized as kW", () => {
    expect(extractTechnicalCriteria("motor power at least 10 kilowatts", SPECS)).toEqual([
      { specification_id: MOTOR_POWER_ID, operator: "gte", value: 10 },
    ]);
    expect(extractTechnicalCriteria("motor power at least 10 kilowatt", SPECS)).toEqual([
      { specification_id: MOTOR_POWER_ID, operator: "gte", value: 10 },
    ]);
  });
});

describe("Part 5 — new motor operator phrases", () => {
  it("'should not go beyond' — the exact real buyer phrase", () => {
    expect(extractTechnicalCriteria("Motor should not go beyond 22 kW", SPECS)).toEqual([
      { specification_id: MOTOR_POWER_ID, operator: "lte", value: 22 },
    ]);
  });

  it("'not beyond'", () => {
    expect(extractTechnicalCriteria("motor power not beyond 22 kW", SPECS)).toEqual([
      { specification_id: MOTOR_POWER_ID, operator: "lte", value: 22 },
    ]);
  });

  it("bare-number semantics are unchanged — '22 kW' alone with no operator still produces nothing", () => {
    expect(extractTechnicalCriteria("motor power 22 kW", SPECS)).toEqual([]);
  });
});
