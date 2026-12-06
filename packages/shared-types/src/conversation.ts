export type ConversationMessageRole = "user" | "assistant" | "system";

export type ConversationMessageStatus =
  | "pending"
  | "streaming"
  | "completed"
  | "interrupted"
  | "failed";

export interface ConversationCitation {
  source_type: "canonical" | "provenance" | "external" | "general_ai";
  label: string;
  url?: string | null;
  entity_slug?: string | null;
}

export type ConversationStructuredBlockType =
  | "discovery"
  | "company_dossier"
  | "product_dossier"
  | "comparison"
  | "requirement_summary"
  | "matches"
  | "clarification"
  | "attachment";

export interface ConversationStructuredBlock {
  type: ConversationStructuredBlockType;
  payload: Record<string, unknown>;
}

export interface ConversationMessagePublic {
  id: string;
  conversation_id: string;
  client_message_id: string | null;
  role: ConversationMessageRole;
  status: ConversationMessageStatus;
  content: string;
  intent_type: string | null;
  structured_blocks: ConversationStructuredBlock[];
  citations: ConversationCitation[];
  tool_trace: Record<string, unknown>;
  last_event_seq: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  is_guest: boolean;
  created_at: string;
  updated_at: string;
}

export interface ConversationCreateResponse extends ConversationSummary {
  guest_token: string | null;
}

export interface ConversationDetail extends ConversationSummary {
  context_state: Record<string, unknown>;
  messages: ConversationMessagePublic[];
}

export interface ConversationStreamStatusEvent {
  seq: number;
  message_id: string;
  step: string;
  label: string;
}

export interface ConversationStreamTokenEvent {
  seq: number;
  message_id: string;
  delta: string;
}

export interface ConversationStreamBlockEvent {
  seq: number;
  message_id: string;
  type: ConversationStructuredBlockType;
  payload: Record<string, unknown>;
}

export interface ConversationStreamCitationsEvent {
  seq: number;
  message_id: string;
  items: ConversationCitation[];
}

export interface ConversationStreamDoneEvent {
  seq: number;
  message_id: string;
  status: ConversationMessageStatus;
  intent: string;
  replayed?: boolean;
  latency_ms: number;
}

export interface ConversationStreamErrorEvent {
  seq: number;
  message_id?: string;
  status?: ConversationMessageStatus;
  code: string;
  message: string;
  recoverable: boolean;
}
