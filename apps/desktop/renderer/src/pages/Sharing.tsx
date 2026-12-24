import { Badge, Button, Confirm, Field, format, Input, Note, Select, Skeleton, Switch, toast } from "@memento/ui";
import { useIsMutating, useQuery } from "@tanstack/react-query";
import {
  CircleAlert,
  CircleCheck,
  CircleDashed,
  Copy,
  Globe,
  Info,
  Network,
  Play,
  RefreshCw,
  ServerCog,
  Square,
  TriangleAlert,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { copyLink, Invitations } from "../components/Invitations";
import { PageBody, PageHeader, Rows, Section } from "../components/Page";
import { TextSetting } from "../components/TextSetting";
import { get, patch, post, put, queryClient, useAction } from "../lib/api";
import { useHosting, useScope, useSettings } from "../lib/queries";
import { usePreferences } from "../lib/store";
import type { Diagnosis, Hosting, Settings } from "../lib/types";
import { inBrowser } from "../lib/web";

type Config = Settings["hosting"];
type Mode = Config["mode"];

const MODES: { value: Mode; icon: ReactNode; title: string; text: string }[] = [
  {
    value: "lan",
    icon: <Network />,
    title: "Same Wi-Fi",
    text: "Only devices in this network. Nothing reaches the internet. Best during the event.",
  },
  {
    value: "tunnel",
    icon: <Globe />,
    title: "Internet",
    text: "Through a free tunnel, without changing your router. Best after the event.",
  },
  {
    value: "custom",
    icon: <ServerCog />,
    title: "Own domain",
    text: "Behind your own web server or reverse proxy. For people who run one.",
  },
];

export function SharingPage() {
  const { data: hosting } = useHosting();
  const { data: settings } = useSettings();
  const [asking, setAsking] = useState(false);
  const saving = useIsMutating({ mutationKey: SAVING }) > 0;
  const start = useAction(() => post("/api/hosting/start"), { onSettled: () => setAsking(false) });
  const stop = useAction(() => post("/api/hosting/stop"));
  if (!hosting || !settings)
    return (
      <>
        <PageHeader title="Sharing and hosting" />
        <PageBody>{<Skeleton className="h-64" />}</PageBody>
      </>
    );
  const begin = (): void => (settings.hosting.mode === "lan" ? start.mutate() : setAsking(true));
  return (
    <>
      <PageHeader
        title="Sharing and hosting"
        actions={
          hosting.running ? (
            <Button icon={<Square className="size-3.5" />} busy={stop.isPending} onClick={() => stop.mutate()}>
              Stop sharing
            </Button>
          ) : (
            <Button
              variant="primary"
              icon={<Play className="size-4" />}
              busy={start.isPending || saving}
              onClick={begin}
            >
              Start sharing
            </Button>
          )
        }
      />
      <PageBody className="max-w-4xl">
        <State hosting={hosting} onRestart={() => stop.mutate(undefined, { onSuccess: begin })} />
        <Mode config={settings.hosting} hosting={hosting} />
        <Checks hosting={hosting} />
        <Links />
        <Limits config={settings.hosting} />
      </PageBody>
      {asking && (
        <Confirm
          title="Open your galleries to the internet?"
          action="Start sharing"
          busy={start.isPending}
          onClose={() => setAsking(false)}
          onConfirm={() => start.mutate()}
        >
          Anyone who has an invitation link can reach the sign-in page from anywhere. Everyone sees only their own
          gallery and the collections you shared, over an encrypted connection.
          {settings.hosting.mode === "tunnel" &&
            (settings.hosting.tunnel === "tailscale"
              ? " The traffic passes through Tailscale, which cannot read it because the encryption ends at this computer."
              : " The traffic passes through Cloudflare, which ends the encryption at its servers and could technically see it.")}
        </Confirm>
      )}
    </>
  );
}

function State({ hosting: h, onRestart }: { hosting: Hosting; onRestart: () => void }) {
  if (!h.running)
    return (
      <div className="mb-9">
        {h.error ? (
          <Note tone="bad" icon={<CircleAlert />}>
            {h.error}
          </Note>
        ) : (
          <Note icon={<Info />}>
            Sharing is off. While it is on, this computer serves the galleries: it has to stay switched on, awake and
            connected. When it is off, nobody can open a gallery.
          </Note>
        )}
      </div>
    );
  return (
    <section className="mb-9 rounded-xl border border-line bg-raised p-5" aria-label="Current state">
      <div className="flex items-center gap-4">
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-2 text-ink-2">
            {h.ready ? (
              <Badge tone="good">
                <CircleCheck /> Sharing
              </Badge>
            ) : h.error || h.tunnel.error ? (
              <Badge tone="bad">
                <CircleAlert /> Not reachable
              </Badge>
            ) : (
              <Badge tone="warn">
                <CircleDashed /> Connecting
              </Badge>
            )}
            {h.started_at && `since ${format.moment(h.started_at)}`}
          </p>
          <p className="mt-1.5 truncate text-lg font-semibold" data-selectable>
            {h.url ?? "Waiting for the public address…"}
          </p>
          {(h.error ?? h.tunnel.error) && <p className="mt-1 text-bad">{h.error ?? h.tunnel.error}</p>}
        </div>
        <Button icon={<Copy className="size-4" />} disabled={!h.url} onClick={() => void copyLink(h.url!)}>
          Copy address
        </Button>
      </div>
      {h.tunnel.action && (
        <div className="mt-4">
          <Note
            icon={<Info />}
            action={
              <Button
                size="sm"
                variant="primary"
                onClick={() => void window.memento.openExternal(h.tunnel.action!.url)}
              >
                Open Tailscale
              </Button>
            }
          >
            {h.tunnel.action.text}
          </Note>
        </div>
      )}
      <dl className="mt-5 grid grid-cols-4 gap-6">
        <Figure label="People active" value={format.count(h.traffic.people)} />
        <Figure label="Sending now" value={`${format.bytes(h.traffic.bytes_per_second)}/s`} />
        <Figure label="Sent in total" value={format.bytes(h.traffic.bytes_total)} />
        <Figure label="Open transfers" value={format.count(h.traffic.streams)} />
      </dl>
      {h.certificate_fingerprint && (
        <p className="mt-4 text-xs leading-relaxed text-ink-3" data-selectable>
          Browsers warn about the certificate because it was made by this computer. Its fingerprint is{" "}
          <span className="[overflow-wrap:anywhere]">{h.certificate_fingerprint}</span>
        </p>
      )}
      {h.restart_required && (
        <div className="mt-4">
          <Note
            tone="warn"
            icon={<TriangleAlert />}
            action={
              <Button size="sm" onClick={onRestart}>
                Restart sharing
              </Button>
            }
          >
            You changed settings that apply after a restart. Open downloads are interrupted and can be continued.
          </Note>
        </div>
      )}
    </section>
  );
}

const Figure = ({ label, value }: { label: string; value: string }) => (
  <div>
    <dt className="text-ink-3">{label}</dt>
    <dd className="text-lg font-semibold">{value}</dd>
  </div>
);

function Mode({ config, hosting }: { config: Config; hosting: Hosting }) {
  const save = useSave();
  return (
    <Section title="How participants connect">
      <fieldset className="mb-6 grid grid-cols-3 gap-3">
        <legend className="sr-only">How participants connect</legend>
        {MODES.map((m) => (
          <label
            key={m.value}
            className="grid cursor-default content-start gap-1 rounded-lg border border-line p-3.5 transition-colors hover:bg-hover has-checked:border-accent has-checked:bg-accent-soft has-focus-visible:outline-2 has-focus-visible:outline-accent [&_svg]:size-5"
          >
            <input
              type="radio"
              name="mode"
              className="sr-only"
              checked={config.mode === m.value}
              onChange={() => save.mutate({ mode: m.value })}
            />
            <span className="flex items-center gap-2 font-semibold">
              {m.icon} {m.title}
            </span>
            <span className="leading-relaxed text-ink-2">{m.text}</span>
          </label>
        ))}
      </fieldset>
      <div className="grid gap-5">
        {config.mode === "lan" && <Lan config={config} hosting={hosting} save={save.mutate} />}
        {config.mode === "tunnel" && <Tunnel config={config} hosting={hosting} save={save.mutate} />}
        {config.mode === "custom" && <Custom config={config} save={save.mutate} />}
      </div>
    </Section>
  );
}

/** Sharing must not start while a change of the mode is still on its way. */
const SAVING = ["hosting", "save"];
const useSave = () =>
  useAction((values: Partial<Config>) => patch<Settings>("/api/settings", { hosting: values }), {
    mutationKey: SAVING,
    onSuccess: (settings) => queryClient.setQueryData(["settings"], settings),
  });

type Save = (values: Partial<Config>) => void;

const Port = ({ config, save }: { config: Config; save: Save }) => (
  <TextSetting
    label="Port"
    hint={inBrowser ? "Has to match the port in compose.yaml." : "Change it only if another program uses this one."}
    type="number"
    className="w-28"
    value={String(config.port)}
    onSave={(v) => save({ port: Number(v) })}
  />
);

function Lan({ config, hosting, save }: { config: Config; hosting: Hosting; save: Save }) {
  return (
    <>
      <div className="grid grid-cols-2 gap-4">
        {inBrowser ? (
          <TextSetting
            label="Address of the computer Memento runs on"
            hint="Its address in your Wi-Fi, shown in the network settings of that computer. Ask your router to keep it the same, or links stop working."
            placeholder="192.168.1.20"
            value={config.lan_address ?? ""}
            onSave={(v) => save({ lan_address: v || null })}
          />
        ) : (
          <Field label="Address of this computer" hint="Choose the network your guests are in.">
            {(p) => (
              <Select
                {...p}
                value={config.lan_address ?? ""}
                onChange={(e) => save({ lan_address: e.target.value || null })}
              >
                <option value="">Automatic{hosting.addresses[0] && ` (${hosting.addresses[0].address})`}</option>
                {hosting.addresses.map((a) => (
                  <option key={a.address} value={a.address}>
                    {a.address} ({a.interface}
                    {a.virtual && ", virtual"})
                  </option>
                ))}
                {config.lan_address && !hosting.addresses.some((a) => a.address === config.lan_address) && (
                  <option value={config.lan_address}>{config.lan_address} (not connected)</option>
                )}
              </Select>
            )}
          </Field>
        )}
        <Port config={config} save={save} />
      </div>
      {!inBrowser && hosting.addresses.length === 0 && (
        <Note tone="warn" icon={<TriangleAlert />}>
          This computer is not connected to a network.
        </Note>
      )}
      <Switch
        label="Encrypt with a certificate made by this computer"
        hint="Protects against others in the same Wi-Fi and allows the live camera, but every participant first has to accept a browser warning. Without it, use only a Wi-Fi you trust."
        checked={config.lan_https}
        onChange={(lan_https) => save({ lan_https })}
      />
    </>
  );
}

const KINDS: Record<Config["tunnel"], string> = {
  tailscale:
    "Needs a free Tailscale account, but no domain. The address stays the same, so links keep working. Start sharing to sign in.",
  quick:
    "No account needed. The address is random and changes every time you start sharing, so send new links after a restart. Cloudflare offers it for trying things out, without a guarantee.",
  named: "Needs a free Cloudflare account and a domain. The address stays the same, so links keep working.",
};

function Tunnel({ config, hosting, save }: { config: Config; hosting: Hosting; save: Save }) {
  const { tunnel } = hosting;
  const [token, setToken] = useState("");
  const install = useAction(() => post("/api/hosting/tunnel/install"), {
    onSuccess: () => toast.good("The tunnel program is installed."),
  });
  const saveToken = useAction((value: string | null) => put("/api/hosting/tunnel/token", { token: value }), {
    onSuccess: () => setToken(""),
  });
  return (
    <>
      {!tunnel.installed && config.tunnel !== "tailscale" && (
        <Note
          icon={<Info />}
          action={
            tunnel.can_install && (
              <Button size="sm" variant="primary" busy={install.isPending} onClick={() => install.mutate()}>
                Install
              </Button>
            )
          }
        >
          {tunnel.can_install
            ? `The tunnel needs the free program cloudflared ${tunnel.version} from Cloudflare. It is downloaded from GitHub and checked before it is used.`
            : "The tunnel needs the free program cloudflared from Cloudflare. Install it on this computer first."}
        </Note>
      )}
      <Field label="Kind of tunnel" hint={KINDS[config.tunnel]}>
        {(p) => (
          <Select
            {...p}
            className="w-72"
            value={config.tunnel}
            onChange={(e) => save({ tunnel: e.target.value as Config["tunnel"] })}
          >
            {(hosting.has_tailscale || config.tunnel === "tailscale") && (
              <option value="tailscale">Fixed address with Tailscale</option>
            )}
            <option value="quick">Temporary address</option>
            <option value="named">Own domain at Cloudflare</option>
          </Select>
        )}
      </Field>
      {config.tunnel === "tailscale" && (
        <TextSetting
          label="Address in invitations (optional)"
          hint="A nicer address that forwards to the one from Tailscale, for example from Firebase. Links and QR codes then use it."
          placeholder="https://my-event.web.app"
          value={config.link_address ?? ""}
          onSave={(v) => save({ link_address: v || null })}
        />
      )}
      {config.tunnel === "named" && (
        <>
          <TextSetting
            label="Public hostname"
            hint={`Set it up in the Cloudflare dashboard so that it points to http://localhost:${config.port}`}
            placeholder="photos.example.com"
            value={config.tunnel_hostname ?? ""}
            onSave={(v) => save({ tunnel_hostname: v || null })}
          />
          <Field
            label="Tunnel token"
            hint="From the Cloudflare dashboard. It is stored encrypted and never shown again."
          >
            {(p) => (
              <div className="flex gap-2">
                <Input
                  {...p}
                  type="password"
                  autoComplete="off"
                  placeholder={hosting.has_tunnel_token ? "A token is stored" : "Paste the token"}
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                />
                <Button
                  disabled={!token.trim()}
                  busy={saveToken.isPending}
                  onClick={() => saveToken.mutate(token.trim())}
                >
                  Save
                </Button>
                {hosting.has_tunnel_token && <Button onClick={() => saveToken.mutate(null)}>Remove</Button>}
              </div>
            )}
          </Field>
        </>
      )}
      {tunnel.log.length > 0 && (
        <details>
          <summary className="font-medium text-ink-2">Messages of the tunnel program</summary>
          <pre
            className="mt-2 max-h-52 overflow-auto rounded-lg bg-inset p-3 text-xs leading-relaxed text-ink-2"
            data-selectable
          >
            {tunnel.log.join("\n")}
          </pre>
        </details>
      )}
    </>
  );
}

function Custom({ config, save }: { config: Config; save: Save }) {
  return (
    <>
      <div className="grid grid-cols-[1fr_auto] gap-4">
        <TextSetting
          label="Public address"
          hint="Your web server must offer it over HTTPS and pass requests on to this computer."
          placeholder="https://photos.example.com"
          value={config.custom_url ?? ""}
          onSave={(v) => save({ custom_url: v || null })}
        />
        <Port config={config} save={save} />
      </div>
      <TextSetting
        label="Trusted proxies"
        hint="Addresses of your web server, separated by commas. Only they may report who a visitor is."
        value={config.trusted_proxies.join(", ")}
        onSave={(v) =>
          save({
            trusted_proxies: v
              .split(",")
              .map((a) => a.trim())
              .filter(Boolean),
          })
        }
      />
      {!inBrowser && (
        <Switch
          label="The web server runs on another computer"
          hint="Memento then accepts connections from your network instead of only from this computer."
          checked={config.custom_bind_all}
          onChange={(custom_bind_all) => save({ custom_bind_all })}
        />
      )}
    </>
  );
}

const ICONS = {
  ok: <CircleCheck className="text-good" aria-label="Works" />,
  info: <Info className="text-ink-3" aria-label="Note" />,
  error: <CircleAlert className="text-bad" aria-label="Problem" />,
  idle: <CircleDashed className="text-ink-3" aria-label="Not checked" />,
};

function Checks({ hosting }: { hosting: Hosting }) {
  const { data, isFetching, refetch } = useQuery({
    queryKey: ["hosting", "diagnose", hosting.running, hosting.ready],
    queryFn: () => get<Diagnosis[]>("/api/hosting/diagnose"),
  });
  return (
    <Section
      title="Connection check"
      actions={
        <Button size="sm" icon={<RefreshCw className="size-3.5" />} busy={isFetching} onClick={() => void refetch()}>
          Check again
        </Button>
      }
    >
      {data ? (
        <Rows>
          {data.map((d) => (
            <div key={d.key} className="flex gap-3 py-2.5 [&_svg]:mt-0.5 [&_svg]:size-4 [&_svg]:shrink-0">
              {ICONS[d.state]}
              <div>
                <p className="font-medium">{d.title}</p>
                <p className="leading-relaxed text-ink-2">{d.detail}</p>
              </div>
            </div>
          ))}
        </Rows>
      ) : (
        <Skeleton className="h-28" />
      )}
    </Section>
  );
}

function Links() {
  const { event, events } = useScope();
  const set = usePreferences((s) => s.set);
  const [other, setOther] = useState<string | null>(null);
  const active = events.filter((e) => e.status === "active");
  const shown = event ?? active.find((e) => e.id === other) ?? active[0];
  if (!shown) return null;
  return (
    <Section
      title="Invitations"
      actions={
        active.length > 1 && (
          <Select
            aria-label="Event"
            className="w-56"
            value={shown.id}
            onChange={(e) => (event ? set({ eventId: e.target.value }) : setOther(e.target.value))}
          >
            {active.map((e) => (
              <option key={e.id} value={e.id}>
                {e.name}
              </option>
            ))}
          </Select>
        )
      }
    >
      <Invitations key={shown.id} eventId={shown.id} archived={shown.status === "archived"} />
    </Section>
  );
}

function Limits({ config }: { config: Config }) {
  const save = useSave();
  return (
    <Section title="Limits">
      <div className="grid gap-5">
        {inBrowser ? (
          <Note icon={<Info />}>
            Memento cannot keep the computer awake from inside its container. Turn off sleep mode in the settings of the
            computer while you are sharing, and keep the lid of a laptop open.
          </Note>
        ) : (
          <Switch
            label="Keep this computer awake while sharing"
            hint="Prevents sleep mode. Closing the lid of a laptop can still put it to sleep."
            checked={config.keep_awake}
            onChange={(keep_awake) => save.mutate({ keep_awake })}
          />
        )}
        <div className="grid grid-cols-2 gap-4">
          <TextSetting
            label="Upload limit (Mbit/s)"
            hint="Leaves room for your own internet use. 0 means no limit."
            type="number"
            className="w-32"
            value={String(config.bandwidth_mbps)}
            onSave={(v) => save.mutate({ bandwidth_mbps: Number(v) })}
          />
          <TextSetting
            label="Connections at the same time"
            hint="A browser uses up to six."
            type="number"
            className="w-32"
            value={String(config.max_connections)}
            onSave={(v) => save.mutate({ max_connections: Number(v) })}
          />
        </div>
      </div>
    </Section>
  );
}
