import type {
  ProductCategory,
  ProductSpecification,
  RequirementSpecificationCriterionInput,
} from "@platform/shared-types";

/**
 * The Requirement Object — per Phase 3B's own governing rule: "The
 * AI conversation is NOT the product. The user's REQUIREMENTS are the
 * product." Every conversation exists to produce this. It is designed
 * to outlive today's deterministic search: `unfulfillableToday` fields
 * (quantity/budget/timeline) are still captured and kept on the
 * object even though nothing in this phase can act on them, so a
 * future LLM, RFQ generator, analytics pipeline, or procurement
 * workspace has them available without this shape needing to change.
 *
 * Object construction stays purely client-side/deterministic (no NLP,
 * no LLM) exactly as Phase 3B built it. What changed: once this object
 * is complete, the Consult flow now submits it to the real
 * Module 7A-1 backend (POST /api/v1/requirements) and reads ranked
 * matches from the real Module 7A-2 engine (see
 * lib/requirements-api.ts and app/consult/page.tsx) instead of the old
 * client-only GET /companies/search + keyword-explanation path.
 */

export type IntentType =
  | "find_manufacturer"
  | "find_supplier"
  | "find_distributor"
  | "find_exporter"
  | "find_company";

export type FieldConfidence = "explicit" | "inferred" | "missing";

export interface RequirementField<T> {
  value: T | null;
  confidence: FieldConfidence;
}

export interface RequirementObject {
  id: string;
  createdAt: string;
  rawQuery: string;
  intent: { type: IntentType; confidence: FieldConfidence };
  productOrCategory: RequirementField<string>;
  country: RequirementField<string>;
  city: RequirementField<string>;
  certifications: RequirementField<string[]>;
  // Captured for completeness (the Requirement Object's whole purpose),
  // never used to filter search results — see docs/frontend/
  // backend-enhancements.md and Phase 3A Section 5/12: no pricing,
  // capacity, or lead-time data exists anywhere in the backend.
  quantity: RequirementField<string>;
  budget: RequirementField<string>;
  timeline: RequirementField<string>;
  // Numeric technical constraints ("motor power at least 3 kW") —
  // see extractTechnicalCriteria() below. Unlike every other field on
  // this object, these are never accumulated turn-by-turn: they
  // require the buyer's category's REAL specifications (an async
  // fetch), so they're computed once, at search time, from rawQuery
  // only — always [] until then, never populated speculatively.
  technicalCriteria: RequirementSpecificationCriterionInput[];
  overallConfidence: number; // 0-100, see computeConfidence()
}

const ROLE_KEYWORDS: Record<IntentType, string[]> = {
  find_manufacturer: ["manufacturer", "manufacture", "produce", "producer", "factory"],
  find_supplier: ["supplier", "supply"],
  find_distributor: ["distributor", "distribute", "distribution"],
  find_exporter: ["exporter", "export"],
  find_company: [],
};

// A small, honest, fixed lookup list — not a geo database, not NLP.
// Deliberately limited; see this file's extractCountry() docstring.
const KNOWN_COUNTRIES = [
  "india",
  "china",
  "germany",
  "usa",
  "united states",
  "japan",
  "italy",
  "france",
  "uk",
  "united kingdom",
  "south korea",
  "vietnam",
  "taiwan",
  "mexico",
  "brazil",
  "turkey",
  "spain",
  "poland",
  "thailand",
  "indonesia",
];

// Matches real VerificationDocument.document_type values (Module 3B) —
// only certifications ForgeX can actually check for are recognized.
// See app/models/verification_document.py's DocumentType enum.
const KNOWN_CERTIFICATIONS: Record<string, string> = {
  iso: "ISO",
  ce: "CE",
  bis: "BIS",
  gst: "GST Certificate",
  msme: "MSME",
};

// A small, honest, fixed lookup list — same "not a geo database, not
// NLP" philosophy as KNOWN_COUNTRIES above. Longer/more specific names
// listed first so "new delhi" wins over a bare "delhi" substring check
// when both would otherwise match.
const KNOWN_CITIES = [
  "new delhi",
  "delhi",
  "mumbai",
  "bengaluru",
  "bangalore",
  "pune",
  "chennai",
  "kolkata",
  "hyderabad",
  "ahmedabad",
  "gurugram",
  "gurgaon",
  "noida",
  "surat",
  "jaipur",
];

// Word-form cardinals a real buyer might type instead of a digit
// ("one unit" as well as "1 unit") — deliberately small and fixed,
// not a number-parsing library.
const WORD_NUMBERS: Record<string, string> = {
  one: "1",
  two: "2",
  three: "3",
  four: "4",
  five: "5",
  six: "6",
  seven: "7",
  eight: "8",
  nine: "9",
  ten: "10",
  eleven: "11",
  twelve: "12",
  fifteen: "15",
  twenty: "20",
};
// Comma-grouped ("20,000") tried first, then a plain digit run of any
// length ("20000") — quantity/timeline never exercised a bare number
// over 3 digits before (their real values are always small), but a
// budget legitimately can be. Without the plain-digit-run alternative,
// `\d{1,3}(?:,\d{3})*` alone can only ever match the first 1-3 digits
// of an uncommaed 4+-digit number (e.g. just "200" of "20000"), which
// then fails the pattern's own trailing `\b` boundary check since
// there's no word boundary between two consecutive digits — so the
// whole match silently fails instead of capturing the full number.
const NUMBER_WORD_PATTERN = `(?:\\d{1,3}(?:,\\d{3})*|\\d+|${Object.keys(WORD_NUMBERS).join("|")})`;

function numberTokenToDigits(token: string): string {
  const lower = token.toLowerCase();
  return WORD_NUMBERS[lower] ?? token;
}

// A small, honest, fixed lookup — same philosophy as KNOWN_COUNTRIES:
// only currency tokens a real buyer would actually type, not an
// exchange-rate-aware parser.
const CURRENCY_PATTERN = "(?:USD|INR|EUR|GBP|Rs\\.?|₹|\\$|€)";

// Referenced by QUANTITY_OPENING_PATTERN below as well as the
// productOrCategory remainder-stripping logic further down this file —
// declared here (rather than only where it's used later) so both can
// share the one list instead of drifting apart.
const FILLER_PREFIXES = [
  "i need",
  "i want",
  "need",
  "looking for",
  "i'm looking for",
  "im looking for",
  "find",
  "find me",
  "source",
  "sourcing",
];

// Three independent, additive shapes for the same field — a bare
// "<number> <unit word>" (the original rule), a "<label> <number>"
// shape ("quantity 500", "qty: 500") a buyer stating several fields in
// one sentence tends to use instead, and a number sitting directly
// after the sentence's own opening phrase ("I need 500 room heaters",
// "Need 5,000 hydraulic cylinders" — the platform's own homepage
// example). All three stay strict/adjacent, never a bare unlabeled
// number anywhere in the sentence — that would risk grabbing an
// unrelated digit (a budget, a year, a phone number) as a quantity,
// which is exactly the false-positive risk this file's own docstring
// above warns against. QUANTITY_OPENING_PATTERN in particular only
// fires when the number is the very first thing after a recognized
// opening phrase, so "I need a manufacturer ... a few hundred pieces"
// (the number nowhere near the opening) still correctly falls through
// to missing rather than grabbing the wrong digit.
const QUANTITY_UNIT_PATTERN = new RegExp(`\\b(${NUMBER_WORD_PATTERN})\\s+(?:units?|pieces?|pcs?)\\b`, "i");
const QUANTITY_LABEL_PATTERN = new RegExp(`\\b(?:quantity|qty)\\s*(?:of|is|:)?\\s*(${NUMBER_WORD_PATTERN})\\b`, "i");
// A hedge word a real buyer sometimes puts between the opening phrase
// and the number ("Need about 500 room heaters") — small, fixed list,
// same philosophy as every other lookup in this file, not a general
// adverb parser.
const QUANTITY_HEDGE_PATTERN = "(?:(?:about|around|approximately|roughly)\\s+)?";
// Guards QUANTITY_OPENING_PATTERN/QUANTITY_VERB_PATTERN against a number
// that's actually a measurement or a model/year, not a count — "500 mm
// pumps" is one 500mm-diameter pump, "2026 model pumps" is model-year
// 2026, neither is "how many". Same small/fixed-list philosophy as
// KNOWN_COUNTRIES/KNOWN_CITIES/KNOWN_CERTIFICATIONS above, not a units
// database. A glued suffix with no space at all ("500W") already fails
// the patterns' own trailing `\b` (digit and letter are both word
// characters, so no boundary exists between them) and needs no explicit
// guard here.
const QUANTITY_DISALLOWED_SUFFIX_PATTERN = "(?!\\s*(?:mm|cm|km|kg|mg|kw|hp|volts?|watts?|models?)\\b)";
const QUANTITY_OPENING_PATTERN = new RegExp(
  `^(?:${FILLER_PREFIXES.join("|")})\\s+${QUANTITY_HEDGE_PATTERN}(${NUMBER_WORD_PATTERN})${QUANTITY_DISALLOWED_SUFFIX_PATTERN}\\b`,
  "i"
);
// ForgeX Product Audit P0: covers a number sitting right after the verb
// that actually names the sourcing action ("who can produce 5,000 X",
// "can manufacture 500 X") rather than right after the sentence's own
// opening phrase — a real buyer sentence with a relative clause between
// the opening and the number ("I need a manufacturer near Delhi who can
// produce 5,000 X") previously matched none of the three patterns above,
// so the quantity fell through to Unknown *and* the "5,000" was never
// stripped out of productOrCategory's remainder either, since that strip
// is itself gated on a quantity having been found. Deliberately a short,
// specific verb list (same "adjacent, never a bare number" discipline as
// every other pattern in this file) — not a general "any verb near a
// number" rule, which would risk the same false-positive a bare-number
// rule elsewhere in this file already guards against.
const QUANTITY_VERB_PATTERN = new RegExp(
  `\\b(?:produce|manufacture|supply|deliver|provide|make)\\s+(${NUMBER_WORD_PATTERN})${QUANTITY_DISALLOWED_SUFFIX_PATTERN}\\b`,
  "i"
);
// Mirrors QUANTITY_OPENING_PATTERN for the productOrCategory remainder
// (see below): by the time that code runs, the opening filler phrase
// itself has already been stripped off the front of the remainder, so
// what's left to strip is just the (optionally hedged) number sitting
// at the new start.
const QUANTITY_OPENING_STRIP_PATTERN = new RegExp(`^${QUANTITY_HEDGE_PATTERN}(?:${NUMBER_WORD_PATTERN})\\s+`, "i");

// "months"/"years" added alongside the original days/weeks/hours — a
// real buyer's timeline is at least as likely to be stated in months as
// in days. Same adjacency rule as before: only an explicit number
// directly next to a real time unit counts.
const TIMELINE_PATTERN = new RegExp(
  `\\b(?:within\\s+)?(${NUMBER_WORD_PATTERN})\\s+(days?|weeks?|months?|years?|hours?)\\b`,
  "i"
);

// Requires the word "budget" itself — never inferred from a bare number
// anywhere in the sentence (that number could just as easily be a
// quantity or a year). An optional currency token may sit on either
// side of the number ("budget 20000 USD", "budget: $20,000", "budget of
// ₹50000"); the field stores whichever one was actually present so
// nothing is invented that wasn't typed.
const BUDGET_PATTERN = new RegExp(
  `\\bbudget\\s*(?:of|is|:)?\\s*(${CURRENCY_PATTERN})?\\s*(${NUMBER_WORD_PATTERN})\\s*(${CURRENCY_PATTERN})?\\b`,
  "i"
);

function matchQuantity(text: string): RegExpMatchArray | null {
  return (
    text.match(QUANTITY_UNIT_PATTERN) ??
    text.match(QUANTITY_LABEL_PATTERN) ??
    text.match(QUANTITY_OPENING_PATTERN) ??
    text.match(QUANTITY_VERB_PATTERN)
  );
}

/**
 * Applies an answer to the specific field that was just asked about —
 * used when the user responds to a clarifying question (via a chip or
 * free text typed in direct reply). More precise than routing through
 * extractFromText: here, unlike a fresh opening message, we already
 * know exactly which field the reply answers.
 */
export function applyClarifyingAnswer(
  req: RequirementObject,
  field: "intent" | "productOrCategory" | "country" | "certifications",
  answer: string
): RequirementObject {
  const next: RequirementObject = structuredClone(req);
  if (field === "intent") {
    const found = (Object.keys(ROLE_KEYWORDS) as IntentType[]).find(
      (type) => INTENT_DISPLAY[type].toLowerCase() === answer.toLowerCase()
    );
    next.intent = { type: found ?? "find_company", confidence: "explicit" };
  } else if (field === "productOrCategory") {
    next.productOrCategory = { value: answer.trim(), confidence: "explicit" };
  } else if (field === "country") {
    next.country =
      answer.toLowerCase() === "any" ? { value: null, confidence: "explicit" } : { value: answer.trim(), confidence: "explicit" };
  } else if (field === "certifications") {
    next.certifications =
      answer.toLowerCase() === "none"
        ? { value: [], confidence: "explicit" }
        : { value: [answer.trim()], confidence: "explicit" };
  }
  return next;
}

export const INTENT_DISPLAY: Record<IntentType, string> = {
  find_manufacturer: "Manufacturer",
  find_supplier: "Supplier",
  find_distributor: "Distributor",
  find_exporter: "Exporter",
  find_company: "Company",
};

export function newRequirementObject(rawQuery: string): RequirementObject {
  return {
    id: crypto.randomUUID(),
    createdAt: new Date().toISOString(),
    rawQuery,
    intent: { type: "find_company", confidence: "missing" },
    productOrCategory: { value: null, confidence: "missing" },
    country: { value: null, confidence: "missing" },
    city: { value: null, confidence: "missing" },
    certifications: { value: null, confidence: "missing" },
    quantity: { value: null, confidence: "missing" },
    budget: { value: null, confidence: "missing" },
    timeline: { value: null, confidence: "missing" },
    technicalCriteria: [],
    overallConfidence: 0,
  };
}

/**
 * Deterministic, keyword-based extraction from free text — not NLP, not
 * an LLM. Every rule here is a simple, explainable, auditable check
 * (a keyword list, a number regex, a filler-word strip). Per Phase 3A's
 * "ask, don't guess" principle (Section 3): fields this function can't
 * confidently extract are left `missing` and asked for explicitly,
 * rather than guessed. This function only ever *narrows* — it never
 * overwrites a field the object already has.
 *
 * `isFirstMessage`: the opening message is treated specially for
 * `productOrCategory` — per the platform's own worked example ("Need
 * CNC machining" → product = "CNC machining", not a separate
 * question), the remaining text after stripping a recognized filler
 * prefix and any already-extracted role/country/number/certification
 * words is taken as the product/category description. This is a
 * simple text-stripping rule, not an understanding of the sentence —
 * marked `explicit` because the user did state it, verbatim.
 */
export function extractFromText(
  existing: RequirementObject,
  text: string,
  isFirstMessage = false
): RequirementObject {
  const next: RequirementObject = structuredClone(existing);
  const lower = text.toLowerCase();
  // Set alongside next.quantity below, holding the exact substring that
  // matched (e.g. "5,000", not the normalized "5000"; or "five", not the
  // normalized "5") — the productOrCategory remainder-stripping logic
  // further down needs the literal text that's actually still sitting in
  // the sentence, not the normalized value, to find and remove it.
  let quantityRawToken: string | null = null;

  if (next.intent.confidence === "missing") {
    for (const [type, keywords] of Object.entries(ROLE_KEYWORDS) as [IntentType, string[]][]) {
      if (keywords.some((kw) => lower.includes(kw))) {
        next.intent = { type, confidence: "explicit" };
        break;
      }
    }
  }

  if (next.country.value === null) {
    const match = KNOWN_COUNTRIES.find((c) => lower.includes(c));
    if (match) {
      next.country = { value: titleCase(match), confidence: "explicit" };
    }
  }

  if (next.city.value === null) {
    const match = KNOWN_CITIES.find((c) => new RegExp(`\\b${c}\\b`, "i").test(text));
    if (match) {
      next.city = { value: titleCase(match), confidence: "explicit" };
    }
  }

  if (next.quantity.value === null) {
    // Requires the number to sit directly next to a real unit-of-goods
    // word ("1 unit", "one piece") or a "quantity"/"qty" label
    // ("quantity 500") — deliberately stricter than a bare "any 2+
    // digit number anywhere" rule (which would also have wrongly
    // captured e.g. "5" from "within 5 days"), while also covering the
    // single-item/word-form case a bare digit-count rule missed
    // entirely. Still never invents a number that wasn't typed.
    const quantityMatch = matchQuantity(text);
    if (quantityMatch) {
      // Non-null: group 1 is a required (non-"?") capture in both
      // QUANTITY_UNIT_PATTERN and QUANTITY_LABEL_PATTERN, so a truthy
      // overall match guarantees it matched too — TS just can't derive
      // that from the regex source itself.
      quantityRawToken = quantityMatch[1]!;
      next.quantity = { value: numberTokenToDigits(quantityMatch[1]!), confidence: "explicit" };
    }
  }

  if (next.timeline.value === null) {
    // Same adjacency principle as quantity: only an explicit number
    // directly next to a real time unit counts. A vague phrase like
    // "quickly"/"ASAP"/"urgently" matches nothing here and stays
    // missing — never guessed into an invented day count.
    const timelineMatch = text.match(TIMELINE_PATTERN);
    if (timelineMatch) {
      // Non-null: both groups are required captures in TIMELINE_PATTERN.
      next.timeline = {
        value: `${numberTokenToDigits(timelineMatch[1]!)} ${timelineMatch[2]!.toLowerCase()}`,
        confidence: "explicit",
      };
    }
  }

  if (next.budget.value === null) {
    // Requires the word "budget" itself — see BUDGET_PATTERN's own
    // comment above for why a bare number is never enough.
    const budgetMatch = text.match(BUDGET_PATTERN);
    if (budgetMatch) {
      // Groups 1 and 3 (currency) are genuinely optional in the
      // pattern — only group 2 (the amount) is required.
      const currency = (budgetMatch[1] ?? budgetMatch[3])?.toUpperCase().replace(/\.$/, "");
      const amount = numberTokenToDigits(budgetMatch[2]!);
      next.budget = { value: currency ? `${amount} ${currency}` : amount, confidence: "explicit" };
    }
  }

  if (next.certifications.value === null) {
    const found = Object.entries(KNOWN_CERTIFICATIONS)
      .filter(([key]) => new RegExp(`\\b${key}\\b`, "i").test(text))
      .map(([, label]) => label);
    if (found.length > 0) {
      next.certifications = { value: found, confidence: "explicit" };
    }
  }

  if (isFirstMessage && next.productOrCategory.value === null) {
    let remainder = text.trim();
    for (const prefix of FILLER_PREFIXES) {
      if (remainder.toLowerCase().startsWith(prefix)) {
        remainder = remainder.slice(prefix.length).trim();
        break;
      }
    }
    // Strip whatever this pass already recognized as a role keyword,
    // known country, or certification, so the remainder is just the
    // product/category description.
    for (const keywords of Object.values(ROLE_KEYWORDS)) {
      for (const kw of keywords) {
        remainder = remainder.replace(new RegExp(`\\b${kw}s?\\b`, "gi"), "").trim();
      }
    }
    if (next.country.value) {
      // Strip a leading preposition together with the country/city itself
      // ("near Delhi", "in India") as one unit where present — otherwise
      // the preposition is left dangling mid-sentence once its object is
      // gone (only the *trailing* case was handled below; "near Delhi who
      // can…" doesn't end the sentence, so that check never caught it).
      // The plain bare-name strip right after is a no-op once the
      // preposition+name form already matched, and still catches the
      // (less common) case where no preposition preceded the name at all.
      remainder = remainder.replace(new RegExp(`\\b(?:in|near|at)\\s+${next.country.value}\\b`, "gi"), "").trim();
      remainder = remainder.replace(new RegExp(`\\b${next.country.value}\\b`, "gi"), "").trim();
    }
    if (next.city.value) {
      remainder = remainder.replace(new RegExp(`\\b(?:in|near|at)\\s+${next.city.value}\\b`, "gi"), "").trim();
      remainder = remainder.replace(new RegExp(`\\b${next.city.value}\\b`, "gi"), "").trim();
    }
    if (next.quantity.value) {
      remainder = remainder
        .replace(new RegExp(QUANTITY_UNIT_PATTERN, "gi"), "")
        .replace(new RegExp(QUANTITY_LABEL_PATTERN, "gi"), "")
        // The opening filler phrase itself was already stripped off the
        // front of `remainder` above, so a quantity captured via
        // QUANTITY_OPENING_PATTERN now shows up as a bare number at the
        // new start of `remainder` ("500 stainless steel ball valves…") —
        // strip just that.
        .replace(QUANTITY_OPENING_STRIP_PATTERN, "")
        .trim();
      if (quantityRawToken) {
        // QUANTITY_VERB_PATTERN's own verb half ("produce", "manufacture"…)
        // is also a ROLE_KEYWORDS entry, already stripped above — leaving
        // just the bare number sitting mid-sentence ("who can  5,000
        // stainless-steel…"). None of the three patterns above match that
        // shape, so strip the literal matched token directly.
        remainder = remainder.replace(new RegExp(`\\b${quantityRawToken}\\b`, "i"), "").trim();
      }
    }
    if (next.timeline.value) {
      remainder = remainder.replace(new RegExp(TIMELINE_PATTERN, "gi"), "").trim();
    }
    if (next.budget.value) {
      remainder = remainder.replace(new RegExp(BUDGET_PATTERN, "gi"), "").trim();
    }
    if (next.certifications.value && next.certifications.value.length > 0) {
      // Same "strip whatever this pass already recognized" principle as
      // the role-keyword strip above — a certification keyword found by
      // the extraction block earlier in this function is a label, not
      // part of the product/category description.
      for (const key of Object.keys(KNOWN_CERTIFICATIONS)) {
        // Strips "ISO-certified"/"ISO certified" as one unit, not just
        // the bare "ISO" — otherwise a hyphenated compound like
        // "ISO-certified" leaves an orphaned "-certified" fragment (the
        // hyphen itself already counts as a word boundary, so `\bISO\b`
        // alone matches and removes only the letters, not the suffix
        // riding along with it). Still matches plain "ISO" with no
        // suffix exactly as before.
        remainder = remainder
          .replace(new RegExp(`\\b${key}(?:[- ]?(?:certified|approved|compliant))?\\b`, "gi"), "")
          .trim();
      }
    }
    // Strip connective clauses and bare field labels left dangling once
    // the fields above are removed ("preferably in", "delivered
    // within", "and I need it quickly", the standalone word "timeline"
    // once its "2 months" has already been stripped, a relative clause
    // like "who can"/"that can" once the verb it led into is gone) —
    // same "simple text-stripping, not sentence understanding"
    // principle as the rest of this function; never affects which
    // fields were actually extracted, only how the leftover
    // product/category text reads.
    remainder = remainder
      .replace(
        /\b(preferably|delivered|and i need it \w+|quantity|qty|budget|timeline|who can|that can|which can)\b/gi,
        ""
      )
      .trim();
    // A leading article ("a manufacturer" -> "a" once "manufacturer" is
    // stripped above) reads as noise in front of a product/category
    // description — only stripped at the very start, never mid-sentence,
    // so a genuine product name is never touched.
    remainder = remainder.replace(/^(?:a|an|the)\s+/i, "").trim();
    // Collapse any run of two-or-more commas (left behind wherever a
    // field sat between two other stripped fields, e.g. "heater , ,
    // budget...") down to one — the original single-pair version of
    // this only handled exactly two consecutive commas, which sufficed
    // before a sentence could have more than one of quantity/budget/
    // timeline extracted out of it at once.
    remainder = remainder.replace(/,(?:\s*,)+/g, ",").trim();
    // Strip a preposition left dangling after removing the country
    // (e.g. "CNC machining in" once "India" is removed) — this isn't
    // cosmetic: a trailing word here would break the real ILIKE
    // substring match against the industry field once used in search.
    remainder = remainder.replace(/\s+(in|for|from|at|near)\s*$/i, "").trim();
    remainder = remainder.replace(/^[,\s]+|[,\s]+$/g, "").trim();
    remainder = remainder.replace(/[.,!?]+$/, "").trim();
    // Every strip above leaves a gap rather than closing it up (e.g. "a
    // manufacturer" -> "a  " once "manufacturer" alone is removed) —
    // collapse any run of internal whitespace left behind by the whole
    // pipeline into a single space, as a final pass rather than after
    // every individual strip.
    remainder = remainder.replace(/\s{2,}/g, " ").trim();
    if (remainder.length >= 2) {
      next.productOrCategory = { value: remainder, confidence: "explicit" };
    }
  }

  return next;
}

function titleCase(s: string): string {
  return s.replace(/\b\w/g, (c) => c.toUpperCase());
}

/**
 * Which required field to ask for next, or null if enough is known to
 * search. Order matches Phase 3A Section 3 (information value) and
 * Section 5 (per-intent required fields). Enforces the 4-question
 * ceiling (Phase 3A Section 3) via the caller tracking questionsAsked.
 */
export function nextClarifyingField(
  req: RequirementObject
): "intent" | "productOrCategory" | "country" | "certifications" | null {
  if (req.intent.confidence === "missing") return "intent";
  if (req.productOrCategory.confidence === "missing") return "productOrCategory";
  if (req.country.confidence === "missing") return "country";
  if (req.certifications.confidence === "missing") return "certifications";
  return null;
}

/**
 * A transparent, documented formula — not a black-box score. Required
 * fields (intent, product, country) carry more weight than fields that
 * don't affect search results today (quantity/budget/timeline,
 * captured only for the Requirement Object's completeness — see the
 * type's own docstring).
 */
export function computeConfidence(req: RequirementObject): number {
  const weights: Array<[FieldConfidence, number]> = [
    [req.intent.confidence, 25],
    [req.productOrCategory.confidence, 30],
    [req.country.confidence, 15],
    [req.certifications.confidence, 10],
    [req.quantity.confidence, 7],
    [req.budget.confidence, 7],
    [req.timeline.confidence, 6],
  ];
  let score = 0;
  for (const [confidence, weight] of weights) {
    if (confidence === "explicit") score += weight;
    else if (confidence === "inferred") score += weight * 0.6;
  }
  return Math.round(score);
}

const CATEGORY_WORD_PATTERN = /[a-z0-9]+/g;

function normalizeCategoryWords(text: string): string[] {
  return text.toLowerCase().match(CATEGORY_WORD_PATTERN) ?? [];
}

/**
 * Deterministic, rule-based singular normalization — NOT a stemming
 * library, NOT fuzzy/semantic matching. Strips exactly the common
 * English plural inflections (heaters -> heater, lehengas -> lehenga,
 * categories -> category) so a category name and a buyer's plural
 * phrasing of it compare equal after normalization; the comparison
 * itself in resolveCategoryId is still plain exact-string equality,
 * only the input token is normalized first. Guarded against the
 * obvious false-positive shapes so it stays conservative:
 *   - words of length <= 3 are left alone (avoids "gas" -> "ga")
 *   - a double-s ending is left alone (avoids "glass" -> "glas")
 *   - a word already ending "us"/"ss" is left alone
 * This intentionally does not attempt irregular plurals (e.g.
 * "boxes" -> "box") — those fall back to requiring the exact word,
 * which is the same honest "no match found" behavior as today rather
 * than a guess.
 */
function singularize(word: string): string {
  if (word.length <= 3) return word;
  if (word.endsWith("ies") && word.length > 4) return word.slice(0, -3) + "y";
  if (/(?:s|x|z|ch|sh)es$/.test(word)) return word.slice(0, -2);
  if (word.endsWith("ss") || word.endsWith("us")) return word;
  if (word.endsWith("s")) return word.slice(0, -1);
  return word;
}

function wordSequencePresent(haystackWords: string[], needleWords: string[]): boolean {
  const n = needleWords.length;
  if (n === 0 || n > haystackWords.length) return false;
  return Array.from({ length: haystackWords.length - n + 1 }, (_, i) => i).some((i) =>
    needleWords.every((word, j) => haystackWords[i + j] === word)
  );
}

// Real, evidenced pump-family phrases a buyer uses instead of a
// category's own literal name — keyed by the REAL category name this
// pilot's data actually has (same "small, explicit lookup keyed by a
// real, specific name" pattern as TECHNICAL_SPEC_ALIASES/
// PUMP_TYPE_PHRASE_TO_CANONICAL above, not a generic/data-driven
// mechanism), so an alias here can never accidentally resolve a
// DIFFERENT, unrelated category — only ever the one it's listed under.
// Every phrase is grounded in this pilot's own real, VERIFIED product
// data: KSB's real products are Pump Type "Submersible Motor
// Pumpset" under this exact category; CRI's and Grundfos's real
// products are "Vertical Multistage Centrifugal Pump" under it. A
// real buyer test found "vertical multistage pump" (no "centrifugal")
// and "submersible motor pumpset" (no "centrifugal pump" at all)
// both returned `category_required` despite ForgeX holding real,
// matching evidence for exactly those pump families. Several of these
// phrases already resolve today via the plain word-sequence check
// above (e.g. "vertical multistage centrifugal pump" already contains
// "centrifugal pump" contiguously) — listed anyway for completeness
// and direct regression coverage, since a redundant alias is harmless.
const CATEGORY_CONCEPT_ALIASES: Record<string, string[]> = {
  "Centrifugal Pumps": [
    "vertical multistage pump",
    "vertical multistage centrifugal pump",
    "multistage centrifugal pump",
    "submersible motor pumpset",
    "submersible pump",
    "submersible pumpset",
    "centrifugal pump",
    "industrial centrifugal pump",
    "industrial pump",
  ],
};

/**
 * Deterministic, keyword-based category resolution — the same
 * whole-word/whole-phrase philosophy as the backend's own
 * requirement_matching_service._label_present (never a blind substring
 * match, never NLP/an LLM/embeddings). The real Module 7A-2 matching
 * engine requires a `product_category_id` to run at all (it returns
 * `status: "category_required"` otherwise) — this only resolves *which*
 * existing category the user's free text refers to; it never scores or
 * ranks anything itself, so it doesn't duplicate backend matching
 * logic.
 *
 * Word comparison is done on the singularized form of every token (see
 * `singularize` above), so "room heaters" matches a "Room Heater"
 * category and vice versa — still exact-equality matching, just on a
 * normalized token, never a fuzzy/similarity score.
 *
 * Beyond the category's own literal name, also checks
 * CATEGORY_CONCEPT_ALIASES — a small, closed, per-category-name list
 * of real pump-family synonyms (see that const's own docstring). This
 * never creates or renames a category; it only widens which of the
 * user's own words can point at an EXISTING one, and only for
 * categories explicitly listed there.
 *
 * Returns null when neither a category's full name nor any of its
 * aliases appears as a contiguous word sequence in the requirement
 * text — an honest "unknown", not a guess. The real backend's own
 * `category_required` status is what surfaces that to the user; this
 * function never fabricates a best-effort match. When more than one
 * name/alias matches, the longest (most specific) one wins — a
 * deterministic tie-break, same spirit as the backend's own tie-break
 * rules.
 */
export function resolveCategoryId(categories: ProductCategory[], text: string): string | null {
  const requirementWords = normalizeCategoryWords(text).map(singularize);
  if (requirementWords.length === 0) return null;

  let best: { id: string; wordCount: number } | null = null;
  for (const category of categories) {
    const nameWords = normalizeCategoryWords(category.name).map(singularize);
    if (wordSequencePresent(requirementWords, nameWords) && (best === null || nameWords.length > best.wordCount)) {
      best = { id: category.id, wordCount: nameWords.length };
    }

    for (const alias of CATEGORY_CONCEPT_ALIASES[category.name] ?? []) {
      const aliasWords = normalizeCategoryWords(alias).map(singularize);
      if (wordSequencePresent(requirementWords, aliasWords) && (best === null || aliasWords.length > best.wordCount)) {
        best = { id: category.id, wordCount: aliasWords.length };
      }
    }
  }
  return best?.id ?? null;
}

// --------------------------------------------------------------------
// Technical criteria extraction — numeric specs (gte/lte) and Pump
// Type (eq).
//
// Deterministic, explicit-vocabulary extraction of technical
// constraints ("motor power at least 3 kW", "a centrifugal pump") into
// real RequirementSpecificationCriterionInput rows — the identical
// "ask, don't guess" discipline as every extractor above: a criterion
// is produced ONLY when the buyer's text explicitly, unambiguously
// states it. For numeric specs: a recognized specification phrase, a
// recognized operator phrase, a number, AND that specification's OWN
// configured unit must ALL be present — no default operator (a bare
// "3 kW motor" produces nothing, not an assumed "="), no unit
// conversion (HP is never read as kW, L/min is never read as m3/hr, ft
// is never read as m). For Pump Type: an explicit, recognized type
// phrase must appear in the text — never inferred from company,
// category, motor power, head, flow, or supplier identity.
//
// Scoped to exactly the four specs this pilot has today (Motor Power,
// Flow Rate, Head — all NUMBER/gte-lte; Pump Type — TEXT/eq). Only
// fires against a specification the caller actually passed in (the
// category's REAL, backend-fetched specs — see lib/products.ts's
// listCategorySpecifications), never a hardcoded/guessed
// specification_id.
// --------------------------------------------------------------------

// Expanded from the pilot's original 5-phrase-each vocabulary after a
// real buyer test found ordinary RFQ phrasing — "should not exceed",
// "minimum of", "not less than", the >=/<= shorthand a spec sheet
// might use — produced NO criterion at all: the buyer's explicit hard
// constraint was silently dropped with no warning anywhere. Same
// finite/explicit-list discipline as before, just wider coverage of
// how a real buyer actually phrases a bound; still never a default or
// inferred operator (see the bare-number tests in
// requirement-technical-criteria.test.ts).
const GTE_OPERATOR_PHRASES = [
  "at least",
  "minimum of",
  "minimum",
  "greater than",
  "more than",
  "above",
  "not less than",
  ">=",
];
const LTE_OPERATOR_PHRASES = [
  "at most",
  "maximum",
  "max",
  "less than",
  "fewer than",
  "below",
  "should not exceed",
  // "not exceeding" (gerund) is a genuinely different literal string
  // from "should not exceed" (verb phrase) — a real buyer pilot
  // sentence used this exact form ("motor power not exceeding 15 kW")
  // and it silently fell through to ambiguous under the old list.
  "not exceeding",
  "no more than",
  "not more than",
  "up to",
  "<=",
];

// Explicit, finite alias table — deliberately small, same philosophy
// as KNOWN_COUNTRIES/KNOWN_CITIES/KNOWN_CERTIFICATIONS above. Keyed by
// the real ProductSpecification.name this pilot's Industrial Pumps
// category actually has. "discharge" is included for Flow Rate only —
// a real, demonstrated industry synonym for this exact category, not
// a guess: the real KSB India brochure this pilot sourced Motor Power
// from (ksbindia.in Submersible-Pumps.pdf, page 4, Selection Table)
// literally labels its flow-rate column "Discharge (m3/hr.)".
// Bare "motor"/"flow" appended (not prepended — the more specific
// multi-word aliases are still tried first per alias, since
// extractTechnicalCriteria's own loop breaks on the first alias that
// produces a match) to cover real, ordinary industrial phrasing
// ("15 kW motor", "flow 15 m3/hr", "minimum flow 15 m3/hr") that the
// original multi-word-only list silently missed. Still only fires
// alongside a real operator + this spec's own unit — a bare "motor"
// mention with no adjacent kW value never produces anything, hard
// criterion or ambiguous flag alike.
const TECHNICAL_SPEC_ALIASES: Record<string, string[]> = {
  "Motor Power": ["motor power", "motor capacity", "power of motor", "motor"],
  "Flow Rate": ["flow rate", "discharge", "flow"],
  Head: ["head", "total head"],
};

// Only the exact unit text(s) each specification is genuinely allowed
// to be stated in — never HP for Motor Power, never L/min for Flow
// Rate, never ft for Head. Membership is checked against the
// specification's REAL, backend-fetched `unit` value below; a
// specification whose real unit isn't in this list is never matched
// at all, rather than matched against the wrong unit.
const TECHNICAL_SPEC_UNIT_VARIANTS: Record<string, string[]> = {
  "Motor Power": ["kW"],
  "Flow Rate": ["m³/hr", "m3/hr"],
  Head: ["m"],
};

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

const TECHNICAL_NUMBER_PATTERN = "\\d+(?:\\.\\d+)?";

// Tolerates the punctuation a real buyer's bullet-style spec line
// actually uses between the specification name and its bound
// ("Flow rate: minimum 15 m3/hr", "Total head — at least 150 m") — the
// original bare `\s*` only tolerated extra whitespace, not a
// colon/dash/em-dash/comma separator, which is exactly why a real
// buyer's technical criteria were silently dropped. Still only ever
// whitespace plus at most one punctuation character — never a
// sentence-parsing rule.
const ALIAS_OPERATOR_SEPARATOR = "\\s*(?:[:\\-—,]\\s*)?";

// Builds the regex fragment for one operator phrase/symbol. A plain
// phrase ("minimum", "should not exceed") is wrapped in \b...\b with
// internal spaces widened to \s+ so a multi-word phrase still matches
// across extra whitespace or a line wrap. A symbolic operator (">=",
// "<=") is deliberately NOT \b-wrapped: neither character is a word
// character, so \b would require a word/non-word transition
// immediately at the symbol itself — which fails to match the
// overwhelmingly common "power >= 15" case (space then symbol, both
// non-word, no boundary exists between them).
function operatorFragment(phrase: string): string {
  if (/^[<>]=$/.test(phrase)) return escapeRegExp(phrase);
  return `\\b${escapeRegExp(phrase).replace(/ /g, "\\s+")}\\b`;
}

// A specification's unit is "alias-optional" — safe to recognize from
// an operator+number+unit sequence ALONE, with no spec-name word
// required at all — only when the unit text itself is distinctive
// enough that no other real sentence content could plausibly produce
// it by coincidence. "kW" and "m3/hr"/"m³/hr" qualify (multi-character,
// contain a digit or are a compound abbreviation no other quantity in
// ordinary English writing would use). A bare single-letter unit like
// Head's "m" does NOT qualify — a lone "m" is indistinguishable from a
// stray abbreviation, a variable name, or noise, so Head keeps
// requiring its own alias word ("head"/"total head") to ever resolve,
// same discipline as before this file's real buyer pilot audit found
// the alias-optional gap in the first place (a buyer sentence naming a
// flow value with no "flow"/"discharge" word anywhere at all).
function isAliasOptionalUnit(unit: string | null): boolean {
  return unit !== null && unit.length > 1;
}

// Pump Type (text, eq) — deliberately small alias table, justified
// only by the two real pilot products' own real, VERIFIED Pump Type
// values (CRI MSP-2E/22 = "Vertical Multistage Centrifugal Pump", KSB
// 373/1A = "Submersible Motor Pumpset" — see
// apps/api/scripts/curate_cri_msp_2e_22_pilot.py and this pilot's KSB
// curation session). Buyer phrase -> the FULL canonical value it must
// equal, NOT the buyer's own short phrase: the backend's `eq` operator
// for text specs (app.services.requirement_matching_service
// ._evaluate_criterion) is exact, case-insensitive WHOLE-STRING
// equality — never a substring/contains check. A criterion whose value
// was literally "centrifugal" could never equal "Vertical Multistage
// Centrifugal Pump" and would silently exclude every real candidate,
// always, regardless of type. Mapping the buyer's shorter, more
// natural phrase to the one real canonical string it corresponds to
// today is therefore not an approximation — it is the only
// representation compatible with the matcher's real, unmodified
// semantics. This deliberately does not generalize to a universal pump
// taxonomy: if a future product ever introduces a second, genuinely
// different "centrifugal"-type canonical value, "centrifugal" alone
// would need to stop being unambiguous — a real limitation, not
// silently patched over here.
const PUMP_TYPE_PHRASE_TO_CANONICAL: Record<string, string> = {
  "vertical multistage centrifugal pump": "Vertical Multistage Centrifugal Pump",
  "vertical multistage centrifugal": "Vertical Multistage Centrifugal Pump",
  // A real buyer routinely drops "centrifugal" when they already said
  // "multistage" — a multistage pump design in this pilot's real data
  // (CRI, Grundfos) IS always the centrifugal one; there is no other
  // multistage type in the current schema for this to collide with.
  "vertical multistage pump": "Vertical Multistage Centrifugal Pump",
  "multistage pump": "Vertical Multistage Centrifugal Pump",
  "centrifugal pump": "Vertical Multistage Centrifugal Pump",
  centrifugal: "Vertical Multistage Centrifugal Pump",
  "submersible motor pumpset": "Submersible Motor Pumpset",
  "submersible motor pump": "Submersible Motor Pumpset",
  "submersible pump": "Submersible Motor Pumpset",
  submersible: "Submersible Motor Pumpset",
};

// Longest phrase first — mirrors resolveCategoryId's own "the longest
// (most specific) matching name wins" tie-break above. Matters if a
// future, genuinely distinct canonical value is ever added under a
// shorter alias's own word; today every alias for a given canonical
// value resolves identically regardless of order.
const PUMP_TYPE_PHRASES_LONGEST_FIRST = Object.keys(PUMP_TYPE_PHRASE_TO_CANONICAL).sort(
  (a, b) => b.length - a.length
);

/**
 * Extracts a single Pump Type equality criterion from free text — null
 * when no recognized type phrase is explicitly present. Never inferred
 * from anything other than the buyer's own words.
 */
function extractPumpTypeCriterion(
  text: string,
  spec: ProductSpecification
): RequirementSpecificationCriterionInput | null {
  for (const phrase of PUMP_TYPE_PHRASES_LONGEST_FIRST) {
    if (new RegExp(`\\b${escapeRegExp(phrase)}\\b`, "i").test(text)) {
      return {
        specification_id: spec.id,
        operator: "eq",
        value: PUMP_TYPE_PHRASE_TO_CANONICAL[phrase]!,
      };
    }
  }
  return null;
}

// Bounded numeric ranges ("between 5 and 10 kW") — represented with
// the REAL backend `range` operator (CriterionOperator.RANGE), not
// faked as two separate criteria or collapsed into one bound. This
// operator already exists end to end and was already correct before
// this file ever used it: RequirementSpecificationCriterionInput's own
// Pydantic validator already requires exactly [min, max] with
// min <= max (app/schemas/requirement.py), requirement_service already
// allows RANGE against a NUMBER-datatype spec, and
// requirement_matching_service._evaluate_criterion already evaluates
// it correctly (`low <= parsed <= high`) — confirmed by direct
// inspection before writing this, not assumed. This file only had to
// start emitting it; the model did not need to change, exactly per
// the "use the existing criterion model only if it can faithfully
// represent this" rule — it can, so nothing here is a shortcut or an
// approximation of the buyer's actual stated range.
//
// Each shape below anchors to the spec's own alias, same discipline as
// every gte/lte pattern above — a bare "between 5 and 10 kW" with no
// spec name anywhere is never guessed at (it falls through to
// detectAmbiguousTechnicalMentions instead, same as any other
// unanchored quantity). "around"/"approximately" are never matched by
// any of these shapes — inserting a hedge word between the alias and
// the range breaks the required adjacency, so "around 7 to 15 kW"
// cannot accidentally become a false range any more than it could
// accidentally become a false gte/lte bound.
function buildRangePatterns(aliasPattern: string, unitAlternation: string): RegExp[] {
  const sep = ALIAS_OPERATOR_SEPARATOR;
  const num = TECHNICAL_NUMBER_PATTERN;
  return [
    // "<spec> between 5 and 10 <unit>"
    new RegExp(`\\b${aliasPattern}\\b${sep}between\\s+(${num})\\s+and\\s+(${num})\\s*(?:${unitAlternation})\\b`, "i"),
    // "<spec> from 5 to 10 <unit>"
    new RegExp(`\\b${aliasPattern}\\b${sep}from\\s+(${num})\\s+to\\s+(${num})\\s*(?:${unitAlternation})\\b`, "i"),
    // "<spec> 5 to 10 <unit>" / "<spec> in the 5 to 10 <unit> range"
    // (the optional "in the ... range" wrapper is never required — the
    // bare "5 to 10 <unit>" shape alone is sufficient and already
    // covers the wrapped form as a substring).
    new RegExp(
      `\\b${aliasPattern}\\b${sep}(?:in\\s+the\\s+)?(${num})\\s+to\\s+(${num})\\s*(?:${unitAlternation})\\b`,
      "i"
    ),
    // "<spec> 5-10 <unit>" / "<spec> 5–10 <unit>" (tight hyphen/en-dash)
    new RegExp(`\\b${aliasPattern}\\b${sep}(${num})\\s*[-–]\\s*(${num})\\s*(?:${unitAlternation})\\b`, "i"),
  ];
}

/**
 * Extracts technical criteria from free text against the REAL
 * specifications of the buyer's already-resolved category — numeric
 * gte/lte/range criteria (Motor Power/Flow Rate/Head) and a Pump Type
 * eq criterion. Returns [] whenever the category has none of the
 * supported specs, or the buyer's phrasing doesn't explicitly satisfy
 * every required component for a given spec — never a partial/
 * best-effort criterion. At most one criterion per specification
 * (mirrors the backend's own "duplicate specification_id" rejection,
 * app.services.requirement_service).
 */
export function extractTechnicalCriteria(
  text: string,
  specifications: ProductSpecification[]
): RequirementSpecificationCriterionInput[] {
  const criteria: RequirementSpecificationCriterionInput[] = [];
  const matchedRanges: Array<[number, number]> = [];

  for (const spec of specifications) {
    if (spec.name === "Pump Type" && spec.datatype === "text") {
      const criterion = extractPumpTypeCriterion(text, spec);
      if (criterion) criteria.push(criterion);
      continue;
    }

    if (spec.datatype !== "number") continue; // never fire against a non-numeric spec, even on a name/alias coincidence
    const aliases = TECHNICAL_SPEC_ALIASES[spec.name];
    const unitVariants = TECHNICAL_SPEC_UNIT_VARIANTS[spec.name];
    if (!aliases || !unitVariants) continue; // not one of the 3 supported specs

    // The specification's OWN configured unit must itself be one this
    // parser recognizes for it — a real spec configured in an
    // unsupported unit is skipped entirely, never matched anyway.
    if (!spec.unit || !unitVariants.some((u) => u.toLowerCase() === spec.unit!.toLowerCase())) {
      continue;
    }

    const unitAlternation = unitVariants.map(escapeRegExp).join("|");
    let foundForThisSpec = false;

    // Range check runs FIRST, per alias, before any scalar gte/lte
    // attempt — "motor power between 5 and 10 kW" must never also be
    // read as a lone gte/lte off one of its two numbers. Tried in
    // alias order so a more specific alias still wins first, same as
    // the scalar loop below.
    for (const alias of aliases) {
      if (foundForThisSpec) break;
      const aliasPattern = escapeRegExp(alias);
      for (const pattern of buildRangePatterns(aliasPattern, unitAlternation)) {
        const match = pattern.exec(text);
        if (!match) continue;
        const start = match.index;
        const end = start + match[0].length;
        if (matchedRanges.some(([s, e]) => start < e && end > s)) continue;
        const low = Number(match[1]!);
        const high = Number(match[2]!);
        if (low > high) continue; // buyer stated it backwards — matches nothing, per this file's own no-guessing rule
        criteria.push({ specification_id: spec.id, operator: "range", value: [low, high] });
        matchedRanges.push([start, end]);
        foundForThisSpec = true;
        break;
      }
    }
    if (foundForThisSpec) continue;

    for (const alias of aliases) {
      if (foundForThisSpec) break;
      const aliasPattern = escapeRegExp(alias);

      for (const [phrases, operator] of [
        [GTE_OPERATOR_PHRASES, "gte"],
        [LTE_OPERATOR_PHRASES, "lte"],
      ] as const) {
        if (foundForThisSpec) break;

        for (const phrase of phrases) {
          const opFragment = operatorFragment(phrase);
          // Four independent orders a real buyer's sentence or RFQ
          // bullet line actually uses — each still requires the spec
          // alias, the operator, the number, AND the number's own
          // configured unit all explicitly present; never a default
          // operator (see the bare-number tests below).
          //   A: "<spec>[: /—/,] [of] <operator> <number> <unit>"
          //      e.g. "motor power above 5 kW", "flow rate: minimum 15 m3/hr"
          //   B: "<operator> <number> <unit> <spec>"
          //      e.g. "at least 3 kW motor power"
          //   C: "<operator> <spec> [of] <number> <unit>"
          //      e.g. "minimum head of 150 m"
          //   D: "<spec>[: /—/,] <number> <unit> <operator>"
          //      e.g. "flow rate: 15 m3/hr minimum"
          const patternA = new RegExp(
            `\\b${aliasPattern}\\b${ALIAS_OPERATOR_SEPARATOR}(?:of\\s+)?${opFragment}\\s+(${TECHNICAL_NUMBER_PATTERN})\\s*(?:${unitAlternation})\\b`,
            "i"
          );
          const patternB = new RegExp(
            `${opFragment}\\s+(${TECHNICAL_NUMBER_PATTERN})\\s*(?:${unitAlternation})\\s+${aliasPattern}\\b`,
            "i"
          );
          const patternC = new RegExp(
            `${opFragment}\\s+${aliasPattern}\\b${ALIAS_OPERATOR_SEPARATOR}(?:of\\s+)?(${TECHNICAL_NUMBER_PATTERN})\\s*(?:${unitAlternation})\\b`,
            "i"
          );
          const patternD = new RegExp(
            `\\b${aliasPattern}\\b${ALIAS_OPERATOR_SEPARATOR}(${TECHNICAL_NUMBER_PATTERN})\\s*(?:${unitAlternation})\\s*${opFragment}`,
            "i"
          );

          for (const pattern of [patternA, patternB, patternC, patternD]) {
            const match = pattern.exec(text);
            if (!match) continue;
            const start = match.index;
            const end = start + match[0].length;
            // Non-overlapping matches only — keeps multi-criterion
            // support simple, never a clever conjunction/comma parse.
            if (matchedRanges.some(([s, e]) => start < e && end > s)) continue;

            criteria.push({
              specification_id: spec.id,
              operator,
              value: Number(match[1]!),
            });
            matchedRanges.push([start, end]);
            foundForThisSpec = true;
            break;
          }
          if (foundForThisSpec) break;
        }
      }
    }

    // Contextual fallback — only for a spec whose unit is distinctive
    // enough to stand alone (see isAliasOptionalUnit's own docstring;
    // Head's bare "m" never qualifies). Covers the real buyer sentence
    // "capable of at least 15 m³/hr at 150 m head": Flow Rate is never
    // named ("flow"/"discharge" appear nowhere), only its own
    // unmistakable unit is — "at least 15 m³/hr" is recognized here
    // via the operator+number+unit shape alone. Still requires a real
    // operator adjacent to the number; "around 5.5 kW" has no
    // recognized operator at all and still produces nothing here,
    // exactly as it must (see detectAmbiguousTechnicalMentions for how
    // that case is surfaced instead — as an ambiguous mention, never
    // silently dropped).
    if (!foundForThisSpec && isAliasOptionalUnit(spec.unit)) {
      for (const [phrases, operator] of [
        [GTE_OPERATOR_PHRASES, "gte"],
        [LTE_OPERATOR_PHRASES, "lte"],
      ] as const) {
        if (foundForThisSpec) break;
        for (const phrase of phrases) {
          const opFragment = operatorFragment(phrase);
          // Mirrors patternB/D above minus the alias requirement:
          //   E: "<operator> <number> <unit>"  e.g. "at least 15 m³/hr"
          //   F: "<number> <unit> <operator>"  e.g. "15 m³/hr minimum"
          const patternE = new RegExp(
            `${opFragment}\\s+(${TECHNICAL_NUMBER_PATTERN})\\s*(?:${unitAlternation})\\b`,
            "i"
          );
          const patternF = new RegExp(
            `\\b(${TECHNICAL_NUMBER_PATTERN})\\s*(?:${unitAlternation})\\s*${opFragment}`,
            "i"
          );
          for (const pattern of [patternE, patternF]) {
            const match = pattern.exec(text);
            if (!match) continue;
            const start = match.index;
            const end = start + match[0].length;
            if (matchedRanges.some(([s, e]) => start < e && end > s)) continue;
            criteria.push({ specification_id: spec.id, operator, value: Number(match[1]!) });
            matchedRanges.push([start, end]);
            foundForThisSpec = true;
            break;
          }
          if (foundForThisSpec) break;
        }
      }
    }
  }

  return criteria;
}

// --------------------------------------------------------------------
// Ambiguous / unsupported technical mentions — Requirement Intelligence
// correctness fix (real buyer pilot audit). extractTechnicalCriteria's
// vocabulary was widened above, but no finite phrase list will ever
// cover every real buyer's wording. The correctness bar isn't "parse
// everything" — it's "never silently discard a requirement that was
// actually stated." These two functions never produce a criterion and
// never touch the matcher; they only tell the UI "the buyer probably
// meant to constrain X here, but this couldn't be parsed with
// confidence" or "the buyer asked about X, and ForgeX doesn't track
// that at all today" — so the gap is always visible, never silent.
// --------------------------------------------------------------------

export interface AmbiguousTechnicalMention {
  specificationName: string;
}

/**
 * A supported specification (Motor Power/Flow Rate/Head/Pump Type) is
 * flagged here when the buyer's text mentions both the spec's own name
 * and — for a numeric spec — a value in its real configured unit, but
 * no criterion was actually extracted for it: e.g. "Motor power: 15
 * kW" with no operator at all (never inferred as "=" or any default —
 * see this file's own "ask, don't guess" rule), or a genuine bound
 * stated in a construction outside extractTechnicalCriteria's finite
 * pattern set. Deliberately reuses extractTechnicalCriteria itself
 * (rather than re-deriving which specs resolved) so the two functions
 * can never silently disagree about what counted as "resolved."
 */
export function detectAmbiguousTechnicalMentions(
  text: string,
  specifications: ProductSpecification[]
): AmbiguousTechnicalMention[] {
  const resolvedIds = new Set(extractTechnicalCriteria(text, specifications).map((c) => c.specification_id));
  const mentions: AmbiguousTechnicalMention[] = [];

  for (const spec of specifications) {
    if (resolvedIds.has(spec.id)) continue;

    if (spec.name === "Pump Type" && spec.datatype === "text") {
      if (/\bpump type\b/i.test(text)) mentions.push({ specificationName: spec.name });
      continue;
    }

    if (spec.datatype !== "number") continue;
    const aliases = TECHNICAL_SPEC_ALIASES[spec.name];
    const unitVariants = TECHNICAL_SPEC_UNIT_VARIANTS[spec.name];
    if (!aliases || !unitVariants) continue;
    if (!spec.unit || !unitVariants.some((u) => u.toLowerCase() === spec.unit!.toLowerCase())) continue;

    // For an alias-optional spec (Flow Rate/Motor Power — see
    // isAliasOptionalUnit), the unit itself is already a sufficient
    // anchor — a value present with no alias word nearby (e.g. "around
    // 5.5 kW" with no "motor" anywhere) must still surface as
    // ambiguous, never silently vanish just because this function's
    // own alias check found nothing. Head never gets this treatment:
    // its bare "m" unit alone would false-positive on almost any word
    // that happens to contain the letter m, so it still requires its
    // own real alias word to ever be flagged.
    const aliasPresent =
      aliases.some((alias) => new RegExp(`\\b${escapeRegExp(alias)}\\b`, "i").test(text)) ||
      isAliasOptionalUnit(spec.unit);
    // A number immediately followed by the spec's own unit — not a
    // bare unit-letter search, which would false-positive on "m"
    // (Head) matching almost any word that happens to contain an m.
    const valuePresent = unitVariants.some((unit) =>
      new RegExp(`${TECHNICAL_NUMBER_PATTERN}\\s*${escapeRegExp(unit)}\\b`, "i").test(text)
    );
    if (aliasPresent && valuePresent) mentions.push({ specificationName: spec.name });
  }

  return mentions;
}

// A short, explicit, finite list of real procurement concepts ForgeX
// has no ProductSpecification for at all today — not "hard to parse,"
// genuinely not modeled anywhere in the schema for Industrial Pumps —
// so no amount of better parsing could ever turn these into a
// criterion. Same "small, honest, fixed lookup" philosophy as
// KNOWN_COUNTRIES/KNOWN_CITIES/KNOWN_CERTIFICATIONS above. Flagged
// separately from AmbiguousTechnicalMention so the UI can be honest
// about the difference between "I heard you but couldn't parse it"
// and "ForgeX doesn't track this at all yet."
const UNSUPPORTED_TECHNICAL_CONCEPTS: Record<string, string[]> = {
  "Material / wetted-parts construction": [
    "stainless steel",
    "ss316",
    "ss 316",
    "ss304",
    "ss 304",
    "wetted parts",
    "wetted-parts",
  ],
  "Supplier lead time": ["lead time", "lead-time", "delivery time", "turnaround time"],
  "Duty rating (continuous/intermittent)": [
    "continuous duty",
    "continuous-duty",
    "intermittent duty",
    "duty cycle",
  ],
};

export function detectUnsupportedTechnicalMentions(text: string): string[] {
  return Object.entries(UNSUPPORTED_TECHNICAL_CONCEPTS)
    .filter(([, phrases]) => phrases.some((phrase) => new RegExp(`\\b${escapeRegExp(phrase)}\\b`, "i").test(text)))
    .map(([label]) => label);
}

// Indian states only — mirrors KNOWN_CITIES' own "not a geo database"
// scope, one administrative level up. Purely informational: the real
// backend Requirement.state field (app/schemas/requirement.py's
// RequirementCreate) is a single string, so a buyer's OR-of-several-
// states preference ("Gujarat, Maharashtra or Tamil Nadu") can never
// be turned into one hard filter value without arbitrarily picking one
// and silently discarding the rest — which would be worse than not
// filtering at all. Surfaced to the buyer as a noted preference
// instead (see TechnicalUnderstandingCard); never sent to
// POST /requirements.
const KNOWN_STATES = [
  "gujarat",
  "maharashtra",
  "tamil nadu",
  "karnataka",
  "telangana",
  "andhra pradesh",
  "uttar pradesh",
  "rajasthan",
  "punjab",
  "haryana",
  "west bengal",
  "madhya pradesh",
  "kerala",
  "bihar",
  "odisha",
];

export function extractRegionalPreference(text: string): string[] {
  return KNOWN_STATES.filter((state) => new RegExp(`\\b${escapeRegExp(state)}\\b`, "i").test(text)).map(titleCase);
}

const OPERATOR_DISPLAY: Record<string, string> = { gte: ">=", lte: "<=", eq: "=" };

/**
 * Human-readable "ForgeX understood" lines for the resolved technical
 * criteria — e.g. "Flow Rate: >= 15 m3/hr", "Motor Power: 5-10 kW".
 * Purely presentational (no extraction logic of its own); kept here
 * rather than inline in the Consult page so it's covered by the same
 * test file as the extraction it renders. `range`'s value is the real
 * [min, max] tuple the backend criterion itself carries — rendered as
 * "min-max unit", never collapsed into a single bound.
 */
export function formatTechnicalCriteria(
  criteria: RequirementSpecificationCriterionInput[],
  specifications: ProductSpecification[]
): string[] {
  const byId = new Map(specifications.map((s) => [s.id, s]));
  return criteria.map((c) => {
    const spec = byId.get(c.specification_id);
    const name = spec?.name ?? "Specification";
    const unit = spec?.unit ? ` ${spec.unit}` : "";
    if (c.operator === "range" && Array.isArray(c.value)) {
      const [low, high] = c.value;
      return `${name}: ${low}-${high}${unit}`;
    }
    const symbol = OPERATOR_DISPLAY[c.operator] ?? c.operator;
    return `${name}: ${symbol} ${c.value}${unit}`;
  });
}
