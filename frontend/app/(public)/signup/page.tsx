import { SignUpForm } from "@/components/auth/SignUpForm";

export const metadata = {
  title: "Create account",
  description: "Create an individual, company, or admin account for OASIS.",
};

export default function SignUpPage() {
  return <SignUpForm />;
}
