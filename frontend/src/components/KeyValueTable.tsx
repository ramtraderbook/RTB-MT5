import { JsonBlock } from "./JsonBlock";

export function KeyValueTable({ data }: { data: Record<string, unknown> }) {
  const entries = Object.entries(data);
  return (
    <table>
      <tbody>
        {entries.map(([key, value]) => (
          <tr key={key}>
            <th scope="row">{key}</th>
            <td>
              {value !== null && typeof value === "object" ? (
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
