import { authorizedFetch, ensureOk, type Schemas } from "@/lib/api/client";

export type Attachment = Schemas["AttachmentOut"];

export const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;
export const ACCEPTED_FILES = ".png,.jpg,.jpeg,.gif,.webp,.pdf,.txt,.log,.csv,.docx,.xlsx";

export async function uploadFile(file: File): Promise<Attachment> {
  const form = new FormData();
  form.append("file", file);
  const response = await ensureOk(
    await authorizedFetch("/api/v1/files", { method: "POST", body: form }),
  );
  return (await response.json()) as Attachment;
}

/** Downloads go through fetch so the access token is sent; the browser then saves the blob. */
export async function downloadAttachment(attachment: Attachment) {
  const response = await ensureOk(await authorizedFetch(`/api/v1/files/${attachment.id}`));
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = attachment.filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
