"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { getMe, type MeInfo } from "@/lib/api";
import ThemeToggle from "./ThemeToggle";
import MeridianMark from "./MeridianMark";

// Prompt 32 Phase 1 -- slim context bar mounted above the content pane,
// alongside AppRail.tsx. Carries context only (brand crumb, tenant ·
// binding chip) -- deliberately has no <nav> role and no surface links,
// per the prompt's explicit "must not duplicate navigation" rule.
//
// Account & Settings Chrome Rework, Phase 4: the account entry point that
// used to live here (a plain Link to /settings, labelled by email) is
// removed -- AppRail.tsx's sidebar-footer Account popover is now the sole
// account surface, and the /settings route itself is deleted. ThemeToggle
// and the tenant/binding chip below are UNCHANGED and stay here -- Phase 0
// flagged them as two separate concerns that would be orphaned by a
// wholesale removal of "the account cluster"; only the account link itself
// is gone, not this bar.
const SURFACE_LABELS: Record<string, string> = {
  "/": "Standards Specialist",
  "/calculators": "Calculators",
};

const BINDING_LABEL: Record<MeInfo["binding_mode"], string> = {
  production: "Production",
  validation: "Validation",
};

export default function ContextBar() {
  const pathname = usePathname();
  const [me, setMe] = useState<MeInfo | null>(null);
  const [meFailed, setMeFailed] = useState(false);

  useEffect(() => {
    getMe()
      .then(setMe)
      .catch(() => setMeFailed(true));
  }, []);

  const surfaceLabel = SURFACE_LABELS[pathname ?? ""];

  return (
    <div className="flex items-center justify-between gap-3 border-b border-rule bg-surface px-4 sm:px-6 py-2.5 text-sm">
      <div className="flex items-center gap-2 min-w-0 text-text-muted">
        <span className="font-display font-semibold text-normative shrink-0">
          <MeridianMark /> Meridian
        </span>
        {surfaceLabel && (
          <>
            <span aria-hidden="true">/</span>
            <span className="text-text-primary truncate">{surfaceLabel}</span>
          </>
        )}
      </div>

      <div className="flex items-center gap-3 shrink-0">
        <ThemeToggle />
        {me && (
          // Hidden below sm -- on a narrow phone viewport there isn't room
          // for brand + surface + this chip without overlapping (confirmed
          // visually at 390px). The organisation name is also shown,
          // regardless of viewport, inside the sidebar-footer Account
          // popover (AccountFooterPopover.tsx) -- binding_mode specifically
          // (production/validation for the default corpus) is not
          // duplicated there, so a narrow-viewport user loses only that one
          // detail, not tenant identity.
          <span className="hidden sm:flex items-center gap-1.5 rounded-full border border-rule px-2.5 py-1 text-xs">
            <span className="text-text-primary">{me.tenant_name}</span>
            <span aria-hidden="true" className="text-text-muted">
              ·
            </span>
            {/* corpus-status axis (validated/draft/...), NOT trust-tier.
                NOT retokenised to --color-corpus-status-validated: that
                token (amber-600) measures 3.0:1 as text against
                --color-surface, the same under-the-floor value
                --color-precedent had before its own amber-600 -> 700 fix --
                adopting it here would regress the existing amber-700's
                4.5:1. Reported in the token-adoption follow-on's Phase 3,
                not silently patched; same finding as PdfViewerPanel.tsx's
                watermark notice and AccountFooterPopover.tsx's own
                StatusBadge (relocated from the now-deleted /settings page,
                Phase 4). */}
            <span className={me.binding_mode === "validation" ? "text-amber-700" : "text-text-muted"}>
              {BINDING_LABEL[me.binding_mode]}
            </span>
          </span>
        )}
        {meFailed && (
          <span role="alert" className="hidden sm:inline text-xs text-error">
            Tenant context unavailable
          </span>
        )}
      </div>
    </div>
  );
}
