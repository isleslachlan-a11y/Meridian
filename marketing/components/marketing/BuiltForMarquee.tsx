import type { DemoPageContent } from "@/content/demo-page";
import { EditableText } from "./PlaceholderBox";

// Phase 2: scrolling marquee (see .marquee-track in globals.css). The list
// is rendered twice back-to-back so the loop seam is invisible; paused on
// hover/focus; falls back to a static (non-scrolling) row under
// prefers-reduced-motion.
export default function BuiltForMarquee({ content }: { content: DemoPageContent["builtFor"] }) {
  const { heading, roles } = content;
  return (
    <section className="py-16 bg-cream">
      <EditableText
        as="p"
        value={heading}
        className="text-sm uppercase tracking-wide text-pine-700 font-medium mb-6 text-center"
      />
      <div className="overflow-hidden">
        <ul className="marquee-track flex gap-3 w-max list-none">
          {roles.map((item, i) => (
            <li key={`a${i}`}>
              <EditableText
                value={item}
                className="text-sm border border-border bg-bone rounded-full px-4 py-1.5 whitespace-nowrap text-ink"
              />
            </li>
          ))}
          {/* Duplicate set for the seamless loop -- hidden from assistive tech so roles/firm types aren't announced twice. */}
          {roles.map((item, i) => (
            <li key={`b${i}`} aria-hidden="true">
              <EditableText
                value={item}
                className="text-sm border border-border bg-bone rounded-full px-4 py-1.5 whitespace-nowrap text-ink"
              />
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
