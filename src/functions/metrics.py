import logging
import os
import boto3
from src.config import get_settings, FAILURES_METRIC_NAME, METRICS_NAMESPACE, METRICS_WITH_OWN_ALARM

logger = logging.getLogger(__name__)
settings = get_settings()
_cloudwatch = None


def get_cloudwatch():
    global _cloudwatch
    if _cloudwatch is None:
        _cloudwatch = boto3.client("cloudwatch", region_name=settings.aws_region)
    return _cloudwatch


def emit_metric(metric_name: str, reason: str) -> None:
    try:
        metric_data = [{
            "MetricName": metric_name,
            "Dimensions": [{"Name": "Reason", "Value": reason}],
            "Value": 1,
            "Unit": "Count",
        }]
        if (metric_name, reason) not in METRICS_WITH_OWN_ALARM:
            metric_data.append({
                "MetricName": FAILURES_METRIC_NAME,
                "Dimensions": [{"Name": "FunctionName", "Value": os.environ["AWS_LAMBDA_FUNCTION_NAME"]}],
                "Value": 1,
                "Unit": "Count",
            })
        get_cloudwatch().put_metric_data(Namespace=METRICS_NAMESPACE, MetricData=metric_data)
    except Exception as e:
        logger.error(f"Failed to emit metric {metric_name}/{reason}: {e}")
