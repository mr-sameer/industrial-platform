import { afterEach, describe, expect, it, vi } from "vitest";

import { replaceDocument, uploadDocument } from "@/lib/company-verification";
import {
  createGraphRelationship,
  deleteFactory,
  deleteGraphCapability,
  listFactoryCapabilities,
  listFactoryCertifications,
  listFactoryRelationships,
  updateFactory,
  updateGraphCapability,
} from "@/lib/graph";
import { getCompanyOffering, listCompanyProducts, listOfferingsForCompany } from "@/lib/offerings";
import {
  archiveProduct,
  deleteCategory,
  deleteCategorySpecification,
  deleteProduct,
  publishProduct,
  searchProducts,
} from "@/lib/products";
import {
  createCertification,
  createProcess,
  createSpecificationAlias,
  deleteSpecificationAlias,
  listCertifications,
  listIndustries,
  listMaterials,
  listProcesses,
  listSpecificationAliases,
} from "@/lib/taxonomy";

function okEnvelope(data: unknown = {}) {
  return {
    status: 200,
    headers: new Headers(),
    json: async () => ({
      success: true,
      data,
      meta: { requestId: "req-1", timestamp: "2026-11-21T00:00:00Z" },
    }),
  };
}

function noContentResponse() {
  return {
    status: 204,
    headers: new Headers(),
    json: async () => {
      throw new Error("204 has no body");
    },
  };
}

describe("API Client Backend Contract Synchronization", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  describe("products.ts contracts", () => {
    it("passes status filter on searchProducts and hits publish/archive/delete endpoints", async () => {
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(okEnvelope({ items: [], total: 0, page: 1, page_size: 20, total_pages: 1 }))
        .mockResolvedValueOnce(okEnvelope({ id: "p1", status: "published" }))
        .mockResolvedValueOnce(okEnvelope({ id: "p1", status: "archived" }))
        .mockResolvedValueOnce(noContentResponse())
        .mockResolvedValueOnce(noContentResponse())
        .mockResolvedValueOnce(noContentResponse());
      vi.stubGlobal("fetch", fetchMock);

      await searchProducts({ name: "pump", status: "draft", page: 2, page_size: 10 });
      await publishProduct("p1", "tok");
      await archiveProduct("p1", "tok");
      await deleteProduct("p1", "tok");
      await deleteCategory("cat-1", "tok");
      await deleteCategorySpecification("cat-1", "spec-1", "tok");

      expect(fetchMock.mock.calls[0]?.[0]).toBe(
        "http://localhost:8000/api/v1/products/search?name=pump&status=draft&page=2&page_size=10"
      );
      expect(fetchMock.mock.calls[1]).toEqual([
        "http://localhost:8000/api/v1/products/p1/publish",
        expect.objectContaining({ method: "POST" }),
      ]);
      expect(fetchMock.mock.calls[2]).toEqual([
        "http://localhost:8000/api/v1/products/p1/archive",
        expect.objectContaining({ method: "POST" }),
      ]);
      expect(fetchMock.mock.calls[3]).toEqual([
        "http://localhost:8000/api/v1/products/p1",
        expect.objectContaining({ method: "DELETE" }),
      ]);
      expect(fetchMock.mock.calls[4]).toEqual([
        "http://localhost:8000/api/v1/product-categories/cat-1",
        expect.objectContaining({ method: "DELETE" }),
      ]);
      expect(fetchMock.mock.calls[5]).toEqual([
        "http://localhost:8000/api/v1/product-categories/cat-1/specifications/spec-1",
        expect.objectContaining({ method: "DELETE" }),
      ]);
    });
  });

  describe("offerings.ts direct company-scoped contracts", () => {
    it("uses GET /api/v1/companies/{id}/offerings directly with role/status/pagination instead of product scan", async () => {
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(
          okEnvelope({ items: [], total: 0, page: 2, page_size: 20, total_pages: 3 })
        )
        .mockResolvedValueOnce(okEnvelope({ id: "off-1" }))
        .mockResolvedValueOnce(okEnvelope([{ product_id: "p1", name: "Pump", slug: "pump", role: "manufacturer", status: "draft" }]));
      vi.stubGlobal("fetch", fetchMock);

      const listRes = await listOfferingsForCompany("comp-1", {
        accessToken: "tok",
        params: { page: 2, page_size: 20, role: "manufacturer", status: "active" },
      });
      await getCompanyOffering("comp-1", "off-1", "tok");
      await listCompanyProducts("comp-1", "tok");

      expect(listRes.success).toBe(true);
      if (listRes.success) {
        expect(listRes.data.source).toBe("company_api");
        expect(listRes.data.truncated).toBe(true);
      }
      expect(fetchMock).toHaveBeenCalledTimes(3);
      expect(fetchMock.mock.calls[0]?.[0]).toBe(
        "http://localhost:8000/api/v1/companies/comp-1/offerings?page=2&page_size=20&role=manufacturer&status=active"
      );
      expect(fetchMock.mock.calls[1]?.[0]).toBe(
        "http://localhost:8000/api/v1/companies/comp-1/offerings/off-1"
      );
      expect(fetchMock.mock.calls[2]?.[0]).toBe(
        "http://localhost:8000/api/v1/companies/comp-1/products"
      );
    });
  });

  describe("graph.ts factory vs company subject & CRUD contracts", () => {
    it("sends mutually exclusive subject_type payloads for Factory vs Company relationships", async () => {
      const fetchMock = vi.fn().mockResolvedValue(okEnvelope({ id: "rel-1" }));
      vi.stubGlobal("fetch", fetchMock);

      await createGraphRelationship(
        {
          subject_type: "factory",
          factory_subject_id: "fac-1",
          relationship_type: "has_capability",
          object_type: "capability",
          capability_object_id: "cap-1",
          status: "observed",
          confidence: 0.9,
        },
        "tok"
      );
      await createGraphRelationship(
        {
          subject_type: "company",
          company_subject_id: "comp-1",
          relationship_type: "has_capability",
          object_type: "capability",
          capability_object_id: "cap-1",
        },
        "tok"
      );

      const factoryPayload = JSON.parse(fetchMock.mock.calls[0]?.[1]?.body as string);
      expect(factoryPayload).toEqual({
        subject_type: "factory",
        factory_subject_id: "fac-1",
        company_subject_id: null,
        relationship_type: "has_capability",
        object_type: "capability",
        capability_object_id: "cap-1",
        status: "observed",
        confidence: 0.9,
      });

      const companyPayload = JSON.parse(fetchMock.mock.calls[1]?.[1]?.body as string);
      expect(companyPayload).toEqual({
        subject_type: "company",
        company_subject_id: "comp-1",
        factory_subject_id: null,
        relationship_type: "has_capability",
        object_type: "capability",
        capability_object_id: "cap-1",
      });
    });

    it("covers Factory and Capability CRUD + Factory sub-resource endpoints", async () => {
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(okEnvelope({ id: "fac-1" }))
        .mockResolvedValueOnce(noContentResponse())
        .mockResolvedValueOnce(okEnvelope([]))
        .mockResolvedValueOnce(okEnvelope([]))
        .mockResolvedValueOnce(okEnvelope([]))
        .mockResolvedValueOnce(okEnvelope({ id: "cap-1", name: "Renamed" }))
        .mockResolvedValueOnce(noContentResponse());
      vi.stubGlobal("fetch", fetchMock);

      await updateFactory("fac-1", { company_id: "comp-1", name: "Plant A", city: "Pune" }, "tok");
      await deleteFactory("fac-1", "tok");
      await listFactoryCapabilities("fac-1", "tok");
      await listFactoryCertifications("fac-1", "tok");
      await listFactoryRelationships("fac-1", "tok");
      await updateGraphCapability("cap-1", { name: "Renamed" }, "tok");
      await deleteGraphCapability("cap-1", "tok");

      expect(fetchMock.mock.calls[0]?.[0]).toBe("http://localhost:8000/api/v1/graph/factories/fac-1");
      expect(fetchMock.mock.calls[0]?.[1]?.method).toBe("PATCH");
      expect(fetchMock.mock.calls[1]?.[1]?.method).toBe("DELETE");
      expect(fetchMock.mock.calls[2]?.[0]).toBe("http://localhost:8000/api/v1/graph/factories/fac-1/capabilities");
      expect(fetchMock.mock.calls[3]?.[0]).toBe("http://localhost:8000/api/v1/graph/factories/fac-1/certifications");
      expect(fetchMock.mock.calls[4]?.[0]).toBe("http://localhost:8000/api/v1/graph/factories/fac-1/relationships");
      expect(fetchMock.mock.calls[5]?.[0]).toBe("http://localhost:8000/api/v1/graph/capabilities/cap-1");
      expect(fetchMock.mock.calls[5]?.[1]?.method).toBe("PATCH");
      expect(fetchMock.mock.calls[6]?.[1]?.method).toBe("DELETE");
    });
  });

  describe("taxonomy.ts contracts", () => {
    it("queries all Stage 2.5A taxonomy endpoints and sends specification_id in alias body", async () => {
      const fetchMock = vi.fn().mockResolvedValue(okEnvelope({ items: [], total: 0, page: 1, page_size: 20, total_pages: 1 }));
      vi.stubGlobal("fetch", fetchMock);

      await listProcesses({ q: "cnc", page: 1, page_size: 50 });
      await listMaterials({ page_size: 100 });
      await listIndustries();
      await listCertifications({ page: 2 });
      await createProcess({ name: "Laser Cutting", description: "Fiber laser" }, "tok");
      await createCertification({ name: "ISO 14001", issuing_body: "ISO" }, "tok");
      await listSpecificationAliases("spec-1");
      await createSpecificationAlias("spec-1", { alias: "Nominal Flow" }, "tok");
      await deleteSpecificationAlias("spec-1", "alias-1", "tok");

      expect(fetchMock.mock.calls[0]?.[0]).toBe("http://localhost:8000/api/v1/taxonomy/processes?q=cnc&page=1&page_size=50");
      expect(fetchMock.mock.calls[1]?.[0]).toBe("http://localhost:8000/api/v1/taxonomy/materials?page_size=100");
      expect(fetchMock.mock.calls[2]?.[0]).toBe("http://localhost:8000/api/v1/taxonomy/industries");
      expect(fetchMock.mock.calls[3]?.[0]).toBe("http://localhost:8000/api/v1/taxonomy/certifications?page=2");
      expect(JSON.parse(fetchMock.mock.calls[5]?.[1]?.body as string)).toEqual({
        name: "ISO 14001",
        description: null,
        issuing_body: "ISO",
      });
      expect(fetchMock.mock.calls[6]?.[0]).toBe("http://localhost:8000/api/v1/taxonomy/specifications/spec-1/aliases");
      const aliasBody = JSON.parse(fetchMock.mock.calls[7]?.[1]?.body as string);
      expect(aliasBody).toEqual({
        specification_id: "spec-1",
        alias: "Nominal Flow",
      });
      expect(fetchMock.mock.calls[8]?.[0]).toBe(
        "http://localhost:8000/api/v1/taxonomy/specifications/spec-1/aliases/alias-1"
      );
      expect(fetchMock.mock.calls[8]?.[1]?.method).toBe("DELETE");
    });
  });

  describe("company-verification.ts document expiry FormData contracts", () => {
    it("appends expiry_date on POST upload and PATCH replace without forcing JSON Content-Type", async () => {
      const fetchMock = vi.fn().mockResolvedValue(okEnvelope({ id: "doc-1", expiry_date: "2028-05-01" }));
      vi.stubGlobal("fetch", fetchMock);

      const file = new File(["%PDF-1.4"], "cert.pdf", { type: "application/pdf" });
      await uploadDocument("comp-1", "iso", file, "tok", "2028-05-01");
      await replaceDocument("comp-1", "doc-1", file, "tok", "2029-05-01");

      const [uploadUrl, uploadInit] = fetchMock.mock.calls[0] as [string, RequestInit];
      expect(uploadUrl).toBe("http://localhost:8000/api/v1/companies/comp-1/documents");
      expect(uploadInit.method).toBe("POST");
      const uploadForm = uploadInit.body as FormData;
      expect(uploadForm.get("document_type")).toBe("iso");
      expect(uploadForm.get("expiry_date")).toBe("2028-05-01");
      expect((uploadInit.headers as Record<string, string>)["Content-Type"]).toBeUndefined();

      const [replaceUrl, replaceInit] = fetchMock.mock.calls[1] as [string, RequestInit];
      expect(replaceUrl).toBe("http://localhost:8000/api/v1/companies/comp-1/documents/doc-1/replace");
      expect(replaceInit.method).toBe("PATCH");
      const replaceForm = replaceInit.body as FormData;
      expect(replaceForm.get("expiry_date")).toBe("2029-05-01");
    });
  });
});
