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

// The public marketing/demo content now lives at the site root, not just
// /demo -- per explicit instruction: this site must be reachable by anyone
// without ever presenting a sign-in prompt first. The previous root page
// was a bare "Sign in" placeholder with no marketing content of its own,
// which read (and functioned) like a gate in front of the real page. It
// wasn't actually auth-gated -- /demo had always been freely public -- it
// was simply the wrong page to land visitors on. Content/behaviour below
// is unchanged from the former /demo page (moved, not duplicated); see
// app/demo/page.tsx for the redirect that keeps any existing /demo links
// working.
export const metadata: Metadata = {
  title: "Meridian — Engineering intelligence for building services",
  description:
    "Clause-cited standards answers and integrated engineering calculators for building services consultancies.",
};

// Reads all copy/assets from content/demo-page.ts -- never edit copy here,
// edit that file. Renders no calls to the production /query endpoint or
// any auth check: every section below is composed entirely from the static
// content object, except DemoRequestForm's own POST to /demo-request (see
// lib/api.ts) -- both fully public, no sign-in required anywhere on this
// page.
export default function Home() {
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
