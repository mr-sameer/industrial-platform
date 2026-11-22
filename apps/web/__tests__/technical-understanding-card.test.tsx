import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  describeMatchCompleteness,
  TechnicalUnderstandingCard,
  type TechnicalUnderstanding,
} from "@/components/consult/TechnicalUnderstandingCard";

const EMPTY: TechnicalUnderstanding = { criteria: [], ambiguous: [], unsupported: [], regionalPreference: [] };

describe("TechnicalUnderstandingCard", () => {
  it("renders nothing when there is genuinely nothing to say", () => {
    const { container } = render(<TechnicalUnderstandingCard understanding={EMPTY} />);
    expect(container.firstChild).toBeNull();
  });

  it("renders a resolved criterion as a confirmed (checkmark) line", () => {
    render(<TechnicalUnderstandingCard understanding={{ ...EMPTY, criteria: ["Flow Rate: >= 15 m3/hr"] }} />);
    expect(screen.getByText("Flow Rate: >= 15 m3/hr")).toBeTruthy();
  });

  it("renders an ambiguous mention as a warning, never as a confirmed criterion", () => {
    // Requirement Intelligence V3: the card now renders `ambiguous`
    // entries verbatim (they arrive pre-formatted via
    // formatAmbiguousTechnicalMentions, mirroring `criteria`'s own
    // formatTechnicalCriteria) rather than constructing its own suffix
    // text — see technical-understanding-formatting.test.ts for the
    // formatting logic itself.
    render(
      <TechnicalUnderstandingCard
        understanding={{
          ...EMPTY,
          ambiguous: [
            "Motor Power was mentioned but couldn't be parsed with confidence — not applied as a requirement. Try restating it, e.g. \"at least\" / \"no more than\" a number and unit.",
          ],
        }}
      />
    );
    expect(screen.getByText(/Motor Power was mentioned but couldn't be parsed/)).toBeTruthy();
  });

  it("renders an unsupported concept as a warning naming what isn't matchable", () => {
    render(
      <TechnicalUnderstandingCard
        understanding={{ ...EMPTY, unsupported: ["Material / wetted-parts construction"] }}
      />
    );
    expect(screen.getByText(/Material \/ wetted-parts construction requirement is not currently matchable/)).toBeTruthy();
  });

  it("renders a noted regional preference without implying it was applied as a filter", () => {
    render(
      <TechnicalUnderstandingCard
        understanding={{ ...EMPTY, regionalPreference: ["Gujarat", "Maharashtra", "Tamil Nadu"] }}
      />
    );
    expect(screen.getByText(/Regional preference noted: Gujarat, Maharashtra, Tamil Nadu/)).toBeTruthy();
  });

  it("renders every category together for the full real buyer pilot understanding", () => {
    render(
      <TechnicalUnderstandingCard
        understanding={{
          criteria: ["Flow Rate: >= 15 m3/hr", "Head: >= 150 m", "Motor Power: <= 15 kW", "Pump Type: = Vertical Multistage Centrifugal Pump"],
          ambiguous: [],
          unsupported: ["Material / wetted-parts construction"],
          regionalPreference: ["Gujarat", "Maharashtra", "Tamil Nadu"],
        }}
      />
    );
    expect(screen.getByText("Flow Rate: >= 15 m3/hr")).toBeTruthy();
    expect(screen.getByText("Head: >= 150 m")).toBeTruthy();
    expect(screen.getByText("Motor Power: <= 15 kW")).toBeTruthy();
    expect(screen.getByText("Pump Type: = Vertical Multistage Centrifugal Pump")).toBeTruthy();
    expect(screen.getByText(/Regional preference noted/)).toBeTruthy();
    expect(screen.getByText(/not currently matchable/)).toBeTruthy();
  });
});

/**
 * Requirement Intelligence V2 — Part 5/6 (completeness gate / result
 * headline safety). Real buyer validation found a "3 companies match
 * your requirement" headline sitting directly above three products,
 * two of which the matcher never actually checked against the buyer's
 * real Flow Rate/Head duty point — a technically-true-per-card,
 * misleading-as-a-whole result. This is the fix: the headline itself
 * must reflect whether anything the buyer said is still unresolved,
 * not just whether the matcher found candidates.
 */
describe("describeMatchCompleteness", () => {
  const EMPTY: TechnicalUnderstanding = { criteria: [], ambiguous: [], unsupported: [], regionalPreference: [] };

  it("uses the plain, pre-existing headline when nothing is ambiguous or unsupported", () => {
    expect(describeMatchCompleteness(3, EMPTY)).toBe("3 companies match your requirement.");
  });

  it("preserves the exact pre-existing singular string too — never grammar-corrected as a side effect", () => {
    expect(describeMatchCompleteness(1, EMPTY)).toBe("1 companies match your requirement.");
  });

  it("blocks the normal headline outright when any technical mention is ambiguous, regardless of match count", () => {
    const understanding: TechnicalUnderstanding = { ...EMPTY, ambiguous: ["Head"] };
    expect(describeMatchCompleteness(3, understanding)).toBe(
      "ForgeX cannot safely qualify suppliers yet because some technical requirements could not be verified."
    );
  });

  it("still blocks the headline even when zero candidates were returned", () => {
    const understanding: TechnicalUnderstanding = { ...EMPTY, ambiguous: ["Flow Rate", "Head"] };
    expect(describeMatchCompleteness(0, understanding)).toBe(
      "ForgeX cannot safely qualify suppliers yet because some technical requirements could not be verified."
    );
  });

  it("uses a softer, scoped headline for unsupported-only mentions (a known, permanent gap, not an open question)", () => {
    const understanding: TechnicalUnderstanding = { ...EMPTY, unsupported: ["Material / wetted-parts construction"] };
    expect(describeMatchCompleteness(3, understanding)).toBe(
      "3 products match the criteria ForgeX could verify — some parts of your requirement aren't tracked yet."
    );
  });

  it("ambiguous outranks unsupported when both are present", () => {
    const understanding: TechnicalUnderstanding = {
      ...EMPTY,
      ambiguous: ["Head"],
      unsupported: ["Material / wetted-parts construction"],
    };
    expect(describeMatchCompleteness(3, understanding)).toBe(
      "ForgeX cannot safely qualify suppliers yet because some technical requirements could not be verified."
    );
  });

  it("a noted regional preference alone does not block or soften the headline — it is informational only", () => {
    const understanding: TechnicalUnderstanding = { ...EMPTY, regionalPreference: ["Gujarat"] };
    expect(describeMatchCompleteness(2, understanding)).toBe("2 companies match your requirement.");
  });
});
