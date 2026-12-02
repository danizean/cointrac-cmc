"use client";

import dynamic from "next/dynamic";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { DeskSkeleton } from "@/components/ui/primitives";
import { WorkspaceShell } from "@/components/workspace/workspace-shell";
import { isAdminRoutePath } from "@/lib/admin-navigation";
import type { PlatformRoleStatus } from "@/lib/supabase/server";

const AdminExperience = dynamic(
  () => import("@/components/admin/admin-experience").then((mod) => mod.AdminExperience),
  { loading: () => <DeskSkeleton /> },
);

export function AppRoleShell({
  email,
  platformRoleStatus,
  children,
}: {
  email: string;
  platformRoleStatus: PlatformRoleStatus;
  children: ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const onAdminRoute = isAdminRoutePath(pathname);
  const isSuperAdmin = platformRoleStatus === "super_admin";

  useEffect(() => {
    if (onAdminRoute && !isSuperAdmin) {
      router.replace("/app");
    }
  }, [isSuperAdmin, onAdminRoute, router]);

  if (onAdminRoute && !isSuperAdmin) {
    return (
      <main id="content" className="mx-auto max-w-4xl px-4 py-12">
        <DeskSkeleton />
      </main>
    );
  }

  if (isSuperAdmin && onAdminRoute) {
    return (
      <AdminExperience email={email}>{children}</AdminExperience>
    );
  }

  return (
    <WorkspaceShell email={email} showAdminLink={isSuperAdmin}>
      {children}
    </WorkspaceShell>
  );
}
