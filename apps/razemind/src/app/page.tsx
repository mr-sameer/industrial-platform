import React, { Suspense } from "react";

import { RazemindIcon } from "@/components/RazemindLogo";
import { RazemindWorkspace } from "@/components/RazemindWorkspace";

export default function HomePage() {
  return (
    <Suspense
      fallback={
        <div className="rm-chat-shell flex w-full flex-col items-center justify-center gap-3 bg-[var(--rm-bg-canvas)] text-sm text-[var(--rm-text-muted)]">
          <RazemindIcon size={40} variant="auto" />
          <span className="font-heading font-medium">Loading Razemind…</span>
        </div>
      }
    >
      <RazemindWorkspace />
    </Suspense>
  );
}
