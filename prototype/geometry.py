"""Column-vector transforms between OCR pixels O and normalized page points P."""

import numpy as np


def quad_basis(quad):
    """Return the averaged edges and area of a convex quad, or None for noise."""
    q = np.asarray(quad, dtype=float)
    if q.shape != (4, 2) or not np.isfinite(q).all():
        raise ValueError("OCR quadrilateral must have four finite points")
    edges = np.roll(q, -1, axis=0) - q
    following = np.roll(edges, -1, axis=0)
    turns = edges[:, 0] * following[:, 1] - edges[:, 1] * following[:, 0]
    if np.max(np.abs(turns)) <= 1e-6:
        return None
    if np.any(turns <= 0):
        raise ValueError("OCR quadrilateral must be convex in TL/TR/BR/BL order")
    u = (edges[0] - edges[2]) / 2
    v = (edges[1] - edges[3]) / 2
    area = u[0] * v[1] - u[1] * v[0]
    return (u, v, area) if area > 1e-6 else None


def quad_axis(quad) -> int:
    """Nearest clockwise quarter-axis of the quad's first pair of edges."""
    q = np.asarray(quad, dtype=float)
    edge = (q[1] - q[0]) + (q[2] - q[3])
    return int(np.floor((np.degrees(np.arctan2(edge[1], edge[0])) + 45) / 90) * 90) % 360


def legacy_horizontal(quad) -> bool:
    """Only the old, near-horizontal wide-box contract can omit direction."""
    q = np.asarray(quad, dtype=float)
    width = max(np.linalg.norm(q[0]-q[1]), np.linalg.norm(q[2]-q[3]))
    height = max(np.linalg.norm(q[0]-q[3]), np.linalg.norm(q[1]-q[2]))
    return quad_axis(q) == 0 and height < width * 1.5


def page_transform(image_size: tuple[int, int], page_size: tuple[float, float]) -> np.ndarray:
    values = np.asarray((*image_size, *page_size), dtype=float)
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("Image and page dimensions must be finite and positive")
    return np.diag([page_size[0] / image_size[0], page_size[1] / image_size[1], 1.0])


def map_points(points, matrix) -> np.ndarray:
    points = np.asarray(points, dtype=float)
    matrix = np.asarray(matrix, dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or matrix.shape != (3, 3):
        raise ValueError("Expected N x 2 points and a 3 x 3 matrix")
    if not np.isfinite(points).all() or not np.isfinite(matrix).all():
        raise ValueError("Non-finite geometry")
    mapped = (matrix @ np.column_stack([points, np.ones(len(points))]).T).T
    if (np.abs(mapped[:, 2]) < 1e-12).any():
        raise ValueError("Point maps to infinity")
    return mapped[:, :2] / mapped[:, 2, None]
