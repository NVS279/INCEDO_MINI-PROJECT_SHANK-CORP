// Typed client for the local API. Types mirror src/shank_assistant/api/schemas.py.
// All requests are same-origin; the session cookie is httpOnly (never readable here).

export type Stage = "queued" | "understanding" | "querying data" | "retrieving" | "generating" | "verifying";
export type Status =
  | "answered" | "partial" | "refused" | "unavailable" | "clarify" | "info" | "withdrawn" | "cancelled";

export interface Persona { employee_id: string; full_name: string; department: string; grade: string }
export type AuthMode = "dev_persona" | "session";
export interface Me extends Persona { roles: string[]; auth_mode: AuthMode }
/** Phase 6 governance: queue items carry content (preview) only for the owning reviewers. */
export interface ReviewItem {
  doc_id: string; title: string; owner: string; kind: "approval" | "cross_department" | "awaiting_cross_review" | "quarantined";
  scopes: string[]; uploader_department: string; classification?: string; access_scope?: string;
  co_owners?: string[]; reason?: string; supersedes?: string; preview?: string;
}
export interface MyUpload { doc_id: string; title: string; lifecycle: string; reason: string }
export interface ManagedDoc { doc_id: string; title: string; classification: string; read_principals: string[]; effective_from: string }
export interface Citation {
  number: number; source_type: "document"; doc_id: string; title: string; owner: string;
  version: string; effective: string; section: string; quote: string;
}
/** Structured-data citation (Phase 5): summary only; the table is fetched (and re-executed). */
export interface SqlCitation {
  number: number; source_type: "sql"; snapshot_id: string; datasets: string[]; filters: string[];
  row_count: number;
}
export interface TableCell { value: string; highlight: boolean }
export interface TableRow { number: number | null; cells: TableCell[]; highlight: boolean }
/** Shared by spreadsheet and SQL citations (TableCitation component). */
export interface TableView {
  kind: "spreadsheet" | "sql"; title: string; sheet: string; header: string[]; rows: TableRow[];
  provenance: [string, string][]; precision: "exact" | "approximate"; precision_note: string;
  truncated: boolean; stale: boolean;
}
export interface Why {
  intent: string; as_of: string; rewritten_question: string; retrieved_count: number;
  sources_cited: number; claims_verified: number; claims_removed: number; reason: string;
  model: string; prompt: string; total_ms: number;
  execution?: string; fallback?: string[]; verification?: string;
}
export interface Message {
  message_id: string; role: "user" | "assistant"; text: string; status: Status | "";
  created_at: string; citations: Citation[]; sql_citations?: SqlCitation[]; why: Why | null; label: string;
}
export interface Conversation { conversation_id: string; title: string; updated_at: string }
export interface ConversationDetail extends Conversation { messages: Message[] }
export interface PageHighlight { page: number; width: number; height: number; boxes: number[][]; image_url: string }
export interface Source {
  number: number; doc_id: string; title: string; owner: string; version: string; effective: string;
  classification: string; source_format: string; quote: string; viewer: "pdf_page" | "text" | "table";
  precision: "exact" | "approximate"; precision_note: string; location: string; section: string;
  pages: PageHighlight[]; text_before: string; text_after: string; table?: TableView | null;
}

/** Phase 9 Control Center (system_admin / security_auditor; masked metadata only). */
export interface Pctl { n: number; p50: number; p95: number }
export interface ProviderStatus {
  provider: string; model: string; circuit: "open" | "closed"; consecutive_failures: number; reopens_in_s: number;
  usage: { rpm: number; tpm: number; rpd: number; tpd: number }; limits: { rpm: number; rpd: number; tpm: number; tpd: number };
}
export interface OpsMetrics {
  window_hours: number; total: number; mode: string; outcomes: Record<string, number>;
  latency_ms: Pctl & { mean: number }; latency_by_execution: Record<string, Pctl>; stages: Record<string, Pctl>;
  execution: Record<string, number>; providers: Record<string, number>; intents: Record<string, number>;
  fallback_reasons: Record<string, number>; flags: Record<string, number>;
  tokens_by_provider: Record<string, { requests: number; prompt: number; completion: number }>;
  quota_today_utc: { provider: string; requests: number; tokens: number }[]; providers_status: ProviderStatus[];
  recent: { request: string; at: number; intent: string; outcome: string; reason: string; execution: string; provider: string; total_ms: number; stages: Record<string, number> }[];
}

/** Phase 10 personal attachment (metadata only; extracted text is shown via verified citations). */
export interface Attachment {
  attachment_id: string; filename: string; file_type: string; size_bytes: number;
  status: "ready" | "rejected"; reason: string; message: string; pages: number | null;
  chunks: number; ocr: boolean; ocr_confidence: number | null; process_ms: number;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

const WRITE_HEADERS = { "Content-Type": "application/json", "X-Shank-Client": "web" };
const post = (path: string, body?: unknown) =>
  request<Record<string, unknown>>(path, { method: "POST", headers: WRITE_HEADERS, body: body === undefined ? undefined : JSON.stringify(body) });

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(path, { credentials: "same-origin", ...init });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch { /* non-JSON error body */ }
    throw new ApiError(res.status, typeof detail === "string" ? detail : "Request failed");
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export const api = {
  opsMetrics: (hours = 24) => request<OpsMetrics>(`/api/ops/metrics?hours=${hours}`),
  personas: () => request<Persona[]>("/api/dev/personas"),
  login: (employee_id: string) =>
    request<Me>("/api/dev/login", { method: "POST", headers: WRITE_HEADERS, body: JSON.stringify({ employee_id }) }),
  logout: (mode: AuthMode = "dev_persona") =>
    request<void>(mode === "session" ? "/api/auth/logout" : "/api/dev/logout", { method: "POST", headers: WRITE_HEADERS }),
  authMode: () => request<{ mode: AuthMode }>("/api/auth/mode"),
  passwordLogin: (employee_id: string, password: string) =>
    request<Me>("/api/auth/login", { method: "POST", headers: WRITE_HEADERS, body: JSON.stringify({ employee_id, password }) }),
  logoutAll: () => request<void>("/api/auth/logout-all", { method: "POST", headers: WRITE_HEADERS }),
  upload: (form: FormData) =>
    request<{ doc_id: string; status: string; note: string }>("/api/documents", {
      method: "POST", headers: { "X-Shank-Client": "web" }, body: form,
    }),
  myUploads: () => request<MyUpload[]>("/api/documents/mine"),
  reviewQueue: () => request<ReviewItem[]>("/api/review/queue"),
  managed: () => request<ManagedDoc[]>("/api/documents/managed"),
  retire: (id: string) => post(`/api/documents/${encodeURIComponent(id)}/retire`, {}),
  revoke: (id: string, principal: string) => post(`/api/documents/${encodeURIComponent(id)}/revoke`, { principal }),
  approve: (id: string, scope: string) => post(`/api/review/${encodeURIComponent(id)}/approve`, { scope }),
  reject: (id: string, reason: string) => post(`/api/review/${encodeURIComponent(id)}/reject`, { reason }),
  cross: (id: string, decision: "release" | "block") => post(`/api/review/${encodeURIComponent(id)}/cross`, { decision }),
  me: () => request<Me>("/api/me"),
  conversations: () => request<Conversation[]>("/api/conversations"),
  newConversation: () => request<Conversation>("/api/conversations", { method: "POST", headers: WRITE_HEADERS }),
  conversation: (id: string) => request<ConversationDetail>(`/api/conversations/${encodeURIComponent(id)}`),
  deleteConversation: (id: string) =>
    request<void>(`/api/conversations/${encodeURIComponent(id)}`, { method: "DELETE", headers: WRITE_HEADERS }),
  source: (messageId: string, n: number) =>
    request<Source>(`/api/messages/${encodeURIComponent(messageId)}/citations/${n}`),
  health: () => request<{ status: string; index_ready: boolean; attachments?: boolean }>("/api/health"),
  attachments: (cid: string) => request<Attachment[]>(`/api/conversations/${encodeURIComponent(cid)}/attachments`),
  uploadAttachment: (cid: string, file: File) => {
    const form = new FormData(); form.append("file", file);
    return request<Attachment>(`/api/conversations/${encodeURIComponent(cid)}/attachments`, {
      method: "POST", headers: { "X-Shank-Client": "web" }, body: form,
    });
  },
  deleteAttachment: (cid: string, aid: string) =>
    request<void>(`/api/conversations/${encodeURIComponent(cid)}/attachments/${encodeURIComponent(aid)}`,
      { method: "DELETE", headers: WRITE_HEADERS }),
  sqlSource: (messageId: string, n: number) =>
    request<TableView>(`/api/messages/${encodeURIComponent(messageId)}/sql-citations/${n}`),
};

export type AskEvent =
  | { event: "accepted"; data: { user_message: Message } }
  | { event: "progress"; data: { stage: Stage; sources?: string[] } }
  | { event: "answer"; data: { message: Message } }
  | { event: "error"; data: { message: string } };

/** Parse a block of Server-Sent Events text ("event: x\ndata: {...}\n\n"). Exported for tests. */
export function parseSse(chunk: string): AskEvent[] {
  const out: AskEvent[] = [];
  for (const block of chunk.split("\n\n")) {
    let event = "";
    let data = "";
    for (const line of block.split("\n")) {
      if (line.startsWith("event: ")) event = line.slice(7).trim();
      else if (line.startsWith("data: ")) data += line.slice(6);
    }
    if (event && data) out.push({ event, data: JSON.parse(data) } as AskEvent);
  }
  return out;
}

/** POST a question and consume the SSE stream. Aborting `signal` disconnects, which makes the
 * server stop before its next pipeline stage. Only the final verified answer carries text. */
export async function ask(
  conversationId: string, question: string, onEvent: (e: AskEvent) => void, signal: AbortSignal,
): Promise<void> {
  const res = await fetch(`/api/conversations/${encodeURIComponent(conversationId)}/ask`, {
    method: "POST", headers: WRITE_HEADERS, body: JSON.stringify({ question }), signal,
    credentials: "same-origin",
  });
  if (!res.ok || !res.body) {
    let detail = "The assistant is temporarily unavailable.";
    try { detail = (await res.json()).detail ?? detail; } catch { /* ignore */ }
    throw new ApiError(res.status, typeof detail === "string" ? detail : "Request failed");
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const cut = buffer.lastIndexOf("\n\n");
    if (cut >= 0) {
      parseSse(buffer.slice(0, cut)).forEach(onEvent);
      buffer = buffer.slice(cut + 2);
    }
  }
  if (buffer.trim()) parseSse(buffer).forEach(onEvent);
}
