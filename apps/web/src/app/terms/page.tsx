import type { Metadata } from "next";
import { LegalView } from "@/components/marketing/legal-view";

export const metadata: Metadata = {
  title: "Terms of Service",
  alternates: { canonical: "/terms" },
  description:
    "CoinTrac read-only market intelligence terms, CoinMarketCap data disclosures, Hidden Gem V1.2 & AI Analyst notices, rate limits, and non-advisory rules.",
};

export default function TermsPage() {
  return <LegalView kind="terms" />;
}
