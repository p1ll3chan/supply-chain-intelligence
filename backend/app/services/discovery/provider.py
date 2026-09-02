from abc import ABC, abstractmethod
from typing import List, Dict, Any

class SupplierDiscoveryProvider(ABC):
    """
    Abstract base class for supplier discovery providers.
    Provides an abstraction layer to swap out discovery logic (e.g. mock vs web search).
    """

    @abstractmethod
    def discover_suppliers(self, component_name: str, component_category: str) -> List[Dict[str, Any]]:
        """
        Discover potential suppliers for a given component.
        
        Args:
            component_name (str): The name of the component.
            component_category (str): The category of the component.
            
        Returns:
            List[Dict[str, Any]]: A list of dictionaries, where each dict contains supplier candidate data.
            Expected keys in dict: supplier_name, website, contact_email, contact_phone, location, confidence_score
        """
        pass
