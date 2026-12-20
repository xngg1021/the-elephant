"""Optional third domain, on the frozen interface."""
import networkx as nx

from boundary import Gate, observe
from flow import execute


def route(view):
    graph = nx.DiGraph()
    graph.add_weighted_edges_from(view["roads"])
    graph.remove_edges_from(view["closed"])
    try:
        cost, path = nx.single_source_dijkstra(graph, "dock", "hall")
        return dict(ok=True, path=path, cost=cost)
    except nx.NetworkXNoPath:
        return dict(ok=False, reason="unreachable")


def receive(view):
    path = view["route"]["path"]
    return dict(ok=True, itinerary=path, arrival=view["start"] + view["route"]["cost"])


def review(req, out):
    prices = {(a, b): c for a, b, c in req["roads"] if [a, b] not in req["closed"]}
    path = out["receive"]["itinerary"]
    links = list(zip(path, path[1:]))
    return (path[0] == "dock" and path[-1] == "hall" and all(k in prices for k in links)
            and out["receive"]["arrival"] == req["start"] + sum(prices[k] for k in links))


def run(folder):
    folder.mkdir()
    host = Gate(folder, "C")
    steps = [("route", "planner", ("roads", "closed"), route),
             ("receive", "receiver", ("route", "start"), receive)]
    roads = [["dock", "gate", 1], ["gate", "hall", 1], ["dock", "hall", 5]]
    closed = [["gate", "hall"], ["dock", "hall"]]
    summary = []
    for i in range(3):
        event = execute(host, steps, review, "freight", i + 1, dict(roads=roads, closed=closed[:i], start=9),
                        {"closed": "dispatcher"}, "dispatcher")
        leg = event["outputs"]["route"]
        summary.append(dict(path=leg.get("path"), cost=leg.get("cost"), state=event["state"],
                            writes=observe(folder, event["key"], event.get("payload", {}))[1]))
    return summary
