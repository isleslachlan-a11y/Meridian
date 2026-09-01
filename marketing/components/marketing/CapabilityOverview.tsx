import type { CapabilityOverviewContent } from "@/content/demo-page";
import { EditableText } from "./PlaceholderBox";

export default function CapabilityOverview({ content }: { content: CapabilityOverviewContent }) {
  return (
    <section className="border-y border-border bg-bone">
      <div className="mx-auto max-w-5xl px-6 py-24">
        <EditableText
          as="h2"
          value={content.heading}
          className="font-display font-semibold text-3xl text-pine-950 mb-10 text-center"
        />
        <div className="grid md:grid-cols-3 gap-8">
          {content.items.map((p, i) => (
            <div key={i} className="bg-cream border border-border rounded-lg p-6 flex flex-col gap-2">
              <span
                className={`text-xs uppercase tracking-wide font-medium ${
                  p.status === "live" ? "text-pine-700" : "text-muted"
                }`}
              >
                {p.status === "live" ? "Live" : "Roadmap"}
              </span>
              <EditableText as="h3" value={p.title} className="font-display font-semibold text-lg text-pine-950" />
              <EditableText as="p" value={p.body} className="text-sm text-muted leading-relaxed" />
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
