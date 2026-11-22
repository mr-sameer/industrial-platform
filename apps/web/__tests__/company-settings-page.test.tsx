import type { CompanyDetail } from "@platform/shared-types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import CompanySettingsPage from "@/app/(app)/companies/[id]/settings/page";

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "company-1" }),
  useRouter: () => ({ push: pushMock }),
}));

const authState = vi.hoisted(() => ({
  status: "authenticated" as "authenticated" | "unauthenticated" | "loading",
  accessToken: "token-owner" as string | null,
  user: { id: "u1", role: "viewer" } as null | Record<string, unknown>,
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => authState,
}));

const getCompanyMock = vi.hoisted(() => vi.fn());
const updateCompanyMock = vi.hoisted(() => vi.fn());
const deleteCompanyMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/companies", () => ({
  getCompany: getCompanyMock,
  updateCompany: updateCompanyMock,
  deleteCompany: deleteCompanyMock,
}));

function makeCompany(overrides: Partial<CompanyDetail> = {}): CompanyDetail {
  return {
    id: "company-1",
    name: "Apex Alloys",
    legal_name: "Apex Alloys Private Limited",
    slug: "apex-alloys",
    description: "Precision castings and valves.",
    industry: "Industrial Valves",
    website: "https://apexalloys.example.com",
    email: "sales@apexalloys.example.com",
    phone: "+91-44-2222-1111",
    year_established: 1998,
    company_size: "51-200",
    gst_number: "33AAACA1234A1Z5",
    country: "India",
    state: "Tamil Nadu",
    city: "Coimbatore",
    status: "active",
    verification_status: "unverified",
    member_count: 3,
    my_role: "owner",
    created_at: "2026-01-10T00:00:00Z",
    updated_at: "2026-01-10T00:00:00Z",
    ...overrides,
  };
}

describe("CompanySettingsPage", () => {
  afterEach(() => {
    pushMock.mockClear();
    getCompanyMock.mockReset();
    updateCompanyMock.mockReset();
    deleteCompanyMock.mockReset();
    authState.status = "authenticated";
    authState.accessToken = "token-owner";
    authState.user = { id: "u1", role: "viewer" };
  });

  it("loads and displays all 12 editable fields", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });

    render(<CompanySettingsPage />);

    await waitFor(() => expect(screen.getByLabelText("Company name")).toBeTruthy());
    expect((screen.getByLabelText("Company name") as HTMLInputElement).value).toBe("Apex Alloys");
    expect((screen.getByLabelText("Legal name") as HTMLInputElement).value).toBe("Apex Alloys Private Limited");
    expect((screen.getByLabelText("Description") as HTMLTextAreaElement).value).toBe("Precision castings and valves.");
    expect((screen.getByLabelText("Industry") as HTMLInputElement).value).toBe("Industrial Valves");
    expect((screen.getByLabelText("Website") as HTMLInputElement).value).toBe("https://apexalloys.example.com");
    expect((screen.getByLabelText("Contact email") as HTMLInputElement).value).toBe("sales@apexalloys.example.com");
    expect((screen.getByLabelText("Phone") as HTMLInputElement).value).toBe("+91-44-2222-1111");
    expect((screen.getByLabelText("Year established") as HTMLInputElement).value).toBe("1998");
    expect((screen.getByLabelText("Company size") as HTMLSelectElement).value).toBe("51-200");
    expect((screen.getByLabelText("Country") as HTMLInputElement).value).toBe("India");
    expect((screen.getByLabelText("State") as HTMLInputElement).value).toBe("Tamil Nadu");
    expect((screen.getByLabelText("City") as HTMLInputElement).value).toBe("Coimbatore");
  });

  it("sends only changed fields and converts cleared optional inputs to null", async () => {
    const initial = makeCompany();
    const updated = makeCompany({
      email: "info@apexalloys.example.com",
      phone: "+91-44-9999-0000",
      year_established: null,
      company_size: "201-1000",
      city: "Chennai",
    });

    getCompanyMock.mockResolvedValue({
      success: true,
      data: initial,
      meta: { requestId: "r1", timestamp: "now" },
    });
    updateCompanyMock.mockResolvedValue({
      success: true,
      data: updated,
      meta: { requestId: "r2", timestamp: "now" },
    });

    render(<CompanySettingsPage />);

    await waitFor(() => expect(screen.getByLabelText("Contact email")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("Contact email"), {
      target: { value: "info@apexalloys.example.com" },
    });
    fireEvent.change(screen.getByLabelText("Phone"), {
      target: { value: "+91-44-9999-0000" },
    });
    fireEvent.change(screen.getByLabelText("Year established"), {
      target: { value: "" },
    });
    fireEvent.change(screen.getByLabelText("Company size"), {
      target: { value: "201-1000" },
    });
    fireEvent.change(screen.getByLabelText("City"), {
      target: { value: "Chennai" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(updateCompanyMock).toHaveBeenCalledWith(
        "company-1",
        {
          email: "info@apexalloys.example.com",
          phone: "+91-44-9999-0000",
          year_established: null,
          company_size: "201-1000",
          city: "Chennai",
        },
        "token-owner"
      )
    );
    expect(screen.getByText("Saved.")).toBeTruthy();
  });

  it("validates email, website protocol, and year range client-side before saving", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany(),
      meta: { requestId: "r1", timestamp: "now" },
    });

    render(<CompanySettingsPage />);

    await waitFor(() => expect(screen.getByLabelText("Contact email")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("Contact email"), { target: { value: "not-an-email" } });
    fireEvent.change(screen.getByLabelText("Website"), { target: { value: "ftp://invalid.example.com" } });
    fireEvent.change(screen.getByLabelText("Year established"), { target: { value: "1700" } });

    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(screen.getByText(/enter a valid contact email address/i)).toBeTruthy();
    expect(screen.getByText(/website must be a valid http/i)).toBeTruthy();
    expect(screen.getByText(/between 1800 and 2100/i)).toBeTruthy();
    expect(updateCompanyMock).not.toHaveBeenCalled();
  });

  it("shows server errors and disables legal_name for editors", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany({ my_role: "editor" }),
      meta: { requestId: "r1", timestamp: "now" },
    });
    updateCompanyMock.mockResolvedValue({
      success: false,
      error: { code: "VALIDATION_ERROR", message: "Backend rejected phone format." },
      meta: { requestId: "r2", timestamp: "now" },
    });

    render(<CompanySettingsPage />);

    await waitFor(() => expect(screen.getByLabelText(/legal name/i)).toBeTruthy());
    expect((screen.getByLabelText(/legal name/i) as HTMLInputElement).disabled).toBe(true);

    fireEvent.change(screen.getByLabelText("Phone"), { target: { value: "invalid" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(screen.getByText("Backend rejected phone format.")).toBeTruthy());
  });

  it("renders view-only state for viewer role", async () => {
    getCompanyMock.mockResolvedValue({
      success: true,
      data: makeCompany({ my_role: "viewer" }),
      meta: { requestId: "r3", timestamp: "now" },
    });

    render(<CompanySettingsPage />);

    await waitFor(() => expect(screen.getByText(/view-only access/i)).toBeTruthy());
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  });
});
