"use client";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { useRouter } from "next/navigation";
import { ClusterDetail } from "./cluster-detail";
import { Button } from "@/components/ui/button";
import { ChevronLeft, X } from "lucide-react";

export function ClusterDetailOverlay({ id }: { id: string }) {
  const router = useRouter();
  const close = () => router.back();
  return (
    <Dialog open onOpenChange={(v) => !v && close()}>
      <DialogContent className="w-screen h-[100dvh] max-w-none rounded-none p-0 sm:rounded-lg sm:w-[min(880px,90vw)] sm:h-[min(900px,90vh)]">
        <div className="flex h-full flex-col">
          <div className="flex items-center justify-between border-b px-4 sm:px-6 h-12">
            <Button variant="ghost" size="sm" onClick={close} aria-label="Back to results">
              <ChevronLeft className="h-4 w-4 mr-1" /> Back to results
            </Button>
            <Button variant="ghost" size="icon" onClick={close} aria-label="Close">
              <X className="h-5 w-5" />
            </Button>
          </div>
          <div className="overflow-auto flex-1">
            <ClusterDetail id={id} />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
