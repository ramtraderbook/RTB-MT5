import { Component, type ErrorInfo, type ReactNode } from "react";
import { ErrorMessage } from "./ErrorMessage";

interface AppErrorBoundaryProps {
  children: ReactNode;
}

interface AppErrorBoundaryState {
  failed: boolean;
}

/** Top-level error boundary mounted in `main.tsx`.
 *
 * `apiFetch` is contractually non-throwing and every view maps its
 * `ApiResult` to a loading/error/empty state, so this boundary is not the
 * app's error-handling strategy — it is the last resort for an UNEXPECTED
 * render-time throw (a malformed value reaching a render path, a bug in a
 * component). React unmounts the whole tree when such a throw is
 * uncaught, which produces a white page with no explanation; this
 * converts that into the same visible `role="alert"` message every other
 * failure uses.
 *
 * A class is required: `getDerivedStateFromError`/`componentDidCatch` have
 * no hook equivalent in React 19. */
export class AppErrorBoundary extends Component<AppErrorBoundaryProps, AppErrorBoundaryState> {
  constructor(props: AppErrorBoundaryProps) {
    super(props);
    this.state = { failed: false };
  }

  static getDerivedStateFromError(): AppErrorBoundaryState {
    return { failed: true };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    // The boundary must not swallow the diagnosis: the user sees a generic
    // message, the developer still gets the stack in the console.
    console.error("Unhandled render error", error, errorInfo.componentStack);
  }

  render(): ReactNode {
    if (this.state.failed) {
      return (
        <ErrorMessage
          result={{
            kind: "backendError",
            status: 0,
            message: "Unexpected application error. Reload the page to try again.",
          }}
        />
      );
    }
    return this.props.children;
  }
}
