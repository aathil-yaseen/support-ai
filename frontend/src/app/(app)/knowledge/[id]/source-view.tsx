"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, FileText, RefreshCw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/page-header";
import { SimpleSelect } from "@/components/simple-select";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api, call, errorMessage } from "@/lib/api/client";
import { useOrgKey } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { formatDateTime } from "@/lib/format";
import {
  formatBytes,
  SOURCE_TYPE_LABELS,
  type SourceDetail,
  useKnowledgeChunks,
  useKnowledgeSource,
  VISIBILITY_OPTIONS,
  type Visibility,
} from "@/lib/knowledge/queries";

import { SOURCE_ICONS, StatusBadge, VisibilityBadge } from "../source-badges";

export function SourceView() {
  const { id } = useParams<{ id: string }>();
  const source = useKnowledgeSource(id);

  if (source.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-72" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (source.isError) {
    // 422: the id in the address is not a valid id, so there is no such source either.
    const missing = source.error instanceof ApiError && [404, 422].includes(source.error.status);
    return (
      <div className="space-y-4">
        <BackLink />
        <p className="text-sm text-destructive">
          {missing ? "This source does not exist or was deleted." : errorMessage(source.error)}
        </p>
      </div>
    );
  }
  return <SourceContent key={source.data.id} source={source.data} />;
}

function BackLink() {
  return (
    <Link
      href="/knowledge"
      className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
    >
      <ArrowLeft className="size-4" aria-hidden /> Knowledge base
    </Link>
  );
}

function SourceContent({ source }: { source: SourceDetail }) {
  const { can } = useAuth();
  const canWrite = can("knowledge:write");
  const queryClient = useQueryClient();
  const org = useOrgKey();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const Icon = SOURCE_ICONS[source.type];
  const processing = source.status === "PENDING" || source.status === "PROCESSING";

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: [org, "knowledge"] });
  }

  async function reingest() {
    setBusy(true);
    try {
      await call(
        api.POST("/api/v1/knowledge/sources/{source_id}/reingest", {
          params: { path: { source_id: source.id } },
        }),
      );
      toast.success("Re-indexing started");
      refresh();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await call(
        api.DELETE("/api/v1/knowledge/sources/{source_id}", {
          params: { path: { source_id: source.id } },
        }),
      );
      toast.success(`Deleted “${source.title}”`);
      refresh();
      router.push("/knowledge");
    } catch (error) {
      toast.error(errorMessage(error));
      setBusy(false);
    }
  }

  return (
    <>
      <div className="mb-4">
        <BackLink />
      </div>
      <PageHeader
        icon={FileText}
        title={source.title}
        description={
          <span className="inline-flex flex-wrap items-center gap-2">
            <Icon className="size-4" aria-hidden /> {SOURCE_TYPE_LABELS[source.type]}
            <StatusBadge status={source.status} />
            <VisibilityBadge visibility={source.visibility} />
          </span>
        }
        actions={
          canWrite ? (
            <div className="flex gap-2">
              <Button
                variant="outline"
                onClick={() => void reingest()}
                disabled={busy || processing}
              >
                <RefreshCw aria-hidden /> Re-index
              </Button>
              <Button variant="outline" onClick={() => setConfirmDelete(true)} disabled={busy}>
                <Trash2 aria-hidden /> Delete
              </Button>
            </div>
          ) : null
        }
      />

      {source.status === "FAILED" && source.error ? (
        <Alert variant="destructive" className="mb-6">
          <AlertTitle>Indexing failed</AlertTitle>
          <AlertDescription>
            {source.error}
            {source.current_version > 0 ? " The previous version is still searchable." : null}
          </AlertDescription>
        </Alert>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-[1fr_18rem]">
        <div className="min-w-0 space-y-6">
          {canWrite ? <EditCard source={source} onSaved={refresh} /> : null}
          <ChunksCard source={source} />
        </div>
        <DetailsCard source={source} />
      </div>

      <Dialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete this source?</DialogTitle>
            <DialogDescription>
              “{source.title}” and its {source.chunk_count} indexed chunks will be removed from
              search{source.type === "FILE" ? ", and the uploaded file deleted" : ""}. This cannot
              be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={() => void remove()} disabled={busy}>
              Delete source
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function EditCard({ source, onSaved }: { source: SourceDetail; onSaved: () => void }) {
  const editable = source.type === "FAQ" || source.type === "ARTICLE";
  const [title, setTitle] = useState(source.title);
  const [content, setContent] = useState(source.content ?? "");
  const [visibility, setVisibility] = useState<Visibility>(source.visibility);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dirty =
    title.trim() !== source.title ||
    visibility !== source.visibility ||
    (editable && content.trim() !== (source.content ?? ""));

  async function save() {
    setSaving(true);
    setError(null);
    try {
      await call(
        api.PATCH("/api/v1/knowledge/sources/{source_id}", {
          params: { path: { source_id: source.id } },
          body: {
            title: title.trim() !== source.title ? title.trim() : undefined,
            visibility: visibility !== source.visibility ? visibility : undefined,
            content:
              editable && content.trim() !== (source.content ?? "") ? content.trim() : undefined,
          },
        }),
      );
      toast.success("Saved");
      onSaved();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{editable ? "Edit" : "Settings"}</CardTitle>
        <CardDescription>
          {editable
            ? "Saving new text re-indexes it. Searches keep using the current version until the new one is ready."
            : source.type === "FILE"
              ? "To change the text, upload the new file as a new source and delete this one."
              : "Use Re-index to import the page again after it changes."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <FieldGroup>
          {error ? (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          ) : null}
          <Field>
            <FieldLabel htmlFor="source-title">
              {source.type === "FAQ" ? "Question" : "Title"}
            </FieldLabel>
            <Input
              id="source-title"
              value={title}
              maxLength={300}
              onChange={(e) => setTitle(e.target.value)}
            />
          </Field>
          {editable ? (
            <Field>
              <FieldLabel htmlFor="source-content">
                {source.type === "FAQ" ? "Answer" : "Content (Markdown)"}
              </FieldLabel>
              <Textarea
                id="source-content"
                rows={source.type === "FAQ" ? 5 : 16}
                className={source.type === "ARTICLE" ? "font-mono text-sm" : undefined}
                value={content}
                onChange={(e) => setContent(e.target.value)}
              />
            </Field>
          ) : null}
          <Field>
            <FieldLabel htmlFor="source-visibility">Visibility</FieldLabel>
            <SimpleSelect
              id="source-visibility"
              value={visibility}
              onChange={(v) => setVisibility(v as Visibility)}
              options={VISIBILITY_OPTIONS}
            />
          </Field>
          <div>
            <Button
              onClick={() => void save()}
              disabled={!dirty || saving || !title.trim() || (editable && !content.trim())}
            >
              {saving ? "Saving…" : "Save changes"}
            </Button>
          </div>
        </FieldGroup>
      </CardContent>
    </Card>
  );
}

function ChunksCard({ source }: { source: SourceDetail }) {
  const chunks = useKnowledgeChunks(source.id, source.current_version > 0);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Indexed chunks</CardTitle>
        <CardDescription>
          The sections search works with. Each is embedded together with its heading path.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {source.current_version === 0 ? (
          <p className="text-sm text-muted-foreground">
            {source.status === "FAILED"
              ? "Nothing was indexed."
              : "Chunks appear here once indexing finishes."}
          </p>
        ) : chunks.isPending ? (
          <Skeleton className="h-24 w-full" />
        ) : chunks.isError ? (
          <p className="text-sm text-destructive">{errorMessage(chunks.error)}</p>
        ) : (
          <ol className="space-y-3">
            {chunks.data.map((chunk) => (
              <li key={chunk.id} className="rounded-md border p-3">
                <div className="mb-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
                  <span className="font-medium text-foreground">#{chunk.chunk_index + 1}</span>
                  {chunk.heading_path ? <span>{chunk.heading_path}</span> : null}
                  {chunk.page ? <span>Page {chunk.page}</span> : null}
                  <span>~{chunk.token_count} tokens</span>
                </div>
                <p className="text-sm whitespace-pre-wrap">{chunk.content}</p>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

function DetailsCard({ source }: { source: SourceDetail }) {
  const rows: [string, React.ReactNode][] = [];
  if (source.source_url) {
    rows.push([
      "Address",
      <a
        key="url"
        href={source.source_url}
        target="_blank"
        rel="noopener noreferrer nofollow"
        className="break-all underline-offset-4 hover:underline"
      >
        {source.source_url}
      </a>,
    ]);
  }
  if (source.file_name) rows.push(["File", source.file_name]);
  if (source.size_bytes != null) rows.push(["Size", formatBytes(source.size_bytes)]);
  rows.push(["Chunks", source.chunk_count]);
  rows.push(["Version", source.current_version || "Not indexed yet"]);
  if (source.embedding_model) rows.push(["Embedding model", source.embedding_model]);
  if (source.last_ingested_at) rows.push(["Last indexed", formatDateTime(source.last_ingested_at)]);
  rows.push(["Added", formatDateTime(source.created_at)]);

  return (
    <Card className="h-fit">
      <CardHeader>
        <CardTitle>Details</CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        <dl className="space-y-3 text-sm">
          {rows.map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs text-muted-foreground">{label}</dt>
              <dd className="mt-0.5">{value}</dd>
            </div>
          ))}
        </dl>
        {source.versions.length > 1 ? (
          <div>
            <h3 className="mb-2 text-xs font-medium text-muted-foreground">Version history</h3>
            <ul className="space-y-1 text-sm">
              {source.versions.map((v) => (
                <li key={v.version} className="flex justify-between gap-2">
                  <span>v{v.version}</span>
                  <span className="text-muted-foreground">
                    {v.chunk_count} chunks · {formatDateTime(v.created_at)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
