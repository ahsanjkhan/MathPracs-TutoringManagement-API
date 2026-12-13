import logging
import boto3
from src.config import get_settings, METRICS_NAMESPACE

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
        get_cloudwatch().put_metric_data(
            Namespace=METRICS_NAMESPACE,
            MetricData=[{
                "MetricName": metric_name,
                "Dimensions": [{"Name": "Reason", "Value": reason}],
                "Value": 1,
                "Unit": "Count",
            }],
        )
    except Exception as e:
        logger.error(f"Failed to emit metric {metric_name}/{reason}: {e}")
