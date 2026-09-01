import type { FooterContent } from "@/content/demo-page";
import { EditableText, EditableLink } from "./PlaceholderBox";

export default function Footer({ content }: { content: FooterContent }) {
  return (
    <footer className="border-t border-border bg-cream">
      <div className="mx-auto max-w-5xl px-6 py-10 flex flex-col md:flex-row items-center justify-between gap-4">
        <div>
          <span className="font-display font-semibold text-lg text-pine-900">{content.brand}</span>
          <EditableText as="p" value={content.descriptor} className="text-sm text-muted mt-1" />
        </div>
        <nav className="flex gap-4 text-sm text-muted">
          <EditableLink href={content.linkedinHref}>LinkedIn</EditableLink>
          <EditableLink href={content.termsHref}>Terms</EditableLink>
          <EditableLink href={content.privacyHref}>Privacy</EditableLink>
        </nav>
      </div>
      <div className="mx-auto max-w-5xl px-6 pb-6 text-xs text-muted">{content.copyright}</div>
    </footer>
  );
}
