import pandas as pd
from typing import List, Tuple, Dict, Any
from io import BytesIO
from app.schemas.component import ComponentCreate
from pydantic import ValidationError

REQUIRED_COLUMNS = [
    "component_name",
    "component_category",
    "quantity_required",
    "unit",
    "required_date"
]

# Optional columns for industry-agnostic materials (any manufacturing sector)
OPTIONAL_TEXT_COLUMNS = ["industry", "hsn_code", "description"]

def parse_components_excel(file_content: bytes) -> Tuple[List[ComponentCreate], List[Dict[str, Any]]]:
    """
    Parses an Excel file containing component requirements.
    Returns a tuple of (valid_components, errors).
    """
    try:
        df = pd.read_excel(BytesIO(file_content))
    except Exception as e:
        return [], [{"row": 0, "error": f"Failed to read Excel file: {str(e)}"}]

    # Check for missing columns
    missing_cols = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_cols:
        return [], [{"row": 0, "error": f"Missing required columns: {', '.join(missing_cols)}"}]

    valid_components = []
    errors = []

    for index, row in df.iterrows():
        # Add 2 to index to get the actual Excel row number (1-indexed + header row)
        row_num = index + 2
        
        try:
            # Prepare data dictionary, handling NaNs
            data = {
                "component_name": str(row["component_name"]) if pd.notna(row["component_name"]) else "",
                "component_category": str(row["component_category"]) if pd.notna(row["component_category"]) else "",
                "quantity_required": float(row["quantity_required"]) if pd.notna(row["quantity_required"]) else -1.0,
                "unit": str(row["unit"]) if pd.notna(row["unit"]) else "",
                # Handle dates carefully, pandas might read them as Timestamps or strings
                "required_date": row["required_date"].date() if pd.notna(row["required_date"]) and hasattr(row["required_date"], 'date') else row["required_date"]
            }
            for col in OPTIONAL_TEXT_COLUMNS:
                if col in df.columns and pd.notna(row[col]):
                    value = row[col]
                    # HSN codes are numeric-looking; keep them as clean strings ("7208", not "7208.0")
                    if isinstance(value, float) and value.is_integer():
                        value = int(value)
                    data[col] = str(value).strip()

            # Pydantic validation
            component = ComponentCreate(**data)
            valid_components.append(component)
        except ValidationError as e:
            # Extract readable errors from Pydantic
            error_msgs = [f"{err['loc'][0]}: {err['msg']}" for err in e.errors()]
            errors.append({"row": row_num, "error": ", ".join(error_msgs)})
        except Exception as e:
             errors.append({"row": row_num, "error": str(e)})

    return valid_components, errors
