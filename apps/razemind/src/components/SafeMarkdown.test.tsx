import { render, screen } from "@testing-library/react";
import React from "react";
import { describe, expect, it } from "vitest";

import { SafeMarkdown } from "./SafeMarkdown";

describe("SafeMarkdown", () => {
  it("renders GFM pipe tables, italics, bold, horizontal rules, and <br> breaks safely", () => {
    const markdown = [
      "## Comparison",
      "",
      "| Grade | PREN | Notes |",
      "| --- | --- | --- |",
      "| **TP316L** | ~25 | *Standard* austenitic<br>Lower chloride limit |",
      "| **Duplex 2205** | ~35 | High `Cl-` resistance |",
      "",
      "---",
      "",
      "1. Verify **EN 10204 3.1** MTC",
      "2. Confirm hydrostatic test report",
    ].join("\n");

    const { container } = render(<SafeMarkdown content={markdown} />);

    expect(container.querySelector("table")).not.toBeNull();
    expect(container.querySelectorAll("thead th").length).toBe(3);
    expect(container.querySelectorAll("tbody tr").length).toBe(2);
    expect(container.querySelector("hr")).not.toBeNull();
    expect(container.querySelector("em")?.textContent).toBe("Standard");
    expect(container.querySelector("code")?.textContent).toBe("Cl-");
    expect(container.querySelector("br")).not.toBeNull();
    expect(container.querySelectorAll("ol li").length).toBe(2);
  });

  it("renders raw script/HTML injection payloads as inert text without executing HTML", () => {
    const xss = `Check <script>alert("xss")</script> and <img src=x onerror=alert(1)>`;
    const { container } = render(<SafeMarkdown content={xss} />);

    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(/<script>alert\("xss"\)<\/script>/)).toBeTruthy();
  });

  it("renders single-line, multi-line, and multi-paragraph Markdown blockquotes safely without literal '>' prefixes", () => {
    const markdown = [
      "> **Note:** No verified catalog records matched `API 610`.",
      "> Review *hydrostatic test* documentation directly with vendors.",
      ">",
      ">> Nested guidance paragraph with <script>alert('xss')</script>.",
      "",
      "```bash",
      "> echo keep angle bracket in code block",
      "```",
    ].join("\n");

    const { container } = render(<SafeMarkdown content={markdown} />);

    const blockquotes = container.querySelectorAll("blockquote");
    expect(blockquotes.length).toBe(1);
    const bq = blockquotes[0]!;
    expect(bq.textContent).not.toMatch(/^\s*>/);
    expect(bq.querySelectorAll("p").length).toBe(2);
    expect(bq.querySelector("strong")?.textContent).toBe("Note:");
    expect(bq.querySelector("code")?.textContent).toBe("API 610");
    expect(bq.querySelector("em")?.textContent).toBe("hydrostatic test");
    expect(bq.querySelector("br")).not.toBeNull();
    expect(bq.querySelector("script")).toBeNull();
    expect(bq.textContent).toContain("<script>alert('xss')</script>");

    // Fenced code blocks starting with '>' must remain code, not blockquotes
    const codeBlock = container.querySelector("pre code");
    expect(codeBlock?.textContent).toBe("> echo keep angle bracket in code block");
  });
});
