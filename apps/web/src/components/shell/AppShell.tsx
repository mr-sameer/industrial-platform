"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { Footer } from "@/components/shell/Footer";
import { ProfileMenu } from "@/components/shell/ProfileMenu";
import { Sidebar } from "@/components/shell/Sidebar";
import { TopBar } from "@/components/shell/TopBar";
import { useRequireAuth } from "@/hooks/useRequireAuth";

function Brand() {
  return (
    <span className="font-display text-sm font-semibold tracking-tight text-ink-inverse">
      Forge<span className="text-accent">X</span>
    </span>
  );
}

function AppShellLoading() {
  return (
    <div className="flex h-screen items-center justify-center bg-canvas">
      <div
        className="h-8 w-8 animate-spin rounded-full border-2 border-border-strong border-t-accent"
        role="status"
        aria-label="Loading"
      />
    </div>
  );
}

function AppShellContent({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const query = searchParams?.toString() ?? "";
  const redirectTarget = pathname ? (query ? `${pathname}?${query}` : pathname) : "/dashboard";
  const auth = useRequireAuth(redirectTarget);

  // ForgeX Product Audit P1 #6: "unauthenticated" used to render nothing —
  // a blank white flash between the moment logout (or any other session
  // drop) takes effect and the redirect effect above actually landing on
  // /login. Same spinner as the "loading" bootstrap state below, since
  // both are "something is happening, hold on" moments, not a real empty
  // state.
  if (auth.status === "loading" || auth.status === "unauthenticated") {
    return <AppShellLoading />;
  }

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      <Sidebar header={<Brand />} footer={<ProfileMenu />} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar />
        <main className="flex-1 overflow-y-auto">{children}</main>
        <Footer />
      </div>
    </div>
  );
}

/**
 * The authenticated app shell — sidebar + top bar + footer, wrapping
 * every page under the (app) route group (see
 * src/app/(app)/layout.tsx). Owns the auth guard itself and preserves the
 * requested path + query string across login redirects.
 */
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<AppShellLoading />}>
      <AppShellContent>{children}</AppShellContent>
    </Suspense>
  );
}
