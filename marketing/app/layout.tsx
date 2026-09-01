import type { Metadata } from "next";
import { Cormorant, Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";

// Same three-font brand pairing as the product app (frontend/app/layout.tsx:
// Cormorant display / Inter body / JetBrains Mono technical) -- duplicated
// deliberately, not imported, per this app's "no cross-imports" constraint.
// Keep both in sync by hand if the brand pairing ever changes.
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
  description: "Engineering intelligence for building services.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${cormorant.variable} ${body.variable} ${technical.variable} h-full`}>
      <body className="min-h-full flex flex-col font-sans bg-cream text-ink antialiased">
        {children}
      </body>
    </html>
  );
}
