#utils.py
import csv
from typing import Dict, List

from qgis.PyQt.QtCore import QSettings
from qgis.core import (
    QgsVectorFileWriter, QgsCoordinateReferenceSystem, QgsFeatureRequest,
    QgsProject, QgsCoordinateTransform, QgsPointXY,)

SKEY_ROOT = "QGISTool/"
SKEY_GEOM = SKEY_ROOT + "dock_geom"

settings = QSettings()

ENCODINGS = ["utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "cp932", "utf-8"]

def normalize_header(h: str) -> str:
    if h is None:
        return ""
    s = h
    for a, b in [
        ("\ufeff", ""), ("\u200b", ""), ("\u200d", ""),
        ("\u00a0", " "), ("\u202f", " "), ("\u3000", " "),
    ]:
        s = s.replace(a, b)
    s = s.strip().lower()
    if len(s) >= 2 and ((s[0] == s[-1]) and s[0] in ("'", '"')):
        s = s[1:-1].strip()
    return s

def header_map(fieldnames: List[str]) -> Dict[str, str]:
    return {normalize_header(h): h for h in (fieldnames or [])}

def open_with_fallback(path: str):
    last_err = None
    for enc in ENCODINGS:
        try:
            f = open(path, 'r', encoding=enc, newline='')
            pos = f.tell(); f.read(1); f.seek(pos)
            return f, enc
        except Exception as e:
            last_err = e
    raise last_err or Exception('Unknown encoding')

class EditContext:
    def __init__(self, layer):
        self.layer = layer
    def __enter__(self):
        if self.layer and not self.layer.isEditable():
            self.layer.startEditing()
        return self.layer
    def __exit__(self, exc_type, exc, tb):
        if not self.layer:
            return
        try:
            if exc_type is None:
                self.layer.commitChanges()
            else:
                self.layer.rollBack()
        except Exception:
            pass

def export_layer_to_csv(layer, out_csv_path: str, only_selected: bool = False):
    if not layer or not layer.isValid():
        raise Exception("Layer is invalid")

    dest_crs = QgsCoordinateReferenceSystem("EPSG:4326")
    ctx = QgsProject.instance().transformContext()
    request = QgsFeatureRequest().setDestinationCrs(dest_crs, ctx)
    if only_selected:
        request.setFilterFids(layer.selectedFeatureIds())

    # Calculate geographic coordinates from geometry on an export-only copy.
    export_layer = layer.materialize(request)
    lat_index = export_layer.fields().indexFromName("lat")
    lon_index = export_layer.fields().indexFromName("lon")
    if not export_layer.isValid() or min(lat_index, lon_index) < 0:
        raise RuntimeError("Could not prepare lat/lon fields for CSV export.")

    coordinates = {}
    for feature in export_layer.getFeatures():
        geometry = feature.geometry()
        lat, lon = None, None
        if not geometry.isEmpty():
            point = geometry.asPoint()
            lat, lon = point.y(), point.x()
        coordinates[feature.id()] = {lat_index: lat, lon_index: lon}
    if coordinates and not export_layer.dataProvider().changeAttributeValues(coordinates):
        raise RuntimeError("Could not write lat/lon values for CSV export.")

    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "CSV"
    options.fileEncoding = "UTF-8"
    options.layerOptions = ["SEPARATOR=COMMA", "CREATE_CSVT=NO"]
    # Omit the legacy image field even when exporting an existing layer.
    options.attributes = [
        index for index, field in enumerate(export_layer.fields())
        if field.name().casefold() != "jpg"
    ]

    result = QgsVectorFileWriter.writeAsVectorFormatV2(
        export_layer, out_csv_path, ctx, options
    )
    if result[0] != QgsVectorFileWriter.NoError:
        raise RuntimeError(f"Failed to export CSV: {result[1]}")

def detect_csv_dialect(file_obj, sample_size=8192):
    """CSVの区切り文字を自動推定してcsv.Dialectを返す"""
    sample = file_obj.read(sample_size)
    file_obj.seek(0)
    try:
        return csv.Sniffer().sniff(sample, delimiters=[",", "\t", ";", "|"])
    except Exception:
        import csv as _csv
        if "\t" in sample:
            return _csv.excel_tab
        elif ";" in sample and sample.count(";") > sample.count(","):
            d = _csv.excel
            d.delimiter = ";"
            return d
        else:
            return _csv.excel

def transform_point(lat, lon, src_epsg="EPSG:4326", dst_crs=None):
    """QgsPointXYをdst_crsに変換（必要な場合のみ）"""
    pt = QgsPointXY(lon, lat)
    if not dst_crs or not dst_crs.isValid():
        return pt
    src = QgsCoordinateReferenceSystem(src_epsg)
    if dst_crs == src:
        return pt
    transform = QgsCoordinateTransform(src, dst_crs, QgsProject.instance())
    return transform.transform(pt)

# streetview
def make_streetview_url(lat: float, lon: float, heading: float = 0.0) -> str:
    """Google Street View のURLを生成（純関数）"""
    if lat is None or lon is None:
        raise ValueError("Invalid coordinates")

    return (
        f"https://www.google.com/maps/@?api=1&map_action=pano"
        f"&viewpoint={lat:.6f},{lon:.6f}"
        f"&heading={heading:.1f}&pitch=0&fov=90"
    )


