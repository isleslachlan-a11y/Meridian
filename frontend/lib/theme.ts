// Theme preference storage + resolution. "system" means no explicit
// override -- absence of the localStorage key, not a stored literal, so a
// stale "system" string left over from an old build can never linger and
// diverge from actually following the OS.
export type ThemePreference = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";

const STORAGE_KEY = "meridian-theme";

export function getStoredPreference(): ThemePreference {
  if (typeof window === "undefined") return "system";
  const v = window.localStorage.getItem(STORAGE_KEY);
  return v === "light" || v === "dark" ? v : "system";
}

export function systemTheme(): ResolvedTheme {
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function resolveTheme(pref: ThemePreference): ResolvedTheme {
  return pref === "system" ? systemTheme() : pref;
}

export function applyTheme(pref: ThemePreference): void {
  document.documentElement.setAttribute("data-theme", resolveTheme(pref));
}

export function setPreference(pref: ThemePreference): void {
  if (pref === "system") {
    window.localStorage.removeItem(STORAGE_KEY);
  } else {
    window.localStorage.setItem(STORAGE_KEY, pref);
  }
  applyTheme(pref);
}

// Inlined verbatim into app/layout.tsx's pre-hydration <script> -- kept here
// too, as a single source of truth for the logic, even though the actual
// executed copy has to be a plain string (can't import a module in an inline
// script). Keep the two in sync if this ever changes.
export const PRE_HYDRATION_THEME_SCRIPT = `
(function() {
  try {
    var stored = localStorage.getItem("${STORAGE_KEY}");
    var theme = (stored === "light" || stored === "dark")
      ? stored
      : (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    document.documentElement.setAttribute("data-theme", theme);
  } catch (e) {
    document.documentElement.setAttribute("data-theme", "light");
  }
})();
`;
