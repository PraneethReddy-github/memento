import { Button, Field, Input, Mark, Note } from "@memento/ui";
import { CircleAlert, Info } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { useTheme } from "../lib/theme";
import { authenticate } from "../lib/web";

const SHORTEST = 10;

function Card({ title, lead, children }: { title: string; lead: string; children: ReactNode }) {
  useTheme(undefined);
  return (
    <main className="grid min-h-full place-items-center overflow-y-auto p-6">
      <div className="grid w-full max-w-sm gap-6">
        <Mark className="size-10 text-accent" />
        <div className="grid gap-1.5">
          <h1 className="text-xl font-semibold">{title}</h1>
          <p className="leading-relaxed text-ink-2">{lead}</p>
        </div>
        {children}
      </div>
    </main>
  );
}

function useSubmit(run: () => Promise<void>) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = (e: FormEvent): void => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    run().catch((failure: Error) => {
      setError(failure.message);
      setBusy(false);
    });
  };
  return { error, busy, submit };
}

const Problem = ({ children }: { children: string | null }) =>
  children && (
    <div role="alert">
      <Note tone="bad" icon={<CircleAlert />}>
        {children}
      </Note>
    </div>
  );

export function SignIn() {
  const [password, setPassword] = useState("");
  const { error, busy, submit } = useSubmit(() => authenticate("sign-in", { password }));
  return (
    <Card title="Welcome back" lead="After a restart, galleries stay closed for everyone until you sign in once.">
      <form className="grid gap-4" onSubmit={submit}>
        <Field label="Password">
          {(p) => (
            <Input
              {...p}
              autoFocus
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          )}
        </Field>
        <Problem>{error}</Problem>
        <Button type="submit" variant="primary" busy={busy} disabled={!password}>
          Sign in
        </Button>
      </form>
    </Card>
  );
}

export function ChoosePassword() {
  const linked = new URLSearchParams(location.hash.slice(1)).get("setup") ?? "";
  const [code, setCode] = useState(linked);
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const { error, busy, submit } = useSubmit(async () => {
    await authenticate("setup", { code, password });
    // The code is used up and has no place in the address any more.
    history.replaceState(null, "", "/#/");
  });
  const mismatch = repeat !== "" && repeat !== password;
  return (
    <Card title="Choose your password" lead="It opens this page and locks the key that protects face data.">
      <form className="grid gap-4" onSubmit={submit}>
        {!linked && (
          <Field label="Setup code" hint="Shown by “docker compose logs memento”.">
            {(p) => <Input {...p} autoComplete="off" value={code} onChange={(e) => setCode(e.target.value)} />}
          </Field>
        )}
        <Field label="Password" hint={`At least ${SHORTEST} characters. Several random words are a good choice.`}>
          {(p) => (
            <Input
              {...p}
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          )}
        </Field>
        <Field label="Repeat the password" error={mismatch ? "The passwords are different." : null}>
          {(p) => (
            <Input
              {...p}
              type="password"
              autoComplete="new-password"
              value={repeat}
              onChange={(e) => setRepeat(e.target.value)}
            />
          )}
        </Field>
        <Note icon={<Info />}>
          Nobody can reset it. Without it, only a backup and its passphrase bring face data and events back.
        </Note>
        <Problem>{error}</Problem>
        <Button
          type="submit"
          variant="primary"
          busy={busy}
          disabled={!code.trim() || password.length < SHORTEST || repeat !== password}
        >
          Continue
        </Button>
      </form>
    </Card>
  );
}
