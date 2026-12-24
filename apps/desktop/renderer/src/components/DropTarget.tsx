import { ImageDown } from "lucide-react";
import { useEffect, useState } from "react";
import { filesIn } from "../lib/send";
import { useDialogs } from "../lib/store";
import { inBrowser } from "../lib/web";

/** Files and folders dropped anywhere on the window open the import dialog. */
export function DropTarget() {
  const show = useDialogs((s) => s.show);
  const [over, setOver] = useState(false);
  useEffect(() => {
    let depth = 0;
    const files = (e: DragEvent): boolean => Boolean(e.dataTransfer?.types.includes("Files"));
    const enter = (e: DragEvent): void => {
      if (!files(e)) return;
      e.preventDefault();
      depth += 1;
      setOver(true);
    };
    const leave = (): void => {
      depth = Math.max(0, depth - 1);
      if (depth === 0) setOver(false);
    };
    const drop = (e: DragEvent): void => {
      e.preventDefault();
      depth = 0;
      setOver(false);
      if (inBrowser && e.dataTransfer) {
        void filesIn(e.dataTransfer).then((found) => found.length && show({ kind: "import", files: found }));
        return;
      }
      const paths = [...(e.dataTransfer?.files ?? [])].map((f) => window.memento.pathOf(f)).filter(Boolean);
      if (paths.length) show({ kind: "import", paths });
    };
    const allow = (e: DragEvent): void => e.preventDefault();
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragleave", leave);
    window.addEventListener("dragover", allow);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("dragover", allow);
      window.removeEventListener("drop", drop);
    };
  }, [show]);
  if (!over) return null;
  return (
    <div className="pointer-events-none fixed inset-0 z-50 grid animate-fade place-items-center bg-scrim p-6">
      <div className="grid size-full place-items-center rounded-xl border-2 border-dashed border-accent bg-canvas/80">
        <p className="flex items-center gap-3 text-lg font-semibold">
          <ImageDown className="size-6 text-accent-text" /> Drop to add photos and videos
        </p>
      </div>
    </div>
  );
}
