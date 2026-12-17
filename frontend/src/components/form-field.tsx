"use client";

import type { FieldError as RHFFieldError, UseFormRegisterReturn } from "react-hook-form";

import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";

export function TextField({
  id,
  label,
  registration,
  error,
  description,
  type = "text",
  autoComplete,
  placeholder,
  disabled,
}: {
  id: string;
  label: string;
  registration: UseFormRegisterReturn;
  error?: RHFFieldError;
  description?: string;
  type?: string;
  autoComplete?: string;
  placeholder?: string;
  disabled?: boolean;
}) {
  return (
    <Field data-invalid={!!error || undefined}>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <Input
        id={id}
        type={type}
        autoComplete={autoComplete}
        placeholder={placeholder}
        disabled={disabled}
        aria-invalid={!!error || undefined}
        {...registration}
      />
      {description && !error ? <FieldDescription>{description}</FieldDescription> : null}
      <FieldError errors={[error]} />
    </Field>
  );
}
