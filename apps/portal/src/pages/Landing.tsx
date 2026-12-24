import { Button, Field, Input } from "@memento/ui";
import { useState } from "react";
import { useNavigate } from "react-router";
import { Brand, Page } from "../components/Event";

/** For visitors without access. Also the way back in after opening the app from the home screen. */
export function Landing() {
  const navigate = useNavigate();
  const [link, setLink] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <Page>
      <Brand />
      <h1 className="font-title text-[2.25rem] font-semibold leading-[1.08] tracking-tight">Open your invitation</h1>
      <p className="mt-4 text-ink-2">
        This gallery is only for people who were invited. Scan the QR code again or open the link you received from the
        organiser.
      </p>
      <form
        className="mt-8 grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          const token = link.trim().split("#").pop() ?? "";
          if (/^[A-Za-z0-9_-]{16,120}$/.test(token)) void navigate(`/join#${token}`);
          else setError("This is not a complete invitation link.");
        }}
      >
        <Field label="Or paste the link here" error={error}>
          {(p) => (
            <Input
              {...p}
              value={link}
              onChange={(e) => {
                setLink(e.target.value);
                setError(null);
              }}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              className="h-12 text-base"
            />
          )}
        </Field>
        <Button type="submit" size="lg" variant="primary" disabled={!link.trim()}>
          Continue
        </Button>
      </form>
    </Page>
  );
}
