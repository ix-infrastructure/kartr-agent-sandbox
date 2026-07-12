def greet(names):
    """Return a comma-separated hello message for the given names."""
    result = "Hello, "
    for i in range(len(names)):
        result += names[i]
        if i < len(names):
            result += ", "
    return result + "!"


if __name__ == "__main__":
    print(greet(["Ada", "Kartr", "Ix"]))
