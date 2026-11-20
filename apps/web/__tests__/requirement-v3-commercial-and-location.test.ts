import { describe, expect, it } from "vitest";

import { detectUnsupportedCommercialMentions, extractFromText, newRequirementObject } from "@/lib/requirement";

/**
 * Requirement Intelligence V3 — Part 7 (commercial intent must not
 * silently disappear) and Part 8 (city/location language). Real
 * customer validation found "budget is capped around ₹9 lakh" and
 * "first batch of 3 within 5 weeks" vanished with zero trace, and
 * "our Nashik plant" produced no city at all (Nashik is a real
 * supplier city in ForgeX's own canonical dataset).
 */

describe("Part 7 — commercial intent must not silently disappear", () => {
  it("a budget mentioned in prose ('capped around ₹9 lakh') that cannot be structurally parsed is surfaced as unsupported, not dropped", () => {
    const text = "Our budget is capped around ₹9 lakh for this order.";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.budget.value).toBeNull(); // real extraction does not parse lakh amounts — confirmed pre-existing behavior
    expect(detectUnsupportedCommercialMentions(text, req)).toContain("Budget (commercial)");
  });

  it("does not flag budget as unsupported when no budget language is present at all", () => {
    const text = "We need 6 units delivered to our Pune plant.";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(detectUnsupportedCommercialMentions(text, req)).not.toContain("Budget (commercial)");
  });

  it("does not double-flag budget as unsupported once it IS structurally captured", () => {
    const text = "need a supplier, budget of 15000";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.budget.value).not.toBeNull();
    expect(detectUnsupportedCommercialMentions(text, req)).not.toContain("Budget (commercial)");
  });

  it("phased/staged delivery ('first batch of 3 within 5 weeks') is surfaced as unsupported, not silently dropped", () => {
    const text = "We'd like the first batch of 3 within 5 weeks, remainder to follow.";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(detectUnsupportedCommercialMentions(text, req)).toContain("Phased/staged delivery schedule");
  });

  it("'initial batch of N' phrasing is also recognized", () => {
    const text = "Please plan for an initial batch of 3 units first.";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(detectUnsupportedCommercialMentions(text, req)).toContain("Phased/staged delivery schedule");
  });

  it("a plain quantity mention with no phasing language is not flagged as phased delivery", () => {
    const text = "We need 6 units total.";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(detectUnsupportedCommercialMentions(text, req)).not.toContain("Phased/staged delivery schedule");
  });
});

describe("Part 8 — generic city extraction", () => {
  it("'our Nashik plant' extracts Nashik as the city — a real supplier city not on the curated KNOWN_CITIES list", () => {
    const text = "We need submersible pumps for a borewell at our Nashik plant.";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.city.value).toBe("Nashik");
    expect(req.city.confidence).toBe("explicit");
  });

  it("does not infer a country from the extracted city", () => {
    const text = "We need submersible pumps for a borewell at our Nashik plant.";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.country.value).toBeNull();
  });

  it("'facility in Pune' — role word before city via the 'in' preposition pattern", () => {
    const text = "Replacement pump needed for our facility in Pune.";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.city.value).toBe("Pune");
  });

  it("does not extract a generic stopword ('our new plant') as if it were a city name", () => {
    const text = "We need a pump for our new plant.";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.city.value).toBeNull();
  });

  it("does not misidentify a state name as a city via the generic pattern", () => {
    const text = "We need a pump for our Gujarat plant.";
    const req = extractFromText(newRequirementObject(text), text, true);
    // Gujarat is a known state, not a city — the generic pattern must not
    // promote it to city just because it precedes a role word.
    expect(req.city.value).toBeNull();
  });

  it("an explicit KNOWN_CITIES match still takes priority and behaves as before", () => {
    const text = "Looking for suppliers near Mumbai for a new plant.";
    const req = extractFromText(newRequirementObject(text), text, true);
    expect(req.city.value).toBe("Mumbai");
  });
});
