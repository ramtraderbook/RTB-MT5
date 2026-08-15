import type { ApiResult } from "../api/client";

type ErrorResult<T> = Exclude<ApiResult<T>, { kind: "ok" }>;

/** Renders the error branch of an `ApiResult`, per the status taxonomy
 * (spec `frontend-shell`, "Loading/error/empty state parity") — every
 * view uses this same mapping instead of inventing its own error text. */
export function ErrorMessage<T>({ result }: { result: ErrorResult<T> }) {
  switch (result.kind) {
    case "notFound":
      return <p role="alert">Not found: {result.detail}</p>;
    case "validationError":
      return (
        <div role="alert">
          <p>Validation error</p>
          <ul>
            {result.fieldErrors.map((fieldError, index) => (
              <li key={`${index}-${fieldError.field}`}>
                {fieldError.field}: {fieldError.message}
              </li>
            ))}
          </ul>
        </div>
      );
    case "backendError":
      return (
        <div role="alert">
          <p>{result.message}</p>
          <p>
            {result.status === 0
              ? "The application could not read a valid response. Check that the backend is running."
              : "The backend could not complete this request. No successful result was recorded."}
          </p>
          <button type="button" onClick={() => window.location.reload()}>
            Retry
          </button>
        </div>
      );
  }
}
