interface ReferenceBadgeProps {
  storeId: string;
  referenceDate: string;
}

export function ReferenceBadge({ storeId, referenceDate }: ReferenceBadgeProps) {
  return (
    <div className="ref-badge" data-testid="reference-badge">
      Store: {storeId} | Operating Date: {referenceDate}
    </div>
  );
}

