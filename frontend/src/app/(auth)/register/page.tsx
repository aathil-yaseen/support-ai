import type { Metadata } from "next";
import { Suspense } from "react";

import { RegisterForm } from "./register-form";

export const metadata: Metadata = { title: "Create a workspace" };

export default function RegisterPage() {
  return (
    <Suspense>
      <RegisterForm />
    </Suspense>
  );
}
