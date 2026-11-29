import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { sanitizeRedirectPath } from "@/lib/auth-redirect";
import { getSupabasePublicConfig } from "@/lib/supabase/config";

function isProtectedAppPath(pathname: string): boolean {
  return pathname === "/app" || pathname.startsWith("/app/");
}

export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const cfg = getSupabasePublicConfig();

  // Fail closed on protected /app/* routes if Supabase public auth config is absent
  if (!cfg) {
    if (isProtectedAppPath(pathname)) {
      const loginUrl = request.nextUrl.clone();
      loginUrl.pathname = "/login";
      loginUrl.searchParams.set("error", "auth_not_configured");
      return NextResponse.redirect(loginUrl);
    }
    return NextResponse.next({ request });
  }

  let supabaseResponse = NextResponse.next({ request });

  const supabase = createServerClient(cfg.url, cfg.publishableKey, {
    cookies: {
      getAll() {
        return request.cookies.getAll();
      },
      setAll(cookiesToSet) {
        cookiesToSet.forEach(({ name, value }) => {
          request.cookies.set(name, value);
        });
        supabaseResponse = NextResponse.next({ request });
        cookiesToSet.forEach(({ name, value, options }) => {
          supabaseResponse.cookies.set(name, value, options);
        });
      },
    },
  });

  // Always validate against Supabase Auth via getUser() (never getSession())
  const {
    data: { user },
  } = await supabase.auth.getUser();

  if (request.cookies.get("ct_recovery")?.value === "1" && user && isProtectedAppPath(pathname)) {
    const resetUrl = request.nextUrl.clone();
    resetUrl.pathname = "/reset-password";
    resetUrl.search = "";
    resetUrl.searchParams.set("mode", "update");
    const resetResponse = NextResponse.redirect(resetUrl);
    supabaseResponse.cookies.getAll().forEach((cookie) => {
      resetResponse.cookies.set(cookie);
    });
    return resetResponse;
  }

  if ((!user || !user.email_confirmed_at) && isProtectedAppPath(pathname)) {
    const loginUrl = request.nextUrl.clone();
    loginUrl.pathname = "/login";
    loginUrl.search = "";
    if (user && !user.email_confirmed_at) {
      loginUrl.searchParams.set("error", "email_not_confirmed");
    } else {
      const safeNext = sanitizeRedirectPath(`${pathname}${search}`, "/app");
      loginUrl.searchParams.set("next", safeNext);
    }
    return NextResponse.redirect(loginUrl);
  }

  return supabaseResponse;
}

export const config = {
  matcher: [
    "/((?!_next/static|_next/image|favicon.ico|api/cointrac|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)",
  ],
};
