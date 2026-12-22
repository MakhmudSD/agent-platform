import { api, API_ORIGIN, USE_API_PROXY, type Card } from "@/lib/api";

const WS_URL = `${API_ORIGIN.replace(/^http/, "ws")}/ws/runs`;

export type LiveEvent =
  | { type: "node_started"; node: string }
  | { type: "node_finished"; node: string }
  | { type: "node_failed"; node: string; error: string }
  | { type: "audit_event"; event_type: string; payload: Record<string, any> }
  | { type: "llm_token"; node: string | null; text: string }
  | { type: "result"; run_id: string; status: string; card: Card }
  | { type: "error"; detail: string };

export type AuditLogEntry = { event_type: string; payload: Record<string, any>; ts: number };

export type RunAction =
  // requester_name deliberately absent -- the server derives it from the
  // session cookie now (routes/ws_runs.py), never from client input.
  | { action: "start"; message: string }
  | { action: "message"; run_id: string; message: string }
  | { action: "field_patch"; run_id: string; field: string; value: unknown }
  | { action: "approval"; run_id: string; approved: boolean; reason?: string };

// Cookie mode uses one long-lived connection; proxy mode obtains a new
// short-lived authenticated ticket for each action. Never replay an action
// on disconnect: the server may already have committed it.
export class RunSocket {
  private ws?: WebSocket;
  private queued: string[] = [];
  private intentionalClose = false;
  private disconnected = false;
  private onDisconnect?: () => void;
  private open: (ticket?: string) => void;
  private markDisconnected: () => void;
  private pending = false;

  // onDisconnect fires for a real drop (backend restart, network blip,
  // sleep/wake) -- not for the close() this class's own caller triggers on
  // unmount. Without this, a dead socket previously just left `send()`
  // queuing messages that would never be delivered, with the UI stuck on
  // "Working..." forever and no error surfaced.
  constructor(onEvent: (event: LiveEvent) => void, onDisconnect?: () => void) {
    this.onDisconnect = onDisconnect;
    this.markDisconnected = () => {
      if (this.intentionalClose || this.disconnected) return;
      this.disconnected = true;
      this.queued = [];
      this.pending = false;
      onDisconnect?.();
    };
    this.open = (ticket?: string) => {
      if (this.intentionalClose || this.disconnected) return;
      const socket = new WebSocket(WS_URL, ticket ? ["ax-run", ticket] : undefined);
      this.ws = socket;
      socket.onopen = () => {
        this.queued.forEach((msg) => socket.send(msg));
        this.queued = [];
      };
      socket.onmessage = (e) => {
        if (this.ws !== socket) return;
        const event: LiveEvent = JSON.parse(e.data);
        if (USE_API_PROXY && (event.type === "result" || event.type === "error")) {
          // A ticket is valid for only 30s. Retire the completed connection
          // before reporting the terminal event; the next action fetches a
          // fresh ticket, even if this one is not expired yet.
          this.ws = undefined;
          this.pending = false;
          socket.close();
        }
        onEvent(event);
      };
      socket.onclose = socket.onerror = () => {
        if (this.ws === socket) this.markDisconnected();
      };
    };
    if (!USE_API_PROXY) this.open();
  }

  send(action: RunAction) {
    if (this.intentionalClose || this.disconnected) return false;
    if (this.ws && this.ws.readyState > WebSocket.OPEN) return false;

    const payload = JSON.stringify(action);
    if (USE_API_PROXY) {
      if (this.pending) return false;
      this.pending = true;
      this.queued.push(payload);
      api.getRunSocketTicket().then(({ ticket }) => this.open(ticket)).catch(this.markDisconnected);
      return true;
    }
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(payload);
    } else {
      this.queued.push(payload);
    }
    return true;
  }

  close() {
    this.intentionalClose = true;
    // An intentional close on an empty queue means exactly what it says --
    // this instance is done, nothing to clean up, no need to tell anyone.
    // But if a send() landed here first and is still sitting in `queued`,
    // the caller believes that action is in flight (busy=true) and this is
    // the last chance to say otherwise: closing the socket means nothing
    // will ever flush this queue, so without this the UI hangs on
    // "Working..." forever with no error. This is reachable for real, not
    // just when React StrictMode's dev-only double-invoke closes a socket
    // before it ever opens -- any effect that tears down and recreates the
    // connection (e.g. user?.id changing on re-login) can race a send the
    // same way. Reusing onDisconnect's own "connection was lost, refresh"
    // messaging is the right call either way: whatever the cause, the
    // action truly did not go through.
    if (this.queued.length > 0) this.onDisconnect?.();
    this.ws?.close();
  }
}
