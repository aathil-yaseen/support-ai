"use client";

import { useEffect, useRef } from "react";

export interface LiveEvent {
  type:
    | "ticket.created"
    | "ticket.updated"
    | "ticket.assigned"
    | "message.created"
    | "sla.breached"
    | (string & {});
  data: Record<string, unknown> & { number?: number; id?: string; by?: string | null };
}

/**
 * Keep a WebSocket to /api/v1/ws open while `enabled`. Each connection uses a fresh single-use
 * ticket from `getTicket`, so the server re-checks the session on every (re)connect. Events
 * carry ids only: handlers refetch what they show.
 */
export function useLiveSocket({
  enabled,
  getTicket,
  onEvent,
}: {
  enabled: boolean;
  getTicket: () => Promise<string>;
  onEvent: (event: LiveEvent) => void;
}) {
  const handlers = useRef({ getTicket, onEvent });
  useEffect(() => {
    handlers.current = { getTicket, onEvent };
  });

  useEffect(() => {
    if (!enabled) return;
    let socket: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    let stopped = false;

    const schedule = () => {
      if (stopped) return;
      const delay = Math.min(30_000, 1_000 * 2 ** failures) + Math.random() * 500;
      failures += 1;
      timer = setTimeout(connect, delay);
    };

    async function connect() {
      if (stopped) return;
      let ticket: string;
      try {
        ticket = await handlers.current.getTicket();
      } catch {
        schedule();
        return;
      }
      if (stopped) return;
      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(
        `${protocol}//${window.location.host}/api/v1/ws?ticket=${encodeURIComponent(ticket)}`,
      );
      socket = ws;
      ws.onopen = () => {
        failures = 0;
      };
      ws.onmessage = (message) => {
        try {
          handlers.current.onEvent(JSON.parse(String(message.data)) as LiveEvent);
        } catch {
          // Ignore malformed frames.
        }
      };
      ws.onclose = () => {
        if (socket === ws) socket = null;
        schedule();
      };
    }

    void connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      socket?.close();
    };
  }, [enabled]);
}
