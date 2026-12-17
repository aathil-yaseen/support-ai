"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { TextField } from "@/components/form-field";
import { SimpleSelect } from "@/components/simple-select";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import { api, call, errorMessage } from "@/lib/api/client";
import { useOrgKey } from "@/lib/api/queries";
import { PRIORITIES, PRIORITY_LABELS } from "@/lib/tickets/labels";
import { applyFieldErrors } from "@/lib/validation";

const schema = z
  .object({
    email: z.union([z.literal(""), z.email("Enter a valid email address").max(254)]),
    name: z.string().trim().max(100, "Use at most 100 characters"),
    subject: z.string().trim().min(1, "Add a short subject").max(200, "Use at most 200 characters"),
    body: z
      .string()
      .trim()
      .min(1, "Describe what the customer needs")
      .max(20000, "Use at most 20,000 characters"),
    priority: z.enum(["LOW", "MEDIUM", "HIGH", "CRITICAL"]),
  })
  .refine((v) => v.email || v.name, {
    path: ["email"],
    message: "Enter the customer's email or name",
  });
type Values = z.infer<typeof schema>;

const EMPTY: Values = { email: "", name: "", subject: "", body: "", priority: "MEDIUM" };

export function NewTicketDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const org = useOrgKey();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: EMPTY });

  async function onSubmit(values: Values) {
    setFormError(null);
    try {
      const ticket = await call(
        api.POST("/api/v1/tickets", {
          body: {
            customer: { email: values.email || null, name: values.name || null },
            subject: values.subject,
            body: values.body,
            priority: values.priority,
          },
        }),
      );
      void queryClient.invalidateQueries({ queryKey: [org, "tickets"] });
      void queryClient.invalidateQueries({ queryKey: [org, "ticket-counts"] });
      toast.success(`Ticket #${ticket.number} created`);
      form.reset(EMPTY);
      onOpenChange(false);
      router.push(`/tickets/${ticket.number}`);
    } catch (error) {
      if (
        !applyFieldErrors(error, form.setError, {
          "customer.email": "email",
          "customer.name": "name",
          customer: "email",
        })
      ) {
        setFormError(errorMessage(error));
      }
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) setFormError(null);
        onOpenChange(next);
      }}
    >
      <DialogContent className="sm:max-w-lg">
        <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
          <DialogHeader>
            <DialogTitle>New ticket</DialogTitle>
            <DialogDescription>
              Log a request a customer made by phone, chat or in person.
            </DialogDescription>
          </DialogHeader>
          <FieldGroup className="py-4">
            {formError ? (
              <Alert variant="destructive">
                <AlertDescription>{formError}</AlertDescription>
              </Alert>
            ) : null}
            <div className="grid gap-4 sm:grid-cols-2">
              <TextField
                id="ticket-email"
                label="Customer email"
                type="email"
                registration={form.register("email")}
                error={form.formState.errors.email}
              />
              <TextField
                id="ticket-name"
                label="Customer name"
                registration={form.register("name")}
                error={form.formState.errors.name}
              />
            </div>
            <TextField
              id="ticket-subject"
              label="Subject"
              registration={form.register("subject")}
              error={form.formState.errors.subject}
            />
            <Field data-invalid={!!form.formState.errors.body || undefined}>
              <FieldLabel htmlFor="ticket-body">What does the customer need?</FieldLabel>
              <Textarea
                id="ticket-body"
                rows={5}
                className="max-h-72"
                aria-invalid={!!form.formState.errors.body || undefined}
                {...form.register("body")}
              />
              <FieldError errors={[form.formState.errors.body]} />
            </Field>
            <Field>
              <FieldLabel htmlFor="ticket-priority">Priority</FieldLabel>
              <Controller
                control={form.control}
                name="priority"
                render={({ field }) => (
                  <SimpleSelect
                    id="ticket-priority"
                    value={field.value}
                    onChange={field.onChange}
                    options={PRIORITIES.map((p) => ({ value: p, label: PRIORITY_LABELS[p] }))}
                  />
                )}
              />
            </Field>
          </FieldGroup>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={form.formState.isSubmitting}>
              {form.formState.isSubmitting ? "Creating…" : "Create ticket"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
