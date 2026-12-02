"use client";

import dynamic from "next/dynamic";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const PublicChrome = dynamic(() =>
  import("./public-chrome").then((mod) => mod.PublicChrome),
);

export function MarketingChrome({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const workspace = pathname === "/app" || pathname.startsWith("/app/");

  if (workspace) {
    return <div className="flex min-h-full flex-1 flex-col">{children}</div>;
  }

  return <PublicChrome>{children}</PublicChrome>;
}
