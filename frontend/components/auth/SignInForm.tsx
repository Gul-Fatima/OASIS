"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { FormEvent, useState } from "react";

import { AuthScreen, fieldClass, labelClass } from "@/components/auth/AuthScreen";
import { ApiError } from "@/lib/api";
import { safeNextPath, signIn } from "@/lib/auth";

export function SignInForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setPending(true);
    try {
      const session = await signIn({ email, password });
      router.push(
        session.user.account_type === "admin"
          ? "/admin"
          : safeNextPath(searchParams.get("next")),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not sign in.");
      setPending(false);
    }
  }

  return (
    <AuthScreen
      title="Sign in"
      subtitle="Use the account you created for OASIS. The workspace stays behind this page."
      footer={
        <>
          New here?{" "}
          <Link href="/signup" className="font-medium text-[#176B48] hover:underline">
            Create an account
          </Link>
        </>
      }
    >
      <form onSubmit={onSubmit} className="space-y-4">
        <label className={labelClass}>
          Email
          <input
            className={fieldClass}
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        <label className={labelClass}>
          Password
          <input
            className={fieldClass}
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        {error ? (
          <p className="rounded-lg border border-[#F3C7C7] bg-[#FDF4F4] px-3 py-2 text-sm text-[#9B2C2C]">
            {error}
          </p>
        ) : null}
        <button
          type="submit"
          disabled={pending}
          className="w-full rounded-lg bg-[#176B48] px-4 py-2.5 text-sm font-medium text-white transition hover:bg-[#12583B] disabled:opacity-60"
        >
          {pending ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </AuthScreen>
  );
}
