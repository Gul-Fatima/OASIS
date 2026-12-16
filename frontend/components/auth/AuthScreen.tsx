import Link from "next/link";
import type { ReactNode } from "react";

export function AuthScreen({
  title,
  subtitle,
  children,
  footer,
}: {
  title: string;
  subtitle: string;
  children: ReactNode;
  footer: ReactNode;
}) {
  return (
    <main className="min-h-screen bg-[#F7F7FC] text-[#20252C]">
      <header className="border-b border-[#E8E7F0] bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-4">
          <Link href="/" className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#E3F2E8] text-[#176B48]">
              <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M20 4c-8 0-14 3-14 10a6 6 0 0 0 6 6c7 0 8-8 8-16Z" />
                <path d="M4 20c3-5 6-8 11-11" />
              </svg>
            </span>
            <span className="text-lg font-semibold tracking-tight">OASIS</span>
          </Link>
          <Link href="/" className="text-sm font-medium text-[#45495A] hover:text-[#20252C]">
            Back to home
          </Link>
        </div>
      </header>

      <div className="mx-auto flex max-w-lg flex-col px-6 py-12 sm:py-16">
        <p className="text-xs font-semibold uppercase tracking-wider text-[#28754F]">Account</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-2 text-sm leading-6 text-[#737786]">{subtitle}</p>
        <div className="mt-8 rounded-2xl border border-[#E5E3EF] bg-white p-6 shadow-sm sm:p-8">
          {children}
        </div>
        <p className="mt-6 text-sm text-[#737786]">{footer}</p>
      </div>
    </main>
  );
}

export const fieldClass =
  "mt-1.5 w-full rounded-lg border border-[#DDDCE8] bg-white px-3 py-2.5 text-sm text-[#20252C] outline-none transition placeholder:text-[#A0A2B0] focus:border-[#176B48] focus:ring-2 focus:ring-[#176B48]/20";

export const labelClass = "block text-sm font-medium text-[#343746]";
