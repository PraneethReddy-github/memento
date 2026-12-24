import { Button } from "@memento/ui";
import { Hourglass } from "lucide-react";
import { useNavigate } from "react-router";
import { Brand, Page } from "../components/Event";
import { useAction } from "../lib/api";
import type { Me } from "../lib/types";
import { signOut } from "./Join";

export function Waiting({ me }: { me: Me }) {
  const navigate = useNavigate();
  const leave = useAction(signOut, { onSuccess: () => void navigate("/") });
  return (
    <Page>
      <Brand />
      <Hourglass className="mb-5 mt-10 size-8 text-ink-3" strokeWidth={1.5} aria-hidden />
      <h1 className="font-title text-[2rem] font-semibold leading-tight">Hello {me.name}, almost there</h1>
      <p className="mt-4 text-ink-2" role="status">
        The organiser of “{me.event.name}” has to let you in. This page opens your gallery as soon as that happens. You
        can also close it and come back later with the same browser.
      </p>
      {me.features.face_matching && me.registration === "face" && me.references.length === 0 && (
        <Button size="lg" className="mt-8" onClick={() => void navigate("/register")}>
          Add a photo of your face
        </Button>
      )}
      <p className="mt-10 text-sm text-ink-3">
        Not {me.name}?{" "}
        <button
          type="button"
          className="font-semibold text-accent-text"
          disabled={leave.isPending}
          onClick={() => leave.mutate()}
        >
          Start again
        </button>
      </p>
    </Page>
  );
}
