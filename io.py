#io.py
from __future__ import annotations
import csv
from pathlib import Path
from typing import Optional, Callable, Tuple

from qgis.core import QgsFeature, QgsGeometry

from .utils import (
    open_with_fallback, header_map, normalize_header,
    detect_csv_dialect, transform_point, export_layer_to_csv, EditContext
)
from .fields import FN, FEATURE_IMAGE_FIELDS, apply_schema

# ========== Clicks のエクスポート（UI依存なし） ==========
def export_clicks_csv(layer, out_csv: str, only_selected: bool) -> str:
    p = Path(out_csv)
    if p.suffix.lower() != ".csv":
        out_csv = str(p.with_suffix(".csv"))
    Path(out_csv).parent.mkdir(parents=True, exist_ok=True)

    export_layer_to_csv(layer, out_csv, only_selected=only_selected)

    return out_csv


# ========== Clicks のインポート（UI依存なし） ==========
def import_clicks_csv(
    layer,
    csv_path: str,
    *,
    dst_crs,
    clear: bool = True,
    on_progress: Optional[Callable[[int], None]] = None,
) -> Tuple[int, int]:
    # CSV読み込み
    f, enc = open_with_fallback(csv_path)
    added = 0
    skipped = 0

    with f:
        dialect = detect_csv_dialect(f)
        rdr = csv.DictReader(f, dialect=dialect)
        headers = header_map(rdr.fieldnames or [])
        missing = sorted({"lat", "lon"} - headers.keys())
        if missing:
            detected = ", ".join([normalize_header(h) for h in (rdr.fieldnames or [])])
            raise Exception(
                "Missing coordinate columns in CSV.\n"
                f"Missing: {', '.join(missing)}\n"
                f"Detected headers: {detected}\n"
                f"Detected delimiter: {repr(dialect.delimiter)} / Encoding: {enc}"
            )

        video_fields = [name for name in FEATURE_IMAGE_FIELDS if name.lower() in headers]
        if video_fields:
            apply_schema(layer, video_fields)
        field_names = layer.fields().names()

        def _pf(val: str):
            try:
                return float((val or "").strip())
            except Exception:
                return None

        def _gs(row, *keys):
            for k in keys:
                if k in headers:
                    try:
                        return (row[headers[k]] or "").strip()
                    except Exception:
                        pass
            return ""

        with EditContext(layer):
            if clear:
                ids = [f.id() for f in layer.getFeatures()]
                if ids and not layer.deleteFeatures(ids):
                    raise RuntimeError("Could not replace the existing points.")

            for i, row in enumerate(rdr, start=2):
                if on_progress and (i % 2000 == 0):
                    on_progress(i)

                try:
                    lon = _pf(row[headers["lon"]])
                    lat = _pf(row[headers["lat"]])
                    if lat is None or lon is None:
                        skipped += 1
                        continue

                    jpg = _gs(row, "jpg")
                    cat = (_gs(row, "category") or "").strip().lower()
                    ts = (_gs(row, "trafficsign", "traffic_sign", "traffic sign") or "").strip().lower()
                    pl = (_gs(row, "pole") or "").strip().lower()
                    fh = (_gs(row, "fire_hydrant", "fire hydrant") or "").strip().lower()
                    unk = (_gs(row, "unknown", "unk") or "").strip().lower()
                    sc = (_gs(row, "subcat") or "").strip().lower()

                    try:
                        pt = transform_point(lat, lon, dst_crs=dst_crs)
                    except Exception:
                        skipped += 1
                        continue

                    feat = QgsFeature(layer.fields())
                    feat.setGeometry(QgsGeometry.fromPointXY(pt))

                    attrs = {}
                    # Keep coordinate attributes consistent with map-created
                    # features, where they store coordinates in the layer CRS.
                    if FN.LAT in field_names: attrs[FN.LAT] = pt.y()
                    if FN.LON in field_names: attrs[FN.LON] = pt.x()
                    if FN.JPG in field_names: attrs[FN.JPG] = jpg
                    if FN.CATEGORY in field_names: attrs[FN.CATEGORY] = cat
                    if FN.TRAFFIC_SIGN in field_names: attrs[FN.TRAFFIC_SIGN] = ts
                    if FN.POLE in field_names: attrs[FN.POLE] = pl
                    if FN.FIREHYDRANT in field_names: attrs[FN.FIREHYDRANT] = fh
                    if FN.UNKNOWN in field_names: attrs[FN.UNKNOWN] = unk
                    if "subcat" in field_names: attrs["subcat"] = sc

                    for name in video_fields:
                        attrs[name] = _gs(row, name.lower()) or None

                    feat.setAttributes([attrs.get(n, None) for n in field_names])
                    if not layer.addFeature(feat):
                        skipped += 1
                        continue
                    added += 1
                except Exception:
                    skipped += 1
                    continue

    layer.triggerRepaint()
    return added, skipped
