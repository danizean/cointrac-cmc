import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Page not found",
  robots: { index: false, follow: false },
};

export default function NotFound() {
  return (
    <main id="content" className="mx-auto flex w-full max-w-xl flex-1 flex-col justify-center px-4 py-24">
      <p className="font-mono text-xs font-semibold uppercase tracking-[0.14em] text-link">404</p>
      <h1 className="mt-3 text-3xl font-semibold tracking-[-0.03em] text-foreground">
        This page is not on CoinTrac.
      </h1>
      <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
        The address may be outdated. Product, docs, and the playground are still available.
      </p>
      <div className="mt-6 flex flex-wrap gap-3">
        <Link href="/" className="tg-btn tg-btn-primary inline-flex">
          Home
        </Link>
        <Link href="/docs" className="tg-btn tg-btn-secondary inline-flex">
          API docs
        </Link>
        <Link href="/playground" className="tg-btn tg-btn-secondary inline-flex">
          Playground
        </Link>
      </div>
    </main>
  );
}
