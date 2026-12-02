import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { sanitizeRedirectPath } from "@/lib/auth-redirect";
import { buildContentSecurityPolicy } from "@/lib/content-security-policy";
import { getSupabasePublicConfig, supabaseCookieOptions } from "@/lib/supabase/config";

function isProtectedAppPath(pathname: string): boolean {
  return pathname === "/app" || pathname.startsWith("/app/");
}

function documentNonce(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const nonce = documentNonce();
  const csp = buildContentSecurityPolicy(nonce, {
    https: request.nextUrl.protocol === "https:",
    allowEval: process.env.NODE_ENV !== "production",
  });

  const forward = () => {
    const headers = new Headers(request.headers);
    headers.set("x-nonce", nonce);
    headers.set("x-pathname", pathname);
    headers.set("content-security-policy", csp);
    const response = NextResponse.next({ request: { headers } });
    response.headers.set("Content-Security-Policy", csp);
    return response;
  };

  const seal = (response: NextResponse) => {
    response.headers.set("Content-Security-Policy", csp);
    return response;
  };

  const cfg = getSupabasePublicConfig();

  // Fail closed on protected /app/* routes if Supabase public auth config is absent
  if (!cfg) {
    if (isProtectedAppPath(pathname)) {
      const loginUrl = request.nextUrl.clone();
      loginUrl.pathname = "/login";
      loginUrl.searchParams.set("error", "auth_not_configured");
      return seal(NextResponse.redirect(loginUrl));
    }
    return forward();
  }

  let supabaseResponse = forward();

  const supabase = createServerClient(cfg.url, cfg.publishableKey, {
    cookieOptions: supabaseCookieOptions(),
    cookies: {
      getAll() {
        return request.cookies.getAll();
      },
      setAll(cookiesToSet) {
        cookiesToSet.forEach(({ name, value }) => {
          request.cookies.set(name, value);
        });
        supabaseResponse = forward();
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
    return seal(resetResponse);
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
    return seal(NextResponse.redirect(loginUrl));
  }

  return supabaseResponse;
}

export const config = {
  matcher: [
    "/((?!_next/static|_next/image|favicon.ico|api/cointrac|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)",
  ],
};
