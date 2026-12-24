import { Button, Mark, Note, Spinner, Toasts } from "@memento/ui";
import { CircleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router";
import type { BackendState } from "../../electron/bridge";
import { Commands } from "./components/Commands";
import { DropTarget } from "./components/DropTarget";
import { CreateEventDialog } from "./components/EventDialog";
import { FolderPicker } from "./components/FolderPicker";
import { ImportDialog } from "./components/ImportDialog";
import { Sidebar } from "./components/Sidebar";
import { useLiveUpdates } from "./lib/live";
import { useSettings } from "./lib/queries";
import { useDialogs, usePreferences } from "./lib/store";
import { useTheme } from "./lib/theme";
import { ActivityPage } from "./pages/Activity";
import { CategoriesPage } from "./pages/Categories";
import { CollectionPage } from "./pages/Collection";
import { CollectionsPage } from "./pages/Collections";
import { EventPage } from "./pages/Event";
import { EventsPage } from "./pages/Events";
import { LibraryPage } from "./pages/Library";
import { MapPage } from "./pages/Map";
import { OverviewPage } from "./pages/Overview";
import { ParticipantPage } from "./pages/Participant";
import { PeoplePage } from "./pages/People";
import { PersonPage } from "./pages/Person";
import { QueuePage } from "./pages/Queue";
import { SettingsPage } from "./pages/Settings";
import { SetupPage } from "./pages/Setup";
import { SharingPage } from "./pages/Sharing";
import { ChoosePassword, SignIn } from "./pages/SignIn";
import { SimilarPage } from "./pages/Similar";
import { UploadsPage } from "./pages/Uploads";

export function App() {
  const [backend, setBackend] = useState<BackendState>({ state: "starting" });
  useEffect(() => {
    void window.memento.backend.current().then(setBackend);
    return window.memento.backend.onChange(setBackend);
  }, []);
  if (backend.state === "failed") return <Failed state={backend} />;
  if (backend.state === "new") return <ChoosePassword />;
  if (backend.state === "locked") return <SignIn />;
  if (backend.state !== "ready") return <Starting />;
  return <Ready />;
}

function Starting() {
  useTheme(undefined);
  return (
    <div className="drag grid h-full place-items-center">
      <div className="grid animate-fade justify-items-center gap-4 text-ink-2">
        <Mark className="size-12 text-accent" />
        <p className="flex items-center gap-2">
          <Spinner className="size-3.5" /> Opening your library
        </p>
      </div>
    </div>
  );
}

function Failed({ state }: { state: Extract<BackendState, { state: "failed" }> }) {
  useTheme(undefined);
  return (
    <div className="drag grid h-full place-items-center p-8">
      <div className="no-drag grid w-full max-w-lg gap-4">
        <h1 className="text-xl font-semibold">Your library could not be opened</h1>
        <Note tone="bad" icon={<CircleAlert />}>
          <span data-selectable>{state.message || "The processing service stopped unexpectedly."}</span>
        </Note>
        <p className="leading-relaxed text-ink-2">
          Your photos and settings are still on this computer. Try again first. If it keeps failing, the log says why:
          <br />
          <code className="text-xs">{state.log}</code>
        </p>
        <div className="flex gap-2">
          <Button variant="primary" onClick={() => void window.memento.backend.restart()}>
            Try again
          </Button>
          <Button onClick={() => void window.memento.openLogs()}>Open logs</Button>
        </div>
      </div>
    </div>
  );
}

function Ready() {
  useLiveUpdates();
  const { data: settings } = useSettings();
  useTheme(settings?.appearance);
  const sidebar = usePreferences((s) => s.sidebar);
  const dialog = useDialogs((s) => s.open);
  const show = useDialogs((s) => s.show);
  const ready = settings?.setup_complete;

  useEffect(() => {
    if (!ready) return;
    const onKey = (e: KeyboardEvent): void => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        show({ kind: "commands" });
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "i") {
        e.preventDefault();
        show({ kind: "import" });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [ready, show]);

  if (!settings) return <Starting />;
  if (!settings.setup_complete)
    return (
      <>
        <SetupPage settings={settings} />
        <FolderPicker />
        <Toasts />
      </>
    );
  return (
    <div className="flex h-full">
      {sidebar && <Sidebar />}
      <main className="flex min-w-0 flex-1 flex-col">
        <Routes>
          <Route index element={<OverviewPage />} />
          <Route path="events" element={<EventsPage />} />
          <Route path="events/:id" element={<EventPage />} />
          <Route path="library" element={<LibraryPage />} />
          <Route path="library/similar" element={<SimilarPage />} />
          <Route path="library/map" element={<MapPage />} />
          <Route path="people" element={<PeoplePage />} />
          <Route path="people/:id" element={<PersonPage />} />
          <Route path="participants/:id" element={<ParticipantPage />} />
          <Route path="collections" element={<CollectionsPage />} />
          <Route path="collections/:id" element={<CollectionPage />} />
          <Route path="categories" element={<CategoriesPage />} />
          <Route path="uploads" element={<UploadsPage />} />
          <Route path="queue" element={<QueuePage />} />
          <Route path="sharing" element={<SharingPage />} />
          <Route path="activity" element={<ActivityPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <DropTarget />
      {dialog?.kind === "commands" && <Commands />}
      {dialog?.kind === "create-event" && <CreateEventDialog />}
      {dialog?.kind === "import" && (
        <ImportDialog
          key={(dialog.paths ?? []).join()}
          {...(dialog.paths ? { paths: dialog.paths } : {})}
          {...(dialog.files ? { files: dialog.files } : {})}
          {...(dialog.eventId ? { eventId: dialog.eventId } : {})}
        />
      )}
      <FolderPicker />
      <Toasts />
    </div>
  );
}
