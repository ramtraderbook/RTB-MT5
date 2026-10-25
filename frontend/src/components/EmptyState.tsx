export function EmptyState({ message = "No data", className, announce = false }: {
  message?: string;
  className?: string;
  /** Opt-in `role="status"` so pages with their own live region announce the result. */
  announce?: boolean;
}) {
  return <p className={className} role={announce ? "status" : undefined}>{message}</p>;
}
