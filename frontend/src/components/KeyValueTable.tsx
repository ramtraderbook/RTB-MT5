import { JsonBlock } from "./JsonBlock";

/** Generic over `T extends object` rather than fixed to
 * `Record<string, unknown>` so callers can pass typed API response objects
 * directly — no `as unknown as Record<string, unknown>` cast needed at call
 * sites (fix for the type-erasing cast pattern flagged in review). */
export function KeyValueTable<T extends object>({ data }: { data: T }) {
  const entries = Object.entries(data);
  return (
    <table className="key-value-table">
      <tbody>
        {entries.map(([key, value]) => (
          <tr key={key}>
            <th scope="row">{key}</th>
            <td>
              {value === null ? (
                "—"
              ) : typeof value === "object" ? (
                <JsonBlock value={value} />
              ) : (
                String(value)
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
