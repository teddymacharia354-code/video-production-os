"""Live projection and relationship queries against the existing Aura database."""

from datetime import datetime, timezone
import json
from threading import Lock, RLock
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from video_os.core.graph import GraphNotConfiguredError

SCOPE = "video-production-os"


class AuraProjection:
    def __init__(self, settings, driver=None):
        self.settings = settings
        self.driver = driver
        self.lock = Lock()
        self.write_lock = RLock()
        self.next_probe = 0.0
        self.healthy = False
        self.checked_at = None
        self.sync_counts = None
        uri = urlsplit(settings.neo4j_uri or "")
        self.configured = settings.neo4j_mode == "live" and bool(
            uri.scheme == "neo4j+s" and uri.hostname and uri.hostname.endswith(".databases.neo4j.io")
            and not uri.username and not uri.password and not uri.query and not uri.fragment
            and settings.neo4j_user and settings.neo4j_password
        )

    def _driver(self):
        if not self.configured:
            raise GraphNotConfiguredError("The existing Aura database connection is not configured.")
        with self.lock:
            if self.driver is None:
                from neo4j import GraphDatabase
                self.driver = GraphDatabase.driver(
                    self.settings.neo4j_uri, auth=(self.settings.neo4j_user, self.settings.neo4j_password),
                    connection_timeout=4, connection_acquisition_timeout=6, max_transaction_retry_time=2,
                    max_connection_pool_size=2,
                )
            return self.driver

    def close(self):
        with self.lock:
            if self.driver is not None:
                self.driver.close()
                self.driver = None

    def _query(self, statement, *, timeout=5, access="READ", **params):
        from neo4j import Query
        from neo4j.exceptions import DriverError, Neo4jError

        try:
            with self._driver().session(database=self.settings.neo4j_database, default_access_mode=access) as session:
                records = [dict(row) for row in session.run(Query(statement, timeout=timeout), **params)]
            self.healthy = True
            self.checked_at = datetime.now(timezone.utc).isoformat()
            self.next_probe = monotonic() + 60
            return records
        except (DriverError, Neo4jError, OSError, ValueError, ImportError):
            self.healthy = False
            self.checked_at = datetime.now(timezone.utc).isoformat()
            self.next_probe = monotonic() + 30
            raise GraphNotConfiguredError("Aura is unavailable or rejected the operation.") from None

    def status(self, refresh=False):
        if self.configured and (refresh or monotonic() >= self.next_probe):
            try:
                # Probe the actual target database. The driver reconnects as needed.
                self._query("RETURN 1 AS ready")
            except GraphNotConfiguredError:
                pass
        return {"configured": self.configured, "connected": self.healthy if self.configured else False,
                "last_checked_at": self.checked_at, "last_sync": self.sync_counts}

    def sync(self, projection, full=True):
        nodes = [{"id": n["id"], "kind": n["label"], "payload": json.dumps(n["properties"])}
                 for n in projection["nodes"]]
        edges = [{"start": e["start"], "end": e["end"], "kind": e["type"], "payload": json.dumps(e["properties"])}
                 for e in projection["relationships"]]
        with self.write_lock:
            counts = self._query(
                """CALL () {
                UNWIND $nodes AS row
                MERGE (n:VideoOSProjection {workspace: $scope, id: row.id})
                SET n.kind = row.kind, n.payload = row.payload, n.generation = $generation
                RETURN count(n) AS nodes
            }
            CALL () {
                UNWIND $edges AS row
                MATCH (a:VideoOSProjection {workspace: $scope, id: row.start}),
                      (b:VideoOSProjection {workspace: $scope, id: row.end})
                MERGE (a)-[r:VIDEO_OS_LINK {kind: row.kind}]->(b)
                SET r.payload = row.payload, r.generation = $generation
                RETURN count(r) AS relationships
            }
            CALL () {
                MATCH (a:VideoOSProjection {workspace:$scope})-[r:VIDEO_OS_LINK]->
                      (b:VideoOSProjection {workspace:$scope})
                WHERE $full AND coalesce(r.generation, '') <> $generation
                DELETE r
                RETURN count(*) AS removed_links
            }
            CALL () {
                MATCH (n:VideoOSProjection {workspace:$scope})
                WHERE $full AND coalesce(n.generation, '') <> $generation AND NOT (n)--()
                DELETE n
                RETURN count(*) AS removed_nodes
            }
            RETURN nodes, relationships, removed_links, removed_nodes""",
                timeout=20, access="WRITE", scope=SCOPE, nodes=nodes, edges=edges,
                full=full, generation=uuid4().hex,
            )
        if full:
            self.sync_counts = counts[0]
        return counts[0]

    def capability_engines(self, capabilities):
        if not capabilities or not self.configured or (not self.healthy and monotonic() < self.next_probe):
            return []
        try:
            result = self._query(
                """MATCH (e:VideoOSProjection {workspace: $scope})-[r:VIDEO_OS_LINK]->
                         (c:VideoOSProjection {workspace: $scope})
                   WHERE r.kind = 'ENGINE_HAS_CAPABILITY' AND c.id IN $capabilities
                   RETURN DISTINCT e.id AS id ORDER BY id""",
                scope=SCOPE, capabilities=[f"capability:{c}" for c in capabilities],
            )
            return [r["id"].removeprefix("engine:") for r in result]
        except GraphNotConfiguredError:
            return []

    def engine_context(self, engine_id):
        rows = self._query(
            """MATCH (n:VideoOSProjection {workspace: $scope, id: $id})
               CALL (n) {
                  OPTIONAL MATCH (n)-[r:VIDEO_OS_LINK]-(m:VideoOSProjection {workspace: $scope})
                  RETURN collect(CASE WHEN m IS NULL THEN null ELSE
                    {id:m.id, kind:m.kind, link:r.kind, properties:m.payload} END) AS related
               }
               CALL (n) {
                  OPTIONAL MATCH (n)-[:VIDEO_OS_LINK {kind:'ENGINE_HAS_CAPABILITY'}]->
                      (c:VideoOSProjection {workspace:$scope})<-[:VIDEO_OS_LINK {kind:'ENGINE_HAS_CAPABILITY'}]-
                      (other:VideoOSProjection {workspace:$scope})
                  WHERE other <> n
                  WITH other, count(DISTINCT c) AS overlap ORDER BY overlap DESC, other.id LIMIT 12
                  RETURN collect(CASE WHEN other IS NULL THEN null ELSE
                      {id:other.id, overlap:overlap, properties:other.payload} END) AS alternatives
               }
               RETURN n.payload AS engine, related, alternatives""",
            scope=SCOPE, id=f"engine:{engine_id}",
        )
        if not rows:
            return {"engine": None, "related": [], "alternatives": []}
        return {"engine": json.loads(rows[0]["engine"]),
                "related": [{**r, "properties": json.loads(r["properties"])} for r in rows[0]["related"]],
                "alternatives": [{**r, "properties": json.loads(r["properties"])} for r in rows[0]["alternatives"]]}


def sync_projection(settings, projection: dict) -> dict:
    aura = AuraProjection(settings)
    try:
        return {"connected_to_neo4j": True, "database": settings.neo4j_database, **aura.sync(projection)}
    finally:
        aura.close()
