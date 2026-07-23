import { Link, useLocation } from "react-router-dom";
import { ErrorMessage } from "../components/ErrorMessage";

/** Catch-all screen for any URL the route table in `App` does not match —
 * a typo, a stale bookmark or a trailing slash. Without it, an unmatched
 * URL renders an empty `<main>`: the one screen state in the app that had
 * no loading/error/empty parity (spec `frontend-shell`, "Loading/error/
 * empty state parity").
 *
 * The message is rendered through the shared `ErrorMessage` in its
 * `notFound` branch rather than through bespoke markup, so an unmatched
 * URL looks exactly like a 404 coming back from the backend. */
export function NotFoundPage() {
  const location = useLocation();

  return (
    <div>
      <ErrorMessage result={{ kind: "notFound", detail: `no page matches ${location.pathname}` }} />
      <Link to="/">Back to campaigns</Link>
    </div>
  );
}
