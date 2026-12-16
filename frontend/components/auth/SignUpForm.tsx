"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { AuthScreen, fieldClass, labelClass } from "@/components/auth/AuthScreen";
import { ApiError } from "@/lib/api";
import { ACCOUNT_OPTIONS, type AccountType, signUp } from "@/lib/auth";

export function SignUpForm() {
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [accountType, setAccountType] = useState<AccountType>("individual");
  const [companyName, setCompanyName] = useState("");
  const [adminCode, setAdminCode] = useState("");
  const [invitationToken, setInvitationToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get("invitation_token");
    if (token) {
      setInvitationToken(token);
      setAccountType("company");
    }
  }, []);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setPending(true);
    try {
      const session = await signUp({
        full_name: fullName,
        email,
        password,
        account_type: accountType,
        company_name: accountType === "company" ? companyName : undefined,
        admin_code: accountType === "admin" ? adminCode : undefined,
        invitation_token: invitationToken || undefined,
      });
      router.push(session.user.account_type === "admin" ? "/admin" : "/home");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not create the account.");
      setPending(false);
    }
  }

  return (
    <AuthScreen
      title="Create an account"
      subtitle={invitationToken ? "Create your account to join the invited company workspace." : "Choose how you will use OASIS: as an individual, a company, or an admin."}
      footer={
        <>
          Already have an account?{" "}
          <Link href="/signin" className="font-medium text-[#176B48] hover:underline">
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={onSubmit} className="space-y-4">
        {invitationToken ? (
          <p className="rounded-lg border border-[#C9E3D4] bg-[#F4FAF5] px-3 py-2 text-sm text-[#176B48]">
            Company invitation detected. Your account will join the organization when you sign up.
          </p>
        ) : <fieldset>
          <legend className={labelClass}>Account type</legend>
          <div className="mt-2 grid gap-2">
            {ACCOUNT_OPTIONS.map((option) => {
              const selected = accountType === option.id;
              return (
                <label
                  key={option.id}
                  className={`flex cursor-pointer items-start gap-3 rounded-xl border px-3 py-3 transition ${
                    selected
                      ? "border-[#176B48] bg-[#F4FAF5]"
                      : "border-[#E8E7F0] bg-[#FAFAFD] hover:border-[#C9E3D4]"
                  }`}
                >
                  <input
                    type="radio"
                    name="account_type"
                    value={option.id}
                    checked={selected}
                    onChange={() => setAccountType(option.id)}
                    className="mt-1 accent-[#176B48]"
                  />
                  <span>
                    <span className="block text-sm font-medium text-[#20252C]">{option.label}</span>
                    <span className="mt-0.5 block text-xs leading-5 text-[#737786]">{option.description}</span>
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>}

        {accountType === "company" && !invitationToken ? (
          <label className={labelClass}>
            Company name
            <input
              className={fieldClass}
              required
              value={companyName}
              onChange={(event) => setCompanyName(event.target.value)}
              placeholder="Northwind Labs"
            />
          </label>
        ) : null}

        {accountType === "admin" ? (
          <label className={labelClass}>
            Admin access code
            <input
              className={fieldClass}
              required
              value={adminCode}
              onChange={(event) => setAdminCode(event.target.value)}
              autoComplete="off"
            />
          </label>
        ) : null}

        <label className={labelClass}>
          Full name
          <input
            className={fieldClass}
            required
            autoComplete="name"
            value={fullName}
            onChange={(event) => setFullName(event.target.value)}
          />
        </label>
        <label className={labelClass}>
          Email
          <input
            className={fieldClass}
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        <label className={labelClass}>
          Password
          <input
            className={fieldClass}
            type="password"
            required
            minLength={8}
            autoComplete="new-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <span className="mt-1 block text-xs font-normal text-[#858696]">At least 8 characters.</span>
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
          {pending ? "Creating account…" : "Create account"}
        </button>
      </form>
    </AuthScreen>
  );
}
