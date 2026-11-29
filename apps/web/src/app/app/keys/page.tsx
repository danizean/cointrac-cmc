import type { Metadata } from "next";
import { Suspense } from "react";
import { DeskSkeleton } from "@/components/ui/primitives";
import { KeysConsole } from "@/components/workspace/keys-console";

export const metadata: Metadata = {
  title: "API Keys",
  description: "Manage personal CoinTrac API keys for MCP and REST integrations.",
};

export default function AppKeysPage() {
  return (
    <Suspense fallback={<DeskSkeleton />}>
      <KeysConsole />
    </Suspense>
  );
}
