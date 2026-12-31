import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

interface ReplaceDialogProps {
  open: boolean;
  profileName: string;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
}

/** Asks before an extraction overwrites a profile that already holds data. */
export function ReplaceDialog({
  open,
  profileName,
  onOpenChange,
  onConfirm,
}: ReplaceDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Replace the data in “{profileName}”?</DialogTitle>
          <DialogDescription>
            The data read from the resume replaces everything in this profile,
            including your own edits. To keep them, cancel and duplicate the
            profile first.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={onConfirm}>Replace data</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
