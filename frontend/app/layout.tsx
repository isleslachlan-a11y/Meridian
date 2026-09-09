import type { Metadata } from "next";
import { Cormorant, Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";
import { PRE_HYDRATION_THEME_SCRIPT } from "@/lib/theme";

// Titles: Cormorant Semibold 600 headings / Regular 400 body (per brand spec).
const cormorant = Cormorant({
  variable: "--font-cormorant",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
});

const body = Inter({
  variable: "--font-body",
  subsets: ["latin"],
});

const technical = JetBrains_Mono({
  variable: "--font-technical",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Meridian",
  description: "Discipline-specialist AI assistant for building services engineers.",
};

// Intentionally minimal -- just html/body/fonts. The chat-app header/nav
// lives in app/(app)/layout.tsx and the marketing nav lives in
// app/(marketing)/layout.tsx, so neither route group's chrome leaks into
// the other (see CLAUDE.md "Prompt 28" note).
export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${cormorant.variable} ${body.variable} ${technical.variable} h-full`}
      // data-theme is deliberately set only by the inline script below, after
      // SSR and before hydration -- React will always see a mismatch between
      // its own server-rendered (theme-less) markup and what's already in the
      // DOM by the time it hydrates. That's the intended flash-prevention
      // trick, not a bug; suppress the warning it would otherwise print.
      suppressHydrationWarning
    >
      <head>
        {/* Sets data-theme before hydration/paint -- deliberately NOT a
            useEffect, which would paint light-then-flash-to-dark on every
            load for a dark-preferring user. See lib/theme.ts. */}
        <script dangerouslySetInnerHTML={{ __html: PRE_HYDRATION_THEME_SCRIPT }} />
      </head>
      <body className="min-h-full flex flex-col font-sans bg-surface text-text-primary antialiased">
        {children}
      </body>
    </html>
  );
}
