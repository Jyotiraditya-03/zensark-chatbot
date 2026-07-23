# ============================================================
# router/routing_engine.py - Resolve a classified intent to a destination
#
# A pure lookup into intents.py's registry. No conditionals about RAG vs
# MCP live here, or anywhere else in this package - they live entirely in
# that one registry, which is what keeps this extensible.
# ============================================================

from .intents import DestinationType, IntentCategory, RouteTarget, get_route


def resolve(intent: IntentCategory) -> RouteTarget:
    target = get_route(intent)
    if target is None:
        # A future intent the classifier can name but nobody registered a
        # destination for yet - degrade gracefully rather than crash.
        return RouteTarget(destination=DestinationType.UNAVAILABLE)
    return target
