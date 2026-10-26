export function EmptyState({ message = "No data", className, announce = false }: {
  message?: string;
  className?: string;
  /** Opt-in `role="status"` so pages with their own live region announce the result. */
  announce?: boolean;
}) {
  const emptyClass = ["app-empty", className].filter(Boolean).join(" ");
  return <p className={emptyClass} role={announce ? "status" : undefined}>{message}</p>;
}
