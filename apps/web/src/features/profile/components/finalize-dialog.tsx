"use client";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

interface FinalizeDialogProps {
  open: boolean;
  profileName: string;
  pending: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
}

/**
 * Confirmation dialog for finalizing a profile. The copy carries two
 * commitments the user must acknowledge: the profile content becomes
 * immutable, and matching sends a redacted copy of the profile to external
 * LLM providers (the free-LLM-pool egress disclosure, decision #5 of the
 * M26-M30 spec).
 */
export function FinalizeDialog({
  open,
  profileName,
  pending,
  onOpenChange,
  onConfirm,
}: FinalizeDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Finalize “{profileName}”?</DialogTitle>
          <DialogDescription asChild>
            <div className="space-y-3 text-left">
              <p>
                Finalizing locks this profile: its content becomes immutable and
                can no longer be edited or re-extracted. To keep iterating,
                duplicate the profile and edit the copy.
              </p>
              <p>
                Once finalized, job matching sends a redacted version of this
                profile — with your name, email, phone number, and links removed
                — to external LLM providers via the free-LLM pool.
              </p>
            </div>
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button onClick={onConfirm} disabled={pending}>
            {pending ? "Finalizing…" : "Finalize profile"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
