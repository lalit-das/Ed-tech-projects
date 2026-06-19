def flatten(lst):
    stack = list(lst)
    result = []
    while stack:
        x = stack.pop(0)
        if type(x) == list:
            stack = x + stack
        else:
            result.append(x)
    return result

print(flatten([1, [2, 3, [4, 5]], 6]))
