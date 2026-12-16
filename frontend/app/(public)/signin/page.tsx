import { Suspense } from "react";

import { SignInForm } from "@/components/auth/SignInForm";

export const metadata = {
  title: "Sign in",
  description: "Sign in to the OASIS workspace.",
};

export default function SignInPage() {
  return (
    <Suspense fallback={<main className="min-h-screen bg-[#F7F7FC]" />}>
      <SignInForm />
    </Suspense>
  );
}
