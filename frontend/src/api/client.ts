export interface HealthResponse {
  status: string;
  store_id: string;
  reference_date: string;
}

export interface ActionPreview {
  action_id: string;
  action_type: string;
  store_id: string;
  preview_summary: string;
  payload: Record<string, unknown>;
  status: "pending" | "approved" | "rejected" | "executed" | "failed";
}

export interface ChatResponse {
  session_id: string;
  reply: string;
  agent_used: string;
  reference_date: string;
  insight_data: Record<string, unknown> | null;
  pending_action: ActionPreview | null;
}

export interface ActionDecisionResponse {
  action_id: string;
  status: "pending" | "approved" | "rejected" | "executed" | "failed";
  reference_id: string | null;
  record: Record<string, unknown> | null;
  message: string;
}

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch("/api/health");
  if (!res.ok) throw new Error(`Health check failed: ${res.status}`);
  return res.json();
}

export async function sendChatMessage(sessionId: string, message: string): Promise<ChatResponse> {
  const res = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message }),
  });
  if (!res.ok) throw new Error(`Chat failed: ${res.status}`);
  return res.json();
}

export async function approveAction(actionId: string): Promise<ActionDecisionResponse> {
  const res = await fetch(`/api/actions/${encodeURIComponent(actionId)}/approve`, { method: "POST" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Approve failed: ${res.status}`);
  }
  return res.json();
}

export async function rejectAction(actionId: string): Promise<ActionDecisionResponse> {
  const res = await fetch(`/api/actions/${encodeURIComponent(actionId)}/reject`, { method: "POST" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Reject failed: ${res.status}`);
  }
  return res.json();
}

