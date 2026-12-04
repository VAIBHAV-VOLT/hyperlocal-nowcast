import { useEffect } from "react";
import * as L from "leaflet";
import { maplibreGL } from "@maplibre/maplibre-gl-leaflet";
import { GeoJSON, MapContainer, CircleMarker, ZoomControl, useMap } from "react-leaflet";
import { setWorkerUrl } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import type { City, ForecastFeatureCollection, ForecastHorizon, ForecastLayer, Station } from "@/lib/forecast";
import { formatMetric, getRiskBand, HEAT_INDEX_BANDS, PM25_BANDS } from "@/lib/forecast";

setWorkerUrl(workerUrl);

const DARK_STYLE = "https://tiles.openfreemap.org/styles/dark";

interface NowcastMapProps {
  city: City;
  horizon: ForecastHorizon;
  layer: ForecastLayer;
  generatedAt: string;
  geojson: ForecastFeatureCollection;
  stations: Station[];
  selectedStation: string | null;
  onSelectStation: (stationName: string) => void;
}

function OpenFreeMapLayer() {
  const map = useMap();

  useEffect(() => {
    const layer = maplibreGL({ style: DARK_STYLE });
    layer.addTo(map);
    return () => {
      map.removeLayer(layer);
    };
  }, [map]);

  return null;
}

function getFeatureMetricValue(
  feature: ForecastFeatureCollection["features"][number] | undefined,
  layer: ForecastLayer,
): number {
  const properties = feature?.properties;
  const raw =
    layer === "pm25"
      ? (properties?.pm25 ?? properties?.value)
      : (properties?.heat_index_c ?? properties?.heat_index ?? properties?.value);
  return typeof raw === "number" && Number.isFinite(raw) ? raw : 0;
}

function getHexStyle(
  feature: ForecastFeatureCollection["features"][number] | undefined,
  layer: ForecastLayer,
): L.PathOptions {
  const value = getFeatureMetricValue(feature, layer);
  const band = getRiskBand(value, layer);
  return {
    fillColor: band.color,
    fillOpacity: 0.52,
    color: "#090d16",
    weight: 0.75,
    opacity: 0.55,
  };
}

function createHexDetailsElement(feature: ForecastFeatureCollection["features"][number], layer: ForecastLayer) {
  const properties = feature.properties;
  const h3Id = String(properties.h3_id ?? "Unknown cell");
  const pm25 = properties.pm25 ?? (layer === "pm25" ? properties.value : undefined);
  const heat = properties.heat_index_c ?? properties.heat_index ?? (layer === "heat_index" ? properties.value : undefined);
  const content = document.createElement("div");
  content.className = "hex-popup";

  const title = document.createElement("strong");
  title.textContent = h3Id;
  content.append(title);

  const pmLine = document.createElement("span");
  pmLine.textContent = `PM2.5: ${formatMetric(pm25, 1)} µg/m³`;
  const heatLine = document.createElement("span");
  heatLine.textContent = `Heat Index: ${formatMetric(heat, 1)} °C`;
  content.append(pmLine, heatLine);
  return content;
}

function makeLegend(layer: ForecastLayer) {
  return layer === "pm25" ? PM25_BANDS : HEAT_INDEX_BANDS;
}

export default function NowcastMap({
  city,
  horizon,
  layer,
  generatedAt,
  geojson,
  stations,
  selectedStation,
  onSelectStation,
}: NowcastMapProps) {
  const legend = makeLegend(layer);

  return (
    <div className="nowcast-map-wrap">
      <MapContainer
        center={city.center}
        zoom={city.zoom ?? 12}
        minZoom={1}
        zoomControl={false}
        scrollWheelZoom
        attributionControl
        className="nowcast-leaflet-map"
      >
        <OpenFreeMapLayer />
        <ZoomControl position="topright" />
        <GeoJSON
          key={`${city.city_id}-${horizon}-${layer}-${generatedAt}`}
          data={geojson as never}
          style={(feature) =>
            getHexStyle(feature as ForecastFeatureCollection["features"][number] | undefined, layer)
          }
          onEachFeature={(feature, leafletLayer) => {
            const forecastFeature = feature as ForecastFeatureCollection["features"][number];
            const baseStyle = getHexStyle(forecastFeature, layer);
            leafletLayer.bindTooltip(createHexDetailsElement(forecastFeature, layer), {
              sticky: true,
              className: "hex-tooltip",
            });
            leafletLayer.bindPopup(createHexDetailsElement(forecastFeature, layer), {
              className: "hex-popup-shell",
            });
            leafletLayer.on({
              mouseover: (event) => {
                const target = event.target as L.Path;
                target.setStyle({
                  weight: 2,
                  color: "#f8fafc",
                  fillOpacity: 0.78,
                });
                if (typeof target.bringToFront === "function") {
                  target.bringToFront();
                }
              },
              mouseout: (event) => {
                const target = event.target as L.Path;
                target.setStyle(baseStyle);
              },
            });
          }}
        />
        {stations.map((station) => {
          const active = selectedStation === station.station_name;
          return (
            <CircleMarker
              key={station.station_name}
              center={[station.lat, station.lon]}
              radius={active ? 9 : 6}
              pathOptions={{
                color: "var(--station-outline)",
                fillColor: active ? "var(--station-active)" : "var(--station-fill)",
                fillOpacity: 1,
                weight: active ? 3 : 2,
                className: "station-map-marker",
              }}
              eventHandlers={{ click: () => onSelectStation(station.station_name) }}
            >
              <span>{station.station_name}</span>
            </CircleMarker>
          );
        })}
      </MapContainer>

      <div className="map-layer-stamp">
        <span className="map-stamp-dot" />
        <span>{layer === "pm25" ? "PM2.5" : "HEAT INDEX"}</span>
        <span className="map-stamp-divider" />
        <span>+{horizon}H</span>
      </div>

      <div className="map-legend" aria-label={`${layer === "pm25" ? "PM2.5" : "Heat index"} legend`}>
        <p className="map-legend-title">{layer === "pm25" ? "PM2.5 (µG/M³)" : "HEAT INDEX (°C)"}</p>
        {legend.map((item) => (
          <div className="map-legend-item" key={item.label}>
            <span className="map-legend-swatch" style={{ backgroundColor: item.color }} />
            <span>{item.range}</span>
            <span className="ml-auto text-[10px] text-slate-400">{item.label}</span>
          </div>
        ))}
      </div>
    </div>
  );
}