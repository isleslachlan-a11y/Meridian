import type { CtaBandContent } from "@/content/demo-page";
import { EditableText, EditableLink } from "./PlaceholderBox";

export default function CtaBand({ content }: { content: CtaBandContent }) {
  return (
    <section className="border-y border-border bg-pine-950">
      <div className="mx-auto max-w-3xl px-6 py-16 text-center flex flex-col items-center gap-6">
        <EditableText as="h2" value={content.headline} className="font-display font-semibold text-3xl text-cream" />
        {content.subhead && (
          <EditableText as="p" value={content.subhead} className="text-base text-cream/80 -mt-2" />
        )}
        <EditableLink
          href={content.ctaHref}
          className="bg-cream text-pine-950 rounded-lg px-6 py-3 font-medium hover:bg-bone transition-colors"
        >
          {content.ctaLabel}
        </EditableLink>
      </div>
    </section>
  );
}
