"use client";

import Link from "next/link";

export default function AppError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <main id="content" className="mx-auto flex w-full max-w-xl flex-1 flex-col justify-center px-4 py-24">
      <p className="font-mono text-xs font-semibold uppercase tracking-[0.14em] text-link">Error</p>
      <h1 className="mt-3 text-3xl font-semibold tracking-[-0.03em] text-foreground">
        This page could not be loaded.
      </h1>
      <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
        CoinTrac hit an unexpected error while rendering this view. Try again, or return home.
      </p>
      {error.digest ? (
        <p className="mt-3 font-mono text-xs text-subtle-foreground">Reference {error.digest}</p>
      ) : null}
      <div className="mt-6 flex flex-wrap gap-3">
        <button type="button" onClick={() => reset()} className="tg-btn tg-btn-primary inline-flex">
          Try again
        </button>
        <Link href="/" className="tg-btn tg-btn-secondary inline-flex">
          Home
        </Link>
      </div>
    </main>
  );
}
