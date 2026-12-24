import { Button, Check, toast } from "@memento/ui";
import { useEffect, useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { Brand, Notice, Page } from "../components/Event";
import { FacePhoto } from "../components/FacePhoto";
import { References } from "../components/References";
import { ApiError, post, refreshMe, useAction } from "../lib/api";
import type { Me } from "../lib/types";

/** Face matching is an offer with an equal alternative. Nothing is preselected. */
export function Register({ me }: { me: Me }) {
  const navigate = useNavigate();
  const [agreed, setAgreed] = useState(false);
  const decide = useAction((granted: boolean) => post("/api/consent", { granted, notice_sha256: me.notice.sha256 }), {
    onSuccess: async (_, granted) => {
      await refreshMe();
      if (!granted) void navigate("/", { replace: true });
    },
    onError: (error) => {
      toast.bad(error);
      if (error instanceof ApiError) {
        setAgreed(false);
        void refreshMe();
      }
    },
  });

  // The next step starts at its heading, not where the button of the previous one was.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [me.registration, me.references.length]);

  if (!me.features.face_matching) return <Navigate to="/" replace />;

  if (me.registration !== "face") {
    return (
      <Page>
        <Brand />
        <h1 className="font-title text-[2rem] font-semibold leading-tight tracking-tight">
          Find photos of you by your face?
        </h1>
        <p className="mt-4 text-ink-2">
          If you like, a photo of your face is compared with the faces in the pictures of “{me.event.name}”. The
          organiser confirms the result before anything appears in your gallery.
        </p>
        <section className="mt-6 rounded-xl bg-panel p-5" aria-label="What face matching means">
          <Notice notice={me.notice} part="faces" />
        </section>
        <div className="mt-6 [&_label]:text-base [&_input]:mt-1 [&_input]:size-5">
          <Check checked={agreed} onChange={setAgreed}>
            I agree that a face profile is created from my photo and compared with the faces in this event’s photos and
            videos.
          </Check>
        </div>
        <div className="mt-6 grid gap-3">
          <Button
            size="lg"
            variant="primary"
            disabled={!agreed}
            busy={decide.isPending && decide.variables}
            onClick={() => decide.mutate(true)}
          >
            Continue with my face
          </Button>
          <Button
            size="lg"
            disabled={decide.isPending}
            busy={decide.isPending && !decide.variables}
            onClick={() => decide.mutate(false)}
          >
            Continue without face matching
          </Button>
        </div>
        <p className="mt-4 text-center text-sm text-ink-3">You can change this at any time under “You”.</p>
      </Page>
    );
  }

  const count = me.references.length;
  return (
    <Page>
      <Brand />
      <h1 className="font-title text-[2rem] font-semibold leading-tight tracking-tight">
        {count ? "Your photo is good to go" : "A photo of your face"}
      </h1>
      <p className="mt-3 text-ink-2">
        {count
          ? "One more photo helps if you look different in some pictures, for example with glasses, a hat or a beard."
          : "Look straight at the camera, in even light and without sunglasses. Only your face should be visible."}
      </p>
      {count > 0 && (
        <div className="mt-6">
          <References me={me} />
        </div>
      )}
      {count < 5 && <FacePhoto key={count} first={count === 0} />}
      <div className="mt-6 grid">
        <Button size="lg" variant={count ? "primary" : "ghost"} onClick={() => void navigate("/", { replace: true })}>
          {count ? "Done" : "Do this later"}
        </Button>
      </div>
    </Page>
  );
}
