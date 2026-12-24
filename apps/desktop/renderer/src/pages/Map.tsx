import { Empty, format, Skeleton } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { ArrowLeft, MapPinned } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import { IconButton } from "../components/menu";
import { PageHeader } from "../components/Page";
import { post } from "../lib/api";
import { useScope, useSettings } from "../lib/queries";

type Point = [id: string, lat: number, lon: number];
const CELL = 72;

export function MapPage() {
  const { eventId, event } = useScope();
  const navigate = useNavigate();
  const { data: settings } = useSettings();
  const { data: points } = useQuery({
    queryKey: ["assets", "map", eventId],
    queryFn: () => post<Point[]>("/api/assets/map", { event_id: eventId }),
  });
  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            <span className="no-drag -ml-2">
              <IconButton label="Back" icon={<ArrowLeft />} onClick={() => void navigate("/library")} />
            </span>
            Map
          </span>
        }
        meta={`${event?.name ?? "All events"}${points ? ` · ${format.plural(points.length, "item")} with a location` : ""}`}
      />
      {!points || !settings ? (
        <Skeleton className="m-5 flex-1" />
      ) : points.length === 0 ? (
        <Empty icon={<MapPinned />} title="No locations yet">
          Photos appear here when the camera saved where they were taken. Many messengers remove this information.
        </Empty>
      ) : (
        <Atlas
          key={String(settings.privacy.online_map)}
          points={points}
          online={settings.privacy.online_map}
          onArea={(bounds) => void navigate(`/library?bounds=${bounds.join(",")}`)}
        />
      )}
    </>
  );
}

/** Items on a map. The outlines of the countries come with the app; streets need the online map. */
function Atlas({ points, online, onArea }: { points: Point[]; online: boolean; onArea: (bounds: number[]) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<L.Map | null>(null);
  const area = useRef(onArea);
  useEffect(() => {
    area.current = onArea;
  }, [onArea]);

  useEffect(() => {
    if (!box.current) return;
    const made = L.map(box.current, { worldCopyJump: true, minZoom: 2, maxZoom: online ? 18 : 9, zoomControl: false });
    L.control.zoom({ position: "bottomright", zoomInTitle: "Zoom in", zoomOutTitle: "Zoom out" }).addTo(made);
    made.attributionControl.setPrefix(false);
    let alive = true;
    if (online) {
      L.tileLayer("/tiles/{z}/{x}/{y}", {
        maxZoom: 18,
        attribution: "© OpenStreetMap contributors",
      }).addTo(made);
    } else {
      void import("world-atlas/countries-50m.json").then(({ default: atlas }) => {
        if (!alive) return;
        const world = atlas as unknown as Topology<{ countries: GeometryCollection }>;
        L.geoJSON(feature(world, world.objects.countries), {
          interactive: false,
          attribution: "Natural Earth",
          style: { className: "map-land", weight: 0.7 },
        })
          .addTo(made)
          .bringToBack();
      });
    }
    setMap(made);
    return () => {
      alive = false;
      made.remove();
      setMap(null);
    };
  }, [online]);

  useEffect(() => {
    if (!map) return;
    const layer = L.layerGroup().addTo(map);
    const draw = (): void => {
      layer.clearLayers();
      const zoom = map.getZoom();
      const view = map.getBounds().pad(0.3);
      const cells = new Map<string, Point[]>();
      for (const point of points) {
        if (!view.contains([point[1], point[2]])) continue;
        const at = map.project([point[1], point[2]], zoom);
        const key = `${Math.floor(at.x / CELL)}/${Math.floor(at.y / CELL)}`;
        const cell = cells.get(key);
        if (cell) cell.push(point);
        else cells.set(key, [point]);
      }
      for (const members of cells.values()) {
        const bounds = L.latLngBounds(members.map((m) => [m[1], m[2]]));
        const label = `${format.plural(members.length, "item")} here`;
        const node = document.createElement("div");
        node.className = "map-pin";
        const image = document.createElement("img");
        image.src = `/media/${members[0]![0]}/thumb`;
        image.alt = "";
        const count = document.createElement("span");
        count.textContent = format.count(members.length);
        node.append(image, count);
        L.marker(bounds.getCenter(), {
          icon: L.divIcon({ html: node, className: "", iconSize: [52, 52] }),
          title: label,
          alt: label,
          keyboard: true,
        })
          .on("click keypress", () => {
            const spread = map.getBoundsZoom(bounds) > zoom + 1 && members.length > 1 && zoom < map.getMaxZoom();
            if (spread) map.fitBounds(bounds, { padding: [90, 90] });
            else {
              const small = bounds.pad(0.02);
              const margin = 0.0005;
              area.current([
                small.getSouth() - margin,
                small.getWest() - margin,
                small.getNorth() + margin,
                small.getEast() + margin,
              ]);
            }
          })
          .addTo(layer);
      }
    };
    map.fitBounds(L.latLngBounds(points.map((p) => [p[1], p[2]])), { padding: [70, 70], maxZoom: online ? 14 : 6 });
    draw();
    map.on("moveend zoomend", draw);
    return () => {
      map.off("moveend zoomend", draw);
      layer.remove();
    };
  }, [map, points, online]);

  return (
    <div className="relative min-h-0 flex-1">
      <div ref={box} className="absolute inset-0 z-0" />
      {!online && (
        <p className="absolute bottom-3 left-3 z-10 rounded-md bg-raised px-2.5 py-1.5 text-xs text-ink-2 shadow-pop">
          Offline map.{" "}
          <Link to="/settings?tab=privacy" className="font-medium text-accent-text hover:underline">
            Show streets
          </Link>
        </p>
      )}
    </div>
  );
}
