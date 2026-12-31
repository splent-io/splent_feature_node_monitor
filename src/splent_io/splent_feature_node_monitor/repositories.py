from splent_framework.db import db
from splent_framework.repositories.BaseRepository import BaseRepository

from splent_io.splent_feature_node_monitor.models import NodeSample, NodeSpec


class NodeSampleRepository(BaseRepository):
    def __init__(self):
        super().__init__(NodeSample)

    def latest(self, node):
        return (
            db.session.query(NodeSample)
            .filter(NodeSample.node == node)
            .order_by(NodeSample.at.desc(), NodeSample.id.desc())
            .first()
        )

    def since(self, node, moment):
        return (
            db.session.query(NodeSample)
            .filter(NodeSample.node == node, NodeSample.at >= moment)
            .order_by(NodeSample.at, NodeSample.id)
            .all()
        )

    def prune(self, before) -> int:
        return (
            db.session.query(NodeSample)
            .filter(NodeSample.at < before)
            .delete(synchronize_session=False)
        )


class NodeSpecRepository(BaseRepository):
    def __init__(self):
        super().__init__(NodeSpec)

    def all(self) -> list[NodeSpec]:
        return NodeSpec.query.all()
