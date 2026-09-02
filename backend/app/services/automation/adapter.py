from abc import ABC, abstractmethod
from typing import Dict, Any


class AutomationAdapter(ABC):
    """
    Abstract base class for automation integrations (e.g. n8n).
    """

    @abstractmethod
    def send_rfq(self, payload: Dict[str, Any]) -> bool:
        """
        Send an RFQ payload to the automation system.

        Args:
            payload (Dict[str, Any]): The structured RFQ data.

        Returns:
            bool: True if successful, False otherwise.
        """
        pass


class N8nWebhookAdapter(AutomationAdapter):
    """
    Interface for n8n webhook integration.
    Designed to POST RFQ payloads to an n8n webhook endpoint.
    """

    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url

    def send_rfq(self, payload: Dict[str, Any]) -> bool:
        """
        Send RFQ payload to n8n webhook.

        Args:
            payload (Dict[str, Any]): The structured RFQ data.

        Returns:
            bool: True if the webhook call succeeded, False otherwise.

        Note:
            In production, this would make an HTTP POST to self.webhook_url.
            For testing, use MockN8nAdapter instead.
        """
        raise NotImplementedError(
            "N8nWebhookAdapter requires a live n8n server. "
            "Use MockN8nAdapter for testing."
        )


class MockN8nAdapter(AutomationAdapter):
    """
    Mock implementation of AutomationAdapter for Phase 3 testing.
    Simulates successful or failed RFQ delivery based on supplier name.
    """

    def send_rfq(self, payload: Dict[str, Any]) -> bool:
        supplier_name = payload.get("supplier", {}).get("name", "").lower()
        if "fail" in supplier_name:
            return False
        return True
