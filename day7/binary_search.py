def binary_search(numbers, target):
    """오름차순으로 정렬된 리스트에서 target의 인덱스를 반환한다. 없으면 -1."""
    left, right = 0, len(numbers) - 1

    while left <= right:
        mid = (left + right) // 2
        if numbers[mid] == target:
            return mid
        if numbers[mid] < target:
            left = mid + 1
        else:
            right = mid - 1

    return -1
