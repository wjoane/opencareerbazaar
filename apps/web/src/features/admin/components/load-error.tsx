import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";

interface LoadErrorProps {
  error: Error;
  subject: string;
  onRetry: () => void;
}

/** Error box for admin pages: explains missing rights, offers a retry otherwise. */
export function LoadError({ error, subject, onRetry }: LoadErrorProps) {
  const forbidden = error instanceof ApiError && error.status === 403;
  return (
    <div
      role="alert"
      className="rounded border border-destructive/60 bg-destructive/10 p-4 text-sm"
    >
      {forbidden ? (
        "Access denied. You need an administrator account to view this page."
      ) : (
        <>
          Couldn&apos;t load {subject} data.{" "}
          <Button variant="link" onClick={onRetry}>
            Retry
          </Button>
        </>
      )}
    </div>
  );
}
