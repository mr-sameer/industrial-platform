import type { PendingVerificationDocumentPage } from "@platform/shared-types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import AdminHomePage from "@/app/(app)/admin/page";

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock }),
}));

const authState = vi.hoisted(() => ({
  status: "authenticated" as "authenticated" | "unauthenticated" | "loading",
  accessToken: "token-admin" as string | null,
  user: { id: "u-admin", role: "admin" } as null | Record<string, unknown>,
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => authState,
}));

const listPendingDocumentsMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/admin-verification", () => ({
  listPendingDocuments: listPendingDocumentsMock,
}));

function makePage(total: number): PendingVerificationDocumentPage {
  return { items: [], total, page: 1, page_size: 1, total_pages: 1 };
}

describe("AdminHomePage", () => {
  afterEach(() => {
    pushMock.mockClear();
    listPendingDocumentsMock.mockReset();
    authState.status = "authenticated";
    authState.accessToken = "token-admin";
    authState.user = { id: "u-admin", role: "admin" };
  });

  it("redirects non-admin users to /dashboard without querying pending documents", async () => {
    authState.user = { id: "u-analyst", role: "analyst" };

    render(<AdminHomePage />);

    await waitFor(() => expect(pushMock).toHaveBeenCalledWith("/dashboard"));
    expect(listPendingDocumentsMock).not.toHaveBeenCalled();
    expect(screen.queryByText("Admin Operations")).toBeNull();
  });

  it("renders pending count badge and links to /admin/verification", async () => {
    listPendingDocumentsMock.mockResolvedValue({
      success: true,
      data: makePage(7),
      meta: { requestId: "r1", timestamp: "now" },
    });

    render(<AdminHomePage />);

    await waitFor(() => expect(screen.getByText("Admin Operations")).toBeTruthy());
    await waitFor(() => expect(screen.getByText("7 pending")).toBeTruthy());

    const queueLink = screen.getByRole("link", { name: /document verification queue/i });
    expect(queueLink.getAttribute("href")).toBe("/admin/verification");
  });

  it("displays retryable error banner if queue summary fails to load", async () => {
    listPendingDocumentsMock
      .mockResolvedValueOnce({
        success: false,
        error: { code: "API_ERROR", message: "Failed to load admin summary." },
        meta: { requestId: "r1", timestamp: "now" },
      })
      .mockResolvedValueOnce({
        success: true,
        data: makePage(2),
        meta: { requestId: "r2", timestamp: "now" },
      });

    render(<AdminHomePage />);

    await waitFor(() => expect(screen.getByText("Failed to load admin summary.")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.getByText("2 pending")).toBeTruthy());
  });
});
