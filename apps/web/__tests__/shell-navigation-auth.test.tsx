import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AppShell } from "@/components/shell/AppShell";
import { Breadcrumbs } from "@/components/shell/Breadcrumbs";

const pushMock = vi.fn();
const navState = vi.hoisted(() => ({
  pathname: "/admin/verification/doc-42",
  query: "companyId=company-99",
}));

vi.mock("next/navigation", () => ({
  usePathname: () => navState.pathname,
  useSearchParams: () => ({
    toString: () => navState.query,
  }),
  useRouter: () => ({ push: pushMock }),
}));

const authState = vi.hoisted(() => ({
  status: "unauthenticated" as "authenticated" | "unauthenticated" | "loading",
  accessToken: null as string | null,
  user: null as null | Record<string, unknown>,
  logout: vi.fn(),
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => authState,
}));

describe("Shell navigation & auth redirect", () => {
  afterEach(() => {
    pushMock.mockClear();
    navState.pathname = "/admin/verification/doc-42";
    navState.query = "companyId=company-99";
    authState.status = "unauthenticated";
  });

  it("AppShell preserves pathname and query params in ?next= when redirecting unauthenticated users", async () => {
    render(
      <AppShell>
        <div>Protected content</div>
      </AppShell>
    );

    await waitFor(() =>
      expect(pushMock).toHaveBeenCalledWith(
        "/login?next=%2Fadmin%2Fverification%2Fdoc-42%3FcompanyId%3Dcompany-99"
      )
    );
    expect(screen.queryByText("Protected content")).toBeNull();
  });

  it("AppShell preserves pathname cleanly when there are no query parameters", async () => {
    navState.pathname = "/companies/new";
    navState.query = "";

    render(
      <AppShell>
        <div>Create Company</div>
      </AppShell>
    );

    await waitFor(() => expect(pushMock).toHaveBeenCalledWith("/login?next=%2Fcompanies%2Fnew"));
  });

  it("Breadcrumbs maps admin verification detail routes cleanly", () => {
    navState.pathname = "/admin/verification/doc-42";

    render(<Breadcrumbs />);

    expect(screen.getByRole("link", { name: "Admin" }).getAttribute("href")).toBe("/admin");
    expect(screen.getByRole("link", { name: "Verification" }).getAttribute("href")).toBe("/admin/verification");
    expect(screen.getByText("Document Review")).toBeTruthy();
  });

  it("Breadcrumbs renders intermediate offerings segment as text rather than a broken link", () => {
    navState.pathname = "/products/550e8400-e29b-41d4-a716-446655440000/offerings/off-9";

    render(<Breadcrumbs />);

    expect(screen.getByRole("link", { name: "Products" }).getAttribute("href")).toBe("/products");
    const offeringsItem = screen.getByText("Offerings");
    expect(offeringsItem.closest("a")).toBeNull();
  });
});
