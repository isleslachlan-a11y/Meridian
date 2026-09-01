"use client";

import { useState } from "react";
import type { FormContent } from "@/content/demo-page";
import { postDemoRequest } from "@/lib/api";
import { EditableText, EditableLink } from "./PlaceholderBox";

// Phase 3: wired to POST /demo-request (a new, additive FastAPI endpoint --
// see backend/app/routers/demo_request.py). This is the ONLY network call
// this marketing page ever makes; it never touches /query (hard
// constraint #2 is about the showcase specifically, but the whole page is
// built to the same principle -- see Phase 3 sign-off notes).
export default function DemoRequestForm({ content }: { content: FormContent }) {
  const [values, setValues] = useState<Record<string, string>>({});
  // Honeypot -- deliberately separate state from `values`/content.fields:
  // this is a security mechanism, not editable page copy, so it never goes
  // through content/demo-page.ts. A real visitor never sees or fills this
  // input (see the hidden field below); backend/app/routers/demo_request.py
  // silently drops any submission where it's non-empty.
  const [website, setWebsite] = useState("");
  const [status, setStatus] = useState<"idle" | "submitting" | "submitted" | "error">("idle");
  const [errorDetail, setErrorDetail] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setStatus("submitting");
    try {
      await postDemoRequest({
        name: values.name ?? "",
        email: values.email ?? "",
        firm: values.firm ?? "",
        discipline: values.discipline ?? "",
        website,
      });
      setStatus("submitted");
    } catch (err) {
      setErrorDetail(err instanceof Error ? err.message : String(err));
      setStatus("error");
    }
  }

  const fieldClasses =
    "border border-border rounded-lg px-3 py-2.5 bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40";

  return (
    <section id="demo-form" className="mx-auto max-w-xl px-6 py-24 bg-cream">
      <EditableText
        as="h2"
        value={content.headline}
        className="font-display font-semibold text-3xl text-pine-950 mb-3 text-center"
      />
      {content.subhead && (
        <EditableText as="p" value={content.subhead} className="text-base text-muted mb-10 text-center" />
      )}

      {status === "submitted" ? (
        <p role="status" className="text-center text-pine-700 font-medium">
          <EditableText value={content.successMessage} />
        </p>
      ) : (
        <form onSubmit={handleSubmit} className="flex flex-col gap-4" aria-busy={status === "submitting"}>
          {/* Honeypot -- visually hidden (off-screen, not display:none/
              visibility:hidden, which some bots skip), aria-hidden and
              tabIndex=-1 so it's invisible to screen readers and keyboard
              navigation for real users. Deliberately not part of
              content.fields -- see the `website` state above. */}
          <div style={{ position: "absolute", left: "-9999px", top: "auto", width: 1, height: 1, overflow: "hidden" }}>
            <label htmlFor="website" aria-hidden="true">
              Website
            </label>
            <input
              id="website"
              name="website"
              type="text"
              tabIndex={-1}
              autoComplete="off"
              aria-hidden="true"
              value={website}
              onChange={(e) => setWebsite(e.target.value)}
            />
          </div>

          {content.fields.map((field) => (
            <div key={field.name} className="flex flex-col gap-1">
              <label htmlFor={field.name} className="text-sm font-medium text-ink">
                {field.label}
                {field.required && (
                  <span className="text-muted" aria-hidden="true">
                    {" "}
                    *
                  </span>
                )}
              </label>
              {field.type === "select" ? (
                <select
                  id={field.name}
                  name={field.name}
                  required={field.required}
                  value={values[field.name] ?? ""}
                  onChange={(e) => setValues((v) => ({ ...v, [field.name]: e.target.value }))}
                  className={fieldClasses}
                >
                  <option value="" disabled>
                    Select…
                  </option>
                  {(field.options ?? []).map((opt) => (
                    <option key={opt} value={opt}>
                      {opt}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  id={field.name}
                  name={field.name}
                  type={field.type}
                  required={field.required}
                  value={values[field.name] ?? ""}
                  onChange={(e) => setValues((v) => ({ ...v, [field.name]: e.target.value }))}
                  className={fieldClasses}
                />
              )}
            </div>
          ))}

          {status === "error" && (
            <p role="alert" className="text-error text-sm">
              <EditableText value={content.errorMessage} />{" "}
              <EditableLink href={content.errorContactHref} className="underline">
                {content.errorContactLabel}
              </EditableLink>{" "}
              and we&rsquo;ll sort it out. ({errorDetail})
            </p>
          )}

          <button
            type="submit"
            disabled={status === "submitting"}
            className="bg-pine-900 text-cream rounded-lg px-6 py-3 font-medium hover:bg-pine-800 transition-colors mt-2 disabled:opacity-60"
          >
            {status === "submitting" ? "Sending…" : content.submitLabel}
          </button>
        </form>
      )}
    </section>
  );
}
