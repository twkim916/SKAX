import pytest

from binary_search import binary_search


def test_empty_list():
    assert binary_search([], 1) == -1


@pytest.mark.parametrize(
    "numbers, target, expected",
    [
        ([1, 3, 5, 7, 9], 5, 2),  # 가운데
        ([1, 3, 5, 7, 9], 1, 0),  # 첫 번째
        ([1, 3, 5, 7, 9], 9, 4),  # 마지막
        ([1, 3, 5, 7], 7, 3),  # 길이가 짝수
        ([4], 4, 0),  # 원소가 하나
    ],
)
def test_target_found(numbers, target, expected):
    assert binary_search(numbers, target) == expected


@pytest.mark.parametrize("target", [0, 4, 10])  # 최솟값보다 작음, 중간에 없음, 최댓값보다 큼
def test_target_not_found(target):
    assert binary_search([1, 3, 5, 7, 9], target) == -1
