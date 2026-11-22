import { describe, expect, it } from "vitest";

import {
  detectAmbiguousTechnicalMentions,
  extractTechnicalCriteria,
  formatTechnicalCriteria,
} from "@/lib/requirement";

/**
 * Requirement Intelligence V2 — Part 2 (range language). Real buyer
 * validation found "motor power between 5 and 10 kW" produced NO
 * Motor Power criterion at all (only ambiguous), so the matcher
 * returned candidates as low as 2.2 kW — a real, misleading result for
 * a stated 5-10 kW range. The existing backend criterion model already
 * has a real, already-implemented, already-validated `range` operator
 * (CriterionOperator.RANGE, requirement_matching_service
 * ._evaluate_criterion's own `low <= parsed <= high`) — confirmed by
 * direct inspection before writing any of this. This file emits that
 * real operator; it does not invent new matching semantics.
 */

const MOTOR_POWER_ID = "spec-motor-power";
const SPECS = [
  { id: MOTOR_POWER_ID, category_id: "cat-pumps", name: "Motor Power", unit: "kW", datatype: "number" as const, enum_options: null, required: false },
];

describe("extractTechnicalCriteria — bounded numeric ranges (Requirement Intelligence V2)", () => {
  it("'between 5 and 10 kW' produces a real range criterion, not two lost bounds", () => {
    const criteria = extractTechnicalCriteria("We need a pump with motor power between 5 and 10 kW.", SPECS);
    expect(criteria).toEqual([{ specification_id: MOTOR_POWER_ID, operator: "range", value: [5, 10] }]);
  });

  it("'from 5 to 10 kW'", () => {
    const criteria = extractTechnicalCriteria("motor power from 5 to 10 kW", SPECS);
    expect(criteria).toEqual([{ specification_id: MOTOR_POWER_ID, operator: "range", value: [5, 10] }]);
  });

  it("'5 to 10 kW' (bare)", () => {
    const criteria = extractTechnicalCriteria("motor power 5 to 10 kW", SPECS);
    expect(criteria).toEqual([{ specification_id: MOTOR_POWER_ID, operator: "range", value: [5, 10] }]);
  });

  it("'5-10 kW' (tight hyphen)", () => {
    const criteria = extractTechnicalCriteria("motor power 5-10 kW", SPECS);
    expect(criteria).toEqual([{ specification_id: MOTOR_POWER_ID, operator: "range", value: [5, 10] }]);
  });

  it("'5–10 kW' (en-dash)", () => {
    const criteria = extractTechnicalCriteria("motor power 5–10 kW", SPECS);
    expect(criteria).toEqual([{ specification_id: MOTOR_POWER_ID, operator: "range", value: [5, 10] }]);
  });

  it("'in the 5 to 10 kW range'", () => {
    const criteria = extractTechnicalCriteria("motor power in the 5 to 10 kW range", SPECS);
    expect(criteria).toEqual([{ specification_id: MOTOR_POWER_ID, operator: "range", value: [5, 10] }]);
  });

  it("colon formatting — 'Motor power: between 5 and 10 kW'", () => {
    const criteria = extractTechnicalCriteria("Motor power: between 5 and 10 kW", SPECS);
    expect(criteria).toEqual([{ specification_id: MOTOR_POWER_ID, operator: "range", value: [5, 10] }]);
  });

  it("does not produce a range for an unsupported unit (HP)", () => {
    const criteria = extractTechnicalCriteria("motor power between 5 and 10 HP", SPECS);
    expect(criteria).toEqual([]);
  });

  it("never infers a hard bound from 'around' — 'around 5.5 kW' produces no criterion at all, range or scalar", () => {
    const criteria = extractTechnicalCriteria("motor power around 5.5 kW", SPECS);
    expect(criteria).toEqual([]);
  });

  it("'around 5.5 kW' still surfaces as an ambiguous mention — never silently lost", () => {
    // Requirement Intelligence V3: the approximate value itself (5.5)
    // is now preserved on the mention, not just the bare spec name —
    // see requirement-approximation.test.ts for dedicated coverage.
    const mentions = detectAmbiguousTechnicalMentions("motor power around 5.5 kW", SPECS);
    expect(mentions).toEqual([{ specificationName: "Motor Power", approximateValue: 5.5, approximateUnit: "kW" }]);
  });

  it("a backwards range ('between 10 and 5 kW') matches nothing rather than silently swapping the bounds", () => {
    const criteria = extractTechnicalCriteria("motor power between 10 and 5 kW", SPECS);
    expect(criteria).toEqual([]);
  });
});

describe("formatTechnicalCriteria — range display", () => {
  it("renders a range as 'min-max unit', never collapsed into one bound", () => {
    const lines = formatTechnicalCriteria([{ specification_id: MOTOR_POWER_ID, operator: "range", value: [5, 10] }], SPECS);
    expect(lines).toEqual(["Motor Power: 5-10 kW"]);
  });
});

describe("the exact real regression case — 'motor power between 5 and 10 kW'", () => {
  it("produces the real range criterion, and the 2.2 kW products would correctly be excluded by the real backend's own low <= parsed <= high evaluation", () => {
    // This test asserts only the frontend's emitted criterion shape —
    // the backend evaluation itself (_evaluate_criterion's RANGE
    // branch) is real, existing, unmodified Python code, covered by
    // its own test suite; it is not re-implemented or mocked here.
    const criteria = extractTechnicalCriteria(
      "We need a vertical multistage centrifugal pump in India with motor power between 5 and 10 kW.",
      SPECS
    );
    expect(criteria).toEqual([{ specification_id: MOTOR_POWER_ID, operator: "range", value: [5, 10] }]);
    const [low, high] = criteria[0]!.value as [number, number];
    expect(2.2).toBeLessThan(low); // a 2.2 kW product falls outside [5,10] — would be excluded, not falsely matched
    expect(high).toBe(10);
  });
});
