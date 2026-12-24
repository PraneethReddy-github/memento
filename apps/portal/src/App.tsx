import { Button, Mark, Spinner } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import { CloudOff } from "lucide-react";
import { Navigate, Route, Routes, useLocation } from "react-router";
import { Shell } from "./components/Shell";
import { fetchMe } from "./lib/api";
import { Downloads } from "./pages/Downloads";
import { Gallery } from "./pages/Gallery";
import { Join } from "./pages/Join";
import { Landing } from "./pages/Landing";
import { Profile } from "./pages/Profile";
import { Register } from "./pages/Register";
import { Uploads } from "./pages/Uploads";
import { Waiting } from "./pages/Waiting";

export function App() {
  const { pathname, hash } = useLocation();
  const {
    data: me,
    errorUpdateCount,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ["me"],
    queryFn: fetchMe,
    // Approval and matches happen on the organiser's side while this page is open.
    refetchInterval: ({ state: { data } }) =>
      data?.status === "pending" ? 8_000 : data ? 30_000 : data === null ? false : 15_000,
  });

  if (me === undefined) {
    if (errorUpdateCount) return <Away busy={isFetching} onRetry={() => void refetch()} />;
    return (
      <div className="grid min-h-dvh place-items-center">
        <Spinner className="size-7 text-ink-3" />
      </div>
    );
  }
  // A new link starts a new form, even when the previous one was already open in this tab.
  if (pathname === "/join") return <Join key={hash} token={hash.slice(1)} me={me} />;
  if (!me) return <Landing />;
  if (pathname === "/register") return <Register me={me} />;
  if (me.registration === "undecided" && me.features.face_matching) return <Navigate to="/register" replace />;
  if (me.status !== "active") return <Waiting me={me} />;
  return (
    <Shell me={me}>
      <Routes>
        <Route path="/" element={<Gallery me={me} />} />
        {me.features.contributions && <Route path="/uploads" element={<Uploads me={me} />} />}
        {me.features.downloads && <Route path="/downloads" element={<Downloads />} />}
        <Route path="/profile" element={<Profile me={me} />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Shell>
  );
}

function Away({ busy, onRetry }: { busy: boolean; onRetry: () => void }) {
  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col justify-center px-6 py-12">
      <Mark className="mb-8 size-9 text-accent" />
      <h1 className="font-title text-3xl font-semibold leading-tight">The gallery is not reachable</h1>
      <p className="mt-4 text-ink-2">
        The photos are on the organiser’s own computer. They can be opened while it is switched on, connected and
        sharing.
      </p>
      <p className="mt-3 text-ink-2">
        If you should be in the same Wi-Fi, check that your phone uses it. This page keeps trying by itself.
      </p>
      <Button
        size="lg"
        className="mt-8 self-start"
        busy={busy}
        icon={<CloudOff className="size-5" />}
        onClick={onRetry}
      >
        Try again
      </Button>
    </main>
  );
}
