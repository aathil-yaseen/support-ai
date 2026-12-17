import { z } from "zod";

import { ApiError } from "@/lib/api/client";

// Mirrors the API rules (the API stays the source of truth and re-validates everything).
export const emailSchema = z.email("Enter a valid email address").max(254);
export const nameSchema = z.string().trim().min(1, "Enter your name").max(100);
export const newPasswordSchema = z
  .string()
  .min(10, "Use at least 10 characters")
  .max(128, "Use at most 128 characters");
export const orgNameSchema = z
  .string()
  .trim()
  .min(2, "Use at least 2 characters")
  .max(100, "Use at most 100 characters");

/** Copy field-level API errors (e.g. weak password) onto react-hook-form fields. */
export function applyFieldErrors(
  error: unknown,
  setError: (name: never, error: { message: string }) => void,
  fieldMap: Record<string, string> = {},
): boolean {
  if (!(error instanceof ApiError) || !error.problem.errors?.length) return false;
  for (const { field, message } of error.problem.errors) {
    const name = fieldMap[field] ?? field;
    setError(name as never, { message });
  }
  return true;
}
