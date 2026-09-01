import type { FaqItem } from "@/content/demo-page";
import { EditableText, EditableLink } from "./PlaceholderBox";

// Native <details>/<summary> -- keyboard-navigable and screen-reader
// friendly with zero JS (hard constraint #5).
export default function FAQSection({ items }: { items: FaqItem[] }) {
  return (
    <section className="mx-auto max-w-3xl px-6 py-24 bg-cream">
      <h2 className="font-display font-semibold text-3xl text-pine-950 mb-10 text-center">FAQ</h2>
      <div className="flex flex-col divide-y divide-border border-t border-b border-border">
        {items.map((item, i) => (
          <details key={i} className="group py-4">
            <summary className="flex items-center justify-between gap-4 cursor-pointer list-none font-medium text-ink">
              <EditableText as="span" value={item.question} />
              <span
                aria-hidden="true"
                className="text-pine-700 transition-transform group-open:rotate-45 text-xl leading-none shrink-0"
              >
                +
              </span>
            </summary>
            <EditableText as="p" value={item.answer} className="text-sm text-muted leading-relaxed mt-3" />
            {item.exampleTags && item.exampleTags.length > 0 && (
              <div className="flex flex-wrap gap-2 mt-3">
                {item.exampleTags.map((tag, ti) => (
                  <span
                    key={ti}
                    className="text-xs border border-border bg-bone rounded-full px-3 py-1 text-muted"
                  >
                    {tag}
                  </span>
                ))}
              </div>
            )}
            {item.link && (
              <p className="mt-2">
                <EditableLink href={item.link.href} className="text-sm underline text-pine-700 hover:text-pine-900">
                  {item.link.label}
                </EditableLink>
              </p>
            )}
          </details>
        ))}
      </div>
    </section>
  );
}
