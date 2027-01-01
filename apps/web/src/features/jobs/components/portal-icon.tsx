"use client";
import Image from "next/image";
import { useState } from "react";
import { cn } from "@/lib/utils";

const PALETTE = [
  "bg-slate-200 text-slate-800",
  "bg-amber-200 text-amber-900",
  "bg-emerald-200 text-emerald-900",
  "bg-sky-200 text-sky-900",
  "bg-rose-200 text-rose-900",
  "bg-violet-200 text-violet-900",
  "bg-lime-200 text-lime-900",
  "bg-orange-200 text-orange-900",
];

function hashIndex(input: string, mod: number): number {
  let h = 0;
  for (let i = 0; i < input.length; i++) h = (h * 31 + input.charCodeAt(i)) | 0;
  return Math.abs(h) % mod;
}

export function PortalIcon({
  filename,
  portalId,
  portalName,
  size = 28,
  className,
}: {
  filename: string | null;
  portalId: string;
  portalName: string;
  size?: number;
  className?: string;
}) {
  const [failed, setFailed] = useState(false);
  const px = `${size}px`;
  const monogram = portalName.slice(0, 2).toUpperCase();
  const palette = PALETTE[hashIndex(portalId, PALETTE.length)];

  if (!filename || failed) {
    return (
      <span
        aria-label={portalName}
        title={portalName}
        className={cn(
          "inline-flex items-center justify-center rounded-full font-semibold text-[10px] border-2 border-white",
          palette,
          className,
        )}
        style={{ width: px, height: px }}
      >
        {monogram}
      </span>
    );
  }
  return (
    <Image
      src={`/portal-icons/${filename}`}
      alt={portalName}
      title={portalName}
      width={size}
      height={size}
      onError={() => setFailed(true)}
      className={cn(
        "rounded-full bg-white border-2 border-white object-cover",
        className,
      )}
      unoptimized
    />
  );
}
