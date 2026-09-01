import Link from "next/link";
import { parsePlaceholder } from "@/content/demo-page";

/**
 * Phase 1 scaffold component: renders real copy as-is once filled in, or a
 * visibly-boxed placeholder (with its spec text) while it's still a
 * [[COPY: ...]] marker in content/demo-page.ts. Every text slot on the
 * marketing page should go through this rather than being printed raw, so
 * an unfilled slot is always obvious in-page, not just in the console log.
 */
export function EditableText({
  value,
  as = "span",
  className = "",
}: {
  value: string;
  as?: "h1" | "h2" | "h3" | "p" | "span";
  className?: string;
}) {
  const placeholder = parsePlaceholder(value);
  const Tag = as;
  if (!placeholder) {
    return <Tag className={className}>{value}</Tag>;
  }
  // Deliberately drops the caller's className (brand typography/sizing) so
  // every placeholder looks uniformly neutral regardless of what real
  // content it's standing in for -- text-align/alignment still inherits
  // from the surrounding layout since those are normal CSS inheritance,
  // not part of the className being dropped here.
  return (
    <Tag className="block border border-dashed border-gray-400 bg-gray-50 text-gray-500 text-xs italic px-3 py-2 rounded font-sans">
      [{placeholder.kind}] {placeholder.spec}
    </Tag>
  );
}

/**
 * next/link's <Link> statically analyses its href under the App Router --
 * a literal "[[LINK: ...]]" placeholder string collides with Next's own
 * `[[...slug]]` optional-catch-all route syntax and throws at runtime
 * ("Dynamic href ... not supported"). Every config-supplied href must go
 * through this wrapper rather than straight into <Link href={...}>, so an
 * unfilled [[LINK: ...]] renders as inert placeholder text instead of
 * crashing the page.
 */
export function EditableLink({
  href,
  children,
  className = "",
}: {
  href: string;
  children: React.ReactNode;
  className?: string;
}) {
  const placeholder = parsePlaceholder(href);
  if (placeholder) {
    return (
      <span
        className="inline-block border border-dashed border-gray-400 bg-gray-50 text-gray-500 text-xs italic px-2 py-1 rounded font-sans"
        title={`[${placeholder.kind}] ${placeholder.spec}`}
      >
        {children} ([{placeholder.kind}] {placeholder.spec})
      </span>
    );
  }
  return (
    <Link href={href} className={className}>
      {children}
    </Link>
  );
}

/**
 * A boxed placeholder for non-text slots ([[IMAGE: ...]] / [[ASSET: ...]]) --
 * OR, once a real value is supplied (a real image path/URL, not a marker),
 * renders it as an actual <img>. Every image slot in content/demo-page.ts
 * should go through this rather than a raw <img>, so filling in a real asset
 * later is a content-file edit, not a JSX change.
 */
export function AssetPlaceholder({
  value,
  aspect = "aspect-video",
  className = "",
  alt = "",
}: {
  value: string;
  aspect?: string;
  className?: string;
  alt?: string;
}) {
  const placeholder = parsePlaceholder(value);
  if (!placeholder) {
    // Deliberately a plain <img>, not next/image: `value` is arbitrary
    // content-file data (any local path or remote URL Lachlan supplies
    // later) with no host known ahead of time, and next/image's Image
    // component throws at runtime for a remote src whose host isn't
    // pre-listed in next.config.js's images.remotePatterns -- a worse
    // failure mode here than the LCP-optimization lint warning this trades
    // away. Revisit once the actual asset source (local vs. remote/CDN) is
    // known.
    return (
      <img
        src={value}
        alt={alt}
        className={`${aspect} ${className} w-full object-cover`}
      />
    );
  }
  return (
    <div
      className={`${aspect} ${className} w-full border-2 border-dashed border-gray-400 bg-gray-50 flex items-center justify-center text-gray-500 text-sm text-center p-4 rounded-lg`}
    >
      [{placeholder.kind}] {placeholder.spec}
    </div>
  );
}
