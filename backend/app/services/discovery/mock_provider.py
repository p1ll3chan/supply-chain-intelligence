from typing import List, Dict, Any
from app.services.discovery.provider import SupplierDiscoveryProvider

class MockSupplierDiscoveryProvider(SupplierDiscoveryProvider):
    """
    Mock implementation of SupplierDiscoveryProvider for testing and Phase 2.
    """
    
    def discover_suppliers(self, component_name: str, component_category: str) -> List[Dict[str, Any]]:
        # Handle the empty results case
        if "unknown" in component_name.lower():
            return []

        # Return mock candidates
        return [
            {
                "supplier_name": f"Global {component_category} Supply",
                "website": f"https://global{component_category.lower()}supply.example.com",
                "contact_email": f"sales@global{component_category.lower()}supply.example.com",
                "contact_phone": "+1-800-555-0199",
                "location": "Shenzhen, China",
                "confidence_score": 0.95
            },
            {
                "supplier_name": f"Precision {component_name} Makers",
                "website": f"https://precision{component_name.lower().replace(' ', '')}.example.com",
                "contact_email": f"hello@precision{component_name.lower().replace(' ', '')}.example.com",
                "contact_phone": "+49-30-123456",
                "location": "Berlin, Germany",
                "confidence_score": 0.88
            }
        ]
