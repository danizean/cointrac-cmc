import type { Metadata } from "next";
import { LogOut, MailWarning } from "lucide-react";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { Suspense, type ReactNode } from "react";
import { AppRoleShell } from "@/components/app-role-shell";
import { ResendVerificationButton } from "@/components/auth/resend-verification-button";
import { DeskSkeleton } from "@/components/ui/primitives";
import { getVerifiedServerIdentity, resolveServerPlatformRole } from "@/lib/supabase/server";

export const metadata: Metadata = {
  robots: {
    index: false,
    follow: false,
  },
};

async function AuthenticatedGate({ children }: { children: ReactNode }) {
  const { configured, user, emailVerified } = await getVerifiedServerIdentity();

  if (!configured) {
    redirect("/login?error=auth_not_configured");
  }
  if (!user) {
    redirect("/login");
  }

  if (!emailVerified) {
    return (
      <main id="content" className="mx-auto max-w-xl px-4 py-14">
        <div className="tg-panel rounded-2xl p-6 sm:p-8">
          <div className="flex items-start gap-3">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-accent/40 bg-accent/15 text-accent">
              <MailWarning className="h-5 w-5" aria-hidden="true" />
            </span>
            <div>
              <h1 className="text-lg font-bold text-foreground">Email verification required</h1>
              <p className="mt-1.5 text-sm text-muted-foreground">
                Your session is signed in as{" "}
                <span className="font-mono text-foreground">{user.email ?? "unknown"}</span>, but
                your email address has not been verified yet. Confirm your email before accessing
                CoinTrac workspace routes.
              </p>
            </div>
          </div>

          <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-5">
            {user.email ? <ResendVerificationButton email={user.email} /> : <span />}
            <form action="/auth/signout" method="post">
              <button
                type="submit"
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-border bg-card-elevated px-3.5 py-2 text-xs font-semibold text-foreground hover:border-destructive/40"
              >
                <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Sign out</span>
              </button>
            </form>
          </div>
        </div>
      </main>
    );
  }

  const path = (await headers()).get("x-pathname") ?? "";
  const platformRoleStatus = path.startsWith("/app/admin")
    ? await resolveServerPlatformRole()
    : "user";

  return (
    <AppRoleShell email={user.email ?? ""} platformRoleStatus={platformRoleStatus}>
      {children}
    </AppRoleShell>
  );
}

export default function ProtectedAppLayout({ children }: { children: ReactNode }) {
  return (
    <Suspense
      fallback={
        <div className="flex h-dvh overflow-hidden bg-background" aria-busy="true" aria-label="Loading workspace">
          <aside className="hidden w-[252px] shrink-0 flex-col border-r border-border/80 bg-card/70 lg:flex">
            <div className="flex h-16 items-center gap-2.5 border-b border-border/80 px-4">
              <div className="h-7 w-7 animate-pulse rounded-[8px] bg-primary/30" />
              <div className="h-4 w-20 animate-pulse rounded bg-muted" />
            </div>
            <div className="space-y-2.5 p-3">
              <div className="h-9 animate-pulse rounded-[10px] bg-muted/80" />
              <div className="h-9 animate-pulse rounded-[10px] bg-muted/50" />
              <div className="h-9 animate-pulse rounded-[10px] bg-muted/50" />
              <div className="h-9 animate-pulse rounded-[10px] bg-muted/40" />
            </div>
          </aside>
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="h-16 shrink-0 border-b border-border px-4 sm:px-6 lg:px-8 flex items-center justify-between">
              <div className="h-4 w-32 animate-pulse rounded bg-muted" />
              <div className="h-8 w-24 animate-pulse rounded-full bg-muted/70" />
            </div>
            <div className="h-0.5 w-full overflow-hidden bg-muted">
              <div className="ct-progress-bar h-full w-2/5 bg-primary" />
            </div>
            <main id="content" className="min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-6 lg:px-8">
              <DeskSkeleton />
            </main>
          </div>
        </div>
      }
    >
      <AuthenticatedGate>{children}</AuthenticatedGate>
    </Suspense>
  );
}
