import type { CredibilityContent } from "@/content/demo-page";
import { EditableText } from "./PlaceholderBox";

// Hides cleanly when there's nothing real to show yet (content.enabled === false)
// rather than rendering an empty/placeholder-only strip.
export default function CredibilityStrip({ content }: { content: CredibilityContent }) {
  if (!content.enabled) return null;
  return (
    <section className="border-y border-border bg-bone">
      <div className="mx-auto max-w-4xl px-6 py-6 flex flex-wrap items-center justify-center gap-6">
        <EditableText value={content.line} className="text-sm text-muted" />
        {content.logo && <AssetLogo value={content.logo} />}
      </div>
    </section>
  );
}

function AssetLogo({ value }: { value: string }) {
  // Kept tiny/inline rather than reusing AssetPlaceholder's full aspect-ratio
  // box -- a credibility-strip mark sits inline next to the line, it isn't a
  // block-level image slot.
  return <span className="text-xs italic text-gray-500 border border-dashed border-gray-400 px-2 py-1 rounded">{value}</span>;
}
