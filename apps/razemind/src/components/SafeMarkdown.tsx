"use client";

import React from "react";

function renderInline(text: string): React.ReactNode[] {
  // Safely render **bold**, *italic*, `inline code`, and <br> line breaks using pure React elements (no dangerouslySetInnerHTML).
  const parts: React.ReactNode[] = [];
  const tokenRegex =
    /(<br\s*\/?>|\*\*[^*\n]+\*\*|`[^`\n]+`|\*(?!\s)[^*\n]+?(?<!\s)\*)/gi;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;

  while ((match = tokenRegex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (/^<br\s*\/?>$/i.test(token)) {
      parts.push(<br key={key++} />);
    } else if (token.startsWith("**") && token.endsWith("**")) {
      parts.push(
        <strong key={key++} className="font-semibold text-[var(--rm-text-primary)]">
          {token.slice(2, -2)}
        </strong>
      );
    } else if (token.startsWith("`") && token.endsWith("`")) {
      parts.push(
        <code
          key={key++}
          className="rounded-md bg-[var(--rm-bg-subtle)] px-1.5 py-0.5 font-mono text-[0.85em] text-[var(--rm-text-primary)]"
        >
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith("*") && token.endsWith("*")) {
      parts.push(
        <em key={key++} className="italic text-[var(--rm-text-secondary)]">
          {token.slice(1, -1)}
        </em>
      );
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }
  return parts;
}

function parseTableRow(line: string): string[] {
  let trimmed = line.trim();
  if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
  if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
  return trimmed.split("|").map((cell) => cell.trim());
}

function isTableSeparatorRow(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes("|") || !trimmed.includes("-")) return false;
  const cells = parseTableRow(trimmed);
  return (
    cells.length >= 2 &&
    cells.every((c) => /^:?-{3,}:?$/.test(c.replace(/\s+/g, "")))
  );
}

function isTableRowCandidate(line: string): boolean {
  const trimmed = line.trim();
  return trimmed.includes("|") && parseTableRow(trimmed).length >= 2;
}

interface OrderedItem {
  num: number;
  text: string;
}

export function SafeMarkdown({ content }: { content: string }) {
  const safeContent = typeof content === "string" ? content : String(content ?? "");
  const lines = safeContent.replace(/\r\n/g, "\n").split("\n");
  const blocks: React.ReactNode[] = [];
  let listItems: string[] = [];
  let orderedItems: OrderedItem[] = [];
  let key = 0;

  const flushLists = () => {
    if (listItems.length > 0) {
      blocks.push(
        <ul
          key={key++}
          className="my-2 list-disc space-y-1 pl-5 text-[var(--rm-text-primary)]"
        >
          {listItems.map((item, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInline(item)}
            </li>
          ))}
        </ul>
      );
      listItems = [];
    }
    if (orderedItems.length > 0) {
      const startNum = orderedItems[0]?.num ?? 1;
      blocks.push(
        <ol
          key={key++}
          start={startNum}
          className="my-2 list-decimal space-y-1.5 pl-5 text-[var(--rm-text-primary)]"
        >
          {orderedItems.map((item, idx) => (
            <li key={idx} value={item.num} className="leading-relaxed">
              {renderInline(item.text)}
            </li>
          ))}
        </ol>
      );
      orderedItems = [];
    }
  };

  let i = 0;
  while (i < lines.length) {
    const rawLine = lines[i] ?? "";
    const line = rawLine.trim();

    // Fenced code blocks (IBM Plex Mono)
    if (line.startsWith("```")) {
      flushLists();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !(lines[i] ?? "").trim().startsWith("```")) {
        codeLines.push(lines[i] ?? "");
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push(
        <pre
          key={key++}
          className="my-3 overflow-x-auto rounded-xl border border-[var(--rm-border-default)] bg-[#111A20] p-3.5 text-xs leading-relaxed text-[#F2F1EB]"
        >
          <code className="font-mono">{codeLines.join("\n")}</code>
        </pre>
      );
      continue;
    }

    if (!line) {
      flushLists();
      i += 1;
      continue;
    }

    // Horizontal rule
    if (/^(?:---+|\*\*\*+|___+)$/.test(line)) {
      flushLists();
      blocks.push(
        <hr key={key++} className="my-4 border-[var(--rm-border-subtle)]" />
      );
      i += 1;
      continue;
    }

    // GitHub-Flavored Markdown pipe table (IBM Plex Sans for dense technical specifications)
    const nextLine = lines[i + 1] ?? "";
    if (isTableRowCandidate(line) && isTableSeparatorRow(nextLine)) {
      flushLists();
      const headerCells = parseTableRow(line);
      const bodyRows: string[][] = [];
      i += 2;
      while (i < lines.length) {
        const rowLine = (lines[i] ?? "").trim();
        if (!rowLine || !isTableRowCandidate(rowLine)) break;
        bodyRows.push(parseTableRow(rowLine));
        i += 1;
      }
      blocks.push(
        <div
          key={key++}
          className="my-3.5 overflow-x-auto rounded-xl border border-[var(--rm-border-default)] bg-[var(--rm-bg-card)] shadow-[var(--rm-shadow-card)]"
        >
          <table className="min-w-full divide-y divide-[var(--rm-border-default)] text-left font-spec text-xs tabular-nums sm:text-[13.5px]">
            <thead className="bg-[var(--rm-bg-table-header)]">
              <tr>
                {headerCells.map((cell, cIdx) => (
                  <th
                    key={cIdx}
                    className="px-3.5 py-2.5 font-semibold text-[var(--rm-text-primary)]"
                  >
                    {renderInline(cell)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--rm-border-subtle)] bg-[var(--rm-bg-card)]">
              {bodyRows.map((row, rIdx) => (
                <tr
                  key={rIdx}
                  className="align-top transition-colors hover:bg-[var(--rm-bg-card-hover)]"
                >
                  {headerCells.map((_, cIdx) => (
                    <td
                      key={cIdx}
                      className={`px-3.5 py-2.5 leading-relaxed ${
                        cIdx === 0
                          ? "font-medium text-[var(--rm-text-primary)]"
                          : "text-[var(--rm-text-secondary)]"
                      }`}
                    >
                      {renderInline(row[cIdx] ?? "")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Styled Markdown blockquotes (> Note: ..., multi-line & multi-paragraph quotes)
    if (line.startsWith(">")) {
      flushLists();
      const quoteParagraphs: string[][] = [];
      let currentPara: string[] = [];

      while (i < lines.length && (lines[i] ?? "").trim().startsWith(">")) {
        const stripped = (lines[i] ?? "")
          .trim()
          .replace(/^(?:>\s?)+/, "")
          .trim();
        if (stripped) {
          currentPara.push(stripped);
        } else if (currentPara.length > 0) {
          quoteParagraphs.push(currentPara);
          currentPara = [];
        }
        i += 1;
      }
      if (currentPara.length > 0) {
        quoteParagraphs.push(currentPara);
      }

      if (quoteParagraphs.length > 0) {
        blocks.push(
          <blockquote
            key={key++}
            className="my-3 rounded-r-xl border-l-[3px] border-[var(--rm-accent-primary)] bg-[var(--rm-bg-sidebar)] px-4 py-2.5 text-[14.5px] leading-relaxed text-[var(--rm-text-secondary)]"
          >
            {quoteParagraphs.map((para, pIdx) => (
              <p key={pIdx} className={pIdx > 0 ? "mt-2" : undefined}>
                {para.map((segment, sIdx) => (
                  <React.Fragment key={sIdx}>
                    {sIdx > 0 && <br />}
                    {renderInline(segment)}
                  </React.Fragment>
                ))}
              </p>
            ))}
          </blockquote>
        );
      }
      continue;
    }

    // Unordered list items
    const bulletMatch = /^[-*•]\s+(.*)$/.exec(line);
    if (bulletMatch && bulletMatch[1] !== undefined) {
      if (orderedItems.length > 0) flushLists();
      listItems.push(bulletMatch[1]);
      i += 1;
      continue;
    }

    // Ordered list items
    const numMatch = /^(\d+)\.\s+(.*)$/.exec(line);
    if (numMatch && numMatch[1] !== undefined && numMatch[2] !== undefined) {
      if (listItems.length > 0) flushLists();
      orderedItems.push({ num: Number(numMatch[1]), text: numMatch[2] });
      i += 1;
      continue;
    }

    flushLists();

    if (line.startsWith("#### ")) {
      blocks.push(
        <h4
          key={key++}
          className="mt-3 mb-1 font-heading text-sm font-semibold tracking-tight text-[var(--rm-text-primary)]"
        >
          {renderInline(line.slice(5))}
        </h4>
      );
    } else if (line.startsWith("### ")) {
      blocks.push(
        <h3
          key={key++}
          className="mt-3.5 mb-1 font-heading text-sm font-semibold tracking-tight text-[var(--rm-text-primary)]"
        >
          {renderInline(line.slice(4))}
        </h3>
      );
    } else if (line.startsWith("## ")) {
      blocks.push(
        <h2
          key={key++}
          className="mt-4 mb-1.5 font-heading text-base font-semibold tracking-tight text-[var(--rm-text-primary)]"
        >
          {renderInline(line.slice(3))}
        </h2>
      );
    } else if (line.startsWith("# ")) {
      blocks.push(
        <h1
          key={key++}
          className="mt-4 mb-2 font-heading text-lg font-bold tracking-tight text-[var(--rm-text-primary)]"
        >
          {renderInline(line.slice(2))}
        </h1>
      );
    } else {
      blocks.push(
        <p
          key={key++}
          className="my-1.5 leading-relaxed text-[var(--rm-text-primary)]"
        >
          {renderInline(line)}
        </p>
      );
    }
    i += 1;
  }

  flushLists();

  return (
    <div className="min-w-0 space-y-0.5 break-words font-sans text-[15px] text-[var(--rm-text-primary)]">
      {blocks}
    </div>
  );
}
