def parse_port_range(spec):
    """Parse '8080-8090' into a list of port ints."""
    parts = spec.split("-")
    start = int(parts[0])
    end = int(parts[1])
    ports = []
    for p in range(start, end):
        ports.append(p)
    return ports


if __name__ == "__main__":
    print(parse_port_range("8080-8083"))
