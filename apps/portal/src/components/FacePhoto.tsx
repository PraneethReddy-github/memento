import { Button, cx, toast } from "@memento/ui";
import { Camera, ImageUp, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { call, refreshMe, useAction } from "../lib/api";

type Result = { ok: true; id: string; quality: number } | { ok: false; reason: string; advice: string };

const liveCamera = (): boolean => window.isSecureContext && "mediaDevices" in navigator;

/** Camera or file. The camera preview needs HTTPS; without it, phones open their own camera app instead. */
export function FacePhoto({ first }: { first: boolean }) {
  const [open, setOpen] = useState(false);
  const [advice, setAdvice] = useState<string | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const camera = useRef<HTMLInputElement>(null);
  const library = useRef<HTMLInputElement>(null);

  useEffect(() => () => void (preview && URL.revokeObjectURL(preview)), [preview]);

  const send = useAction(
    ({ photo, source }: { photo: File | Blob; source: "camera" | "upload" }) =>
      call<Result>("POST", "/api/references", {
        body: photo,
        headers: {
          "content-type": "application/octet-stream",
          "x-source": source,
          "x-filename": encodeURIComponent(photo instanceof File ? photo.name : "camera.jpg"),
        },
      }),
    {
      onMutate: ({ photo }) => {
        setAdvice(null);
        setPreview(URL.createObjectURL(photo));
      },
      onSuccess: async (result) => {
        if (result.ok) await refreshMe();
        else setAdvice(result.advice);
      },
      onError: (error) => {
        setPreview(null);
        toast.bad(error);
      },
    },
  );
  const { mutate } = send;
  const capture = useCallback(
    (photo: Blob) => {
      setOpen(false);
      mutate({ photo, source: "camera" });
    },
    [mutate],
  );

  const picker = (ref: typeof camera, source: "camera" | "upload") => (
    <input
      ref={ref}
      type="file"
      accept="image/*,.heic,.heif"
      {...(source === "camera" ? { capture: "user" as const } : {})}
      hidden
      onChange={(e) => {
        const photo = e.target.files?.[0];
        if (photo) mutate({ photo, source });
        e.target.value = "";
      }}
    />
  );

  if (open) return <LiveCamera onPhoto={capture} onClose={() => setOpen(false)} />;
  return (
    <div className="mt-6 grid gap-3">
      {preview && (send.isPending || advice) && (
        <div className="grid justify-items-center gap-4 rounded-xl bg-panel p-5">
          <img
            src={preview}
            alt="Your photo"
            className={cx("size-40 rounded-full object-cover", send.isPending && "animate-breathe")}
          />
          <p
            role="status"
            className={cx("flex gap-2.5 text-[15px] leading-relaxed", advice ? "text-ink" : "text-ink-2")}
          >
            {advice && <TriangleAlert className="mt-0.5 size-5 shrink-0 text-warn" aria-hidden />}
            {advice ?? "Checking the photo on the organiser’s computer…"}
          </p>
        </div>
      )}
      <Button
        size="lg"
        variant={first ? "primary" : "default"}
        disabled={send.isPending}
        icon={<Camera className="size-5" />}
        onClick={() => (liveCamera() ? setOpen(true) : camera.current?.click())}
      >
        {advice ? "Take another photo" : "Take a photo"}
      </Button>
      <Button
        size="lg"
        disabled={send.isPending}
        icon={<ImageUp className="size-5" />}
        onClick={() => library.current?.click()}
      >
        Choose a photo
      </Button>
      {picker(camera, "camera")}
      {picker(library, "upload")}
    </div>
  );
}

function LiveCamera({ onPhoto, onClose }: { onPhoto: (photo: Blob) => void; onClose: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [state, setState] = useState<"starting" | "ready" | "refused" | "missing">("starting");

  useEffect(() => {
    let stream: MediaStream | null = null;
    let closed = false;
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 960 } }, audio: false })
      .then(async (found) => {
        stream = found;
        if (closed) return found.getTracks().forEach((track) => track.stop());
        if (!video.current) return;
        video.current.srcObject = found;
        await video.current.play();
        setState("ready");
      })
      .catch((error: unknown) => {
        if (!closed)
          setState(error instanceof DOMException && error.name === "NotAllowedError" ? "refused" : "missing");
      });
    return () => {
      closed = true;
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  const take = (): void => {
    const source = video.current!;
    const canvas = document.createElement("canvas");
    canvas.width = source.videoWidth;
    canvas.height = source.videoHeight;
    canvas.getContext("2d")!.drawImage(source, 0, 0);
    canvas.toBlob((photo) => photo && onPhoto(photo), "image/jpeg", 0.93);
  };

  const problem = state === "refused" || state === "missing";
  return (
    <div className="mt-6 grid gap-3">
      <div className="relative aspect-[4/5] overflow-hidden rounded-2xl bg-black">
        <video
          ref={video}
          muted
          playsInline
          aria-label="Camera picture"
          className="size-full -scale-x-100 object-cover"
        />
        {state === "ready" && (
          <div
            aria-hidden
            className="pointer-events-none absolute left-1/2 top-[45%] aspect-[3/4] w-[62%] -translate-x-1/2 -translate-y-1/2 rounded-[50%] border-2 border-white/80 shadow-[0_0_0_100vmax_oklch(0_0_0/0.38)]"
          />
        )}
        {state !== "ready" && (
          <p role="status" className="absolute inset-0 grid place-items-center px-8 text-center text-white">
            {state === "starting"
              ? "Allow the camera when your browser asks."
              : state === "refused"
                ? "The camera is blocked for this page. Allow it in the browser’s settings, or choose a photo instead."
                : "No camera was found. Choose a photo instead."}
          </p>
        )}
      </div>
      {!problem && (
        <Button
          size="lg"
          variant="primary"
          disabled={state !== "ready"}
          icon={<Camera className="size-5" />}
          onClick={take}
        >
          Take the photo
        </Button>
      )}
      <Button size="lg" variant={problem ? "primary" : "ghost"} onClick={onClose}>
        Back
      </Button>
    </div>
  );
}
