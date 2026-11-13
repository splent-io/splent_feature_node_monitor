from flask_wtf import FlaskForm
from wtforms import SubmitField


class SplentFeatureNodeMonitorForm(FlaskForm):
    submit = SubmitField("Save splent_feature_node_monitor")
