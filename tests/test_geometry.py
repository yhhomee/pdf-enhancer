import numpy as np
import pytest

from prototype.geometry import map_points, page_transform


def test_pixel_corners_and_center_map_without_height_flip():
    matrix = page_transform((2481, 3509), (595.32, 841.92))
    assert np.allclose(map_points([[0, 0], [2481, 3509], [1240.5, 1754.5]], matrix),
                       [[0, 0], [595.32, 841.92], [297.66, 420.96]])


def test_distinct_ocr_and_display_paths_recover_all_corners():
    source_quad = np.array([[50, 80], [180, 80], [180, 110], [50, 110]])
    o_from_s = np.array([[2, 0, -40], [0, 2, -60], [0, 0, 1]])
    d_from_s = np.diag([0.5, 0.5, 1])
    p_from_d = np.array([[3, 0, 10], [0, 3, 20], [0, 0, 1]])
    quad_o = map_points(source_quad, o_from_s)
    actual = map_points(quad_o, p_from_d @ d_from_s @ np.linalg.inv(o_from_s))
    assert np.allclose(actual, source_quad * 1.5 + [10, 20])


def test_projective_coordinates_are_normalized():
    assert np.allclose(map_points([[4, 2]], [[1, 0, 0], [0, 1, 0], [0.5, 0, 1]]), [[4 / 3, 2 / 3]])
    with pytest.raises(ValueError, match="infinity"):
        map_points([[4, 2]], [[1, 0, 0], [0, 1, 0], [0, 0, 0]])


@pytest.mark.parametrize("size", [(0, 200), (-1, 200), (float('nan'), 200)])
def test_invalid_dimensions_fail(size):
    with pytest.raises(ValueError):
        page_transform(size, (300, 400))
