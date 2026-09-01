import Image from "next/image";
import type { NavContent } from "@/content/demo-page";
import { EditableLink } from "./PlaceholderBox";

// Section 1 of the page structure spec: § wordmark left, "Log in" + primary
// demo-request CTA grouped on the right (Log in first/secondary, CTA last/
// primary). Deliberately not the (app) group's header -- no Standards
// Specialist/Calculators links here. Two separate paths, never merged:
// testers log in (invite-only, no sign-up affordance -- see /login itself),
// prospects request a demo. loginHref ("/login") is a real, already-built,
// server-side-protected route (frontend/proxy.ts), not new auth surface --
// this component only adds the entry point to it.
//
// Two styles, both real (not a placeholder swap):
//  - "transparent": no bar at all, absolutely positioned over the hero
//    (Alloovium-style). Relies on Hero's own top padding for clearance --
//    see Hero.tsx -- and on the hero's cream background giving the pine-900
//    brand/CTA enough contrast without a bar behind them.
//  - "half-bar": the pre-revision solid bg-cream sticky bar. Kept as a real
//    fallback, not removed, in case transparent reads poorly once a busy
//    hero screenshot lands.
export default function Nav({ content }: { content: NavContent }) {
  const isTransparent = content.style === "transparent";
  return (
    <header
      className={
        isTransparent
          ? "absolute top-0 inset-x-0 z-20 bg-transparent"
          : "border-b border-border bg-cream sticky top-0 z-20"
      }
    >
      <div className="mx-auto max-w-6xl px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          {/* Fixed brand asset (public/logo-mark.svg), not marketing copy --
              a missing file 404s as a plain broken image rather than
              rendering a boxed [[IMAGE: ...]] placeholder, by design. */}
          <Image src={content.logo} alt="" width={30} height={30} className="h-[30px] w-auto" priority />
          <span className="font-display font-semibold text-2xl text-pine-900">{content.brand}</span>
        </div>
        <div className="flex items-center gap-4">
          <EditableLink
            href={content.loginHref}
            className="text-sm text-pine-900 hover:underline px-2 py-2"
          >
            {content.loginLabel}
          </EditableLink>
          <EditableLink
            href={content.ctaHref}
            className="text-sm border border-pine-800 text-pine-900 rounded px-4 py-2 hover:bg-pine-900 hover:text-cream transition-colors bg-cream/70 backdrop-blur-sm"
          >
            {content.ctaLabel}
          </EditableLink>
        </div>
      </div>
    </header>
  );
}
