import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ExplanationSection } from "@/components/discover/ExplanationSection";

const mockExplanation = {
  term_field_contributions: [
    { term: "pump", field: "product", match_type: "exact", points: 20 },
    { term: "centrifugal", field: "name", match_type: "prefix", points: 15 },
    { term: "industrial", field: "industry", match_type: "word", points: 10 },
  ],
  trust: {
    score: 75,
    level: "verified",
    role_in_ranking: "tiebreaker",
    note: "Company verified",
  },
  ranking_factors: {
    relevance_score: 45,
    type_priority: 2,
    trust_level: 3,
    external_position: null,
  },
  source_matches: [
    { field: "title", matched_terms: ["pump", "centrifugal"] },
    { field: "snippet", matched_terms: ["industrial"] },
  ],
};

const mockScoreBreakdown = {
  name_match: 15,
  product_match: 20,
  industry_match: 10,
};

describe("ExplanationSection", () => {
  it("shows 'No detailed explanation' when explanation is null", () => {
    render(
      <ExplanationSection
        explanation={null}
        scoreBreakdown={{}}
        resultType="company"
        sourceType="internal"
      />
    );

    expect(screen.getByText("No detailed explanation available for this result.")).toBeTruthy();
  });

  it("renders collapsed by default with summary", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="internal"
      />
    );

    expect(screen.getByText("Explanation")).toBeTruthy();
    expect(screen.getByText("6 details")).toBeTruthy();
    expect(screen.queryByText("Why this matched")).toBeNull();
  });

  it("expands when clicked", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.getByText("Why this matched")).toBeTruthy();
    expect(screen.getByText("Score breakdown")).toBeTruthy();
    expect(screen.getByText("Ranking factors")).toBeTruthy();
    expect(screen.getByText("Trust & verification")).toBeTruthy();
    expect(screen.getByText("External source matches")).toBeTruthy();
  });

  it("renders term field contributions when expanded", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    // Check that term contributions section exists
    expect(screen.getByText("Why this matched")).toBeTruthy();
    // Check that contribution items are rendered (3 items)
    const contributionItems = screen.getAllByText(/Contributed \d+ point/);
    expect(contributionItems).toHaveLength(3);
  });

  it("renders score breakdown correctly", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    // Check score breakdown section
    expect(screen.getByText("Score breakdown")).toBeTruthy();
    expect(screen.getByText("Total relevance")).toBeTruthy();
    expect(screen.getByText("45")).toBeTruthy();
  });

  it("renders ranking factors correctly", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.getByText("Ranking factors")).toBeTruthy();
    expect(screen.getByText("Relevance")).toBeTruthy();
    expect(screen.getByText("Type priority")).toBeTruthy();
    expect(screen.getByText("Trust tiebreaker")).toBeTruthy();
  });

  it("renders trust & verification section", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.getByText("Trust & verification")).toBeTruthy();
    expect(screen.getByText("Trust level")).toBeTruthy();
    expect(screen.getByText("verified")).toBeTruthy();
    expect(screen.getByText("Trust score")).toBeTruthy();
    expect(screen.getByText("75")).toBeTruthy();
    expect(screen.getByText("Role in ranking")).toBeTruthy();
    expect(screen.getByText("Company verified")).toBeTruthy();
  });

  it("renders external source matches for external results", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="external"
        sourceProvider="serper"
        sourceUrl="https://example.com/result"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.getByText("External source matches")).toBeTruthy();
    expect(screen.getByText("title")).toBeTruthy();
    expect(screen.getByText("snippet")).toBeTruthy();
  });

  it("renders source provenance for external results", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="external"
        sourceProvider="serper"
        sourceUrl="https://example.com/result"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.getByText("Source provenance")).toBeTruthy();
    expect(screen.getByText("Provider")).toBeTruthy();
    expect(screen.getByText("serper")).toBeTruthy();
    expect(screen.getByText("Source URL")).toBeTruthy();
    expect(screen.getByText("https://example.com/result")).toBeTruthy();
  });

  it("collapses when clicked again", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);
    expect(screen.getByText("Why this matched")).toBeTruthy();

    fireEvent.click(button);
    expect(screen.queryByText("Why this matched")).toBeNull();
  });

  it("handles missing ranking factors gracefully", () => {
    const explanationWithoutRanking = {
      ...mockExplanation,
      ranking_factors: {
        relevance_score: 45,
        type_priority: 2,
        trust_level: 3,
        external_position: null,
      },
    };

    render(
      <ExplanationSection
        explanation={explanationWithoutRanking}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.getByText("Ranking factors")).toBeTruthy();
  });

  it("handles empty term field contributions", () => {
    const explanationWithoutTerms = {
      ...mockExplanation,
      term_field_contributions: [],
    };

    render(
      <ExplanationSection
        explanation={explanationWithoutTerms}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.queryByText("Why this matched")).toBeNull();
  });

  it("handles empty score breakdown", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={{}}
        resultType="company"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.queryByText("Score breakdown")).toBeNull();
  });

  it("handles null source matches", () => {
    const explanationWithoutSourceMatches = {
      ...mockExplanation,
      source_matches: null,
    };

    render(
      <ExplanationSection
        explanation={explanationWithoutSourceMatches}
        scoreBreakdown={mockScoreBreakdown}
        resultType="company"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.queryByText("External source matches")).toBeNull();
  });

  it("handles different result types", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="product"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.getByText("Explanation")).toBeTruthy();
  });

  it("handles offering result type", () => {
    render(
      <ExplanationSection
        explanation={mockExplanation}
        scoreBreakdown={mockScoreBreakdown}
        resultType="offering"
        sourceType="internal"
      />
    );

    const button = screen.getByRole("button", { name: /explanation/i });
    fireEvent.click(button);

    expect(screen.getByText("Explanation")).toBeTruthy();
  });
});