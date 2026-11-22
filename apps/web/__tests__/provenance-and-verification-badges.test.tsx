import type { VerificationLevel } from "@platform/shared-types";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { CitationChip, extractHostname, sanitizeHttpUrl } from "@/components/public/CitationChip";
import { ProvenanceBadge, type ProvenanceBadgeStatus } from "@/components/public/ProvenanceBadge";
import { VerificationBadge } from "@/components/public/VerificationBadge";

describe("ProvenanceBadge", () => {
  afterEach(() => {
    cleanup();
  });

  const nonVerifiedStatuses: Array<[ProvenanceBadgeStatus, string]> = [
    ["observed", "Observed"],
    ["extracted", "Extracted"],
    ["claimed", "Self-reported"],
    ["under_review", "Under review"],
    ["rejected", "Rejected"],
    ["expired", "Expired"],
    ["external_unverified", "External · Unverified"],
    ["unknown", "Unverified"],
  ];

  it.each(nonVerifiedStatuses)(
    "renders honest label '%s' -> '%s' and never claims Verified",
    (status, expectedLabel) => {
      render(<ProvenanceBadge status={status} />);
      const badge = screen.getByText(expectedLabel);
      expect(badge).toBeTruthy();
      expect(screen.queryByText("Verified")).toBeNull();
    }
  );

  it("renders 'Verified' only when provenance status is verified", () => {
    render(<ProvenanceBadge status="verified" />);
    expect(screen.getByText("Verified")).toBeTruthy();
  });
});

describe("VerificationBadge", () => {
  afterEach(() => {
    cleanup();
  });

  const levels: Array<[VerificationLevel, string]> = [
    ["unverified", "Unverified"],
    ["email_verified", "Email Verified"],
    ["business_verified", "Business Verified"],
    ["factory_verified", "Factory Verified"],
    ["premium_verified", "Premium Verified"],
  ];

  it.each(levels)("renders tier label for %s", (level, expectedLabel) => {
    render(<VerificationBadge level={level} />);
    expect(screen.getByText(expectedLabel)).toBeTruthy();
  });

  it("renders clamped integer percentage when supplied", () => {
    render(<VerificationBadge level="factory_verified" percentage={84.6} />);
    expect(screen.getByText("Factory Verified")).toBeTruthy();
    expect(screen.getByText("85%")).toBeTruthy();
  });
});

describe("CitationChip", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders safe external http/https links with noopener noreferrer", () => {
    render(
      <CitationChip
        url="https://www.example-foundry.com/specs/pump-datasheet.pdf"
        provenanceStatus="observed"
        observedAt="2026-10-15T12:00:00Z"
      />
    );

    const anchor = screen.getByText("example-foundry.com").closest("a");
    expect(anchor).toBeTruthy();
    expect(anchor?.getAttribute("href")).toBe(
      "https://www.example-foundry.com/specs/pump-datasheet.pdf"
    );
    expect(anchor?.getAttribute("target")).toBe("_blank");
    expect(anchor?.getAttribute("rel")).toBe("noopener noreferrer");
    expect(screen.getByText("Observed")).toBeTruthy();
    expect(screen.getByText("Oct 15, 2026")).toBeTruthy();
  });

  it("blocks javascript: and data: URLs from rendering clickable anchors", () => {
    expect(sanitizeHttpUrl("javascript:alert(1)")).toBeNull();
    expect(sanitizeHttpUrl("data:text/html,<script>alert(1)</script>")).toBeNull();
    expect(extractHostname("https://www.indiamart.com/item")).toBe("indiamart.com");

    const { container } = render(<CitationChip url="javascript:alert(1)" label="Untrusted" />);
    expect(container.querySelector("a")).toBeNull();
    expect(screen.getByText("Untrusted")).toBeTruthy();
  });
});
