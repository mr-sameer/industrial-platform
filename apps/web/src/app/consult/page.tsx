"use client";

import type { RequirementMatchCandidate } from "@platform/shared-types";
import { Sparkles } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  Suspense,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import { FollowUpChips } from "@/components/consult/FollowUpChips";
import { RecommendationCard } from "@/components/consult/RecommendationCard";
import { RequirementCard } from "@/components/consult/RequirementCard";
import {
  describeMatchCompleteness,
  TechnicalUnderstandingCard,
  type TechnicalUnderstanding,
} from "@/components/consult/TechnicalUnderstandingCard";
import { ThinkingIndicator } from "@/components/consult/ThinkingIndicator";
import { ResultCard } from "@/components/discover/ResultCard";
import { useAuth } from "@/contexts/AuthContext";
import { cn } from "@/lib/cn";
import { autoGrowTextarea, COMPOSER_CONTAINER_CLASSNAME, COMPOSER_TEXTAREA_CLASSNAME, isComposerSubmitKey } from "@/lib/composer";
import { listCategories, listCategorySpecifications } from "@/lib/products";
import {
  applyClarifyingAnswer,
  computeConfidence,
  detectAmbiguousTechnicalMentions,
  detectUnsupportedCommercialMentions,
  detectUnsupportedTechnicalMentions,
  extractFromText,
  extractRegionalPreference,
  extractTechnicalCriteria,
  formatAmbiguousTechnicalMentions,
  formatTechnicalCriteria,
  mentionsPumpKeyword,
  newRequirementObject,
  nextClarifyingField,
  resolveCategoryId,
  type RequirementObject,
} from "@/lib/requirement";
import { createRequirement, getRequirementMatches, extractRequirement, discoverFromRequirement, type RequirementExtractResponse } from "@/lib/requirements-api";
import { FIELD_LABELS } from "@/lib/discover";
import type { RequirementSpecificationCriterionInput, DiscoveryPage, DiscoveryResult, DiscoveryExternalLead } from "@platform/shared-types";

/**
 * ForgeX Requirement Intelligence — Phase 3B conversation state machine
 * (docs/product/phase-3a-ai-conversation-architecture.md Section 6),
 * now wired to the real Module 7A-1/7A-2 backend: the conversation's
 * only job is still to build a RequirementObject via deterministic
 * keyword rules (lib/requirement.ts — never an LLM), but "Search now"
 * submits it as a real Requirement (POST /api/v1/requirements) and
 * renders the real, evidence-backed ranked matches
 * (GET /api/v1/requirements/{id}/matches) instead of the old
 * client-only GET /companies/search path. No conversation persistence,
 * no memory, no real LLM, no agents — still explicitly out of scope.
 *
 * Both backend endpoints require an authenticated caller (see
 * app/api/v1/requirements.py's own docstring) — the conversational
 * Q&A itself stays open to anyone; only the actual search step checks
 * auth, matching this codebase's existing useRequireAuth pattern.
 *
 * The homepage's "Ask ForgeX" bar (components/home/AISearchBar.tsx)
 * routes here with `?q=<their text>` rather than duplicating any
 * extraction/matching logic of its own — an initial `q` is treated
 * exactly as if the user had typed and sent that text as this page's
 * first message (see the effect in ConsultForm below), so it goes
 * through the identical clarify → summary → search flow, auth boundary
 * included.
 */

type Phase =
  | "greeting"
  | "thinking"
  | "clarifying"
  | "summary"
  | "searching"
  | "results"
  | "no_results"
  | "category_required"
  | "auth_required"
  | "error";
type ClarifyField = "intent" | "productOrCategory" | "country" | "certifications";

interface Message {
  id: string;
  role: "assistant" | "user";
  text: string;
  chips?: string[];
}

const QUESTION_CEILING = 4; // Phase 3A Section 3
const GREETING_TEXT = "Tell me what your business needs — I'll help you find the right company.";
// ForgeX Product Audit P1 #1: a brief, deliberate pause before ForgeX's
// first reply to a homepage handoff — long enough to read as "thinking
// about what you just said" (Phase 3A Section 13's own "no distinction
// between loading data and generating a response — both are ForgeX
// working"), short enough to never feel like a stall. Well under every
// test file's default `waitFor` budget in this repo.
const HANDOFF_THINKING_DELAY_MS = 450;

function questionForField(field: ClarifyField): { text: string; chips?: string[] } {
  switch (field) {
    case "intent":
      return { text: "Who are you looking for?", chips: ["Manufacturer", "Supplier", "Distributor", "Exporter"] };
    case "productOrCategory":
      return { text: "What product or category are you sourcing?" };
    case "country":
      return { text: "Which country?", chips: ["India", "China", "Germany", "Any"] };
    case "certifications":
      return { text: "Any certifications required?", chips: ["ISO", "CE", "BIS", "None"] };
  }
}

let messageIdCounter = 0;
function nextId(): string {
  messageIdCounter += 1;
  return `m${messageIdCounter}`;
}

// P0 #1 (Buyer UX Audit): a logged-out buyer can complete the whole
// clarify -> summary flow and only discover login is required at
// "Search now" (the auth boundary documented at the top of this file).
// Without this, the redirect to /login and back unmounts ConsultForm
// and every bit of state above is gone, forcing a retype. sessionStorage
// (tab-scoped, cleared on read) survives that round trip without
// persisting requirement text any longer than the login detour itself.
const PENDING_SEARCH_KEY = "forgex:consult:pending-search";

interface PendingSearch {
  requirement: RequirementObject;
  messages: Message[];
}

// useSearchParams() opts a page out of static rendering unless wrapped in
// Suspense — Next.js enforces this at build time (see
// https://nextjs.org/docs/messages/missing-suspense-with-csr-bailout).
// Same pattern as app/(auth)/login/page.tsx: the default export below
// is the Suspense wrapper; ConsultForm holds the actual page content
// and is what reads the `?q=` initial-query param.
export default function ConsultPage() {
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center bg-canvas">
          <div className="h-8 w-8 animate-spin rounded-full border-2 border-border-strong border-t-accent" />
        </main>
      }
    >
      <ConsultForm />
    </Suspense>
  );
}

function ConsultForm() {
  const auth = useAuth();
  const searchParams = useSearchParams();
  // ForgeX Product Audit P1 #1: a buyer arriving with `?q=` already told
  // ForgeX what they need on the homepage — showing the generic "Tell me
  // what your business needs" greeting *after* echoing their own message
  // back reads as if ForgeX didn't hear them, and showing all of it at
  // once (greeting + their message + the next question) in the same
  // instant is exactly the "pre-written conversation" feeling the audit
  // flagged. So: with a handoff, the first thing ever rendered is their
  // own message (preserved verbatim, already sent — no reason to delay
  // it) and nothing else; the greeting only exists for a cold, no-`?q=`
  // visit. The real first reply is added by the effect below, after a
  // brief "thinking" pause.
  const initialQueryRef = useRef(searchParams.get("q")?.trim() || null);
  const [messages, setMessages] = useState<Message[]>(() =>
    initialQueryRef.current
      ? [{ id: nextId(), role: "user", text: initialQueryRef.current }]
      : [{ id: nextId(), role: "assistant", text: GREETING_TEXT }]
  );
  const [phase, setPhase] = useState<Phase>(() => (initialQueryRef.current ? "thinking" : "greeting"));
  const [requirement, setRequirement] = useState<RequirementObject | null>(null);
  const [pendingField, setPendingField] = useState<ClarifyField | null>(null);
  const [questionsAsked, setQuestionsAsked] = useState(0);
  const [inputValue, setInputValue] = useState("");
  const [matches, setMatches] = useState<RequirementMatchCandidate[] | null>(null);
  const [discoveryResults, setDiscoveryResults] = useState<DiscoveryResult[] | null>(null);
  const [discoveryExternalLeads, setDiscoveryExternalLeads] = useState<DiscoveryExternalLead[] | null>(null);
  const [technicalUnderstanding, setTechnicalUnderstanding] = useState<TechnicalUnderstanding | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const ranInitialQuery = useRef(false);
  const searchInFlightRef = useRef(false);

  useEffect(() => {
    const initialQuery = initialQueryRef.current;
    if (!initialQuery) return;
    // The guard lives *inside* the timer callback, not around the
    // scheduling itself — React 18 StrictMode double-invokes effects in
    // development (mount, cleanup, mount again on the same instance).
    // Guarding the scheduling would let StrictMode's synchronous
    // cleanup (clearTimeout) cancel the first timer and then the guard
    // block the second mount from ever scheduling a replacement,
    // leaving the "thinking" indicator spinning forever. Guarding the
    // callback instead lets both timers be scheduled (harmless — the
    // first is always cancelled by the real cleanup below) while still
    // guaranteeing handleFirstMessage runs exactly once.
    const timer = setTimeout(() => {
      if (ranInitialQuery.current) return;
      ranInitialQuery.current = true;
      handleFirstMessage(initialQuery);
    }, HANDOFF_THINKING_DELAY_MS);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once on mount only, by design (see the ref guard above)
  }, []);

  const restoredPendingSearch = useRef(false);

  useEffect(() => {
    // Mirrors the `?q=` effect's ref-guard reasoning above. Only fires
    // once auth.status resolves to "authenticated" — i.e. right after the
    // buyer returns from the /login detour this same conversation
    // triggered (see handleSearch's auth_required branch) — so a plain
    // unauthenticated visit never touches this, and it never fires twice
    // under StrictMode's double-invoke.
    if (restoredPendingSearch.current) return;
    if (auth.status !== "authenticated") return;
    restoredPendingSearch.current = true;

    let raw: string | null = null;
    try {
      raw = sessionStorage.getItem(PENDING_SEARCH_KEY);
      if (raw) sessionStorage.removeItem(PENDING_SEARCH_KEY);
    } catch {
      raw = null;
    }
    if (!raw) return;

    try {
      const pending = JSON.parse(raw) as PendingSearch;
      // Fresh ids so they can't collide with nextId()'s own counter,
      // which restarts at 0 on this new page load.
      setMessages(pending.messages.map((m) => ({ ...m, id: nextId() })));
      setRequirement(pending.requirement);
      setPhase("summary");
      scrollToBottom();
    } catch {
      // Corrupt/unexpected stored value — ignore, buyer just sees the
      // ordinary empty greeting instead of a crash.
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- ref-guarded, same reasoning as the ?q= effect above
  }, [auth.status]);

  function scrollToBottom() {
    setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: "smooth" }), 50);
  }

  function addMessage(msg: Omit<Message, "id">) {
    setMessages((prev) => [...prev, { ...msg, id: nextId() }]);
    scrollToBottom();
  }

  function askNextOrSummarize(req: RequirementObject, questionsSoFar: number) {
    const field = nextClarifyingField(req);
    if (field === null || questionsSoFar >= QUESTION_CEILING) {
      const withConfidence = { ...req, overallConfidence: computeConfidence(req) };
      setRequirement(withConfidence);
      setPhase("summary");
      addMessage({ role: "assistant", text: "Here's what I understood:" });
      return;
    }
    const question = questionForField(field);
    setPendingField(field);
    setRequirement(req);
    setPhase("clarifying");
    addMessage({ role: "assistant", text: question.text, chips: question.chips });
  }

  function handleFirstMessage(text: string) {
    const req = extractFromText(newRequirementObject(text), text, true);
    askNextOrSummarize(req, 0);
  }

  function handleClarifyingAnswer(answerText: string) {
    if (!requirement || !pendingField) return;
    const updated = applyClarifyingAnswer(requirement, pendingField, answerText);
    const asked = questionsAsked + 1;
    setQuestionsAsked(asked);
    askNextOrSummarize(updated, asked);
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const text = inputValue.trim();
    if (text.length === 0) return;
    addMessage({ role: "user", text });
    setInputValue("");
    if (phase === "greeting") handleFirstMessage(text);
    else if (phase === "clarifying") handleClarifyingAnswer(text);
  }

  function handleChipClick(value: string) {
    addMessage({ role: "user", text: value });
    if (phase === "clarifying") handleClarifyingAnswer(value);
  }

  async function handleSearch() {
    if (!requirement || searchInFlightRef.current) return;
    searchInFlightRef.current = true;

    try {
      // ForgeX Product Audit P0: auth.status/auth.accessToken here are this
      // render's closure — if the AuthContext bootstrap (POST
      // /api/auth/refresh, fired on every fresh mount) hadn't settled yet
      // when the buyer answered the last clarifying question, this used to
      // read a stale "loading"/null and send a genuinely logged-in buyer
      // into the "please log in" branch right after they'd just answered
      // every question. resolveAuth() waits for the real, settled outcome
      // instead of trusting this closure.
      const resolved = await auth.resolveAuth();
      if (resolved.status !== "authenticated" || !resolved.accessToken) {
        try {
          const pending: PendingSearch = { requirement, messages };
          sessionStorage.setItem(PENDING_SEARCH_KEY, JSON.stringify(pending));
        } catch {
          // Storage unavailable (private browsing, quota) — the buyer falls
          // back to retyping after login, same as before this fix.
        }
        setPhase("auth_required");
        return;
      }
      const accessToken = resolved.accessToken;

      setPhase("searching");
      addMessage({ role: "assistant", text: "Searching…" });

      const categoriesResult = await listCategories();
      if (!categoriesResult.success) {
        setPhase("error");
        addMessage({ role: "assistant", text: "Something went wrong on my end — let's try that again." });
        return;
      }
      const productCategoryId = requirement.productOrCategory.value
        ? resolveCategoryId(categoriesResult.data, requirement.productOrCategory.value)
        : null;

      // Technical criteria (Motor Power / Flow Rate / Head / Pump Type —
      // see lib/requirement.ts's extractTechnicalCriteria) need the
      // category's REAL specifications, only knowable once a category
      // has actually resolved; no category means no criteria, never a
      // guess. A specs-fetch failure fails open to no criteria too —
      // the search itself still proceeds on trust/location/certification
      // signals alone, exactly as it always has.
      //
      // Real buyer pilot fix: alongside the criteria that DID resolve,
      // also compute what did NOT reach the backend and why — an
      // ambiguous mention of a supported spec (detectAmbiguousTechnicalMentions),
      // a concept ForgeX doesn't model at all (detectUnsupportedTechnicalMentions),
      // and a multi-state regional preference the single-value
      // country/state/city filter can never represent
      // (extractRegionalPreference) — so TechnicalUnderstandingCard can
      // show the buyer exactly what was and wasn't applied, instead of
      // a requirement silently vanishing with no trace.
      let technicalCriteria: ReturnType<typeof extractTechnicalCriteria> = [];
      let ambiguous: string[] = [];
      let criteriaDisplay: string[] = [];
      if (productCategoryId) {
        const specsResult = await listCategorySpecifications(productCategoryId);
        if (specsResult.success) {
          technicalCriteria = extractTechnicalCriteria(requirement.rawQuery, specsResult.data);
          // Requirement Intelligence V3: pre-formats each mention into
          // its final display line (including, where detected, the
          // buyer's own approximate value — "around 10 kW" must never
          // just vanish into a generic "couldn't be parsed" warning)
          // here, in lib/requirement.ts, rather than in the card —
          // mirrors formatTechnicalCriteria's own separation of
          // extraction/formatting from rendering.
          ambiguous = formatAmbiguousTechnicalMentions(
            detectAmbiguousTechnicalMentions(requirement.rawQuery, specsResult.data)
          );
          criteriaDisplay = formatTechnicalCriteria(technicalCriteria, specsResult.data);
        }
      }
      setRequirement((prev) => (prev ? { ...prev, technicalCriteria } : prev));
      setTechnicalUnderstanding({
        criteria: criteriaDisplay,
        ambiguous,
        // Requirement Intelligence V3: a technical concept ForgeX
        // doesn't model at all (material, duty rating) and a
        // commercial fact the buyer stated but that failed to reach
        // even the captured-not-matched fields (budget lost to a
        // hedge word; a phased delivery schedule the object has no
        // shape for at all) get the same honest "not currently
        // matchable" treatment — neither kind of gap is allowed to
        // just disappear.
        unsupported: [
          ...detectUnsupportedTechnicalMentions(requirement.rawQuery),
          ...detectUnsupportedCommercialMentions(requirement.rawQuery, requirement),
        ],
        regionalPreference: extractRegionalPreference(requirement.rawQuery),
      });

      // Server-side extraction (deterministic + optional Nemotron) —
      // this is the authoritative source for technical criteria sent to
      // the backend. It runs the same deterministic rules plus Nemotron
      // gap-filling, and returns canonical specification_ids via
      // SpecificationResolver. Fall back to client-side criteria if the
      // server call fails.
      let serverCriteria: RequirementSpecificationCriterionInput[] = technicalCriteria;
      let serverConfidence = requirement.overallConfidence / 100;
      try {
        if (typeof extractRequirement === "function") {
          const extractResult = await extractRequirement(
            {
              text: requirement.rawQuery,
              existingRequirement: requirement,
              product_category_id: productCategoryId ?? undefined,
            },
            accessToken
          );
          if (extractResult.success && extractResult.data) {
            serverCriteria = extractResult.data.extraction.technicalCriteria ?? technicalCriteria;
            serverConfidence = extractResult.data.overallConfidence;
          } else if (
            !extractResult.success &&
            (extractResult.error.code === "RATE_LIMITED" || extractResult.error.code === "HTTP_429")
          ) {
            addMessage({
              role: "assistant",
              text: "AI extraction is temporarily rate-limited — continuing with deterministic requirement matching.",
            });
          }
        }
      } catch (e) {
        console.warn("Server extraction failed, falling back to client-side criteria:", e);
      }

      const created = await createRequirement(
        {
          raw_query: requirement.rawQuery,
          product_category_id: productCategoryId,
          country: requirement.country.value,
          city: requirement.city.value,
          certifications: requirement.certifications.value,
          quantity: requirement.quantity.value,
          budget: requirement.budget.value,
          timeline: requirement.timeline.value,
          extraction_confidence: serverConfidence,
          criteria: serverCriteria,
        },
        accessToken
      );
      if (!created.success) {
        const isRateLimited =
          created.error.code === "RATE_LIMITED" || created.error.code === "HTTP_429";
        setPhase("error");
        addMessage({
          role: "assistant",
          text: isRateLimited
            ? created.error.message ||
              "Too many requests right now. Please wait a moment and try searching again."
            : "Something went wrong on my end — let's try that again.",
        });
        return;
      }

      const matchesResult = await getRequirementMatches(created.data.id, accessToken);
      if (!matchesResult.success) {
        const isRateLimited =
          matchesResult.error.code === "RATE_LIMITED" || matchesResult.error.code === "HTTP_429";
        setPhase("error");
        addMessage({
          role: "assistant",
          text: isRateLimited
            ? matchesResult.error.message ||
              "Too many requests right now. Please wait a moment and try searching again."
            : "Something went wrong on my end — let's try that again.",
        });
        return;
      }

      if (matchesResult.data.status === "category_required") {
        setPhase("category_required");
        return;
      }

      setMatches(matchesResult.data.matches);

      // Also run requirement-aware discovery for additional supplier exploration
      try {
        const discoveryResult = await discoverFromRequirement(created.data.id, accessToken);
        if (discoveryResult.success && discoveryResult.data) {
          setDiscoveryResults(discoveryResult.data.results);
          setDiscoveryExternalLeads(discoveryResult.data.external_leads);
        }
      } catch (e) {
        console.warn("Requirement-aware discovery failed, continuing with matches only:", e);
      }

      setPhase(matchesResult.data.matches.length > 0 ? "results" : "no_results");
    } catch {
      setPhase("error");
      addMessage({ role: "assistant", text: "Something went wrong on my end — let's try that again." });
    } finally {
      searchInFlightRef.current = false;
    }
  }

  function handleStartOver() {
    setMessages([{ id: nextId(), role: "assistant", text: GREETING_TEXT }]);
    setPhase("greeting");
    setRequirement(null);
    setPendingField(null);
    setQuestionsAsked(0);
    setMatches(null);
    setDiscoveryResults(null);
    setDiscoveryExternalLeads(null);
    setTechnicalUnderstanding(null);
  }

  function handleComposerKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (isComposerSubmitKey(e)) {
      e.preventDefault();
      handleSubmit(e as unknown as FormEvent);
    }
  }

  // "thinking"/"searching" keep the composer visible-but-disabled rather
  // than removing it — Phase 3A Section 13's own interaction-states table
  // treats "loading" and "generating a response" identically ("both are
  // ForgeX working"), and a composer that vanishes and reappears between
  // every turn is exactly the kind of layout jump this P1 is fixing.
  const showInput =
    phase === "greeting" || phase === "clarifying" || phase === "thinking" || phase === "searching";
  const inputDisabled = phase === "thinking" || phase === "searching";

  useLayoutEffect(() => {
    if (inputRef.current) autoGrowTextarea(inputRef.current);
  }, [inputValue]);

  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <header className="sticky top-0 z-40 border-b border-border bg-canvas/90 px-4 py-4 backdrop-blur-sm sm:px-6">
        <div className="mx-auto flex max-w-2xl items-center justify-between">
          <Link href="/" className="font-display text-lg font-semibold tracking-tight text-ink">
            Forge<span className="text-accent">X</span>
          </Link>
          <Link href="/discover" className="text-sm text-ink-muted hover:text-ink">
            Search instead
          </Link>
        </div>
      </header>

      <main className="flex-1 px-4 py-8 sm:px-6">
        <div className="mx-auto flex max-w-2xl flex-col gap-4">
          {messages.map((msg) => (
            <div key={msg.id} className="animate-slide-up">
              {msg.role === "assistant" ? (
                <div className="flex items-start gap-2.5">
                  <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent-subtle text-accent">
                    <Sparkles size={13} aria-hidden />
                  </div>
                  <div className="max-w-md rounded-2xl rounded-tl-sm border border-border bg-surface px-4 py-2.5">
                    <p className="whitespace-pre-wrap text-sm text-ink">{msg.text}</p>
                  </div>
                </div>
              ) : (
                <div className="flex justify-end">
                  <p className="max-w-md whitespace-pre-wrap rounded-2xl rounded-br-sm bg-accent px-4 py-2.5 text-sm text-white">
                    {msg.text}
                  </p>
                </div>
              )}
              {msg.chips && msg.id === messages[messages.length - 1]?.id && phase === "clarifying" && (
                <div className="mt-2">
                  <FollowUpChips options={msg.chips} onSelect={handleChipClick} />
                </div>
              )}
            </div>
          ))}

          {(phase === "searching" || phase === "thinking") && (
            <div className="animate-fade-in">
              <ThinkingIndicator />
            </div>
          )}

          {phase === "summary" && requirement && (
            <div className="ml-9 flex flex-col gap-3">
              <RequirementCard requirement={requirement} />
              <FollowUpChips options={["Search now", "Start over"]} onSelect={(v) => (v === "Search now" ? handleSearch() : handleStartOver())} />
            </div>
          )}

          {technicalUnderstanding &&
            (phase === "results" || phase === "no_results" || phase === "category_required") && (
              <div className="ml-9">
                <TechnicalUnderstandingCard understanding={technicalUnderstanding} />
              </div>
            )}

          {phase === "no_results" && (
            <div className="ml-9 flex flex-col gap-2">
              {/* Requirement Intelligence V2: zero results already means
                  "nothing honestly qualifies," but when an ambiguous
                  technical mention also exists, that framing understates
                  the gap — ForgeX didn't confirm nobody qualifies, it
                  never finished checking. Same completeness-gate copy as
                  the results headline, for the same reason. */}
              {technicalUnderstanding && technicalUnderstanding.ambiguous.length > 0 ? (
                <p className="text-sm text-ink-muted">{describeMatchCompleteness(0, technicalUnderstanding)}</p>
              ) : (
                <p className="text-sm text-ink-muted">
                  I couldn&apos;t find a company matching those requirements yet — ForgeX is growing daily.
                </p>
              )}
              <FollowUpChips options={["Start over"]} onSelect={handleStartOver} />
            </div>
          )}

          {phase === "category_required" && (
            <div className="ml-9 flex flex-col gap-2">
              {/* Requirement Intelligence V3, Part 3: a dead-end "I don't
                  recognize this" reads the same whether the buyer typed
                  something ForgeX has never heard of, or clearly asked
                  for a pump without a family word ForgeX's own alias
                  table happens to cover. When the word "pump" is present
                  at all, give a useful clarification instead — naming
                  the real families this pilot's own data actually
                  supports, not inventing new capabilities. */}
              {requirement && mentionsPumpKeyword(requirement.rawQuery) ? (
                <p className="text-sm text-ink-muted">
                  I understand this is a pump sourcing requirement, but I need the pump family clarified before I can
                  safely qualify suppliers — for example: vertical multistage, submersible, end suction, or let me
                  know if you&apos;re not sure. Try restating your message with one of these.
                </p>
              ) : (
                <p className="text-sm text-ink-muted">
                  I don&apos;t recognize &quot;{requirement?.productOrCategory.value}&quot; as a product category
                  ForgeX tracks yet, so I can&apos;t search for it. Try a different phrasing, or start over.
                </p>
              )}
              <FollowUpChips options={["Start over"]} onSelect={handleStartOver} />
            </div>
          )}

          {phase === "auth_required" && (
            <div className="ml-9 flex flex-col gap-2">
              <p className="text-sm text-ink-muted">
                Log in to search ForgeX&apos;s knowledge graph for matching companies.
              </p>
              <Link
                href={`/login?next=${encodeURIComponent("/consult")}`}
                className="w-fit rounded-full bg-accent px-4 py-1.5 text-sm font-medium text-white transition-colors hover:bg-accent-hover"
              >
                Log in
              </Link>
            </div>
          )}

          {phase === "error" && <FollowUpChips options={["Start over"]} onSelect={handleStartOver} />}

          {phase === "results" && matches && (
            <div className="ml-9 flex flex-col gap-3">
              <p className="text-sm text-ink-muted">
                {technicalUnderstanding
                  ? describeMatchCompleteness(matches.length, technicalUnderstanding)
                  : `${matches.length} companies match your requirement.`}
              </p>
              {matches.map((match) => (
                <RecommendationCard key={match.offering_id} match={match} />
              ))}

              {/* Explore Additional Suppliers - requirement-aware discovery */}
              {(discoveryResults && discoveryResults.length > 0) || (discoveryExternalLeads && discoveryExternalLeads.length > 0) ? (
                <div className="mt-6 flex flex-col gap-3">
                  <div className="flex items-center gap-2">
                    <span className="flex items-center gap-1 rounded-full bg-blue-subtle px-2 py-0.5 text-[10px] font-medium text-blue">
                      <Sparkles size={10} aria-hidden />
                      Explore Additional Suppliers
                    </span>
                    <span className="text-xs text-ink-muted">
                      Broader discovery using your requirement — not filtered by technical criteria
                    </span>
                  </div>
{discoveryResults && discoveryResults.length > 0 && (
                        <div className="flex flex-col gap-3">
                          {discoveryResults.map((result) => (
                            <ResultCard key={`${result.result_type}-${result.id}`} match={{ result, verification: null, matchPreview: result.match_preview ?? null }} query={requirement?.rawQuery ?? ""} />
                          ))}
                        </div>
                      )}
                  {discoveryExternalLeads && discoveryExternalLeads.length > 0 && (
                    <div className="flex flex-col gap-3">
                      <div className="flex items-center gap-2">
                        <span className="flex items-center gap-1 rounded-full bg-amber-subtle px-2 py-0.5 text-[10px] font-medium text-amber">
                          <span className="material-icons" style={{fontSize: '10px'}}>public</span> External leads (unverified)
                        </span>
                      </div>
                      {discoveryExternalLeads.map((lead) => (
                        <div key={lead.id} className="rounded-xl border border-amber-200 bg-amber-50 p-4">
                          <div className="flex items-start gap-3">
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-amber-subtle text-amber">
                              <span className="material-icons" style={{fontSize: '18px'}}>public</span>
                            </div>
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <h3 className="font-medium text-ink">{lead.display_name}</h3>
                                <span className="rounded-full bg-amber-subtle px-2 py-0.5 text-[10px] font-medium text-amber">
                                  {lead.source_provider ?? "external"}
                                </span>
                              </div>
                              <p className="mt-1 text-sm text-ink-muted">
                                {lead.matched_fields.map((f) => f).join(", ").toLowerCase() || "External web result"}
                              </p>
                              <p className="mt-1 text-xs text-ink-faint">
                                <span className="font-medium">Source: </span>
                                <a href={lead.source_url} target="_blank" rel="noopener noreferrer" className="underline hover:text-accent break-all">
                                  {lead.source_url}
                                </a>
                              </p>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ) : null}

              <div>
                <FollowUpChips options={["New search"]} onSelect={handleStartOver} />
              </div>
            </div>
          )}

          <div ref={bottomRef} />
        </div>
      </main>

      {showInput && (
        <form onSubmit={handleSubmit} className="sticky bottom-0 border-t border-border bg-canvas px-4 py-4 sm:px-6">
          <div className={cn(COMPOSER_CONTAINER_CLASSNAME, "mx-auto max-w-2xl")}>
            <textarea
              ref={inputRef}
              value={inputValue}
              onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setInputValue(e.target.value)}
              onKeyDown={handleComposerKeyDown}
              placeholder={phase === "greeting" ? "e.g. Need CNC machining in India" : "Type your answer…"}
              aria-label="Your message"
              rows={1}
              disabled={inputDisabled}
              className={COMPOSER_TEXTAREA_CLASSNAME}
            />
            <button
              type="submit"
              disabled={inputValue.trim().length === 0 || inputDisabled}
              className="mb-0.5 shrink-0 rounded-full bg-accent px-4 py-1.5 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
            >
              Send
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
