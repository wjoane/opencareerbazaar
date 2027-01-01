"use client";
import { PortalIcon } from "./portal-icon";
import { ExternalLink } from "lucide-react";
import { isSafeHttpUrl } from "@/lib/url";

export function PortalLink({
  portalId,
  portalName,
  filename,
  url,
}: {
  portalId: string;
  portalName: string;
  filename: string | null;
  url: string;
}) {
  const safe = isSafeHttpUrl(url);
  const host = safe ? new URL(url).host : null;

  const body = (
    <>
      <PortalIcon
        filename={filename}
        portalId={portalId}
        portalName={portalName}
        size={32}
      />
      <div className="flex-1 min-w-0">
        <p className="font-medium">{portalName}</p>
        <p className="text-xs text-muted-foreground truncate">
          {host ?? "Link unavailable"}
        </p>
      </div>
    </>
  );

  if (!safe) {
    return (
      <div className="flex items-center gap-3 p-3 rounded-lg border text-muted-foreground">
        {body}
      </div>
    );
  }

  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`Apply on ${portalName}`}
      className="flex items-center gap-3 p-3 rounded-lg border hover:border-primary/40 hover:bg-accent/40 transition"
    >
      {body}
      <span className="inline-flex items-center text-sm font-medium text-primary">
        Apply <ExternalLink className="ml-1 h-3.5 w-3.5" />
      </span>
    </a>
  );
}
