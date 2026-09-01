import type { VisionContent } from "@/content/demo-page";
import { EditableText } from "./PlaceholderBox";

// Top padding is halved (pt-12, not the standard pt-24) because this section
// immediately follows Showcase on the same bg-cream with no border between
// them -- see app/globals.css's --section-spacing note. Bottom stays the
// full pb-24 since CapabilityOverview after it changes background/border,
// where the full rhythm reads as deliberate, not doubled.
export default function VisionSection({ content }: { content: VisionContent }) {
  return (
    <section className="mx-auto max-w-5xl px-6 pt-12 pb-24 bg-cream">
      <EditableText
        as="h2"
        value={content.heading}
        className="font-display font-semibold text-3xl text-pine-950 mb-10 text-center"
      />
      <div className="grid md:grid-cols-3 gap-10">
        {content.statements.map((s) => (
          <div key={s.number} className="flex flex-col gap-3">
            <span className="font-display text-4xl font-semibold text-pine-700/40">{s.number}</span>
            <EditableText as="h3" value={s.title} className="font-display text-xl font-semibold text-pine-950" />
            <EditableText as="p" value={s.body} className="text-sm text-muted leading-relaxed" />
          </div>
        ))}
      </div>
    </section>
  );
}
