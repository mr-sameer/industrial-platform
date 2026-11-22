import type { ProductAttribute, ProductCategory } from "@platform/shared-types";

/**
 * Frontend-local API extension types covering backend fields/schemas
 * not yet re-exported from @platform/shared-types (see CM-07).
 * Mirrors apps/api/app/schemas/{product,provenance,product_attribute_evidence}.py.
 */

export type ProvenanceEntityType = "company" | "product";

export type ExtractionMethod = "manual" | "rule_based" | "ai_assisted";

export type ProvenanceStatus =
  | "observed"
  | "extracted"
  | "claimed"
  | "under_review"
  | "verified"
  | "rejected"
  | "expired";

export type ConflictStatus = "open" | "resolved";

export type SourceClass =
  | "company_owned"
  | "public_government"
  | "third_party_structured"
  | "news_publication"
  | "association_directory"
  | "user_contribution";

export type CollectionMethod = "manual" | "api" | "structured_file" | "user_submission" | "other";

export type CollectionPolicyStatus = "allowed" | "restricted" | "blocked" | "pending_legal_review";

export interface ProductCategoryWithDescription extends ProductCategory {
  description?: string | null;
  children?: ProductCategoryWithDescription[];
}

export interface ProductAttributeWithEvidence extends ProductAttribute {
  latest_evidence_id?: string | null;
}

export interface SourceRegistryPublic {
  id: string;
  name: string;
  source_class: SourceClass;
  description: string | null;
  base_url: string | null;
  source_domain: string | null;
  reliability_weight: number;
  collection_method: CollectionMethod;
  collection_policy_status: CollectionPolicyStatus;
  geographic_scope: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ProvenanceRecordPublic {
  id: string;
  entity_type: ProvenanceEntityType;
  company_id: string | null;
  product_id: string | null;
  field_name: string;
  raw_observation_id: string;
  value_observed: string;
  extraction_method: ExtractionMethod;
  confidence: number;
  status: ProvenanceStatus;
  verified_by: string | null;
  verified_at: string | null;
  last_observed_at: string;
  conflict_id: string | null;
  review_note: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProvenanceRecordPage {
  items: ProvenanceRecordPublic[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface DataConflictPublic {
  id: string;
  company_id: string | null;
  product_id: string | null;
  field_name: string;
  status: ConflictStatus;
  resolved_by: string | null;
  resolved_at: string | null;
  resolution_note: string | null;
  created_at: string;
  updated_at: string;
}

export interface DataConflictPage {
  items: DataConflictPublic[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface ProductAttributeEvidencePublic {
  id: string;
  product_id: string;
  specification_id: string;
  raw_observation_id: string;
  value_observed: string;
  extraction_method: ExtractionMethod;
  confidence: number;
  status: ProvenanceStatus;
  verified_by: string | null;
  verified_at: string | null;
  last_observed_at: string;
  conflict_id: string | null;
  review_note: string | null;
  verification_document_id: string | null;
  extraction_context: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface ProductAttributeEvidencePage {
  items: ProductAttributeEvidencePublic[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}
