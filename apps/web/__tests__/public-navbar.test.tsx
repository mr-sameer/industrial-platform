import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PUBLIC_NAV_ITEMS, PublicNavbar } from "@/components/public/PublicNavbar";

const navState = vi.hoisted(() => ({
  pathname: "/",
}));

const authState = vi.hoisted(() => ({
  status: "unauthenticated" as "loading" | "authenticated" | "unauthenticated",
  user: null as null | { id: string; full_name: string; email: string; role: "viewer" | "admin" },
}));

vi.mock("next/navigation", () => ({
  usePathname: () => navState.pathname,
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({
    status: authState.status,
    user: authState.user,
    accessToken: null,
    login: vi.fn(),
    register: vi.fn(),
    logout: vi.fn(),
    logoutAll: vi.fn(),
    resolveAuth: vi.fn(),
  }),
}));

describe("PublicNavbar", () => {
  afterEach(() => {
    cleanup();
    navState.pathname = "/";
    authState.status = "unauthenticated";
    authState.user = null;
  });

  it("renders all five agreed public navigation links", () => {
    render(<PublicNavbar />);
    expect(PUBLIC_NAV_ITEMS.map((item) => item.label)).toEqual([
      "Home",
      "Intelligence",
      "Explore",
      "Research",
      "About",
    ]);

    const expectedHrefs: Record<string, string> = {
      Home: "/",
      Intelligence: "/intelligence",
      Explore: "/explore",
      Research: "/research",
      About: "/about",
    };

    for (const [label, href] of Object.entries(expectedHrefs)) {
      const link = screen.getByText(label).closest("a");
      expect(link).toBeTruthy();
      expect(link?.getAttribute("href")).toBe(href);
    }
  });

  it("marks active navigation items accurately for exact and nested paths", () => {
    navState.pathname = "/";
    const { rerender } = render(<PublicNavbar />);
    expect(screen.getByText("Home").closest("a")?.getAttribute("aria-current")).toBe("page");
    expect(screen.getByText("Explore").closest("a")?.getAttribute("aria-current")).toBeNull();

    navState.pathname = "/explore/companies";
    rerender(<PublicNavbar />);
    expect(screen.getByText("Home").closest("a")?.getAttribute("aria-current")).toBeNull();
    expect(screen.getByText("Explore").closest("a")?.getAttribute("aria-current")).toBe("page");
  });

  it("renders Sign in with encoded next path on non-root routes and List company when unauthenticated", () => {
    navState.pathname = "/intelligence";
    render(<PublicNavbar />);

    const signIn = screen.getByText("Sign in").closest("a");
    expect(signIn?.getAttribute("href")).toBe("/login?next=%2Fintelligence");

    const listCompany = screen.getByText("List company").closest("a");
    expect(listCompany?.getAttribute("href")).toBe("/register");
  });

  it("renders Saved, Workspace, and user indicator when authenticated", () => {
    authState.status = "authenticated";
    authState.user = {
      id: "u-1",
      full_name: "Asha Mehta",
      email: "asha@example.com",
      role: "viewer",
    };

    render(<PublicNavbar />);
    expect(screen.getByText("Saved").closest("a")?.getAttribute("href")).toBe("/saved-searches");
    expect(screen.getByText("Workspace").closest("a")?.getAttribute("href")).toBe("/dashboard");
    expect(screen.getByText("Asha Mehta")).toBeTruthy();
    expect(screen.queryByText("Sign in")).toBeNull();
  });

  it("opens and closes the mobile navigation drawer", async () => {
    render(<PublicNavbar />);

    fireEvent.click(screen.getByLabelText("Open navigation menu"));
    await waitFor(() => {
      expect(screen.getByLabelText("Close navigation menu")).toBeTruthy();
    });
    expect(screen.getByLabelText("Mobile navigation")).toBeTruthy();

    fireEvent.click(screen.getByLabelText("Close navigation menu"));
    await waitFor(() => {
      expect(screen.queryByLabelText("Mobile navigation")).toBeNull();
    });
  });
});
