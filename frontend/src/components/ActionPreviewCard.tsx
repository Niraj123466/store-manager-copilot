import type { ActionDecisionResponse, ActionPreview } from "../api/client";

interface ActionPreviewCardProps {
  preview: ActionPreview;
  decision?: ActionDecisionResponse;
  busy: boolean;
  onApprove: (actionId: string) => void;
  onReject: (actionId: string) => void;
}

export function ActionPreviewCard({
  preview,
  decision,
  busy,
  onApprove,
  onReject,
}: ActionPreviewCardProps) {
  const status = decision?.status ?? preview.status;
  return (
    <div className="preview-card" data-testid={`preview-${preview.action_id}`}>
      <strong>Action Preview ({preview.action_type})</strong>
      <div>{preview.preview_summary}</div>
      <div>
        <small>Action ID: {preview.action_id} | Status: {status}</small>
      </div>
      {decision?.reference_id ? (
        <div data-testid="reference-id-result">
          <strong>Reference ID: {decision.reference_id}</strong>
        </div>
      ) : null}
      {status === "pending" ? (
        <div className="preview-actions">
          <button
            type="button"
            className="btn-approve"
            disabled={busy}
            onClick={() => onApprove(preview.action_id)}
          >
            Approve
          </button>
          <button
            type="button"
            className="btn-reject"
            disabled={busy}
            onClick={() => onReject(preview.action_id)}
          >
            Reject
          </button>
        </div>
      ) : null}
    </div>
  );
}

