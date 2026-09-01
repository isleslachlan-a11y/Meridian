import type { HeroContent } from "@/content/demo-page";
import { EditableText, EditableLink, AssetPlaceholder } from "./PlaceholderBox";

// Split layout: product screenshot beside the headline/subhead, not plain
// centred text and not a video (per the resolved layout decision) -- this is
// meant to read as "there's a real product" as soon as the page loads.
// py-24/py-28 top padding gives a transparent-style Nav (see Nav.tsx, which
// is absolutely positioned and takes no layout space of its own) enough
// clearance that the headline never sits under the nav bar.
export default function Hero({ content }: { content: HeroContent }) {
  return (
    <section className="mx-auto max-w-6xl px-6 pt-24 pb-16 sm:pt-28 sm:pb-24 bg-cream">
      <div className="flex flex-col md:flex-row items-center gap-10 md:gap-14">
        <div className="flex flex-col items-start text-left gap-7 md:w-1/2">
          <EditableText
            as="h1"
            value={content.headline}
            className="font-display font-semibold text-3xl sm:text-5xl text-pine-950 leading-tight"
          />
          <EditableText as="p" value={content.subhead} className="text-base sm:text-lg text-muted max-w-xl" />
          <div className="flex flex-wrap items-center gap-4 sm:gap-6 mt-2">
            <EditableLink
              href={content.primaryCtaHref}
              className="bg-pine-900 text-cream rounded-lg px-6 py-3 font-medium hover:bg-pine-800 transition-colors"
            >
              {content.primaryCtaLabel}
            </EditableLink>
            <EditableLink href={content.secondaryLinkHref} className="text-sm underline text-muted hover:text-pine-800">
              {content.secondaryLinkLabel}
            </EditableLink>
          </div>
        </div>
        <div className="md:w-1/2 w-full">
          <AssetPlaceholder
            value={content.image}
            aspect="aspect-[4/3]"
            className="rounded-xl shadow-sm"
            alt="Meridian Standards Specialist — a cited answer with the source clause open beside it"
          />
        </div>
      </div>
    </section>
  );
}
