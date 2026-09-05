import { describe, expect, it } from "vitest";

import { extractTechnicalCriteria, resolveCategoryId } from "@/lib/requirement";

/**
 * Requirement Intelligence V2 — Part 1 (category resolution). Real
 * buyer validation found two category_required failures despite
 * ForgeX holding real, VERIFIED products for exactly the pump family
 * named: "submersible motor pumpset" (KSB 373/1A, 383/2A are real
 * Pump Type "Submersible Motor Pumpset" products under this exact
 * category) and "vertical multistage pump" (CRI MSP-2E/22 and
 * Grundfos CR 15-2/15-6 are real Pump Type "Vertical Multistage
 * Centrifugal Pump" products under it) both failed to resolve the
 * category at all, because resolveCategoryId only ever checked for
 * the category's own literal name ("Centrifugal Pumps") appearing
 * verbatim.
 */

const CENTRIFUGAL_PUMPS = [{ id: "cat-centrifugal-pumps", name: "Centrifugal Pumps", slug: "centrifugal-pumps", parent_id: null }];

// A second, unrelated real category — proves the new alias table can
// never make an unrelated category resolve by accident, since
// CATEGORY_CONCEPT_ALIASES is keyed only to "Centrifugal Pumps".
const WITH_UNRELATED_CATEGORY = [
  ...CENTRIFUGAL_PUMPS,
  { id: "cat-ball-valves", name: "Ball Valves", slug: "ball-valves", parent_id: null },
];

const PUMP_TYPE_ID = "spec-pump-type";
const SPECS = [
  { id: PUMP_TYPE_ID, category_id: "cat-centrifugal-pumps", name: "Pump Type", unit: null, datatype: "text" as const, enum_options: null, required: false },
];

describe("resolveCategoryId — real pump-family concept aliases (Requirement Intelligence V2)", () => {
  it("resolves 'submersible motor pumpset' — previously category_required despite real KSB evidence", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "We need a submersible motor pumpset in India, around 7 to 15 kW.")).toBe(
      "cat-centrifugal-pumps"
    );
  });

  it("resolves 'submersible pump'", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "Looking for a submersible pump manufacturer")).toBe("cat-centrifugal-pumps");
  });

  it("resolves 'submersible pumpset'", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "Need a submersible pumpset supplier")).toBe("cat-centrifugal-pumps");
  });

  it("resolves 'vertical multistage pump' (no 'centrifugal') — previously category_required despite real CRI/Grundfos evidence", () => {
    expect(
      resolveCategoryId(
        CENTRIFUGAL_PUMPS,
        "We're looking for an established Indian manufacturer for a continuous-duty vertical multistage pump, preferably around 5.5 kW or higher."
      )
    ).toBe("cat-centrifugal-pumps");
  });

  it("resolves 'vertical multistage centrifugal pump' (already worked before this change, still works)", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "We need a vertical multistage centrifugal pump in India")).toBe(
      "cat-centrifugal-pumps"
    );
  });

  it("resolves 'multistage centrifugal pump' (already worked before this change, still works)", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "Need a multistage centrifugal pump")).toBe("cat-centrifugal-pumps");
  });

  it("resolves 'centrifugal pump' (already worked before this change, still works)", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "Need a centrifugal pump")).toBe("cat-centrifugal-pumps");
  });

  it("resolves 'industrial centrifugal pump' (already worked before this change, still works)", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "Need an industrial centrifugal pump")).toBe("cat-centrifugal-pumps");
  });

  it("resolves 'industrial pump'", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "Need an industrial pump manufacturer")).toBe("cat-centrifugal-pumps");
  });

  it("does not make an unrelated category resolve accidentally — Ball Valves is never touched by the pump alias list", () => {
    expect(resolveCategoryId(WITH_UNRELATED_CATEGORY, "Need an industrial pump manufacturer")).toBe("cat-centrifugal-pumps");
    expect(resolveCategoryId(WITH_UNRELATED_CATEGORY, "Need a 2 inch ball valve")).toBe("cat-ball-valves");
  });

  it("still returns null for genuinely unrelated text — the alias table never fabricates a match", () => {
    expect(resolveCategoryId(CENTRIFUGAL_PUMPS, "We need custom injection-molded plastic parts")).toBeNull();
  });

  it("still returns null when no categories are passed at all", () => {
    expect(resolveCategoryId([], "We need a submersible motor pumpset")).toBeNull();
  });
});

describe("extractTechnicalCriteria — Pump Type recognizes 'vertical multistage pump' without the word centrifugal", () => {
  it("maps 'vertical multistage pump' to the real canonical Vertical Multistage Centrifugal Pump value", () => {
    const criteria = extractTechnicalCriteria("a continuous-duty vertical multistage pump", SPECS);
    expect(criteria).toEqual([{ specification_id: PUMP_TYPE_ID, operator: "eq", value: "Vertical Multistage Centrifugal Pump" }]);
  });

  it("maps bare 'multistage pump' too", () => {
    const criteria = extractTechnicalCriteria("we need a multistage pump", SPECS);
    expect(criteria).toEqual([{ specification_id: PUMP_TYPE_ID, operator: "eq", value: "Vertical Multistage Centrifugal Pump" }]);
  });
});
