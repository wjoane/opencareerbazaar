import { NextRequest, NextResponse } from "next/server";

const PROTECTED_ROUTES = [
  "/jobs",
  "/profile",
  "/matches",
  "/admin",
  "/account",
];

const SESSION_COOKIE_NAME = "ocb_session";

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;

  // Check if the current route is protected
  const isProtectedRoute = PROTECTED_ROUTES.some((route) =>
    pathname.startsWith(route),
  );

  if (isProtectedRoute) {
    // Check if session cookie exists
    const hasSession = request.cookies.has(SESSION_COOKIE_NAME);

    if (!hasSession) {
      // Redirect to sign-in with the current path as the next parameter
      const signInUrl = new URL("/auth/sign-in", request.url);
      signInUrl.searchParams.set("next", pathname);
      return NextResponse.redirect(signInUrl);
    }
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    // Match all protected routes, including modal intercepted routes at /jobs/[id]
    "/jobs/:path*",
    "/profile/:path*",
    "/matches/:path*",
    "/admin/:path*",
    "/account/:path*",
  ],
};
