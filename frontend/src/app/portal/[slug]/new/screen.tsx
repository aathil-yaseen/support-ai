"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { call } from "@/lib/api/client";
import { usePortal } from "@/lib/portal/portal-provider";

import { MessageForm } from "../portal-ui";
import { Suggestions } from "./suggestions";

export function NewRequestPage() {
  const { client, slug, href } = usePortal();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [subject, setSubject] = useState("");
  const [details, setDetails] = useState("");
  // One id per request being written: links what was suggested to what happened next.
  const [sessionKey] = useState(() => crypto.randomUUID());

  return (
    <div className="space-y-4">
      <Link href={href()} className="text-sm text-muted-foreground hover:underline">
        ← Your requests
      </Link>
      <Card>
        <CardHeader>
          <CardTitle className="text-xl">New request</CardTitle>
          <CardDescription>
            Describe the problem and include anything that helps, such as order numbers or
            screenshots. You will get an email when we reply.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <MessageForm
            label="Details"
            placeholder="What happened, and what did you expect?"
            submitLabel="Send request"
            disabled={!subject.trim()}
            onBodyChange={setDetails}
            beforeActions={<Suggestions text={`${subject}\n${details}`} sessionKey={sessionKey} />}
            onSubmit={async (body, attachmentIds) => {
              const ticket = await call(
                client.api.POST("/api/v1/portal/{org_slug}/tickets", {
                  params: { path: { org_slug: slug } },
                  body: {
                    subject: subject.trim(),
                    body,
                    attachment_ids: attachmentIds,
                    suggestion_session: sessionKey,
                  },
                }),
              );
              await queryClient.invalidateQueries({ queryKey: ["portal", slug, "me", "tickets"] });
              router.push(href(`/tickets/${ticket.number}`));
            }}
          >
            <Field>
              <FieldLabel htmlFor="subject">Subject</FieldLabel>
              <Input
                id="subject"
                maxLength={200}
                placeholder="A short summary"
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
              />
            </Field>
          </MessageForm>
        </CardContent>
      </Card>
    </div>
  );
}
