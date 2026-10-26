import type { ApiResult } from "../api/client";

type ErrorResult<T> = Exclude<ApiResult<T>, { kind: "ok" }>;

/** Renders the error branch of an `ApiResult`, per the status taxonomy
 * (spec `frontend-shell`, "Loading/error/empty state parity") — every
 * view uses this same mapping instead of inventing its own error text. */
export function ErrorMessage<T>({
  result,
  onRetry,
  offerReload = true,
  className,
}: {
  result: ErrorResult<T>;
  onRetry?: () => void;
  /** False when the page keeps its own refresh control and typed input. */
  offerReload?: boolean;
  className?: string;
}) {
  // Themed as a danger alert everywhere; a page may add its own class beside it.
  const alertClass = ["app-alert", "app-alert-danger", className].filter(Boolean).join(" ");
  switch (result.kind) {
    case "notFound":
      return <p role="alert" className={alertClass}>Not found: {result.detail}</p>;
    case "validationError":
      return (
        <div role="alert" className={alertClass}>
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
      const operationRetryAllowed =
        onRetry !== undefined && (result.status === 0 || result.status >= 500);
      return (
        <div role="alert" className={alertClass}>
          <p>{result.message}</p>
          <p>
            {result.message === "Network error"
              ? "The backend could not be reached. Check that it is running and try again."
              : "The backend could not complete this request. No successful result was recorded."}
          </p>
          {onRetry === undefined ? (offerReload ? (
            <button type="button" onClick={() => window.location.reload()}>
              Reload page
            </button>
          ) : null) : operationRetryAllowed ? (
            <button type="button" onClick={onRetry}>
              Retry request
            </button>
          ) : null}
        </div>
      );
  }
}
