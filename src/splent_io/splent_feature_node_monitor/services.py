from splent_io.splent_feature_node_monitor.repositories import NodeMonitorRepository
from splent_framework.services.BaseService import BaseService


class NodeMonitorService(BaseService):
    def __init__(self):
        super().__init__(NodeMonitorRepository())
