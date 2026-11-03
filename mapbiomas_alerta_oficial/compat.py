# -*- coding: utf-8 -*-
"""QGIS 3.22 – 4.x compatibility helpers.

QGIS 4 (Qt6/PyQt6) only exposes scoped enums (e.g. Qgis.MessageLevel.Warning),
while old 3.x releases only guarantee the unscoped names (Qgis.Warning).
Likewise QgsField takes QVariant.Type up to 3.36 and QMetaType.Type from 3.38
(QVariant.Type doesn't exist in PyQt6). Everything version-dependent is
resolved once here, so the rest of the plugin uses plain constants.
"""

from qgis.PyQt.QtCore import QMetaType
from qgis.core import Qgis, QgsVectorFileWriter, QgsWkbTypes
from qgis.gui import QgsMapToolIdentify

try:  # Absent in PyQt6.
    from qgis.PyQt.QtCore import QVariant
except ImportError:  # pragma: no cover - Qt6 only
    QVariant = None


def _enum(owner, scope, member, legacy=None):
    """Return a scoped enum member, falling back to its unscoped name."""
    scoped = getattr(owner, scope, None)
    value = getattr(scoped, member, None) if scoped is not None else None
    if value is None:
        value = getattr(owner, legacy or member)
    return value


MSG_INFO = _enum(Qgis, "MessageLevel", "Info")
MSG_WARNING = _enum(Qgis, "MessageLevel", "Warning")
MSG_CRITICAL = _enum(Qgis, "MessageLevel", "Critical")
MSG_SUCCESS = _enum(Qgis, "MessageLevel", "Success")

WRITER_NO_ERROR = _enum(QgsVectorFileWriter, "WriterError", "NoError")
WRITER_CREATE_OR_OVERWRITE_LAYER = _enum(
    QgsVectorFileWriter, "ActionOnExistingFile", "CreateOrOverwriteLayer"
)

IDENTIFY_TOP_DOWN_ALL = _enum(QgsMapToolIdentify, "IdentifyMode", "TopDownAll")

_layer_type = getattr(Qgis, "LayerType", None)
if _layer_type is not None and getattr(_layer_type, "Vector", None) is not None:
    VECTOR_LAYER_TYPE = _layer_type.Vector
else:  # QGIS < 3.30
    from qgis.core import QgsMapLayerType

    VECTOR_LAYER_TYPE = QgsMapLayerType.VectorLayer

_geometry_type = getattr(Qgis, "GeometryType", None)
if (
    _geometry_type is not None
    and getattr(_geometry_type, "Polygon", None) is not None
):
    POLYGON_GEOMETRY = _geometry_type.Polygon
else:  # QGIS < 3.30
    POLYGON_GEOMETRY = QgsWkbTypes.PolygonGeometry


def _qgis_version_int():
    try:
        return int(Qgis.QGIS_VERSION_INT)
    except (AttributeError, TypeError, ValueError):
        return 0


if (
    QVariant is None
    or not hasattr(QVariant, "String")  # PyQt6: QVariant has no Type enum
    or _qgis_version_int() >= 33800
):
    FIELD_STRING = QMetaType.Type.QString
    FIELD_DOUBLE = QMetaType.Type.Double
else:  # Some QGIS 3 releases expect QVariant.Type here.
    FIELD_STRING = QVariant.String
    FIELD_DOUBLE = QVariant.Double
