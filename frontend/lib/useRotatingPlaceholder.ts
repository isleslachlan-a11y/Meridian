"use client";

import { useEffect, useState } from "react";

const TYPE_MS = 45;
const DELETE_MS = 25;
const PAUSE_AT_FULL_MS = 1800;
const PAUSE_AT_EMPTY_MS = 400;

/**
 * Composer redesign: types and deletes a rotating set of placeholder
 * strings, one character at a time, looping. Returns a plain string meant
 * to be passed straight into a native `placeholder` attribute -- never
 * rendered as visible DOM text of its own, so it can never cause layout
 * shift (a native placeholder never affects box height/width) and never
 * shows up in the accessibility tree as content (placeholders are
 * announced by screen readers as a hint, not read as the field's value).
 *
 * `active` is owned by the caller (Chat.tsx knows whether the textarea is
 * focused/has content, this hook doesn't) -- per the explicit requirement,
 * the animation pauses and clears the moment the field receives focus or
 * contains text, and does not resume until empty and blurred again. When
 * `active` goes false, this returns "" immediately (not whatever partial
 * string was mid-animation) -- there is nothing left to show once focus or
 * content makes the real placeholder irrelevant anyway.
 *
 * `prefers-reduced-motion: reduce` shows the first string statically, no
 * timer ever started -- checked once via matchMedia (SSR-safe: starts
 * false, resolved client-side in an effect, same pattern already used for
 * `finePointer` in AppRail.tsx).
 */
export function useRotatingPlaceholder(strings: readonly string[], active: boolean): string {
  const [reducedMotion, setReducedMotion] = useState(false);
  const [text, setText] = useState("");

  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    // Deferred to a microtask rather than called synchronously in the
    // effect body -- avoids react-hooks/set-state-in-effect's cascading-
    // render warning (same pattern used throughout this codebase, e.g.
    // AppRail.tsx's finePointer state). Resolves before the next paint, so
    // this is not a visible delay.
    Promise.resolve().then(() => setReducedMotion(mq.matches));
    const onChange = (e: MediaQueryListEvent) => setReducedMotion(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    if (reducedMotion) {
      Promise.resolve().then(() => setText(strings[0] ?? ""));
      return;
    }
    if (!active || strings.length === 0) {
      Promise.resolve().then(() => setText(""));
      return;
    }

    let cancelled = false;
    let stringIndex = 0;
    let charIndex = 0;
    let deleting = false;
    let timer: ReturnType<typeof setTimeout>;

    function tick() {
      if (cancelled) return;
      const current = strings[stringIndex];

      if (!deleting) {
        charIndex++;
        setText(current.slice(0, charIndex));
        if (charIndex >= current.length) {
          deleting = true;
          timer = setTimeout(tick, PAUSE_AT_FULL_MS);
          return;
        }
        timer = setTimeout(tick, TYPE_MS);
      } else {
        charIndex--;
        setText(current.slice(0, charIndex));
        if (charIndex <= 0) {
          deleting = false;
          stringIndex = (stringIndex + 1) % strings.length;
          timer = setTimeout(tick, PAUSE_AT_EMPTY_MS);
          return;
        }
        timer = setTimeout(tick, DELETE_MS);
      }
    }

    timer = setTimeout(tick, TYPE_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // `strings` is expected to be a module-level constant from the caller
    // (Chat.tsx), stable across renders -- not included as a dep to avoid
    // restarting the whole type/delete cycle from scratch on every
    // unrelated re-render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, reducedMotion]);

  return text;
}
