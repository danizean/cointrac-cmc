import type { Metadata } from "next";
import { Suspense } from "react";
import { DeskSkeleton } from "@/components/ui/primitives";
import { ConnectionsConsole } from "@/components/workspace/connections-console";

export const metadata: Metadata = {
  title: "MCP Connections",
  description: "Connect AI clients and MCP applications to CoinTrac.",
};

export default function AppConnectionsPage() {
  return (
    <Suspense fallback={<DeskSkeleton />}>
      <ConnectionsConsole />
    </Suspense>
  );
}
