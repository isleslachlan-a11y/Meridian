/**
 * Centralised, editable content for the /demo marketing page (Prompt 28).
 *
 * Relocated here from frontend/content/demo-page.ts into this standalone
 * marketing/ app (own deploy target, own dependency tree -- see this app's
 * scaffold prompt) -- moved, not duplicated; the original no longer exists
 * in frontend/. Only change made as part of the move: nav.loginHref below
 * is now the absolute https://app.meridian.engineer/login, since this app
 * has no /login route of its own (frontend/ did). Everything else is
 * unchanged from the original.
 *
 * Edit THIS FILE, not the components under components/marketing/ -- every
 * section component reads its copy/assets from here so Lachlan never needs
 * to touch JSX to update wording.
 *
 * ---------------------------------------------------------------------------
 * Phase 2 revision -- real copy incorporated (revised draft, see chat).
 * ---------------------------------------------------------------------------
 * Vision statements, capability pillars, FAQ, footer descriptor, and most
 * headlines/subheads below are now REAL, approved copy -- not placeholders.
 * What remains unfilled (STILL a [[KIND: ...]] marker a component will
 * render as a visible dashed-border box):
 *
 *   - hero.image                          product screenshot
 *   - showcase.exchanges[0].answer        cited answer text (capture from the
 *                                         live tool -- the calculation half of
 *                                         this same exchange IS already filled
 *                                         in below, reusing the Prompt 24/27
 *                                         verified carpark numbers)
 *   - showcase.exchanges[1] (whole)       second exchange, entirely uncaptured
 *   - faq[3].link                         data & security policy URL
 *   - footer.links.linkedin/terms/privacy
 *
 * form.destination is NOT a placeholder here (unlike the draft) -- the real
 * endpoint already exists and is wired: DemoRequestForm.tsx calls
 * postDemoRequest() in lib/api.ts, which POSTs to `${API_BASE}/demo-request`
 * (backend/app/routers/demo_request.py). Nothing left to fill there.
 *
 * A NOTE ON showcase.exchanges[1] (TMV / AS 3500.4 -> PCA B2D5): the draft
 * suggests this as "(also verified)". Domain-verified against the PDFs, yes
 * (see meridian/CLAUDE.md "Critical constants") -- but the LIVE pipeline is
 * not: evals/golden_set.jsonl case S5 is status="known_gap" as of the last
 * recorded eval run -- answer_fast_path() does not reliably surface PCA B2D5
 * for this natural query phrasing (a retrieval-ranking gap, not a content
 * gap). Capturing this exact example from the live tool today risks an
 * incomplete/incorrect showcase answer. Recommend either waiting until S5 is
 * promoted to baseline_pass, or choosing a different verified example.
 *
 *   [[COPY: ...]]   text Lachlan writes/approves
 *   [[IMAGE: ...]]  photography/graphics (rendered as a labelled box)
 *   [[ASSET: ...]]  screen recording / Lottie / GIF (showcase alt to scripted)
 *   [[DEMO: ...]]   the showcase script -- question, answer, citations, calc
 *   [[LINK: ...]]   external links (LinkedIn, terms, privacy, security policy)
 *
 * Run `logUnfilledPlaceholders(demoPageContent)` (called automatically in
 * dev, see bottom of this file) to print every unfilled slot to the console.
 * ---------------------------------------------------------------------------
 */

export type PlaceholderKind = "COPY" | "IMAGE" | "ASSET" | "DEMO" | "LINK";

const PLACEHOLDER_RE = /^\[\[(COPY|IMAGE|ASSET|DEMO|LINK):\s*([\s\S]*)\]\]$/;

export function isPlaceholder(value: string): boolean {
  return PLACEHOLDER_RE.test(value);
}

export function parsePlaceholder(value: string): { kind: PlaceholderKind; spec: string } | null {
  const match = PLACEHOLDER_RE.exec(value);
  if (!match) return null;
  return { kind: match[1] as PlaceholderKind, spec: match[2] };
}

export interface NavContent {
  brand: string;
  // Local file under public/ -- see Nav.tsx, rendered via next/image at a
  // fixed small height beside `brand`. Not a [[IMAGE: ...]] placeholder
  // marker: this is a fixed brand asset, not fillable marketing copy, so a
  // missing file fails loud as a broken <img> rather than a boxed
  // placeholder (see PlaceholderBox.tsx's AssetPlaceholder for why that
  // component is for content-slot images, not this).
  logo: string;
  ctaLabel: string;
  ctaHref: string;
  // "transparent": no bar, sits over the hero (Alloovium-style). "half-bar":
  // solid bg-cream sticky bar (Kinso-style, the pre-revision default) --
  // kept as a real fallback, not removed, in case transparent reads poorly
  // once the hero screenshot lands.
  style: "transparent" | "half-bar";
  // Invite-only tester login (separate from the public "Request a demo"
  // CTA -- testers log in, prospects request a demo, never the same path).
  // loginHref points at the real, already-built /login page (Supabase
  // email+password, no sign-up affordance) -- not a placeholder, nothing
  // to fill in here. Absolute cross-app URL, not "/login" -- this app has
  // no /login route of its own (relocated from frontend/, which did; fixed
  // as part of the relocation, see marketing's own scaffold notes).
  loginLabel: string;
  loginHref: string;
}

export interface HeroContent {
  headline: string;
  subhead: string;
  primaryCtaLabel: string;
  primaryCtaHref: string;
  secondaryLinkLabel: string;
  secondaryLinkHref: string; // in-page anchor, e.g. "#showcase"
  image: string; // [[IMAGE: ...]] until supplied -- split layout, text beside this
}

export interface CredibilityContent {
  enabled: boolean; // false hides the section cleanly when there's nothing to show yet
  line: string;
  logo?: string; // [[IMAGE: ...]] slot, optional
}

export interface ShowcaseCitation {
  clauseRef: string; // e.g. "AS/NZS 3500.1:2021 Cl. 3.3.2"
}

export interface ShowcaseCalcField {
  label: string;
  value: string;
}

export interface ShowcaseCalc {
  title: string;
  clauseRef: string;
  inputs: ShowcaseCalcField[];
  results: ShowcaseCalcField[];
}

export interface ShowcaseExchange {
  user: string;
  answer: string;
  citations?: ShowcaseCitation[];
  // Optional -- not every exchange has an attached calculation (e.g. a pure
  // clause lookup). When present, rendered as a structured calc card
  // (matches components/workspace/CalculatorCard.tsx in the real product),
  // not a plain sentence -- this is deliberately richer than the flat
  // `calculation: string` shape in the draft, since a structured card is
  // what actually sells "this is the real product" and the verified data
  // for exchange 1 already exists in this exact shape.
  calc?: ShowcaseCalc;
}

export interface ShowcaseContent {
  heading: string;
  subhead: string;
  behaviour: {
    startOnScroll: boolean; // begin the sequence only once scrolled into view
    loop: boolean; // false = play through all exchanges once and stop
  };
  exchanges: ShowcaseExchange[];
}

export interface VisionStatement {
  number: "01" | "02" | "03";
  title: string;
  body: string;
}

export interface VisionContent {
  heading: string;
  statements: VisionStatement[];
}

export interface CapabilityPillar {
  title: string;
  body: string;
  status: "live" | "roadmap";
}

export interface CapabilityOverviewContent {
  heading: string;
  items: CapabilityPillar[];
}

export interface FaqLink {
  label: string;
  href: string;
}

export interface FaqItem {
  question: string;
  answer: string;
  link?: FaqLink; // rendered as a separate inline link after the answer --
  // never embed a [[LINK: ...]] marker inside `answer` itself: EditableText's
  // placeholder regex only matches a value that IS entirely a placeholder,
  // so a marker glued onto the end of a real sentence would render as
  // literal, unstyled "[[LINK: ...]]" text instead of a boxed placeholder.
  // Optional discrete example-tag row, rendered below `answer` (see
  // FAQSection.tsx). Kept as its own array rather than folded into the
  // prose so it's a one-line delete if the "show concrete standards" call
  // ever gets reversed, instead of a copy edit.
  exampleTags?: string[];
}

export interface CtaBandContent {
  headline: string;
  subhead?: string;
  ctaLabel: string;
  ctaHref: string;
}

export interface FormFieldContent {
  name: string;
  label: string;
  type: "text" | "email" | "select";
  required: boolean;
  options?: string[]; // for select fields -- plain engineering-discipline labels, not branded copy, so filled with real defaults rather than a [[COPY: ...]] placeholder
}

export interface FormContent {
  headline: string;
  subhead?: string;
  fields: FormFieldContent[];
  submitLabel: string;
  successMessage: string;
  errorMessage: string;
  errorContactLabel: string; // link text, e.g. "Email us"
  errorContactHref: string; // see note on FaqItem.link -- same reason this is split out
  submitEndpoint: string; // e.g. "/demo-request" -- relative to API_BASE. Already wired
  // for real in lib/api.ts's postDemoRequest(); this field documents the
  // contract rather than driving it directly.
}

export interface FooterContent {
  brand: string;
  descriptor: string;
  linkedinHref: string;
  termsHref: string;
  privacyHref: string;
  copyright: string;
}

export interface DemoPageContent {
  nav: NavContent;
  hero: HeroContent;
  credibility: CredibilityContent;
  showcase: ShowcaseContent;
  vision: VisionContent;
  pillars: CapabilityOverviewContent;
  builtFor: {
    heading: string;
    roles: string[];
  };
  faq: FaqItem[];
  ctaBand: CtaBandContent;
  form: FormContent;
  footer: FooterContent;
}

export const demoPageContent: DemoPageContent = {
  nav: {
    brand: "Meridian",
    logo: "/logo-mark.svg",
    ctaLabel: "Request a demo",
    ctaHref: "#demo-form",
    style: "transparent",
    loginLabel: "Log in",
    loginHref: "https://app.meridian.engineer/login",
  },

  hero: {
    headline: "The new standard for engineering design.",
    subhead:
      "One place for your standards, calculators, and past project knowledge. " +
      "No more digging through folders. No more chasing colleagues for an answer. " +
      "No more decades of experience walking out the door when a senior engineer leaves.",
    primaryCtaLabel: "Request a demo",
    primaryCtaHref: "#demo-form",
    secondaryLinkLabel: "See Meridian at work ↓",
    secondaryLinkHref: "#showcase",
    image:
      "[[IMAGE: hero — clean, cropped screenshot of the Standards Specialist: a cited answer " +
      "with the clause open in the PDF viewer beside it, on a cream ground. This is what sells " +
      "the 'real product' impression; make it the sharpest asset on the page.]]",
  },

  credibility: {
    enabled: true,
    line: "Built by engineers, for engineers.",
    // logo: "[[IMAGE: optional — AIRAH QLD / affiliation marks, or omit]]",
  },

  showcase: {
    heading: "Meridian at work",
    subhead: "Ask in plain English. Get the exact clause — and the calculation to back it.",
    behaviour: {
      startOnScroll: true,
      loop: false,
    },
    exchanges: [
      // ---------------------------------------------------------------
      // Exchange 1 -- carpark ventilation. `calc` below is REAL, not a
      // placeholder: it's the exact Prompt 24/27-verified data already in
      // this file prior to this revision (AS 1668.2-2012 Cl 4.4.3 simple
      // method, n1=30/floor_area=900m²/residential -> 400 x 30 x 0.3 =
      // 3,600 L/s; re-confirmed byte-identical between the FastAPI endpoint
      // and a direct in-process call in
      // scripts/_prompt27_phase3_calculator_parity.py). `answer` (the cited
      // prose response) is NOT verified anywhere in this codebase and is
      // left as a capture placeholder per the correctness gate -- do not
      // hand-author it.
      // ---------------------------------------------------------------
      {
        user: "What mechanical ventilation rate do I need for a 30-space basement car park?",
        answer:
          "[[DEMO: capture the real cited answer from the tool — expected: AS 1668.2-2012 " +
          "Cl 4.4.3 simple method (enclosed carpark, ≤40 spaces, no special-vehicle population, " +
          "no attendant parking). Show the clause in the PDF viewer.]]",
        calc: {
          title: "AS 1668.2 Carpark Ventilation — Simple Method",
          clauseRef: "AS 1668.2-2012 Cl. 4.4.3",
          inputs: [
            { label: "Parking spaces (n1)", value: "30" },
            { label: "Floor area", value: "900 m²" },
            { label: "Usage category", value: "Residential (P = 0.3)" },
          ],
          results: [
            { label: "Governing option", value: "(a) 400 × n1 × P" },
            { label: "Required airflow rate", value: "3,600 L/s" },
          ],
        },
      },
      // ---------------------------------------------------------------
      // Exchange 2 -- entirely uncaptured. See the file-level note above on
      // why the TMV/PCA B2D5 example specifically may not be safely
      // capturable from the live tool today (evals/golden_set.jsonl S5).
      // ---------------------------------------------------------------
      {
        user:
          "[[DEMO: second exchange — a different discipline for range, e.g. a heated-water/" +
          "TMV outlet-temperature question that resolves to PCA B2D5 via AS 3500.4 (also verified " +
          "against the PDF — but see the file-level note above on S5's live-retrieval gap before " +
          "using this exact example). Keep it short.]]",
        answer: "[[DEMO: capture cited answer from the tool.]]",
      },
      // ---------------------------------------------------------------
      // Exchange 3 (optional, per the draft's "2-3 exchanges" allowance) --
      // added here rather than dropped: this is the ONE exchange that was
      // already fully real, verified, and self-consistent (question,
      // answer, and citation all correctly matched) before this revision.
      // Remove if you'd rather stay at 2 exchanges once 1/2 are captured --
      // it's additive, not load-bearing.
      // ---------------------------------------------------------------
      {
        user: "What is the minimum residual pressure required at the furthest fixture under AS 3500.1?",
        answer:
          "The minimum working pressure at the furthest or most disadvantaged fixture or outlet " +
          "shall be not less than 50 kPa (5 m head), at the flow rate specified in Table 3.2.1.",
        citations: [{ clauseRef: "AS/NZS 3500.1:2021 Cl. 3.3.2" }],
      },
    ],
  },

  vision: {
    heading: "How it works",
    statements: [
      {
        number: "01",
        title: "The clause you need, in seconds",
        body:
          "Stop combing through hundreds of pages for the one clause you know is in there " +
          "somewhere. Ask in plain English and get the exact wording — cited to the source.",
      },
      {
        number: "02",
        title: "Your knowledge stays put",
        body:
          "When a senior engineer leaves, twenty years of judgement shouldn't leave with them. " +
          "Meridian keeps your firm's hard-won knowledge where the whole team can reach it.",
      },
      {
        number: "03",
        title: "Bridging the experience gap",
        body:
          "Good engineers are hard to find and harder to train. Give your graduates the same " +
          "knowledge your principals rely on — from their first week.",
      },
    ],
  },

  pillars: {
    heading: "Where we're at",
    items: [
      {
        status: "live",
        title: "Standards checker",
        body:
          "Search any standard, design guide, or company note in plain English — and get the " +
          "exact clause, cited and shown in the source document, in seconds.",
      },
      {
        status: "live",
        title: "Calculation hub",
        body:
          "Run your design calculations in one place, with inputs and assumptions captured, and " +
          "export a tailored report you can drop straight into a submission.",
      },
      {
        status: "roadmap", // render a visible "Coming" tag — do not imply it's live
        title: "Knowledge Hub",
        body:
          "Your drawings and past project decisions, captured and searchable — so the reasoning " +
          "behind a design never lives in just one person's head.",
      },
    ],
  },

  builtFor: {
    heading: "Built by an engineer, for engineering firms.",
    roles: [
      "Hydraulic & mechanical engineers",
      "Graduates finding their feet",
      "Principals & directors whose experience is the firm's real asset",
      "Small-to-mid consultancies without a dedicated library",
    ],
  },

  faq: [
    {
      question: "What standards and guides does it work with?",
      answer:
        "You own the document, we index it. Meridian works across any discipline's standards, " +
        "codes, and design guides — point it at what your firm actually works from, including " +
        "your own company notes and past project knowledge, and it becomes searchable with " +
        "exact citations.",
      // Concrete examples of what's indexed in THIS demo, not a claim that
      // every vertical below is already covered as a corpus (see
      // meridian/CLAUDE.md "Multi-Tenancy & Corpus Architecture" — BSE is
      // currently the only populated corpus). Delete this array entirely to
      // drop the example row without touching `answer`'s copy.
      exampleTags: ["AS 1668.2", "AS/NZS 3500", "NCC", "AIRAH Technical Handbook"],
    },
    {
      question: "How do I know it isn't making things up?",
      answer:
        "Every clause Meridian cites is shown to you in the source document, in a PDF viewer " +
        "beside the answer. You read the exact wording in the real standard — you never take " +
        "the tool's word for it.",
    },
    {
      question: "Do we have to change how we work?",
      answer:
        "No. Ask questions the way you'd ask a colleague. Meridian fits around your standards " +
        "and your process, not the other way around.",
    },
    {
      question: "Is my data secure?",
      answer:
        "Meridian follows a strict data and security policy, and your documents and project " +
        "data stay yours.",
      link: { label: "Data & security policy", href: "[[LINK: data & security policy]]" },
    },
    {
      question: "Where is Meridian based?",
      answer: "Built and hosted in Australia, with UK expansion coming as we follow our customers.",
    },
  ],

  ctaBand: {
    headline: "Your knowledge. One place. Superior design outcomes.",
    subhead: "One click away.",
    ctaLabel: "Request a demo",
    ctaHref: "#demo-form",
  },

  form: {
    headline: "See Meridian on your standards",
    subhead: "Tell us what your firm works from and we'll tailor the demo to your standards.",
    fields: [
      { name: "name", label: "Name", type: "text", required: true },
      { name: "email", label: "Work email", type: "email", required: true },
      { name: "firm", label: "Firm", type: "text", required: true },
      {
        name: "discipline",
        label: "Discipline",
        type: "select",
        required: true,
        options: ["Hydraulic", "Mechanical", "Both", "Other"],
      },
    ],
    submitLabel: "Request a demo",
    successMessage: "Thanks — we'll be in touch to set up a time.",
    errorMessage: "Something went wrong.",
    errorContactLabel: "Email us",
    errorContactHref: "[[LINK: contact email]]",
    submitEndpoint: "/demo-request",
  },

  footer: {
    brand: "§ Meridian",
    descriptor: "Engineering intelligence for building-services firms. Made in Australia.",
    linkedinHref: "[[LINK: LinkedIn]]",
    termsHref: "[[LINK: Terms]]",
    privacyHref: "[[LINK: Privacy]]",
    copyright: "© 2026 Meridian",
  },
};

/** Walks the content tree and returns every unfilled placeholder, with a
 * dotted path so it's easy to find in this file. */
export function findUnfilledPlaceholders(node: unknown, path = "demoPageContent"): string[] {
  const found: string[] = [];
  if (typeof node === "string") {
    if (isPlaceholder(node)) found.push(`${path} = ${node}`);
    return found;
  }
  if (Array.isArray(node)) {
    node.forEach((item, i) => found.push(...findUnfilledPlaceholders(item, `${path}[${i}]`)));
    return found;
  }
  if (node && typeof node === "object") {
    for (const [key, value] of Object.entries(node)) {
      found.push(...findUnfilledPlaceholders(value, `${path}.${key}`));
    }
  }
  return found;
}

export function logUnfilledPlaceholders(content: DemoPageContent): void {
  const unfilled = findUnfilledPlaceholders(content);
  console.warn(
    `[demo-page.ts] ${unfilled.length} unfilled placeholder(s):\n` +
      unfilled.map((p, i) => `  ${i + 1}. ${p}`).join("\n"),
  );
}

if (process.env.NODE_ENV !== "production") {
  logUnfilledPlaceholders(demoPageContent);
}
