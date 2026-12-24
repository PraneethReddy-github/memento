import { Button, Field, Input, Note, Spinner } from "@memento/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { Brand, EventHeader, Notice, Page } from "../components/Event";
import { ApiError, call, post, queryClient, startOver } from "../lib/api";
import type { Invitation, Me } from "../lib/types";
import { stopAll } from "../lib/uploads";
import { Landing } from "./Landing";

export function Join({ token, me }: { token: string; me: Me | null }) {
  const navigate = useNavigate();
  const [name, setName] = useState<string | null>(null);
  const [pin, setPin] = useState("");
  const invitation = useQuery({
    queryKey: ["invitation", token],
    queryFn: () => post<Invitation>("/api/invitation", { token }),
    enabled: token.length >= 16,
    staleTime: Infinity,
  });
  const cover = useQuery({
    queryKey: ["invitation", token, "cover"],
    // The token travels in a header, so the picture cannot simply be a link.
    queryFn: async () => {
      const answer = await fetch("/api/invitation/cover", { headers: { "x-invitation": token } });
      return answer.ok ? URL.createObjectURL(await answer.blob()) : null;
    },
    enabled: Boolean(invitation.data?.event.has_cover) && invitation.data?.kind !== "device",
    staleTime: Infinity,
  });
  const join = useMutation({
    mutationFn: () => {
      const info = invitation.data!;
      return post("/api/join", {
        token,
        ...(info.kind === "device"
          ? {}
          : { name: name ?? info.name, notice_sha256: info.notice.sha256, ...(pin ? { pin } : {}) }),
      });
    },
    onSuccess: async () => {
      stopAll();
      await startOver();
      void navigate("/", { replace: true });
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "notice_changed")
        void queryClient.invalidateQueries({ queryKey: ["invitation", token] });
    },
  });

  if (token.length < 16) return <Landing />;
  if (invitation.isPending) {
    return (
      <div className="grid min-h-dvh place-items-center">
        <Spinner className="size-7 text-ink-3" />
      </div>
    );
  }
  if (invitation.isError) {
    return (
      <Page>
        <Brand />
        <h1 className="font-title text-[2rem] font-semibold leading-tight">This invitation does not work</h1>
        <p className="mt-4 text-ink-2">{invitation.error.message}</p>
        <p className="mt-3 text-ink-2">Ask the organiser for a new link.</p>
        <Button size="lg" className="mt-8" busy={invitation.isFetching} onClick={() => void invitation.refetch()}>
          Try again
        </Button>
        {me && (
          <Button size="lg" variant="ghost" className="ml-2 mt-8" onClick={() => void navigate("/")}>
            Back to my gallery
          </Button>
        )}
      </Page>
    );
  }

  const info = invitation.data;
  const pinError = join.error instanceof ApiError && join.error.code.startsWith("pin") ? join.error.message : null;
  const shown = name ?? info.name;
  const already = me && (
    <div className="mt-6">
      <Note
        action={
          <button
            type="button"
            className="shrink-0 py-2 font-semibold text-accent-text"
            onClick={() => void navigate("/")}
          >
            Open it
          </button>
        }
      >
        You are signed in as {me.name} for “{me.event.name}”. Continuing here signs you out there. To return, you need a
        link from the organiser.
      </Note>
    </div>
  );

  return (
    <Page>
      <Brand />
      <EventHeader event={info.event} cover={cover.data ?? null} />
      {already}
      <form
        className="mt-8 grid gap-5"
        onSubmit={(e) => {
          e.preventDefault();
          join.mutate();
        }}
      >
        {info.kind === "device" ? (
          <p className="text-ink-2">
            This link signs this device in as <strong className="font-semibold text-ink">{info.name}</strong>. It works
            once.
          </p>
        ) : (
          <>
            <Field label="Your name" hint="The organiser sees it to know who you are.">
              {(p) => (
                <Input
                  {...p}
                  required
                  maxLength={80}
                  autoComplete="name"
                  value={shown}
                  onChange={(e) => setName(e.target.value)}
                  className="h-12 text-base"
                />
              )}
            </Field>
            {info.needs_pin && (
              <Field label="Event PIN" hint="You get it from the organiser, separately from the link." error={pinError}>
                {(p) => (
                  <Input
                    {...p}
                    required
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    pattern="[0-9]{4,10}"
                    maxLength={10}
                    value={pin}
                    onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))}
                    className="h-12 w-40 text-lg tracking-[0.2em]"
                  />
                )}
              </Field>
            )}
            <section aria-labelledby="notice" className="rounded-xl bg-panel p-5">
              <h2 id="notice" className="mb-3 font-semibold">
                How your data is handled
              </h2>
              <Notice notice={info.notice} part="general" />
            </section>
          </>
        )}
        {join.error && !pinError && (
          <p role="alert" className="text-bad">
            {join.error.message}
          </p>
        )}
        <Button type="submit" size="lg" variant="primary" busy={join.isPending}>
          {info.kind === "device" ? "Sign in on this device" : "Accept and join"}
        </Button>
        {info.kind !== "device" && info.needs_approval && (
          <p className="text-center text-sm text-ink-3">The organiser confirms you before you can see anything.</p>
        )}
      </form>
    </Page>
  );
}

/** Used by the profile and the waiting page. */
export async function signOut(): Promise<void> {
  await call("POST", "/api/sign-out", { json: {} });
  stopAll();
  await startOver();
}
