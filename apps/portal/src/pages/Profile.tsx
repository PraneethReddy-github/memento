import { Button, Check, format, toast } from "@memento/ui";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { Notice, when } from "../components/Event";
import { References } from "../components/References";
import { Sheet } from "../components/Sheet";
import { call, del, post, queryClient, refreshMe, startOver, useAction } from "../lib/api";
import type { Me } from "../lib/types";
import { stopAll } from "../lib/uploads";
import { signOut } from "./Join";

type Ask = "withdraw" | "delete" | "sign-out" | null;

export function Profile({ me }: { me: Me }) {
  const navigate = useNavigate();
  const [ask, setAsk] = useState<Ask>(null);
  const [device, setDevice] = useState<{ url: string; expires_at: number; qr: string } | null>(null);
  const [uploads, setUploads] = useState(false);
  const close = (): void => setAsk(null);
  const link = useAction(() => post<NonNullable<typeof device>>("/api/device-link"), { onSuccess: setDevice });
  const withdraw = useAction(() => del("/api/consent"), {
    onSuccess: async () => {
      await refreshMe();
      void queryClient.invalidateQueries({ queryKey: ["gallery"] });
      close();
      toast.good("Your face data was deleted.");
    },
  });
  const out = useAction(signOut, { onSuccess: () => void navigate("/") });
  const leave = useAction(() => call("DELETE", `/api/me?uploads=${uploads}`), {
    onSuccess: async () => {
      stopAll();
      await startOver();
      void navigate("/");
      toast.good("Your details were deleted.");
    },
  });
  const matching = me.registration === "face";

  return (
    <div className="mx-auto max-w-2xl px-4 pt-[calc(1.5rem+env(safe-area-inset-top))]">
      <h1 className="font-title text-[1.75rem] font-semibold leading-tight tracking-tight">{me.name}</h1>
      <p className="mt-2 text-ink-2">
        {me.event.name}
        {when(me.event) && <span className="block text-[15px] text-ink-3">{when(me.event)}</span>}
      </p>

      {(me.features.face_matching || matching) && (
        <Part title="Face matching">
          {matching ? (
            <>
              <p className="text-ink-2">
                On. Your photos are compared only with this event’s pictures, on the organiser’s computer.
              </p>
              {me.references.length > 0 && (
                <div className="mb-3 mt-5">
                  <References me={me} />
                </div>
              )}
              <div className="mt-5 flex flex-wrap gap-2">
                {me.features.face_matching && me.references.length < 5 && (
                  <Button size="lg" onClick={() => void navigate("/register")}>
                    Add a photo
                  </Button>
                )}
                <Button size="lg" variant="ghost" className="!text-bad" onClick={() => setAsk("withdraw")}>
                  Turn off and delete my face data
                </Button>
              </div>
            </>
          ) : (
            <>
              <p className="text-ink-2">Off. The organiser can still add photos to your gallery by hand.</p>
              <Button size="lg" className="mt-4" onClick={() => void navigate("/register")}>
                Find photos of me by my face
              </Button>
            </>
          )}
        </Part>
      )}

      <Part title="Another device">
        <p className="text-ink-2">Open the same gallery on your computer or a second phone. The link works once.</p>
        <Button size="lg" className="mt-4" busy={link.isPending} onClick={() => link.mutate()}>
          Create a link for my other device
        </Button>
      </Part>

      <Part title="Your data">
        <details className="group rounded-xl bg-panel px-5">
          <summary className="flex min-h-12 items-center font-medium">How your data is handled</summary>
          <div className="pb-5">
            <Notice notice={me.notice} part="general" />
          </div>
        </details>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button size="lg" onClick={() => setAsk("sign-out")}>
            Sign out
          </Button>
          <Button size="lg" variant="ghost" className="!text-bad" onClick={() => setAsk("delete")}>
            Leave and delete my details
          </Button>
        </div>
      </Part>

      {device && (
        <Sheet
          title="Open on your other device"
          onClose={() => setDevice(null)}
          footer={
            <Button size="lg" variant="primary" onClick={() => void copy(device.url)}>
              Copy link
            </Button>
          }
        >
          <img src={device.qr} alt="QR code with your personal link" className="mx-auto my-2 size-60 rounded-xl" />
          <p className="mt-4 text-ink-2">
            Scan the code with the other device, or send yourself the link. Whoever opens it first is signed in as you,
            so do not share it. Valid until {format.moment(device.expires_at)}.
          </p>
          <p className="mt-3 select-all break-all rounded-lg bg-panel p-3 text-sm text-ink-2">{device.url}</p>
        </Sheet>
      )}
      {ask === "withdraw" && (
        <Question
          title="Turn off face matching?"
          action="Delete my face data"
          busy={withdraw.isPending}
          onConfirm={() => withdraw.mutate()}
          onClose={close}
        >
          Your reference photos and your face profile are erased. Pictures that were found by your face leave your
          gallery. Pictures the organiser added by hand stay.
        </Question>
      )}
      {ask === "sign-out" && (
        <Question
          title="Sign out?"
          action="Sign out"
          busy={out.isPending}
          onConfirm={() => out.mutate()}
          onClose={close}
        >
          To come back, you need a new link from the organiser or from another device on which you are still signed in.
        </Question>
      )}
      {ask === "delete" && (
        <Question
          title="Leave this event?"
          action="Leave and delete"
          busy={leave.isPending}
          onConfirm={() => leave.mutate()}
          onClose={close}
        >
          Your name, reference photos, face profile, favorites and prepared downloads are deleted, and your access ends.
          This cannot be undone.
          <span className="mt-4 block [&_input]:mt-1 [&_input]:size-5 [&_label]:text-base">
            <Check checked={uploads} onChange={setUploads}>
              Also delete the photos and videos I uploaded
            </Check>
          </span>
        </Question>
      )}
    </div>
  );
}

async function copy(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
    toast.good("Link copied.");
  } catch {
    // Browsers allow this only on encrypted connections; the link is selectable below the code.
    toast.bad("The browser does not allow copying here. Touch and hold the link to copy it.");
  }
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-10">
      <h2 className="mb-2 text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Question({
  title,
  action,
  busy,
  children,
  onConfirm,
  onClose,
}: {
  title: string;
  action: string;
  busy: boolean;
  children: ReactNode;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Sheet
      title={title}
      onClose={onClose}
      footer={
        <>
          <Button size="lg" variant="danger" busy={busy} onClick={onConfirm}>
            {action}
          </Button>
          <Button size="lg" onClick={onClose}>
            Cancel
          </Button>
        </>
      }
    >
      <div className="leading-relaxed text-ink-2">{children}</div>
    </Sheet>
  );
}
