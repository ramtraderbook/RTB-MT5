import { Type } from "typebox";
import boundary from "../../scripts/research_boundary.mjs";

// Project-local Pi entrypoint. Keep this canonical path shared with optional launchers.
export * from "../../scripts/research_boundary.mjs";
export default function rtbBoundary(pi: Parameters<typeof boundary>[0]) {
  return boundary(pi, Type);
}
