from splent_io.splent_feature_node_monitor.models import NodeMonitor
from splent_framework.repositories.BaseRepository import BaseRepository


class NodeMonitorRepository(BaseRepository):
    def __init__(self):
        super().__init__(NodeMonitor)
