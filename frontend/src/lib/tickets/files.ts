import { authorizedFetch, ensureOk, type Schemas } from "@/lib/api/client";

export type Attachment = Schemas["AttachmentOut"];

export const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;
export const ACCEPTED_FILES = ".png,.jpg,.jpeg,.gif,.webp,.pdf,.txt,.log,.csv,.docx,.xlsx";

/** Where uploads go and downloads come from: the staff API, or a customer portal. */
export interface FileTransport {
  upload: (form: FormData) => Promise<Response>;
  download: (id: string) => Promise<Response>;
}

export const staffFiles: FileTransport = {
  upload: async (form) =>
    ensureOk(await authorizedFetch("/api/v1/files", { method: "POST", body: form })),
  download: async (id) => ensureOk(await authorizedFetch(`/api/v1/files/${id}`)),
};

export async function uploadFile(file: File, transport = staffFiles): Promise<Attachment> {
  const form = new FormData();
  form.append("file", file);
  return (await (await transport.upload(form)).json()) as Attachment;
}

/** Downloads go through fetch so the access token is sent; the browser then saves the blob. */
export async function downloadAttachment(attachment: Attachment, transport = staffFiles) {
  const response = await transport.download(attachment.id);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = attachment.filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
