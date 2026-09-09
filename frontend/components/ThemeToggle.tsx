"use client";

/**
 * Three-state theme control -- system / light / dark. Not a binary switch:
 * a binary switch cannot express "follow the OS". Mounted in
 * SettingsFooterPopover.tsx (the sidebar's Settings popover) -- previously
 * ContextBar.tsx, deleted in the app shell consolidation.
 *
 * data-theme is already set correctly before hydration by the inline script
 * in app/layout.tsx (PRE_HYDRATION_THEME_SCRIPT) -- this component only
 * needs to read the stored PREFERENCE (which may differ from the resolved
 * theme -- "system" resolves to whatever the OS says) to highlight the
 * right button, and to react to further clicks or OS-level changes.
 */

import { useEffect, useState } from "react";
import { applyTheme, getStoredPreference, setPreference, systemTheme, type ThemePreference } from "@/lib/theme";

const OPTIONS: { value: ThemePreference; label: string }[] = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

export default function ThemeToggle() {
  // null until mounted -- avoids rendering a guessed active state before we
  // can actually read localStorage (this component has no server-rendered
  // opinion on preference, only the inline script does).
  const [pref, setPref] = useState<ThemePreference | null>(null);

  useEffect(() => {
    let cancelled = false;
    // Deferred to a microtask rather than called synchronously in the effect
    // body -- avoids react-hooks/set-state-in-effect's cascading-render
    // warning (same pattern used elsewhere, e.g. workspace/[projectId]/page.tsx).
    Promise.resolve().then(() => {
      if (!cancelled) setPref(getStoredPreference());
    });

    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onSystemChange = () => {
      // Only re-applies if the user is currently following the OS -- an
      // explicit light/dark override must never be silently overridden by
      // an OS-level change.
      if (getStoredPreference() === "system") applyTheme("system");
    };
    mq.addEventListener("change", onSystemChange);
    return () => {
      cancelled = true;
      mq.removeEventListener("change", onSystemChange);
    };
  }, []);

  function choose(next: ThemePreference) {
    setPreference(next);
    setPref(next);
  }

  if (pref === null) return null;

  return (
    <div
      role="radiogroup"
      aria-label="Theme"
      className="inline-flex items-center rounded-full border border-rule p-0.5 text-xs"
    >
      {OPTIONS.map((opt) => (
        <button
          key={opt.value}
          type="button"
          role="radio"
          aria-checked={pref === opt.value}
          title={opt.value === "system" ? `System (currently ${systemTheme()})` : opt.label}
          onClick={() => choose(opt.value)}
          className={`px-2 py-1 rounded-full transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 ${
            pref === opt.value ? "bg-normative text-on-normative" : "text-text-muted hover:text-text-primary"
          }`}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}
