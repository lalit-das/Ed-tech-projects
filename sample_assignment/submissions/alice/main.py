def flatten(lst):
    """
    Flatten a nested list into a single flat list, recursively.
    """
    result = []
    for item in lst:
        if isinstance(item, list):
            # recurse into the nested list and extend with its flattened result
            result.extend(flatten(item))
        else:
            result.append(item)
    return result


if __name__ == "__main__":
    print(flatten([1, [2, 3, [4, 5]], 6]))   # [1, 2, 3, 4, 5, 6]
    print(flatten([]))                        # []
    print(flatten([1, 2, 3]))                  # [1, 2, 3]
    print(flatten([[[[1]]]]))                  # [1]
