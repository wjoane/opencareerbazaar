"use client";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { VisuallyHidden } from "@radix-ui/react-visually-hidden";
import { useRouter } from "next/navigation";
import { ClusterDetail } from "./cluster-detail";
import { Button } from "@/components/ui/button";
import { ChevronLeft, X } from "lucide-react";

export function ClusterDetailOverlay({ id }: { id: string }) {
  const router = useRouter();
  const close = () => router.back();
  return (
    <Dialog open onOpenChange={(v) => !v && close()}>
      <DialogContent
        hideCloseButton
        className="flex flex-col w-screen h-[100dvh] max-w-none rounded-none p-0 gap-0 sm:rounded-lg sm:w-[min(880px,90vw)] sm:h-[min(900px,90vh)]"
      >
        <VisuallyHidden>
          <DialogTitle>Job cluster details</DialogTitle>
        </VisuallyHidden>
        <div className="flex items-center justify-between border-b px-4 sm:px-6 h-12 shrink-0">
          <Button
            variant="ghost"
            size="sm"
            onClick={close}
            aria-label="Back to results"
          >
            <ChevronLeft className="h-4 w-4 mr-1" /> Back to results
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={close}
            aria-label="Close"
          >
            <X className="h-5 w-5" />
          </Button>
        </div>
        <div className="overflow-auto flex-1">
          <ClusterDetail id={id} />
        </div>
      </DialogContent>
    </Dialog>
  );
}
