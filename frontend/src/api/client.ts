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

let cachedToken: string | null = null;

async function getAuthHeaders(forceRefresh = false): Promise<Record<string, string>> {
  if (!cachedToken || forceRefresh) {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    if (!res.ok) throw new Error(`Auth login failed: ${res.status}`);
    const data = await res.json();
    cachedToken = data.access_token as string;
  }
  return { Authorization: `Bearer ${cachedToken}` };
}

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch("/api/health");
  if (!res.ok) throw new Error(`Health check failed: ${res.status}`);
  return res.json();
}

export async function sendChatMessage(sessionId: string, message: string): Promise<ChatResponse> {
  const auth = await getAuthHeaders();
  let res = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...auth },
    body: JSON.stringify({ session_id: sessionId, message }),
  });
  if (res.status === 401) {
    const refreshed = await getAuthHeaders(true);
    res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...refreshed },
      body: JSON.stringify({ session_id: sessionId, message }),
    });
  }
  if (!res.ok) throw new Error(`Chat failed: ${res.status}`);
  return res.json();
}

export async function sendChatMessageStream(
  sessionId: string,
  message: string,
  onDelta: (delta: string) => void,
): Promise<ChatResponse> {
  const auth = await getAuthHeaders();
  let res = await fetch("/api/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...auth },
    body: JSON.stringify({ session_id: sessionId, message }),
  });
  if (res.status === 401) {
    const refreshed = await getAuthHeaders(true);
    res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...refreshed },
      body: JSON.stringify({ session_id: sessionId, message }),
    });
  }
  if (!res.ok || !res.body) throw new Error(`Chat stream failed: ${res.status}`);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finalResponse: ChatResponse | null = null;

  const processBlock = (block: string) => {
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) eventName = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    }
    if (dataLines.length === 0) return;
    const parsed = JSON.parse(dataLines.join("\n"));
    if (eventName === "chunk" && typeof parsed.delta === "string") {
      onDelta(parsed.delta);
    } else if (eventName === "done") {
      finalResponse = parsed as ChatResponse;
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      if (part.trim()) processBlock(part);
    }
  }
  if (buffer.trim()) processBlock(buffer);
  if (!finalResponse) throw new Error("Stream ended without completion payload");
  return finalResponse;
}

export async function approveAction(actionId: string): Promise<ActionDecisionResponse> {
  const auth = await getAuthHeaders();
  let res = await fetch(`/api/actions/${encodeURIComponent(actionId)}/approve`, {
    method: "POST",
    headers: auth,
  });
  if (res.status === 401) {
    const refreshed = await getAuthHeaders(true);
    res = await fetch(`/api/actions/${encodeURIComponent(actionId)}/approve`, {
      method: "POST",
      headers: refreshed,
    });
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Approve failed: ${res.status}`);
  }
  return res.json();
}

export async function rejectAction(actionId: string): Promise<ActionDecisionResponse> {
  const auth = await getAuthHeaders();
  let res = await fetch(`/api/actions/${encodeURIComponent(actionId)}/reject`, {
    method: "POST",
    headers: auth,
  });
  if (res.status === 401) {
    const refreshed = await getAuthHeaders(true);
    res = await fetch(`/api/actions/${encodeURIComponent(actionId)}/reject`, {
      method: "POST",
      headers: refreshed,
    });
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Reject failed: ${res.status}`);
  }
  return res.json();
}

