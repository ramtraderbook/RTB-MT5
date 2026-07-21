export function EmptyState({ message = "No data" }: { message?: string }) {
  return <p>{message}</p>;
}
