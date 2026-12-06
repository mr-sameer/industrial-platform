import { fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { describe, expect, it, vi } from "vitest";

import { IntelligenceBlocks } from "@/components/IntelligenceBlocks";

describe("IntelligenceBlocks (V2.2 Calm Architect UI)", () => {
  it("renders discovery internal cards separately from unverified external leads and strips unsafe URLs", () => {
    const onFollowUp = vi.fn();
    render(
      <IntelligenceBlocks
        onFollowUp={onFollowUp}
        blocks={[
          {
            type: "discovery",
            payload: {
              query: "hydraulic valve",
              coverage_status: "insufficient",
              coverage_reason: "Found 1 matching internal catalog record.",
              external_search_status: "success",
              external_notice: "Included 1 unverified external web lead.",
              internal_results: [
                {
                  id: "c-1",
                  result_type: "company",
                  name: "Bravo Hydraulics GmbH",
                  country: "Germany",
                  city: "Stuttgart",
                  verified: true,
                  verification_status: "verified",
                  source_type: "internal",
                },
              ],
              external_leads: [
                {
                  id: "e-1",
                  result_type: "company",
                  name: "External Valve Co",
                  source_type: "external",
                  source_url: "https://external-valve.example.com",
                  verified: false,
                },
                {
                  id: "e-xss",
                  result_type: "company",
                  name: "Unsafe Lead",
                  source_type: "external",
                  source_url: "javascript:alert(1)",
                  verified: false,
                },
              ],
            },
          },
        ]}
      />
    );

    expect(screen.getByText("Bravo Hydraulics GmbH")).toBeTruthy();
    expect(screen.getByText("Verified Canonical")).toBeTruthy();
    expect(screen.getByText("External Valve Co")).toBeTruthy();
    expect(screen.getAllByText("External Lead · Unverified").length).toBe(2);

    // Safe https link rendered; javascript: link omitted
    const links = screen.getAllByRole("link");
    expect(links.length).toBe(1);
    expect(links[0]?.getAttribute("href")).toBe("https://external-valve.example.com/");

    // Clicking Inspect triggers conversational follow-up
    fireEvent.click(screen.getByText("Inspect →"));
    expect(onFollowUp).toHaveBeenCalledWith(
      "Research Bravo Hydraulics GmbH — products, verification status, and offerings"
    );
  });

  it("renders company dossier with verification readiness, offerings, and gaps", () => {
    render(
      <IntelligenceBlocks
        blocks={[
          {
            type: "company_dossier",
            payload: {
              found: true,
              company: {
                id: "c-2",
                name: "Alpha Process Pumps",
                country: "USA",
                city: "Houston",
                verification_status: "unverified",
              },
              verification: {
                percentage: 45,
                level: "L1",
                missing_requirements: [
                  { key: "iso", label: "ISO 9001 quality certificate" },
                ],
              },
              offerings: [
                {
                  offering_id: "o-1",
                  product_name: "CP100 Centrifugal Pump",
                  role: "manufacturer",
                  category: "Centrifugal Pumps",
                },
              ],
              factories: [{ name: "Houston Plant 1", country: "USA" }],
              provenance: { total_records: 3, verified_records: 2 },
            },
          },
        ]}
      />
    );

    expect(screen.getByText("Alpha Process Pumps")).toBeTruthy();
    expect(screen.getByText("45%")).toBeTruthy();
    expect(screen.getByText("CP100 Centrifugal Pump")).toBeTruthy();
    expect(screen.getByText(/ISO 9001 quality certificate/)).toBeTruthy();
  });

  it("renders side-by-side comparison matrix with explicit No verified evidence cells", () => {
    render(
      <IntelligenceBlocks
        blocks={[
          {
            type: "comparison",
            payload: {
              entity_kind: "product",
              title: "Product Comparison (2 catalog records)",
              entities: [
                { id: "p-1", name: "CP100 Centrifugal Pump", subtitle: "Centrifugal Pumps" },
                { id: "p-2", name: "CP200 Industrial Pump", subtitle: "Centrifugal Pumps" },
              ],
              rows: [
                {
                  criterion: "Flow Rate",
                  values: { "p-1": "100 m3/h", "p-2": "220 m3/h" },
                },
                {
                  criterion: "Max Head",
                  values: { "p-1": "65 m", "p-2": "No verified evidence" },
                },
              ],
            },
          },
        ]}
      />
    );

    expect(screen.getByText("CP100 Centrifugal Pump")).toBeTruthy();
    expect(screen.getByText("220 m3/h")).toBeTruthy();
    expect(screen.getByText("No verified evidence")).toBeTruthy();
  });

  it("renders requirement_summary cleanly for legacy wrapped RequirementField dicts and normalized payloads without crashing", () => {
    // 1. Exact persisted Neon payload that previously triggered `TypeError: l.map is not a function` & 5500% confidence
    const { unmount } = render(
      <IntelligenceBlocks
        blocks={[
          {
            type: "requirement_summary",
            payload: {
              source: "deterministic",
              category: null,
              location: null,
              product_type: null,
              certifications: { value: null, confidence: "missing" },
              specifications: {},
              overall_confidence: 55,
              technical_criteria: [],
              ambiguities: [],
            },
          },
        ]}
      />
    );

    expect(screen.getByText("Extracted Technical Criteria")).toBeTruthy();
    expect(screen.getByText("deterministic · 55% confidence")).toBeTruthy();
    expect(screen.queryByText(/5500%/)).toBeNull();
    unmount();

    // 2. Normalized & wrapped non-empty fields render cleanly without [object Object]
    render(
      <IntelligenceBlocks
        blocks={[
          {
            type: "requirement_summary",
            payload: {
              source: "deterministic",
              product_type: { value: "Centrifugal Pump", confidence: "explicit" },
              location: { value: "Germany", confidence: "explicit" },
              certifications: { value: ["ISO 9001", "API 610"], confidence: "explicit" },
              specifications: {
                "Flow rate": "100 m³/hr",
                Head: { value: 65, unit: "metres" },
              },
              overall_confidence: 0.82,
            },
          },
        ]}
      />
    );

    expect(screen.getByText("deterministic · 82% confidence")).toBeTruthy();
    expect(screen.getByText("Centrifugal Pump")).toBeTruthy();
    expect(screen.getByText("Germany")).toBeTruthy();
    expect(screen.getByText("Flow rate: 100 m³/hr")).toBeTruthy();
    expect(screen.getByText("Head: 65 metres")).toBeTruthy();
    expect(screen.getByText("Cert: ISO 9001")).toBeTruthy();
    expect(screen.getByText("Cert: API 610")).toBeTruthy();
    expect(screen.queryByText(/\[object Object\]/)).toBeNull();
  });
});
