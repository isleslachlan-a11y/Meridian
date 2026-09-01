import type { Metadata } from "next";
import { demoPageContent } from "@/content/demo-page";
import Nav from "@/components/marketing/Nav";
import Hero from "@/components/marketing/Hero";
import CredibilityStrip from "@/components/marketing/CredibilityStrip";
import Showcase from "@/components/marketing/Showcase";
import VisionSection from "@/components/marketing/VisionSection";
import CapabilityOverview from "@/components/marketing/CapabilityOverview";
import BuiltForMarquee from "@/components/marketing/BuiltForMarquee";
import FAQSection from "@/components/marketing/FAQSection";
import CtaBand from "@/components/marketing/CtaBand";
import DemoRequestForm from "@/components/marketing/DemoRequestForm";
import Footer from "@/components/marketing/Footer";

// Relocated verbatim from frontend/app/(marketing)/demo/page.tsx (Prompt 28)
// into this standalone marketing/ app -- moved, not duplicated; the
// original route no longer exists in frontend/. The route-group layout it
// used to sit under (app/(marketing)/layout.tsx) only existed to keep
// marketing metadata/chrome from leaking into frontend/'s (app) route
// group -- with no such sibling group here, that metadata is inlined
// directly below instead.
export const metadata: Metadata = {
  title: "Meridian — Engineering intelligence for building services",
  description:
    "Clause-cited standards answers and integrated engineering calculators for building services consultancies.",
};

// Public demo/landing page. Reads all copy/assets from content/demo-page.ts
// -- never edit copy here, edit that file. Renders no calls to the
// production /query endpoint: every section below is composed entirely from
// the static content object, except DemoRequestForm's own POST to
// /demo-request (see lib/api.ts).
export default function DemoPage() {
  return (
    <>
      <Nav content={demoPageContent.nav} />
      <Hero content={demoPageContent.hero} />
      <CredibilityStrip content={demoPageContent.credibility} />
      <Showcase content={demoPageContent.showcase} />
      <VisionSection content={demoPageContent.vision} />
      <CapabilityOverview content={demoPageContent.pillars} />
      <BuiltForMarquee content={demoPageContent.builtFor} />
      <FAQSection items={demoPageContent.faq} />
      <CtaBand content={demoPageContent.ctaBand} />
      <DemoRequestForm content={demoPageContent.form} />
      <Footer content={demoPageContent.footer} />
    </>
  );
}
