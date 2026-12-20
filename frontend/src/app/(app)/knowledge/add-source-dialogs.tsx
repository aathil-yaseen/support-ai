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
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api, call, errorMessage } from "@/lib/api/client";
import { useOrgKey } from "@/lib/api/queries";
import {
  ACCEPTED_KNOWLEDGE_FILES,
  MAX_KNOWLEDGE_UPLOAD_BYTES,
  type Source,
  uploadKnowledgeFile,
  VISIBILITY_OPTIONS,
  type Visibility,
} from "@/lib/knowledge/queries";

export type AddKind = "file" | "url" | "faq" | "article";

const visibility = z.enum(["PUBLIC", "INTERNAL"]);

const SCHEMAS = {
  file: z.object({ title: z.string().trim().max(300), visibility }),
  url: z.object({
    url: z
      .string()
      .trim()
      .regex(/^https?:\/\/\S+$/i, "Enter a full address starting with https://"),
    title: z.string().trim().max(300),
    visibility,
  }),
  faq: z.object({
    question: z.string().trim().min(3, "Write the question").max(300),
    answer: z.string().trim().min(1, "Write the answer").max(5000),
    visibility,
  }),
  article: z.object({
    title: z.string().trim().min(1, "Give the article a title").max(300),
    content: z.string().trim().min(1, "Write the article").max(200_000),
    visibility,
  }),
};

const COPY: Record<AddKind, { title: string; description: string; submit: string }> = {
  file: {
    title: "Upload a document",
    description: "PDF, Word (.docx), text, Markdown or CSV, up to 20 MB.",
    submit: "Upload",
  },
  url: {
    title: "Import a web page",
    description:
      "The page's main text is imported (no menus or footers). Use Re-index later to pick up changes.",
    submit: "Import",
  },
  faq: {
    title: "Add an FAQ entry",
    description: "A question customers ask, with the answer you want them to get.",
    submit: "Add entry",
  },
  article: {
    title: "Write an article",
    description: "Markdown is supported. Headings (## Like this) split the article into sections.",
    submit: "Publish article",
  },
};

type Values = {
  title?: string;
  url?: string;
  question?: string;
  answer?: string;
  content?: string;
  visibility: Visibility;
};

export function AddSourceDialog({
  kind,
  onOpenChange,
}: {
  kind: AddKind | null;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog open={kind !== null} onOpenChange={onOpenChange}>
      <DialogContent className={kind === "article" ? "sm:max-w-2xl" : undefined}>
        {kind ? <AddSourceForm key={kind} kind={kind} onDone={() => onOpenChange(false)} /> : null}
      </DialogContent>
    </Dialog>
  );
}

function AddSourceForm({ kind, onDone }: { kind: AddKind; onDone: () => void }) {
  const queryClient = useQueryClient();
  const org = useOrgKey();
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(SCHEMAS[kind] as z.ZodType<Values, Values>),
    defaultValues: {
      title: "",
      url: "",
      question: "",
      answer: "",
      content: "",
      visibility: "PUBLIC",
    },
  });
  const copy = COPY[kind];

  function pickFile(next: File | undefined) {
    setFileError(null);
    if (!next) return setFile(null);
    if (next.size > MAX_KNOWLEDGE_UPLOAD_BYTES) {
      setFile(null);
      setFileError("Files can be at most 20 MB.");
      return;
    }
    setFile(next);
  }

  async function onSubmit(values: Values) {
    setFormError(null);
    try {
      let source: Source;
      if (kind === "file") {
        if (!file) return setFileError("Choose a file to upload.");
        source = await uploadKnowledgeFile(file, values.title ?? "", values.visibility);
      } else if (kind === "url") {
        source = await call(
          api.POST("/api/v1/knowledge/sources/url", {
            body: {
              url: values.url ?? "",
              title: values.title || undefined,
              visibility: values.visibility,
            },
          }),
        );
      } else if (kind === "faq") {
        source = await call(
          api.POST("/api/v1/knowledge/sources/faq", {
            body: {
              question: values.question ?? "",
              answer: values.answer ?? "",
              visibility: values.visibility,
            },
          }),
        );
      } else {
        source = await call(
          api.POST("/api/v1/knowledge/sources/article", {
            body: {
              title: values.title ?? "",
              content: values.content ?? "",
              visibility: values.visibility,
            },
          }),
        );
      }
      void queryClient.invalidateQueries({ queryKey: [org, "knowledge"] });
      toast.success(
        source.status === "READY" ? `“${source.title}” is ready` : `“${source.title}” was added`,
        { description: source.status === "READY" ? undefined : "It is being indexed now." },
      );
      onDone();
      router.push(`/knowledge/${source.id}`);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  }

  return (
    <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
      <DialogHeader>
        <DialogTitle>{copy.title}</DialogTitle>
        <DialogDescription>{copy.description}</DialogDescription>
      </DialogHeader>
      <FieldGroup className="py-4">
        {formError ? (
          <Alert variant="destructive">
            <AlertDescription>{formError}</AlertDescription>
          </Alert>
        ) : null}

        {kind === "file" ? (
          <>
            <Field data-invalid={!!fileError || undefined}>
              <FieldLabel htmlFor="knowledge-file">File</FieldLabel>
              <Input
                id="knowledge-file"
                type="file"
                accept={ACCEPTED_KNOWLEDGE_FILES}
                aria-invalid={!!fileError || undefined}
                onChange={(e) => pickFile(e.target.files?.[0])}
              />
              {fileError ? <FieldError>{fileError}</FieldError> : null}
            </Field>
            <TextField
              id="knowledge-title"
              label="Title (optional)"
              description="Defaults to the file name."
              registration={form.register("title")}
              error={form.formState.errors.title}
            />
          </>
        ) : null}

        {kind === "url" ? (
          <>
            <TextField
              id="knowledge-url"
              label="Page address"
              type="url"
              placeholder="https://help.example.com/refunds"
              registration={form.register("url")}
              error={form.formState.errors.url}
            />
            <TextField
              id="knowledge-title"
              label="Title (optional)"
              description="Defaults to the page's own title."
              registration={form.register("title")}
              error={form.formState.errors.title}
            />
          </>
        ) : null}

        {kind === "faq" ? (
          <>
            <TextField
              id="knowledge-question"
              label="Question"
              placeholder="How do I get a refund?"
              registration={form.register("question")}
              error={form.formState.errors.question}
            />
            <Field data-invalid={!!form.formState.errors.answer || undefined}>
              <FieldLabel htmlFor="knowledge-answer">Answer</FieldLabel>
              <Textarea id="knowledge-answer" rows={5} {...form.register("answer")} />
              <FieldError errors={[form.formState.errors.answer]} />
            </Field>
          </>
        ) : null}

        {kind === "article" ? (
          <>
            <TextField
              id="knowledge-title"
              label="Title"
              registration={form.register("title")}
              error={form.formState.errors.title}
            />
            <Field data-invalid={!!form.formState.errors.content || undefined}>
              <FieldLabel htmlFor="knowledge-content">Content</FieldLabel>
              <Textarea
                id="knowledge-content"
                rows={14}
                className="font-mono text-sm"
                placeholder={"Short introduction.\n\n## First section\n\nDetails…"}
                {...form.register("content")}
              />
              <FieldError errors={[form.formState.errors.content]} />
            </Field>
          </>
        ) : null}

        <Field>
          <FieldLabel htmlFor="knowledge-visibility">Visibility</FieldLabel>
          <Controller
            control={form.control}
            name="visibility"
            render={({ field }) => (
              <SimpleSelect
                id="knowledge-visibility"
                value={field.value}
                onChange={field.onChange}
                options={VISIBILITY_OPTIONS}
              />
            )}
          />
          <FieldDescription>
            Internal content is only ever used to help your team, never shown to customers.
          </FieldDescription>
        </Field>
      </FieldGroup>
      <DialogFooter>
        <Button type="submit" disabled={form.formState.isSubmitting}>
          {form.formState.isSubmitting ? "Saving…" : copy.submit}
        </Button>
      </DialogFooter>
    </form>
  );
}
