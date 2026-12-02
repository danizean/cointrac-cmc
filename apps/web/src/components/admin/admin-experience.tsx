"use client";

import type { ReactNode } from "react";
import { AdminDataProvider } from "./admin-context";
import { AdminShell } from "./admin-shell";

export function AdminExperience({
  email,
  children,
}: {
  email: string;
  children: ReactNode;
}) {
  return (
    <AdminDataProvider>
      <AdminShell email={email}>{children}</AdminShell>
    </AdminDataProvider>
  );
}
